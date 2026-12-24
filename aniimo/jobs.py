"""Durable local job queue, process supervision and replayable log events."""
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from threading import Condition, Thread
import time
from uuid import uuid4

from .settings import BLENDER_PIPELINES, LEGACY, ROOT, TERMINAL, UserError, dependencies, job_config

SCRIPTS = ROOT / 'aniimo/pipeline'


def commands(config, blender):
    pipeline, opt = config['pipeline'], config['options']
    py = [sys.executable, '-B', '-u']
    if pipeline in LEGACY:
        tasks = [('export_glb' if pipeline == 'glb' else 'engine', [*py, str(ROOT / 'aniimo/engine_runner.py')])]
        if pipeline == 'glb':
            _, project = job_config(config)
            tasks.append(('verify_glb', [*py, str(SCRIPTS / 'verify_glb.py'), '--root', str(project), '--report', str(project / 'glb_report.json')]))
        return tasks
    tasks = []
    if pipeline in ('scan', 'export', 'platform', 'all'):
        stages = ['scan']
        if pipeline != 'scan':
            stages.append('export')
        if pipeline in ('platform', 'all'):
            stages.append('platform')
        tasks.extend((stage, [*py, str(SCRIPTS / 'extract.py'), stage]) for stage in stages)
    if pipeline in (*BLENDER_PIPELINES, 'catalog'):
        ids = config['characters'] or ['batch', '0', '1']
        def run(script, *extra):
            return [blender, '-b', '-t', str(config['jobs']), '--factory-startup', '--python-exit-code', '1', '-P', str(SCRIPTS / script), '--', *ids, *extra]
        if pipeline in ('build', 'all', 'actions'):
            tasks.append(('assemble', run('assemble_v5_aligned.py', *(['reuse'] if pipeline == 'actions' else []))))
            tasks.append(('nla', run('tracks120_aligned.py', *(['sample'] if opt.get('sample', True) else []))))
        if pipeline == 'verify' or pipeline != 'catalog' and opt.get('render'):
            tasks.append(('verify', run('tracks120_aligned.py', 'verify', 'sample', *(['render'] if opt.get('render') else []))))
        if pipeline != 'verify':
            tasks.append(('catalog', [*py, str(SCRIPTS / 'index120_aligned.py')]))
    return tasks


