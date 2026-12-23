"""Index bundles and export UnityPy objects in the established Blender format."""

import io
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

from .io_utils import add_local_preloads, atomic_path, clean, dumps, externals, object_path, pointer, read, uid, write
from .layers import save_layers, save_texture

KINDS = {"Mesh": "meshes", "Avatar": "avatars", "AnimationClip": "clips", "Material": "materials",
         "Texture2D": "textures", "Texture2DArray": "layers", "Cubemap": "layers"}
RENDERERS = {"SkinnedMeshRenderer", "MeshRenderer", "MeshFilter"}
GROUP = re.compile(r"parmon(?:_suit)?[_-]?(\d{5,})", re.I)
OWNER = re.compile(r"(?:^|/)Parmon(?:_Suit)?_(\d{5,})_([^/]+)/", re.I)
SCAN_VERSION = 2


def bundle(path):
    # UnityFS bundles are self-contained. Bytes keep UnityPy from walking neighboring
    # directories to resolve PPtrs; cross-bundle references are resolved by CAB ID.
    return UnityPy.load(Path(path).read_bytes())


def group(name, path):
    hit = GROUP.search(path + " " + name)
    return hit[1] if hit else "other"


def inspect_bundle(path):
    env = bundle(path)
    objects = env.objects
    if not objects:
        raise ValueError("UnityPy found no serialized objects")
    refs = {}
    assets = []
    errors = []
    renderers = False
    behaviour = False
    for obj in objects:
        sf = obj.assets_file
        cab = sf.name
        if cab not in refs:
            add_local_preloads(sf)
            refs[cab] = externals(sf)
        kind = obj.type.name
        renderers |= kind in RENDERERS
        behaviour |= kind == "MonoBehaviour"
        if kind not in KINDS:
            continue
        container = object_path(obj)
        try:
            name = obj.peek_name() or ""
        except Exception as exc:
            name = ""
            errors.append([cab, obj.path_id, f"{type(exc).__name__}: {exc}"])
        direct = "parmon" in (name + " " + container).lower()
        assets.append([KINDS[kind], cab, obj.path_id, name, container, direct])
    return dict(assets=assets, externals=refs, renderers=renderers, behaviour=behaviour, errors=errors)


def previous_scan(cache, source, platform, sniff):
    path = cache / "scan_files.json"
    if not path.exists():
        return {}
    try:
        old = read(path)
        if (old["version"], old["input"], old["platform"], old["sniff"]) == (SCAN_VERSION, str(source), platform, sniff):
            return old["files"]
    except (OSError, ValueError, TypeError, KeyError):
        pass  # A stale or incompatible index is never a prerequisite for scanning.
    return {}


