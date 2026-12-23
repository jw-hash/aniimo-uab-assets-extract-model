"""Loopback-only WebUI and JSON/SSE API (Python standard library)."""
import argparse
from contextlib import contextmanager
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import time
from urllib.parse import parse_qs, quote, unquote, urlsplit
import webbrowser

from . import __version__
from .jobs import Jobs
from .settings import MOBILE, ROOT, TERMINAL, UserError, detect_blender, environment, inside, locations, path_value

STATIC = ROOT / 'aniimo/static'
ICONS = ROOT / 'Aniimo_UI_Img_ResearchBook_Enter'
JOB_ROUTE = re.compile(r'/api/jobs/([0-9a-f]{32})(?:/(cancel|retry|events|log|results|files)(?:/(.*))?)?')
ICON = re.compile(r'UI_Img_ResearchBook_Enter_([0-9]{5}(?:[0-9]{2})?)\.png\Z')
OUTPUTS = frozenset(('.blend', '.glb', '.fbx', '.obj', '.mtl', '.materials', '.png', '.jpg', '.jpeg', '.webp', '.wav', '.ogg', '.exr', '.bin', '.zip', '.csv', '.json', '.txt', '.html', '.bytes', '.shader', '.asset'))


def json_file(path):
    return json.loads(path.read_bytes())


def default_roots():
    root = Path.home().resolve()
    defaults = [root]
    for p in (Path('/mnt'), Path('/Volumes'), Path('/media'), root / 'storage/shared'):
        if p.is_dir() and os.access(p, os.R_OK):
            defaults.append(p.resolve())
    if os.name == 'nt':
        defaults.extend(p for x in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' if (p := Path(f'{x}:/')).is_dir())
    return list(dict.fromkeys(defaults))


@contextmanager
def state_lock(state):
    """Prevent another server from recycling or running this queue."""
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'server.lock').open('a+b') as f:
        f.seek(0, 2)
        if f.tell() == 0:
            f.write(b'0'); f.flush()
        f.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise UserError('This state directory is already in use by another WebUI instance.') from exc
        yield


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, manager, roots):
        super().__init__(address, Handler)
        self.manager = manager
        self.roots = roots
        self.token = secrets.token_urlsafe(32)
        self.icons = {m[1]: p for p in ICONS.glob('*.png') if (m := ICON.fullmatch(p.name))}
        self.http_port = self.server_address[1]
        self.hostnames = {f'{h}:{self.http_port}' for h in ('127.0.0.1', 'localhost')}


