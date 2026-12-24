"""Shared validation for the local API and pipeline dispatcher."""
import hashlib
import importlib.metadata
import os
from pathlib import Path
import platform
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parent.parent
MOBILE = bool(os.environ.get('TERMUX_VERSION') or sys.platform == 'android' or '/com.termux/' in sys.prefix)
PIPELINES = ('scan', 'export', 'platform', 'build', 'actions', 'verify', 'catalog', 'all', 'glb', 'assets', 'v4', 'v44', 'v45')
BLENDER_PIPELINES = ('build', 'actions', 'verify', 'all')
LEGACY = ('assets', 'v4', 'v44', 'v45', 'glb')
TERMINAL = ('completed', 'failed', 'cancelled', 'interrupted')
PLATFORMS = ('auto', 'windows', 'android')
BOOLEANS = ('sniff', 'mesh_json', 'skip_existing', 'split', 'raw_fallback', 'fbx', 'no_anim', 'verify', 'render', 'sample',
            'blend', 'pack_textures', 'shell_fur', 'fast_png', 'compress_blend', 'list_characters', 'list_variants',
            'no_tos', 'no_guess', 'no_verify', 'fbx_bake_fur', 'no_textures', 'all_char_textures', 'no_cache')
STRINGS = ('types', 'keyword', 'unity_version', 'variant', 'parts', 'anim_from', 'clips', 'lod_hash',
           'fur_parts', 'fur_materials', 'fur_f_channels')
CHOICES = {'asset_mode': ('export', 'list', 'find'), 'root_motion': ('keep', 'xz', 'all'),
           'fur_mask_channel': ('auto', 'r', 'g', 'b', 'a', 'none')}
INTEGERS = {'lod': (0, 99), 'fps': (1, 240), 'fur_layers': (1, 128), 'fur_viewport_layers': (1, 128)}
FLOATS = {'fur_mask_cull_threshold': (0., 1.), 'fur_length': (0., 1.), 'fur_density': (1., 256.),
          'fur_taper': (.01, 8.), 'fur_cutoff': (0., 1.), 'fur_gravity': (-1., 1.), 'fur_comb': (0., 1.),
          'fur_root_ao': (0., 1.), 'fur_f_preview': (0., 4.), 'root_motion_threshold': (0., 100.)}


class UserError(ValueError):
    """An actionable, user-facing error."""


def inside(path, root):
    return path == root or root in path.parents


