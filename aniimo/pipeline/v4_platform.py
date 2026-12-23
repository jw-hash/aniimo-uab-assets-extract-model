"""Publish legacy PlatformFix/PlatformData.zip and mapping.json artifacts."""

import re
from collections import defaultdict
from contextlib import ExitStack
from zipfile import ZIP_DEFLATED, ZipFile

from .io_utils import atomic_path, clean, dumps, loads, read, write

SPECIAL = re.compile(r"Timeline|ArkInfo|Variant|Shiny|Demonic|Dark|DHJ|_RT_|Cutscene|Rampage|FurOverride", re.I)


def index_by_path(rows):
    grouped = defaultdict(list)
    for uid, row in rows.items():
        if row[2]:
            grouped[row[2].replace("\\", "/").casefold()].append(uid)
    return {path: uids[0] for path, uids in grouped.items() if len(uids) == 1}


def lookup_path(index, ptr):
    return index.get(ptr.get("m_Path", "").replace("\\", "/").casefold())


def build_mapping(root, cache, configs, meshes, materials, errors):
    out = root / "PlatformFix"
    mesh_paths, material_paths = index_by_path(meshes), index_by_path(materials)
    with atomic_path(out / "PlatformData.zip") as temp, ZipFile(temp, "w", ZIP_DEFLATED, compresslevel=1) as archive:
        for key, config in configs.items():
            name = clean(config.get("m_Name", "PlatformData"))
            path_id, cab = key.split("@", 1)
            archive.writestr(f"{name}__{clean(path_id)}@{clean(cab)}.json", dumps(config))

    options = defaultdict(list)
    for key, config in configs.items():
        name = config.get("m_Name", "")
        lods = config["m_DefaultConfig"]["m_Lods"]
        for renderer in lods[0].get("m_Renderers", []):
            mesh = lookup_path(mesh_paths, renderer.get("m_MeshPath", {}))
            slots = [lookup_path(material_paths, ptr) for ptr in renderer.get("m_MaterialList", [])]
            if not mesh or not slots or None in slots or len(slots) != len(meshes[mesh][4][3]):
                continue
            char = meshes[mesh][0]
            names = [materials[slot][1] for slot in slots]
            score = (100 * bool(SPECIAL.search(name + " " + " ".join(names)))
                     + 10 * (f"P_Parmon_{char}_" not in name) + sum("_01a_" not in n for n in names))
            options[mesh].append([score, name, slots, key])

    selected, cards, affected, old_parts = {}, {}, set(), {}
    with ExitStack() as stack:
        archives = {}
        for key, variants in options.items():
            score, name, slots, config = min(variants)
            if score >= 100:
                continue
            selected[key] = [slots, name, config]
            char, mesh_name = meshes[key][:2]
            if char not in old_parts:
                report = cache / f"{char}.report"
                old_parts[char] = ({part[0]: part[1] for part in read(report).get("parts", [])}
                                   if report.is_file() else {})
            object_name = re.sub(r"_-?\d+$", "", mesh_name)
            for i, material in enumerate(slots, 1):
                row = materials[material]
                zip_name, stem = row[3].split("|", 1)
                try:
                    if zip_name not in archives:
                        archives[zip_name] = stack.enter_context(ZipFile(root / zip_name))
                    data = loads(archives[zip_name].read(stem + ".json"))
                    floats = dict(data["m_SavedProperties"]["m_Floats"])
                    card = data["m_Shader"]["m_PathID"] == 494895772932496243 or (
                        floats.get("_AlphaCutoffEnable") and floats.get("_RootGradientEnable") and "Eye" not in row[1])
                    if card:
                        cards[material] = [row[1], row[4].get("_BaseMap"), floats.get("_AlphaCutoff", .5)]
                    old = old_parts[char].get(f"{object_name}.{i:02d}")
                    if old is not None and (old != row[1] or card):
                        affected.add(char)
                except (KeyError, ValueError, OSError) as exc:
                    errors.append([material, f"{type(exc).__name__}: {exc}"])
    mapping = dict(selected=selected, cards=cards, affected=sorted(affected), errors=errors, options=options)
    write(out / "mapping.json", mapping)
    return mapping