class Handler(BaseHTTPRequestHandler):
    server_version = 'AniimoWebUI'
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass  # Detailed operation logs are stored in the local queue, not printed per request.

    def header_block(self, status, kind, size=None, **extra):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if size is not None:
            self.send_header('Content-Length', str(size))
            if self.close_connection:
                self.send_header('Connection', 'close')
        else:
            self.send_header('Connection', 'close')
            self.close_connection = True
        for k, v in extra.items():
            self.send_header(k.replace('_', '-'), v)
        self.end_headers()

    def send_bytes(self, data, kind='application/json; charset=utf-8', status=200, **extra):
        self.header_block(status, kind, len(data), **extra)
        self.wfile.write(data)

    def json(self, data, status=200):
        self.send_bytes(json.dumps(data, ensure_ascii=False).encode(), status=status)

    def send_file(self, path, *, download=False):
        try:
            f = path.open('rb')
        except OSError as exc:
            raise UserError('The file does not exist or cannot be read.') from exc
        disposition = {'Content_Disposition': "attachment; filename*=UTF-8''"+quote(path.name, safe='')} if download else {}
        with f:
            kind = 'application/octet-stream' if download else mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            self.header_block(200, kind, os.fstat(f.fileno()).st_size, **disposition)
            shutil.copyfileobj(f, self.wfile)

    def api_body(self):
        if not hmac.compare_digest(self.headers.get('X-Token', '').encode(), self.server.token.encode()):
            raise UserError('Invalid session token; refresh the page.')
        if self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding'):
            raise UserError('An application/json request is required.')
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 64 * 1024:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (ValueError, UnicodeError) as exc:
            raise UserError('The request body is invalid or too large.') from exc

    def browse(self, body):
        text = body.get('path', '')
        if not text:
            return dict(path='', parent=None, dirs=[dict(name=str(p), path=str(p)) for p in self.server.roots])
        p = path_value(text, 'Directory to browse')
        if not any(inside(p, r) for r in self.server.roots):
            raise UserError('Outside the browse roots. Type an accessible directory in the path field or add a root with --allow-root.')
        try:
            with os.scandir(p) as ls:
                dirs = sorted((e.name for e in ls if e.is_dir(follow_symlinks=False) and not e.name.startswith('.')), key=str.casefold)[:1500]
        except OSError as exc:
            raise UserError('Cannot read this directory. The path may be invalid or access may be denied.') from exc
        parent = str(p.parent) if p.parent != p and any(inside(p.parent, r) for r in self.server.roots) else ''
        return dict(path=str(p), parent=parent, dirs=[dict(name=n, path=str(p / n)) for n in dirs])

    def characters(self, body):
        _, _, _, project, _ = locations(body)
        index = project / 'cache/characters.json'
        indexed = inside(index.resolve(), project) and index.is_file()
        chars = json_file(index) if indexed else [dict(id=k, name=f'Parmon_{k}', meshes=None, clips=None) for k in sorted(self.server.icons)]
        return dict(indexed=indexed, characters=[dict(c, image=f'/icons/{c["id"]}.png' if c['id'] in self.server.icons else '') for c in chars])

    def stream(self, key, after):
        manager = self.server.manager
        manager.get(key)
        self.header_block(200, 'text/event-stream; charset=utf-8', X_Accel_Buffering='no')
        self.wfile.write(b'retry: 2000\n\n'); self.wfile.flush()
        heartbeat = time.monotonic()
        while not manager.closed:
            events = manager.events(key, after)
            if events:
                job = manager.get(key)
                replacements = sorted(((job['config'].get('input_dir'), '[INPUT]'), (job['config'].get('output_dir'), '[OUTPUT]'),
                                       (str(Path.home()), '~')), key=lambda pair: -len(pair[0] or ''))
                for event in events:
                    for old, new in replacements:
                        if old:
                            event['line'] = event['line'].replace(old, new).replace(old.replace('\\', '/'), new)
            for event in events:
                after = event['seq']
                self.wfile.write(f'id: {after}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n'.encode())
            if events:
                self.wfile.flush()
                continue
            job = manager.get(key)
            if job['status'] in TERMINAL:
                # The terminal transition may have followed an event committed after the preceding query.
                if manager.events(key, after):
                    continue
                self.wfile.write(f'event: done\ndata: {json.dumps(job, ensure_ascii=False)}\n\n'.encode()); self.wfile.flush()
                return
            if time.monotonic() - heartbeat >= 10:
                self.wfile.write(b': heartbeat\n\n'); self.wfile.flush(); heartbeat = time.monotonic()
            with manager.cv:
                manager.cv.wait(1)

    @staticmethod
    def result_file(project, rel):
        original = project / rel
        p = original.resolve()
        if not inside(p, project) or p == project or p.suffix.lower() not in OUTPUTS or any(x.startswith('.') for x in p.relative_to(project).parts):
            raise UserError('The file is outside the selected project outputs.')
        if p.relative_to(project).parts[0] in ('cache', 'base') or 'base' in p.relative_to(project).parts[:-1] or original != p:
            raise UserError('Temporary files, caches and symbolic links cannot be downloaded.')
        return p

    def results(self, key, project):
        files, chars = [], []
        for d, directories, names in os.walk(project, followlinks=False):
            directories[:] = sorted(n for n in directories if not n.startswith('.') and n not in ('cache', 'base'))
            for name in sorted(names):
                rel = (Path(d) / name).relative_to(project).as_posix()
                try:
                    file = self.result_file(project, rel)
                    files.append(dict(path=rel, size=file.stat().st_size, url=f'/api/jobs/{key}/files/'+quote(rel)))
                except (UserError, OSError):
                    continue
                if len(files) >= 4000:
                    break
            if len(files) >= 4000:
                break
        for log in sorted((project / 'V5/NLA120_MirrorX/reports').glob('*.json')):
            if not inside(log.resolve(), project):
                continue
            try:
                row = json_file(log)
                chars.append(dict(id=row.get('id', log.stem), clips=row.get('clips', [])))
            except (OSError, ValueError):
                continue
        return dict(files=files, characters=chars, truncated=len(files) >= 4000)

    def handle_request(self, method):
        try:
            host = self.headers.get('Host', '')
            origin = self.headers.get('Origin')
            if host not in self.server.hostnames or origin not in (None, f'http://{host}') or self.headers.get('Sec-Fetch-Site') == 'cross-site':
                self.close_connection = True
                self.json(dict(error='Access is allowed only from this local WebUI.'), 403)
                return
            parsed = urlsplit(self.path)
            path = unquote(parsed.path)
            manager = self.server.manager
            data = self.api_body() if method == 'POST' else None
            if method == 'GET':
                if path == '/':
                    html = (STATIC / 'index.html').read_text(encoding='utf-8').replace('__TOKEN__', self.server.token)
                    return self.send_bytes(html.encode(), 'text/html; charset=utf-8')
                if path in ('/app.js', '/styles.css', '/i18n.js'):
                    return self.send_file(STATIC / path[1:])
                if (match := re.fullmatch('/icons/([0-9]{5,7})\\.png', path)) and match[1] in self.server.icons:
                    return self.send_file(self.server.icons[match[1]])
                if path == '/api/env':
                    return self.json(environment(manager.blender, self.server.roots, __version__))
                if path == '/api/jobs':
                    return self.json(dict(jobs=manager.list()))
            else:
                if path == '/api/jobs':
                    return self.json(manager.submit(data), 201)
                if path == '/api/browse':
                    return self.json(self.browse(data))
                if path == '/api/characters':
                    return self.json(self.characters(data))
                if path == '/api/check':
                    _, _, plat, project, free = locations(data)
                    warnings = ['Less than 5 GiB of output space remains; check the requirements of the selected job.'] if free < 5 * 1024**3 else []
                    if plat == 'android':
                        warnings.append('Android client formats vary by version; scanning reports unsupported containers and textures.')
                    return self.json(dict(ok=True, free_bytes=free, warnings=warnings, project=str(project)))
            if match := JOB_ROUTE.fullmatch(path):
                key, action, rel = match.groups()
                job = manager.get(key)
                if method == 'POST':
                    if action == 'cancel':
                        return self.json(manager.cancel(key))
                    if action == 'retry':
                        if job['status'] not in TERMINAL:
                            raise UserError('The job has not finished yet.')
                        return self.json(manager.submit(job['config']), 201)
                elif action is None:
                    return self.json(job)
                elif action == 'events':
                    raw = self.headers.get('Last-Event-ID') or parse_qs(parsed.query).get('after', ['0'])[0]
                    return self.stream(key, int(raw) if re.fullmatch(r'[0-9]{1,18}', raw) else 0)
                elif action == 'log':
                    after = 0
                    self.header_block(200, 'text/plain; charset=utf-8', Content_Disposition=f'attachment; filename="aniimo-{key}.log"')
                    while events := manager.events(key, after):
                        for e in events:
                            after = e['seq']
                            line = e['line'].replace(job['config']['input_dir'], '[INPUT]').replace(job['config']['output_dir'], '[OUTPUT]').replace(str(Path.home()), '~')
                            self.wfile.write(f'{time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e["ts"]))} [{e["level"]}] [{e["stage"]}] {line}\n'.encode())
                    return
                elif action in ('results', 'files'):
                    project = Path(job['project'])
                    if project != project.resolve():
                        raise UserError('The output directory was redirected.')
                    if action == 'results':
                        return self.json(self.results(key, project))
                    if rel:
                        return self.send_file(self.result_file(project, rel), download=True)
            return self.json(dict(error='API endpoint not found.'), 404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except (OSError, ValueError) as exc:
            self.close_connection = True
            self.json(dict(error=str(exc)), 400)

    def do_GET(self):
        self.handle_request('GET')

    def do_POST(self):
        self.handle_request('POST')


def main(argv=None):
    if sys.version_info < (3, 11):
        raise SystemExit('Python 3.11+ is required.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765, help='loopback port (default 8765); 0 chooses an available port')
    parser.add_argument('--blender', default=os.getenv('BLENDER_BIN'), help='absolute Blender executable path')
    parser.add_argument('--allow-root', action='append', default=[], help='additional local root for directory browsing')
    parser.add_argument('--state-dir', default=str(Path.home() / '.aniimo-webui'), help='directory for local task state')
    parser.add_argument('--open', action='store_true', help='open the desktop browser')
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error('invalid port')
    try:
        state = path_value(args.state_dir, 'Task state directory')
        roots = list(dict.fromkeys([*default_roots(), *(path_value(d, 'Directory browse root') for d in args.allow_root)]))
        blender = detect_blender(args.blender)
        with state_lock(state):
            tasks = Jobs(state, blender)
            try:
                with Server(('127.0.0.1', args.port), tasks, roots) as server:
                    url = 'http://127.0.0.1:'+str(server.http_port)+'/'; print(f'Aniimo WebUI {__version__}: {url}', flush=True)
                    if args.open and not MOBILE:
                        webbrowser.open(url)
                    try:
                        server.serve_forever()
                    except KeyboardInterrupt:
                        pass
            finally:
                tasks.close()
    except (OSError, UserError) as exc:
        parser.exit(1, f'{exc}\n')
