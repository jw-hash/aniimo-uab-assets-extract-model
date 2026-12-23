import http.client
import json
from html.parser import HTMLParser
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aniimo.jobs import Jobs, commands
from aniimo.engine_runner import ENGINES, ROOT as ENGINE_ROOT, command_from_env
from aniimo.pipeline.pipeline_paths import output_paths
from aniimo.pipeline.motion_sources import motion_group_ids
from aniimo.server import Server
from aniimo.settings import UserError, job_config


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / '游戏 assets'
        self.dest = self.root / '输出 results'
        self.source.mkdir()
        self.opts = dict(input_dir=str(self.source), output_dir=str(self.dest), asset_platform='android', pipeline='scan')

    def test_config_platform_and_validation(self):
        config, android = job_config(self.opts)
        _, windows = job_config(dict(self.opts, asset_platform='windows'))
        self.assertNotEqual(android, windows)
        self.assertEqual(config['input_dir'], str(self.source))
        for override in (
            {'characters': ['../escape']}, {'jobs': True}, {'options': {'shell': True}},
            {'output_dir': str(self.source / 'out')}, {'input_dir': str(self.root / 'missing')},
        ):
            with self.subTest(override=override), self.assertRaises(UserError):
                job_config(dict(self.opts, **override))

    def test_pipeline_mapping(self):
        cfg, _ = job_config(dict(self.opts, pipeline='all', characters=['10373'], options={'sample': True}))
        stages = commands(cfg, 'blender')
        self.assertEqual([s for s, _ in stages], ['scan', 'export', 'platform', 'assemble', 'nla', 'catalog'])
        self.assertEqual(stages[4][1][-2:], ['10373', 'sample'])

    def test_blender_intermediate_is_private_build_state(self):
        project = self.root / 'project'
        with patch.dict('os.environ', {'ANIIMO_OUTPUT': str(project)}):
            base, final = output_paths()
        self.assertEqual(base.relative_to(project).as_posix(), 'V5/.work/base/Blender')
        self.assertEqual(final.relative_to(project).as_posix(), 'V5/NLA120')
        self.assertTrue((Path(__file__).resolve().parent.parent / 'aniimo/pipeline/orientation.py').is_file())
        self.assertFalse((Path(__file__).resolve().parent.parent / 'aniimo/pipeline/mirror_x.py').exists())

    def test_derived_character_exports_parent_and_npc_motion_sources(self):
        self.assertEqual(motion_group_ids('1059403'), {'1059403', '10594'})
        self.assertEqual(motion_group_ids('1001201'), {'1001201', '10012'})
        self.assertEqual(motion_group_ids('10784'), {'10784', '10783'})
        self.assertEqual(motion_group_ids('10371'), {'10371'})

    def test_interface_has_complete_localisation_dictionary(self):
        static = Path(__file__).resolve().parent.parent / 'aniimo/static'
        source = (static / 'i18n.js').read_text(encoding='utf-8')
        obj = source.split('const zh = ', 1)[1].split('\n  };', 1)[0].strip().lstrip('{').rstrip().rstrip(',')
        translations = json.loads('{' + obj + '}')
        self.assertTrue(translations)
        self.assertIn('Input & Output', translations)
        reversed_map = {value: key for key, value in translations.items()}
        texts = []
        class Collect(HTMLParser):
            def handle_data(self, data):
                data = data.strip()
                if data and re.search('[\u4e00-\u9fff]', data) and data != '中文':
                    texts.append(data)
            def handle_starttag(self, tag, attrs):
                for key, value in attrs:
                    if key in ('placeholder', 'title', 'aria-label') and value and re.search('[\u4e00-\u9fff]', value):
                        texts.append(value)
        Collect().feed((static / 'index.html').read_text(encoding='utf-8'))
        self.assertEqual([value for value in texts if value not in reversed_map], [])
        app = (static / 'app.js').read_text(encoding='utf-8')
        keys = re.findall(r'\bt\("([^"]+)"', app)
        self.assertEqual([key for key in keys if key not in translations], [])

    def test_export_engines_have_descriptive_names_and_resolve(self):
        self.assertEqual(set(ENGINES), {'assets', 'v4', 'v44', 'v45'})
        self.assertEqual(set(ENGINES.values()), {'extract_unity_assets.py', 'export_rigged_models.py',
                                                'export_shellfur_models.py', 'export_optimized_models.py'})
        for name in ENGINES.values():
            self.assertTrue((ENGINE_ROOT / name).is_file(), name)
            self.assertFalse(name.startswith(('uab_extract', 'uab_to_model')))
        for pipeline, engine in ENGINES.items():
            env = {'ANIIMO_INPUT': str(self.source), 'ANIIMO_OUTPUT': str(self.dest), 'ANIIMO_PIPELINE': pipeline,
                   'ANIIMO_OPTIONS': json.dumps({'asset_mode': 'list'} if pipeline == 'assets' else {}),
                   'ANIIMO_JOBS': '1', 'ANIIMO_PLATFORM': 'auto', 'ANIIMO_SNIFF': '1'}
            argv = command_from_env(env)
            self.assertEqual(Path(argv[argv.index('-u') + 1]).name, engine)

    def test_queue_cancel_interrupt_and_replay(self):
        q = Jobs(self.root / 'state', '', start=False)
        mock_deps = {'UnityPy': '1', 'numpy': '1', 'PIL': '1'}
        with patch('aniimo.jobs.dependencies', return_value=mock_deps):
            j = q.submit(self.opts)
            self.assertEqual(q.cancel(j['id'])['status'], 'cancelled')
            j2 = q.submit(self.opts)
        q.event(j2['id'], 'scan', 'info', '第一行')
        q.event(j2['id'], 'scan', 'warning', '第二行')
        a, b = q.events(j2['id'])
        self.assertEqual(q.events(j2['id'], a['seq']), [b])
        q.close()
        restored = Jobs(self.root / 'state', '', start=False)
        self.addCleanup(restored.close)
        self.assertEqual(restored.get(j2['id'])['status'], 'interrupted')

    def test_api_and_origin(self):
        q = Jobs(self.root / 'state', '', start=False)
        self.addCleanup(q.close)
        server = Server(('127.0.0.1', 0), q, [self.root])
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        conn = http.client.HTTPConnection('127.0.0.1', server.http_port, timeout=6)
        self.addCleanup(conn.close)

        def call(method, path, data=None, **headers):
            if data is not None:
                data = json.dumps(data).encode()
                headers['Content-Type'] = 'application/json'
            conn.request(method, path, data, headers)
            r = conn.getresponse()
            return r.status, r.read()

        self.assertEqual(call('GET', '/api/env')[0], 200)
        self.assertEqual(call('GET', '/api/env', Host='wrong.test')[0], 403)
        self.assertEqual(call('GET', '/api/env', Origin='https://wrong.test')[0], 403)
        self.assertEqual(call('POST', '/api/check', self.opts)[0], 400)
        auth = {'X-Token': server.token}
        self.assertEqual(call('POST', '/api/check', self.opts, **auth)[0], 200)
        self.assertEqual(call('POST', '/api/browse', {'path': str(self.source)}, **auth)[0], 200)
        self.assertEqual(call('POST', '/api/browse', {'path': str(self.root.parent)}, **auth)[0], 400)


if __name__ == '__main__':
    unittest.main()