class Jobs:
    def __init__(self, state, blender, *, start=True):
        self.state = Path(state)
        self.state.mkdir(parents=True, exist_ok=True)
        self.db = self.state / 'jobs.sqlite3'
        self.blender = blender
        self.cv = Condition()
        self.process = None
        self.active = None
        self.closed = False
        self.thread = None
        with closing(self.connect()) as c, c:
            c.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, status TEXT NOT NULL, config TEXT NOT NULL,
                stage TEXT, created REAL, started REAL, ended REAL, error TEXT, project TEXT, progress REAL);
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL,
                ts REAL, stage TEXT, level TEXT, line TEXT);
            CREATE INDEX IF NOT EXISTS events_by_job ON events(job, seq);''')
            c.execute("UPDATE jobs SET status='interrupted',ended=?,error='The service restarted. Click Retry to run this job again.' WHERE status IN ('running','queued')", (time.time(),))
        if start:
            self.thread = Thread(target=self.loop, name='aniimo-jobs', daemon=True)
            self.thread.start()

    def connect(self):
        c = sqlite3.connect(self.db, timeout=20)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def job(row):
        if row is None:
            raise UserError('Job not found.')
        job = dict(row)
        job['config'] = json.loads(job['config'])
        return job

    def get(self, key):
        with closing(self.connect()) as c:
            return self.job(c.execute('SELECT * FROM jobs WHERE id=?', (key,)).fetchone())

    def list(self):
        with closing(self.connect()) as c:
            return [self.job(r) for r in c.execute('SELECT * FROM jobs ORDER BY created DESC LIMIT 100')]

    def submit(self, body):
        config, project = job_config(body)
        opts, pipeline = config['options'], config['pipeline']
        if (pipeline in BLENDER_PIPELINES or pipeline in LEGACY and any(opts.get(k) for k in ('fbx', 'blend', 'shell_fur'))) and not self.blender:
            raise UserError('This workflow requires Blender. Install Blender 4.5 LTS or set --blender and try again.')
        deps = dependencies()
        if pipeline in ('scan', 'export', 'platform', 'all', *LEGACY) and any(not deps[k] for k in ('UnityPy', 'numpy', 'PIL')):
            raise UserError('UnityPy, NumPy or Pillow is missing. Install requirements.txt first.')
        key = uuid4().hex
        with self.cv, closing(self.connect()) as c, c:
            if self.closed:
                raise UserError('The service is shutting down.')
            c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?)', (key, 'queued', json.dumps(config), None, time.time(), None, None, None, str(project), None))
            self.cv.notify_all()
        return self.get(key)

    def events(self, key, after=0):
        with closing(self.connect()) as c:
            return [dict(r) for r in c.execute('SELECT seq,ts,stage,level,line FROM events WHERE job=? AND seq>? ORDER BY seq LIMIT 500', (key, after))]

    def event(self, key, stage, level, line):
        with closing(self.connect()) as c, c:
            c.execute('INSERT INTO events(job,ts,stage,level,line) VALUES(?,?,?,?,?)', (key, time.time(), stage, level, line[:16000]))
        with self.cv:
            self.cv.notify_all()

    def update(self, key, **data):
        with closing(self.connect()) as c, c:
            c.execute('UPDATE jobs SET '+','.join(k+'=?' for k in data)+' WHERE id=?', (*data.values(), key))

    def cancel(self, key):
        with self.cv:
            j = self.get(key)
            if j['status'] not in TERMINAL:
                self.update(key, status='cancelled', ended=time.time(), error='Cancelled by the user.')
                if self.active == key and self.process is not None:
                    stop_process(self.process)
                self.cv.notify_all()
        return self.get(key)

    def close(self):
        with self.cv:
            self.closed = True
            if self.process:
                stop_process(self.process)
            self.cv.notify_all()
        if self.thread:
            self.thread.join(8)

    def loop(self):
        while True:
            with self.cv:
                if self.closed:
                    return
                with closing(self.connect()) as c:
                    row = c.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
                if row is None:
                    self.cv.wait(2)
                    continue
                job = self.job(row)
                key = self.active = job['id']
                self.update(key, status='running', started=time.time())
            try:
                self.execute(job)
                with self.cv:
                    if self.get(key)['status'] != 'cancelled':
                        self.update(key, status='interrupted' if self.closed else 'completed', ended=time.time(), progress=None if self.closed else 100)
            except Exception as exc:
                self.event(key, self.get(key)['stage'], 'error', str(exc))
                with self.cv:
                    if self.get(key)['status'] != 'cancelled':
                        self.update(key, status='interrupted' if self.closed else 'failed', error=str(exc), ended=time.time())
            finally:
                with self.cv:
                    self.active = self.process = None
                    self.cv.notify_all()

    def execute(self, job):
        key, cfg = job['id'], job['config']
        _, project = job_config(cfg)
        if str(project) != job['project']:
            raise UserError('The project directory has changed.')
        if project.is_dir() and any(p.is_symlink() or getattr(p, 'is_junction', lambda: False)() for p in project.rglob('*')):
            raise UserError('The output workspace contains a symbolic link or junction; use an independent output directory.')
        tmp = project / '.tmp'
        tmp.mkdir(parents=True, exist_ok=True)
        opts = cfg['options']
        env = dict(os.environ, ANIIMO_INPUT=cfg['input_dir'], ANIIMO_OUTPUT=str(project), ANIIMO_PLATFORM=cfg['asset_platform'],
                   ANIIMO_JOBS=str(cfg['jobs']), ANIIMO_CHARACTERS=','.join(cfg['characters']) or 'all', ANIIMO_SNIFF='1' if opts.get('sniff', True) else '0',
                   ANIIMO_OPTIONS=json.dumps(opts), ANIIMO_PIPELINE=cfg['pipeline'], PARMON_ROOT=opts.get('root_motion', 'keep'), BLENDER_BIN=self.blender,
                   TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp), BLENDER_USER_RESOURCES=str(tmp / 'blender'), OPENBLAS_NUM_THREADS='1',
                   PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
        for stage, command in commands(cfg, self.blender):
            with self.cv:
                if self.closed or self.get(key)['status'] == 'cancelled':
                    return
                self.update(key, stage=stage)
                p = self.process = subprocess.Popen(command, cwd=project, env=env, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                    start_new_session=os.name != 'nt', creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0))
            self.event(key, stage, 'info', f'Starting stage: {stage}')
            started = time.monotonic()
            try:
                with p.stdout:
                    for line in p.stdout:
                        line = line.strip('\r\n')
                        if line:
                            keyline = line.casefold().lstrip()
                            lvl = 'error' if keyline.startswith(('error', 'traceback', 'fatal')) else 'warning' if keyline.startswith(('warn', '[warn')) else 'info'
                            self.event(key, stage, lvl, line)
            finally:
                code = p.wait()
                with self.cv:
                    self.process = None
            if self.closed or self.get(key)['status'] == 'cancelled':
                return
            if code:
                raise RuntimeError(f'Stage {stage} failed (exit code {code}). Check the detailed log.')
            self.event(key, stage, 'info', f'Completed stage: {stage} ({time.monotonic()-started:.1f}s)')


def stop_process(p):
    if p.poll() is not None:
        return
    try:
        if os.name == 'nt':
            taskkill = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/taskkill.exe'
            done = subprocess.run([str(taskkill), '/T', '/F', '/PID', str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
            if done.returncode and p.poll() is None:
                p.kill()
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        if p.poll() is None:
            p.kill()
