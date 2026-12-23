"""Shared file and Unity pointer utilities; no I/O at import time."""

import json
import ntpath
import re
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

try:
    import orjson
except ImportError:
    orjson = None


def dumps(value):
    if orjson is not None:
        try:
            return orjson.dumps(value, default=list)
        except (orjson.JSONEncodeError, OverflowError):
            pass  # Also handle typetrees containing integers beyond 64 bits.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=list).encode("utf-8")


def loads(data):
    if orjson is not None:
        try:
            return orjson.loads(data)
        except orjson.JSONDecodeError:
            pass
    return json.loads(data)


def read(path):
    return loads(path.read_bytes())


@contextmanager
def atomic_path(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".part", delete=False) as f:
        tmp = Path(f.name)
    try:
        yield tmp
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def write(path, value):
    with atomic_path(path) as tmp:
        tmp.write_bytes(dumps(value))


def clean(name):
    return re.sub(r"[^\w.\-]+", "_", name)[:99].strip(".") or "unnamed"


def uid(cab, pid):
    return f"{cab}@{pid}"


def externals(assets_file):
    return [ntpath.basename(ref.path) for ref in assets_file.externals]


def pointer(cab, refs, ptr):
    index, pid = ptr["m_FileID"], ptr["m_PathID"]
    if not pid or index < 0 or index > len(refs):
        return ""
    return uid(refs[index - 1] if index else cab, pid)


def object_path(obj):
    container = obj.assets_file._container
    return container.path_dict.get(obj.path_id, "") if container is not None else ""


def add_local_preloads(assets_file):
    container = assets_file._container
    if container is not None and container._preload_table:
        for path, info in container.container:
            if info.preloadIndex < 0 or info.preloadSize <= 0:
                continue
            for ptr in container._preload_table[info.preloadIndex:info.preloadIndex + info.preloadSize]:
                if ptr.path_id and not ptr.file_id:
                    container.path_dict.setdefault(ptr.path_id, path)
