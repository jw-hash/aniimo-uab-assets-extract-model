"""Project-local paths and selection shared by the Blender export stages."""

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from uuid import uuid4


def _absolute_env(name):
    value = os.environ.get(name)
    if not value or not Path(value).is_absolute():
        raise SystemExit(f'{name} must be set to an absolute project directory')
    return Path(value).resolve()


def project_root():
    return _absolute_env('ANIIMO_OUTPUT')


def cache_root():
    """Defaults to the project; an existing cache can be provided read-only."""
    return _absolute_env('ANIIMO_CACHE_ROOT') if 'ANIIMO_CACHE_ROOT' in os.environ else project_root()


def output_paths():
    v5 = project_root() / 'V5'
    # Intermediate projects are private build state, not a second deliverable.
    return v5 / '.work' / 'base' / 'Blender', v5 / 'NLA120_MirrorX'


def root_motion():
    mode = os.environ.get('PARMON_ROOT', 'keep')
    if mode not in ('keep', 'xz'):
        raise SystemExit("PARMON_ROOT must be 'keep' or 'xz'")
    return mode


def blender_args():
    return sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []


def selection_parser(description, flags=()):
    parser = argparse.ArgumentParser(description=description)
    metavar = 'ID ... | batch INDEX COUNT'
    parser.add_argument('selection', nargs='*', metavar=metavar,
                        help='explicit Parmon IDs or a zero-based batch partition (batch 0 1 selects all)')
    for flag, help_text in flags:
        parser.add_argument('--' + flag, action='store_true', help=help_text)
    argv = ['--' + arg if arg in {flag for flag, _ in flags} else arg for arg in blender_args()]
    return parser, parser.parse_intermixed_args(argv)


def select(parser, tokens, available):
    available = sorted(set(available))
    if tokens and tokens[0] == 'batch':
        if len(tokens) != 3 or any(not valid_id(x) for x in tokens[1:]):
            parser.error('use batch INDEX COUNT with 0 <= INDEX < COUNT')
        index, count = map(int, tokens[1:])
        if not 0 <= index < count:
            parser.error('use batch INDEX COUNT with 0 <= INDEX < COUNT')
        if not available:
            parser.error('no Parmon projects found for this stage')
        return available[index::count]
    if not tokens or any(not valid_id(x) for x in tokens):
        parser.error('provide explicit Parmon IDs or batch INDEX COUNT')
    requested = list(dict.fromkeys(tokens))
    missing = sorted(set(requested) - set(available))
    if missing:
        parser.error('unknown Parmon IDs for this stage: ' + ', '.join(missing))
    return requested


def valid_id(value):
    return re.fullmatch(r'[0-9]+', value) is not None


def blend_ids(directory):
    for path in directory.glob('Parmon_*.blend'):
        value = path.stem.removeprefix('Parmon_')
        if path.is_file() and valid_id(value):
            yield value


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, data):
    """Publish metadata only after a complete write, even in parallel batches."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     prefix='.' + path.name + '.', suffix='.tmp', delete=False) as fp:
        tmp = Path(fp.name)
        try:
            json.dump(data, fp, ensure_ascii=False)
            fp.write('\n')
            fp.close()
            tmp.replace(path)
        finally:
            fp.close()
            tmp.unlink(missing_ok=True)


def atomic_blend(path, write, check=None):
    """Save into the same project directory and validate before replacing a blend."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Use a sibling: Python's private-mode temporary directories on Windows
    # can deny the Blender writer, and sibling blends use identical relative paths.
    staging = path.with_name(f'.{path.stem}-{uuid4().hex[:10]}.blend')
    try:
        write(staging)
        if check is not None:
            check(staging)
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)
        staging.with_suffix('.blend@').unlink(missing_ok=True)
