"""Resolve default platform material slots by exact mesh path and config owner."""

from collections import Counter, defaultdict

from .io_utils import write
from .v4_platform import index_by_path, lookup_path


def owner_rank(mesh, config):
    char, _, path = mesh[:3]
    head = config.partition("_M_")[0].casefold()
    if "parmon_suit_" in path.casefold():
        folder = path.replace("\\", "/").split("/")[-2].casefold()
        return 0 if folder.startswith("parmon_suit_") and head == "p_" + folder else None
    if head == "p_parmon_" + char:
        return 0
    if head == "p_parmon_" + char + "_spark":
        return 1
    return None


def resolve(cache, configs, meshes, materials, mapping):
    mesh_paths, material_paths = index_by_path(meshes), index_by_path(materials)
    candidates = defaultdict(list)
    counts, rejects = Counter(), Counter()
    loaded_lod0, direct = set(), set()
    for data in configs.values():
        config = data.get("m_Name", "")
        counts["configs"] += 1
        if not data.get("m_Enable", True):
            rejects["disabled"] += 1
            continue
        for lod, detail in enumerate(data["m_DefaultConfig"]["m_Lods"]):
            for renderer in detail.get("m_Renderers", []):
                mesh = lookup_path(mesh_paths, renderer.get("m_MeshPath", {}))
                if not mesh:
                    rejects["unknown_or_ambiguous_mesh"] += 1
                    continue
                if lod == 0:
                    loaded_lod0.add(mesh)
                priority = owner_rank(meshes[mesh], config)
                if priority is None:
                    rejects["other_owner_or_alternate_configuration"] += 1
                    continue
                slots = tuple(lookup_path(material_paths, ptr) for ptr in renderer.get("m_MaterialList", []))
                if not slots or None in slots:
                    rejects["missing_material"] += 1
                    continue
                if len(slots) != len(meshes[mesh][4][3]):
                    rejects["slot_count_mismatch"] += 1
                    continue
                if lod == 0:
                    direct.add(mesh)
                candidates[mesh].append((lod, priority, slots, config))

    choices, ambiguities, checks, cards, changed = {}, [], {}, [], []
    owners, covered = set(), set()
    for mesh, options in sorted(candidates.items()):
        lod, priority, slots, _ = min(options)
        if any((a, b) == (lod, priority) and ls != slots for a, b, ls, _ in options):
            ambiguities.append(meshes[mesh][2])
            continue
        choices[mesh] = slots
        counts[f"lod_{lod}"] += 1
        counts["spark_fallback"] += bool(priority)
        counts["suit"] += "parmon_suit_" in meshes[mesh][2].casefold()
        if mesh not in direct:
            continue
        char, name = meshes[mesh][:2]
        owners.add(char)
        if char in {"10371", "10671", "1058301"}:
            checks[name] = [materials[mat][1] for mat in slots]
        for i, mat in enumerate(slots):
            if mat in mapping["cards"]:
                covered.add(char)
                cards.append([char, name, i, materials[mat][1], mapping["cards"][mat][1]])
                if mapping["selected"].get(mesh, [[]])[0] != list(slots):
                    changed.append(name)
    counts.update(loaded_lod0_meshes=len(loaded_lod0), resolved_lod0_meshes=len(choices.keys() & direct),
                  resolved_lod0_groups=len(owners), card_slots=len(cards), card_groups=len(covered),
                  resolved_meshes=len(choices), resolved_slots=sum(map(len, choices.values())))
    write(cache / "v5slots.json", choices)
    write(cache / "v5slots_report.json", dict(counts=counts, rejected_renderer_references=rejects,
                                              ambiguous=ambiguities, checks=checks, card_slots=cards,
                                              card_changed_from_first_pass=changed))
    print(f"Platform slots: {len(choices)} meshes, {len(ambiguities)} tied conflicts", flush=True)
    return choices