def path_value(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 4096 or '\x00' in value:
        raise UserError(f'{label}: enter a valid local absolute path.')
    p = Path(value.strip()).expanduser()
    if not p.is_absolute():
        raise UserError(f'{label}: the path must be absolute.')
    if os.name == 'nt' and str(p).startswith(('\\\\', '//')):
        raise UserError(f'{label}: local directories only; UNC paths are not supported.')
    return p.resolve()


def locations(body):
    if not isinstance(body, dict):
        raise UserError('A JSON object is required.')
    source = path_value(body.get('input_dir'), 'Game directory')
    dest = path_value(body.get('output_dir'), 'Output directory')
    asset_platform = body.get('asset_platform', 'auto')
    if asset_platform not in PLATFORMS:
        raise UserError('Unknown client asset platform.')
    try:
        with os.scandir(source) as scan:
            next(scan, None)
    except (PermissionError, FileNotFoundError, NotADirectoryError) as exc:
        if isinstance(exc, PermissionError):
            raise UserError('Permission denied reading the game directory. Android app-private storage is usually inaccessible; choose a legally exported readable copy.') from exc
        raise UserError('The game directory does not exist or cannot be read.') from exc
    if inside(dest, source) or inside(source, dest) or inside(dest, ROOT):
        raise UserError('Game, output and project source directories must not overlap; choose an independent output directory.')
    parent = next((p for p in (dest, *dest.parents) if p.exists()), None)
    if parent is None or not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
        raise UserError('The output directory (or its parent) is not writable.')
    key = hashlib.sha256((os.path.normcase(str(source)) + '\0' + asset_platform).encode()).hexdigest()[:12]
    project = dest / f'aniimo-{asset_platform}-{key}'
    if project.resolve() != project:
        raise UserError('The project path cannot point to a symbolic link or another directory.')
    return source, dest, asset_platform, project, shutil.disk_usage(parent).free


def job_config(body):
    source, dest, plat, project, _ = locations(body)
    pipeline = body.get('pipeline')
    if pipeline not in PIPELINES:
        raise UserError('Unknown processing workflow.')
    ids = body.get('characters', [])
    if not isinstance(ids, list) or len(ids) > 2000 or not all(isinstance(i, str) and re.fullmatch(r'[0-9]{5}(?:[0-9]{2})?', i) for i in ids):
        raise UserError('Character IDs must contain five or seven digits.')
    jobs = body.get('jobs', 1 if MOBILE else 2)
    if type(jobs) is not int or not 1 <= jobs <= (2 if MOBILE else 16):
        raise UserError('Worker count is outside the range supported by this machine.')
    opts = body.get('options', {})
    if not isinstance(opts, dict):
        raise UserError('options must be a JSON object.')
    for k, v in opts.items():
        if k in BOOLEANS and type(v) is bool:
            continue
        if k in STRINGS and isinstance(v, str) and len(v) <= 512 and not any(ord(c) < 32 for c in v):
            continue
        if k in CHOICES and v in CHOICES[k]:
            continue
        if k in INTEGERS and type(v) is int and INTEGERS[k][0] <= v <= INTEGERS[k][1]:
            continue
        if k in FLOATS and type(v) in (int, float) and FLOATS[k][0] <= v <= FLOATS[k][1]:
            continue
        raise UserError(f'Invalid or unsupported option: {k}')
    if pipeline not in LEGACY and opts.get('root_motion') == 'all':
        raise UserError('Removing all root motion is only available for traditional GLB/FBX exports.')
    if pipeline == 'assets' and opts.get('asset_mode') == 'find' and not opts.get('keyword', '').strip():
        raise UserError('Search mode requires a keyword.')
    if pipeline == 'glb':
        if opts.get('no_anim'):
            raise UserError('Standalone GLB export includes animations; disable the Skip animations option.')
        conflicts = [k for k in ('fbx', 'blend', 'shell_fur', 'fbx_bake_fur', 'pack_textures', 'compress_blend') if opts.get(k)]
        if conflicts:
            raise UserError('Standalone GLB export does not accept these options: ' + ', '.join(conflicts))
    return dict(input_dir=str(source), output_dir=str(dest), asset_platform=plat,
                pipeline=pipeline, characters=list(dict.fromkeys(ids)), jobs=jobs, options=opts), project


def detect_blender(explicit=None):
    if explicit:
        p = path_value(explicit, 'Blender')
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        raise UserError('The specified Blender executable is not runnable.')
    found = shutil.which('blender')
    if found:
        return str(Path(found).resolve())
    if sys.platform == 'darwin':
        candidates = [Path('/Applications/Blender.app/Contents/MacOS/Blender'), Path.home() / 'Applications/Blender.app/Contents/MacOS/Blender']
    elif os.name == 'nt':
        candidates = sorted((Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Blender Foundation').glob('Blender */blender.exe'), reverse=True)
    else:
        candidates = []
    return next((str(p) for p in candidates if p.is_file() and os.access(p, os.X_OK)), '')


def dependencies():
    versions = {}
    for name, dist in (('UnityPy', 'UnityPy'), ('numpy', 'numpy'), ('PIL', 'Pillow'), ('orjson', 'orjson')):
        try:
            versions[name] = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def environment(blender, roots, version):
    return dict(platform='Android / Termux' if MOBILE else platform.system(), python=platform.python_version(),
                blender=blender, dependencies=dependencies(), roots=[str(p) for p in roots], mobile=MOBILE, version=version,
                defaults={'input_dir': '', 'output_dir': ''})
