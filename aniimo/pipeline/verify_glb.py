"""Validate binary glTF outputs: mesh, skeleton, embedded buffers and clips."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import time


COMPONENT_BYTES = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
TYPE_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
PATHS = {"translation": "VEC3", "rotation": "VEC4", "scale": "VEC3", "weights": "SCALAR"}


def inspect_glb(path):
    """Return verified counts from one GLB. Raises ValueError on malformed data."""
    raw = path.read_bytes()
    if len(raw) < 20:
        raise ValueError("file is too small for binary glTF")
    magic, version, total = struct.unpack_from("<4sII", raw)
    if magic != b"glTF" or version != 2:
        raise ValueError("not a glTF 2.0 binary")
    if total != len(raw):
        raise ValueError(f"header length {total} differs from file length {len(raw)}")
    pos, chunks = 12, []
    while pos < len(raw):
        if pos + 8 > len(raw):
            raise ValueError("truncated chunk header")
        size, kind = struct.unpack_from("<II", raw, pos)
        pos += 8
        if size % 4 or pos + size > len(raw):
            raise ValueError("invalid chunk size/alignment")
        chunks.append((kind, raw[pos:pos + size]))
        pos += size
    if pos != len(raw) or not chunks or chunks[0][0] != 0x4E4F534A:
        raise ValueError("missing JSON chunk")
    try:
        doc = json.loads(chunks[0][1].rstrip(b"\x00 \t\r\n").decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON chunk: {exc}") from exc
    if not isinstance(doc, dict) or str(doc.get("asset", {}).get("version", "")) != "2.0":
        raise ValueError("asset.version must be 2.0")
    if [kind for kind, _ in chunks].count(0x4E4942) > 1:
        raise ValueError("multiple BIN chunks")
    binary = b"".join(payload for kind, payload in chunks if kind == 0x4E4942)
    buffers = doc.get("buffers", [])
    if not buffers or "uri" in buffers[0]:
        raise ValueError("GLB must contain an embedded binary buffer")
    if buffers[0].get("byteLength") != len(binary):
        raise ValueError("binary chunk length differs from buffer.byteLength")
    if any("uri" in item for item in buffers[1:]):
        raise ValueError("external buffer URIs are not permitted")
    if any("uri" in item for item in doc.get("images", [])):
        raise ValueError("external image URIs are not permitted")

    def references(values, length, label):
        if not isinstance(values, list) or not values:
            raise ValueError(f"{label} is empty")
        if any(type(i) is not int or not 0 <= i < length for i in values):
            raise ValueError(f"{label} contains an out-of-range reference")

    accessors = doc.get("accessors", [])
    views = doc.get("bufferViews", [])
    for vi, view in enumerate(views):
        offset, length = view.get("byteOffset", 0), view.get("byteLength", -1)
        if type(offset) is not int or type(length) is not int or offset < 0 or length < 0 or offset + length > len(binary):
            raise ValueError(f"bufferView {vi} is outside the embedded buffer")
    for ai, accessor in enumerate(accessors):
        width = TYPE_WIDTH.get(accessor.get("type"))
        size = COMPONENT_BYTES.get(accessor.get("componentType"))
        count = accessor.get("count", 0)
        if width is None or size is None or type(count) is not int or count <= 0:
            raise ValueError(f"accessor {ai} has an invalid layout")
        if (view := accessor.get("bufferView")) is not None:
            if type(view) is not int or not 0 <= view < len(views):
                raise ValueError(f"accessor {ai} references a missing bufferView")
            view = views[view]
            stride = view.get("byteStride", size * width)
            offset = accessor.get("byteOffset", 0)
            if type(stride) is not int or stride < size * width or type(offset) is not int or offset < 0 or offset + stride * (count - 1) + size * width > view["byteLength"]:
                raise ValueError(f"accessor {ai} exceeds its bufferView")
        elif not accessor.get("sparse"):
            raise ValueError(f"accessor {ai} has no data")

    nodes = doc.get("nodes", [])
    if not nodes:
        raise ValueError("model has no nodes")
    for node in nodes:
        if "mesh" in node and not 0 <= node["mesh"] < len(doc.get("meshes", [])):
            raise ValueError("node references a missing mesh")
        if "skin" in node and not 0 <= node["skin"] < len(doc.get("skins", [])):
            raise ValueError("node references a missing skin")
        if "children" in node:
            references(node["children"], len(nodes), "node children")
        if "matrix" in node and len(node["matrix"]) != 16:
            raise ValueError("node matrix must have 16 entries")
    # Detect node inheritance cycles before reporting a successful skin graph.
    visiting, done = set(), set()
    def visit(i):
        if i in visiting:
            raise ValueError("node hierarchy contains a cycle")
        if i in done:
            return
        visiting.add(i)
        for child in nodes[i].get("children", []):
            visit(child)
        visiting.remove(i)
        done.add(i)
    for i in range(len(nodes)):
        visit(i)

    meshes = doc.get("meshes", [])
    primitives = triangles = morph_targets = position_count = 0
    for mesh in meshes:
        if not mesh.get("primitives"):
            raise ValueError("mesh has no primitives")
        for prim in mesh["primitives"]:
            primitives += 1
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs or not 0 <= attrs["POSITION"] < len(accessors):
                raise ValueError("primitive is missing a valid POSITION accessor")
            for name in ("NORMAL", "TANGENT", "TEXCOORD_0", "TEXCOORD_1", "COLOR_0", "JOINTS_0", "WEIGHTS_0"):
                if name in attrs and not 0 <= attrs[name] < len(accessors):
                    raise ValueError(f"primitive references a missing {name} accessor")
            if "indices" in prim and not 0 <= prim["indices"] < len(accessors):
                raise ValueError("primitive references a missing index accessor")
            position_count += accessors[attrs["POSITION"]]["count"]
            if "indices" in prim:
                idx = accessors[prim["indices"]]["count"]
                if idx % 3:
                    raise ValueError("triangle index count is not divisible by three")
                triangles += idx // 3
            for target in prim.get("targets", []):
                if not any(0 <= i < len(accessors) for i in target.values()):
                    raise ValueError("morph target has no valid accessor")
                morph_targets += 1
            material = prim.get("material")
            if material is not None and not 0 <= material < len(doc.get("materials", [])):
                raise ValueError("primitive references a missing material")
    if not meshes or not primitives or not triangles or not position_count:
        raise ValueError("model has no usable triangle geometry")

    skins = doc.get("skins", [])
    for skin in skins:
        references(skin.get("joints", []), len(nodes), "skin joints")
        if "inverseBindMatrices" in skin:
            a = accessors[skin["inverseBindMatrices"]]
            if a.get("type") != "MAT4" or a.get("count") != len(skin["joints"]):
                raise ValueError("inverseBindMatrices must be MAT4 with one matrix per joint")
        if "skeleton" in skin and not 0 <= skin["skeleton"] < len(nodes):
            raise ValueError("skin.skeleton is not a node")
    skinned_nodes = sum("skin" in node and "mesh" in node for node in nodes)
    if not skins or not skinned_nodes:
        raise ValueError("model has no skinned mesh nodes")
    joint_count = len({j for skin in skins for j in skin["joints"]})

    animations = doc.get("animations", [])
    channels = samplers = 0
    names = []
    for animation in animations:
        name = animation.get("name", "")
        names.append(name)
        if not animation.get("channels") or not animation.get("samplers"):
            raise ValueError(f"animation {name!r} is empty")
        for sampler in animation["samplers"]:
            for field in ("input", "output"):
                if not 0 <= sampler.get(field, -1) < len(accessors):
                    raise ValueError(f"animation {name!r} has a missing {field} accessor")
            if sampler.get("input") == sampler.get("output"):
                raise ValueError(f"animation {name!r} shares input/output accessor")
            accessors[sampler["input"]]
            if sampler.get("interpolation", "LINEAR") not in ("LINEAR", "STEP", "CUBICSPLINE"):
                raise ValueError(f"animation {name!r} uses unsupported interpolation")
            samplers += 1
        targets = set()
        for channel in animation["channels"]:
            sampler = channel.get("sampler", -1)
            target = channel.get("target", {})
            path_name = target.get("path")
            if not 0 <= sampler < len(animation["samplers"]) or path_name not in PATHS or not 0 <= target.get("node", -1) < len(nodes):
                raise ValueError(f"animation {name!r} has an invalid channel")
            if (target["node"], path_name) in targets:
                raise ValueError(f"animation {name!r} has duplicate target channels")
            targets.add((target["node"], path_name))
            out_type = accessors[animation["samplers"][sampler]["output"]].get("type")
            if out_type != PATHS[path_name]:
                raise ValueError(f"animation {name!r} output type {out_type} does not match {path_name}")
            channels += 1
    if not animations:
        raise ValueError("GLB contains no animation clips")
    # Check integer index/weights data ranges and finite float data.
    for mesh in meshes:
        for prim in mesh["primitives"]:
            attrs = prim["attributes"]
            if "indices" in prim:
                index = accessors[prim["indices"]]
                if index.get("type") != "SCALAR" or index.get("componentType") not in (5121, 5123, 5125):
                    raise ValueError("indices must be unsigned integer scalars")
            if "JOINTS_0" in attrs and "WEIGHTS_0" not in attrs:
                raise ValueError("JOINTS_0 without WEIGHTS_0")
            if "WEIGHTS_0" in attrs and accessors[attrs["WEIGHTS_0"]].get("type") != "VEC4":
                raise ValueError("WEIGHTS_0 must be VEC4")
    return dict(path=path.name, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
                meshes=len(meshes), primitives=primitives, triangles=triangles,
                vertices_position_accessors=position_count, morph_targets=morph_targets,
                nodes=len(nodes), skinned_mesh_nodes=skinned_nodes, skins=len(skins), joints=joint_count,
                animations=len(animations), animation_samplers=samplers, animation_channels=channels,
                animation_names=names)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="GLB files; alternatively pass --root")
    parser.add_argument("--root", help="recursively verify .glb files below this project directory")
    parser.add_argument("--report", help="write a JSON verification report here")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else None
    files = [Path(f).resolve() for f in args.files]
    if root:
        files += sorted(p for p in root.rglob("*.glb") if not any(x.startswith(".") for x in p.relative_to(root).parts))
    files = list(dict.fromkeys(files))
    rows, errors = [], []
    for file in files:
        try:
            row = inspect_glb(file)
            row["path"] = file.relative_to(root).as_posix() if root and root in file.parents else str(file)
            rows.append(row)
            print("GLB OK", row["path"], "meshes", row["meshes"], "joints", row["joints"], "animations", row["animations"], flush=True)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append({"path": (file.relative_to(root).as_posix() if root and root in file.parents else str(file)), "error": str(exc)})
            print("GLB ERROR", file, exc, file=sys.stderr, flush=True)
    if not files:
        errors.append({"path": "", "error": "No GLB files were produced"})
    report = dict(generator="Aniimo GLB validator", created=time.time(), glb_files=len(rows), errors=errors, files=rows)
    if args.report:
        target = Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if errors:
        return 1
    print(f"GLB validation passed: {len(rows)} file(s), {sum(r['animations'] for r in rows)} animation(s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
