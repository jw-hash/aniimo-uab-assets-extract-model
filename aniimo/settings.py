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
PIPELINES = ('scan', 'export', 'platform', 'build', 'actions', 'verify', 'catalog', 'all', 'assets', 'v4', 'v44', 'v45')
BLENDER_PIPELINES = ('build', 'actions', 'verify', 'all')
LEGACY = ('assets', 'v4', 'v44', 'v45')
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
        raise UserError(f'{label}：请输入有效的本机绝对路径。')
    p = Path(value.strip()).expanduser()
    if not p.is_absolute():
        raise UserError(f'{label}：必须是绝对路径。')
    if os.name == 'nt' and str(p).startswith(('\\\\', '//')):
        raise UserError(f'{label}：仅支持本机目录，不支持 UNC 路径。')
    return p.resolve()


def locations(body):
    if not isinstance(body, dict):
        raise UserError('需要 JSON 对象。')
    source = path_value(body.get('input_dir'), '游戏目录')
    dest = path_value(body.get('output_dir'), '输出目录')
    asset_platform = body.get('asset_platform', 'auto')
    if asset_platform not in PLATFORMS:
        raise UserError('未知的客户端资源平台。')
    try:
        with os.scandir(source) as scan:
            next(scan, None)
    except (PermissionError, FileNotFoundError, NotADirectoryError) as exc:
        if isinstance(exc, PermissionError):
            raise UserError('没有权限读取游戏目录。Android 应用私有目录通常不可直接访问；请选择合法导出的可读副本。') from exc
        raise UserError('找不到可读取的游戏目录。') from exc
    if inside(dest, source) or inside(source, dest) or inside(dest, ROOT):
        raise UserError('游戏、输出和项目源码目录不能相互覆盖；请另选独立输出目录。')
    parent = next((p for p in (dest, *dest.parents) if p.exists()), None)
    if parent is None or not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
        raise UserError('输出目录（或其上级）不可写。')
    key = hashlib.sha256((os.path.normcase(str(source)) + '\0' + asset_platform).encode()).hexdigest()[:12]
    project = dest / f'aniimo-{asset_platform}-{key}'
    if project.resolve() != project:
        raise UserError('项目路径不可指向符号链接或其他目录。')
    return source, dest, asset_platform, project, shutil.disk_usage(parent).free


def job_config(body):
    source, dest, plat, project, _ = locations(body)
    pipeline = body.get('pipeline')
    if pipeline not in PIPELINES:
        raise UserError('未知的处理流程。')
    ids = body.get('characters', [])
    if not isinstance(ids, list) or len(ids) > 2000 or not all(isinstance(i, str) and re.fullmatch(r'[0-9]{5}(?:[0-9]{2})?', i) for i in ids):
        raise UserError('角色编号需为 5 位或 7 位数字。')
    jobs = body.get('jobs', 1 if MOBILE else 2)
    if type(jobs) is not int or not 1 <= jobs <= (2 if MOBILE else 16):
        raise UserError('并发数量超出本机支持范围。')
    opts = body.get('options', {})
    if not isinstance(opts, dict):
        raise UserError('options 需要是 JSON 对象。')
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
        raise UserError(f'参数无效或不支持：{k}')
    if pipeline not in LEGACY and opts.get('root_motion') == 'all':
        raise UserError('彻底清除根运动仅适用于传统 GLB/FBX 导出。')
    if pipeline == 'assets' and opts.get('asset_mode') == 'find' and not opts.get('keyword', '').strip():
        raise UserError('搜索模式需要关键字。')
    return dict(input_dir=str(source), output_dir=str(dest), asset_platform=plat,
                pipeline=pipeline, characters=list(dict.fromkeys(ids)), jobs=jobs, options=opts), project


def detect_blender(explicit=None):
    if explicit:
        p = path_value(explicit, 'Blender')
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        raise UserError('指定的 Blender 程序不可执行。')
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
                defaults={'input_dir': '', 'output_dir': str(Path.home() / 'AniimoExports')})
