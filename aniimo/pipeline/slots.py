"""Recover ordered material slots from serialized Unity renderer pointers."""

import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from .io_utils import externals, pointer, write
from .unitypy_branch import RENDERERS, bundle

SPECIAL = re.compile(r"shiny|demonic|arkinfo|_rt_|_ghost|_shadow|_hologram|_petrif|_silhouette", re.I)


def scan_renderers(cache, index, meshes, jobs):
    mesh_cabs = {uid.rsplit("@", 1)[0] for uid in meshes}
    paths = [path for path, meta in index["files"].items() if meta["renderers"] and any(
        cab in mesh_cabs or mesh_cabs.intersection(refs) for cab, refs in meta["externals"].items())]

    def parse(path):
        renderers = []
        errors = []
        try:
            objects = bundle(path).objects
        except Exception as exc:
            return renderers, [[path, f"{type(exc).__name__}: {exc}"]]
        filters, static = {}, []
        for obj in objects:
            kind = obj.type.name
            if kind not in RENDERERS:
                continue
            cab = obj.assets_file.name
            refs = externals(obj.assets_file)

            def key(ptr):
                return pointer(cab, refs, ptr)

            try:
                data = obj.read_typetree()
                if kind == "MeshRenderer":
                    static.append((key(data["m_GameObject"]), tuple(map(key, data["m_Materials"]))))
                else:
                    mesh = key(data["m_Mesh"])
                    if mesh not in meshes:
                        continue
                    if kind == "MeshFilter":
                        filters[key(data["m_GameObject"])] = mesh
                    else:
                        materials = tuple(map(key, data["m_Materials"]))
                        if materials and all(materials):
                            renderers.append((mesh, materials))
            except Exception as exc:
                errors.append([path, cab, obj.path_id, f"{type(exc).__name__}: {exc}"])
        renderers.extend((filters[go], materials) for go, materials in static if go and go in filters and materials and all(materials))
        return renderers, errors

    candidates = defaultdict(Counter)
    failures = []
    with ThreadPoolExecutor(max_workers=jobs) as workers:
        for hits, errors in workers.map(parse, paths):
            for mesh, materials in hits:
                candidates[mesh][materials] += 1
            failures.extend(errors)
    write(cache / "slots_errors.json", failures)
    print(f"Renderer slots: {len(candidates)} meshes, {len(paths)} bundles, {len(failures)} errors", flush=True)
    return candidates


def write_slots(cache, candidates, materials):
    names = {key: row[1] for key, row in materials.items()}

    def rank(slots, counts):
        labels = [names.get(key, "") for key in slots]
        return (sum(not label for label in labels), sum(bool(SPECIAL.search(label)) for label in labels),
                -counts[slots], labels, slots)

    write(cache / "slots.json", {mesh: sorted(choices, key=lambda slots: rank(slots, choices))
                                 for mesh, choices in sorted(candidates.items())})