def scan(cache, source, platform, sniff, paths, jobs):
    old = previous_scan(cache, source, platform, sniff)

    def one(path):
        label = str(path)
        try:
            stat = path.stat()
            stamp = [stat.st_size, stat.st_mtime_ns]
            if label in old and old[label]["stamp"] == stamp:
                return label, old[label], True, None
            return label, dict(stamp=stamp, **inspect_bundle(path)), False, None
        except Exception as exc:
            return label, None, False, f"{type(exc).__name__}: {exc}"

    files, failures = {}, []
    reused = 0
    with ThreadPoolExecutor(max_workers=jobs) as workers:
        for start in range(0, len(paths), 512):
            for path, data, cached, failure in workers.map(one, paths[start:start + 512]):
                if failure:
                    failures.append([path, failure])
                else:
                    files[path] = data
                    reused += int(cached)
                    failures.extend([path, *error] for error in data["errors"])
            if start == 0 or (start // 512) % 8 == 7 or start + 512 >= len(paths):
                print(f"Scanned {min(start + 512, len(paths))}/{len(paths)} bundles ({reused} cached)", flush=True)
    write(cache / "scan_errors.json", failures)
    if not files:
        raise ValueError("No readable Unity bundles found; check ANIIMO_INPUT and cache/scan_errors.json")
    signature = sha256(dumps([(path, data["stamp"]) for path, data in files.items()])).hexdigest()
    write(cache / "scan_files.json", dict(version=SCAN_VERSION, input=str(source), platform=platform,
                                          sniff=sniff, signature=signature, files=files))
    records = []
    refs = {}
    for path, data in files.items():
        refs.update(data["externals"])
        records.extend([path, *asset] for asset in data["assets"] if asset[-1] or asset[0] == "textures")
    write(cache / "assets.json", records)
    write(cache / "externals.json", refs)
    catalog = characters(records)
    write(cache / "characters.json", catalog)
    print(f"Indexed {len(files)} bundles, {len(catalog)} characters, {len(failures)} scan errors", flush=True)


def characters(records):
    counts = defaultdict(Counter)
    names = defaultdict(Counter)
    seen = set()
    for _, kind, cab, pid, name, path, direct in records:
        if not direct or kind not in {"meshes", "clips"}:
            continue
        char = group(name, path)
        key = (kind, cab, pid)
        if char == "other" or key in seen:
            continue
        seen.add(key)
        lower = path.lower()
        is_character = not path or ("/character/" in lower and "/effect/" not in lower)
        if not is_character and "/npc_parmon/" not in lower:
            continue
        counts[char][kind] += 1
        hit = OWNER.search(path)
        if hit and hit[1] == char:
            names[char][hit[2]] += 1
    return [dict(id=char, name=names[char].most_common(1)[0][0] if names[char] else ("SeaHorse" if char == "10311" else f"Parmon_{char}"),
                 meshes=counts[char]["meshes"], clips=counts[char]["clips"])
            for char in sorted(counts)]


def mesh_payload(mesh):
    h = MeshHandler(mesh)
    h.process()
    arrays = {"hashes": np.asarray(mesh.m_BoneNameHashes or [], dtype="uint32")}
    for key in ("Vertices", "Normals", "Tangents", "Colors", "UV0", "UV1", "UV2", "UV3", "BoneIndices", "BoneWeights"):
        values = getattr(h, "m_" + key, None)
        if values is not None and len(values):
            arrays[key] = np.asarray(values, dtype=np.int32 if key == "BoneIndices" else np.float32)
    arrays["bind"] = np.asarray([[getattr(mat, f"e{r}{c}") for r in range(4) for c in range(4)]
                                 for mat in mesh.m_BindPose or []], dtype=np.float32)
    triangles = h.get_triangles()
    arrays["sizes"] = np.asarray(list(map(len, triangles)), dtype=np.int32)
    arrays["tri"] = np.asarray([tri for sub in triangles for tri in sub], np.int32).reshape(-1, 3)
    vertices, uv = arrays["Vertices"], arrays.get("UV0")
    if mesh.m_Shapes:
        for i, channel in enumerate(mesh.m_Shapes.channels):
            if not channel.frameCount:
                continue
            frame = mesh.m_Shapes.shapes[channel.frameIndex + channel.frameCount - 1]
            deltas = mesh.m_Shapes.vertices[frame.firstVertex:frame.firstVertex + frame.vertexCount]
            arrays[f"bs{i}_{channel.name}"] = np.asarray([(d.index, d.vertex.x, d.vertex.y, d.vertex.z) for d in deltas], dtype="f").reshape(-1, 4)
    data = io.BytesIO()
    np.savez(data, **arrays)
    uv_ok = uv is not None and len(uv) == len(vertices)
    lines = ["v %.7g %.7g %.7g\n" % tuple(p[:3]) for p in vertices]
    if uv_ok:
        lines.extend("vt %.7g %.7g\n" % tuple(p[:2]) for p in uv)
    for i, sub in enumerate(triangles):
        lines.append(f"g Part_{i}\n")
        for a, b, c in sub:
            a, b, c = a + 1, b + 1, c + 1
            lines.append(f"f {a}/{a} {b}/{b} {c}/{c}\n" if uv_ok else f"f {a} {b} {c}\n")
    return data.getvalue(), "".join(lines).encode(), [len(vertices), len(arrays["tri"]), len(arrays["hashes"]), arrays["sizes"].tolist()]


def export_one(root, kind, obj, row, archive=None, zip_name=None):
    _, _, cab, pid, name, path, direct = row
    char = group(name, path)
    stem = f"{char}/{clean(name)}__{clean(cab)[4:12]}_{pid}"
    if kind == "layers":
        return save_layers(root, obj)
    if kind == "textures":
        location, info = save_texture(root, stem, obj)
    else:
        location, info = f"{zip_name}|{stem}", None
        if kind == "meshes":
            npz, obj_data, info = mesh_payload(obj.read())
            payload = {".mesh": obj.get_raw_data(), ".npz": npz, ".obj": obj_data}
        else:
            data = obj.read_typetree()
            payload = {".json": dumps(data)}
            if kind in {"avatars", "clips"}:
                payload[".unitybin"] = obj.get_raw_data()
            if kind == "materials":
                refs = externals(obj.assets_file)
                info = {}
                for prop, value in data["m_SavedProperties"]["m_TexEnvs"]:
                    key = pointer(cab, refs, value["m_Texture"])
                    if key:
                        info[prop] = key
            elif kind == "clips":
                muscle = data.get("m_MuscleClip") or {}
                info = [data["m_SampleRate"], muscle.get("m_StopTime", 0)]
        for suffix, value in payload.items():
            archive.writestr(stem + suffix, value)
    return [char, name, path, location, info, direct]


def export_kind(root, cache, kind, rows, jobs):
    bundles = defaultdict(list)
    seen = set()
    for row in rows:
        key = uid(row[2], row[3])
        if key not in seen:
            seen.add(key)
            bundles[row[0]].append(row)
    n = min(jobs, len(bundles)) or 1
    shards = [[] for _ in range(n)]
    for i, item in enumerate(bundles.items()):
        shards[i % n].append(item)

    def worker(item):
        i, shard = item
        out, errors = {}, []

        def run(archive=None, zip_name=None):
            for path, objects in shard:
                try:
                    lookup = {(o.assets_file.name, o.path_id): o for o in bundle(path).objects}
                except Exception as exc:
                    errors.append([path, f"{type(exc).__name__}: {exc}"])
                    continue
                for row in objects:
                    _, _, cab, pid, name, _, _ = row
                    try:
                        out[uid(cab, pid)] = export_one(root, kind, lookup[cab, pid], row, archive, zip_name)
                    except Exception as exc:
                        errors.append([path, cab, pid, name, f"{type(exc).__name__}: {exc}"])

        if kind in {"textures", "layers"}:
            run()
        else:
            name = f"{kind}_{i:02d}.zip"
            with atomic_path(root / name) as tmp, ZipFile(tmp, "w", ZIP_DEFLATED, compresslevel=1) as archive:
                run(archive, name)
        return out, errors

    output, errors = {}, []
    with ThreadPoolExecutor(max_workers=n) as workers:
        for result, rejected in workers.map(worker, enumerate(shards)):
            output.update(result)
            errors.extend(rejected)
    write(cache / f"{kind}.json", output)
    write(cache / f"{kind}_errors.json", errors)
    print(f"{kind}: exported {len(output)}/{len(seen)} ({len(errors)} errors)", flush=True)
    return output


def all_rows(scan_index):
    for path, data in scan_index["files"].items():
        for asset in data["assets"]:
            yield [path, *asset]
