"""Scan Unity bundles, export Blender caches, or resolve PlatformData slots."""

import argparse
import os
import re
import sys
from pathlib import Path

# Support both python path/to/extract.py and python -m aniimo.pipeline.extract.
sys.dont_write_bytecode = True
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "aniimo.pipeline"

from .io_utils import read, uid, write

BUNDLE_SUFFIXES = {".uab", ".bundle", ".unity3d", ".assetbundle", ".ab"}
MAGIC = (b"UnityFS\0", b"UnityWeb\0", b"UnityRaw\0", b"UnityArchive\0")
PLATFORM_FOLDERS = {
    "win": "windows", "win32": "windows", "win64": "windows", "windows": "windows", "pc": "windows",
    "standalonewindows": "windows", "standalonewindows64": "windows", "android": "android", "apk": "android",
}


def classify(path, source_dir):
    parts = path.relative_to(source_dir).parts
    for part in reversed((*source_dir.parts[-1:], *parts)):
        if part.casefold() in PLATFORM_FOLDERS:
            return PLATFORM_FOLDERS[part.casefold()]
    # CacheBundleFiles is often selected several levels under uab/<platform>;
    # do not mistake an unrelated ancestor named "win" for a platform folder.
    ancestors = list(source_dir.parts[:-1])
    for parent, child in reversed(list(zip(ancestors, ancestors[1:]))):
        if parent.casefold() == "uab" and child.casefold() in PLATFORM_FOLDERS:
            return PLATFORM_FOLDERS[child.casefold()]
    return None


def discover(source, project, requested, sniff):
    found = []
    source_dir = source if source.is_dir() else source.parent

    def consider(path, platform):
        if path.is_symlink() or (requested != "auto" and platform not in {requested, None}):
            return
        if source.is_file() or path.suffix.casefold() in BUNDLE_SUFFIXES:
            found.append((path, platform))
        elif sniff:
            try:
                with path.open("rb") as fp:
                    if fp.read(16).startswith(MAGIC):
                        found.append((path, platform))
            except OSError as exc:
                print(f"Skipping unreadable candidate {path}: {exc}", file=sys.stderr, flush=True)

    if source.is_file():
        consider(source, classify(source.parent, source_dir))
    else:
        for base, dirs, files in os.walk(source, onerror=lambda exc: print(f"Skipping directory: {exc}", file=sys.stderr)):
            parent = Path(base)
            dirs[:] = sorted(name for name in dirs if not name.startswith(".") and not (parent / name).is_symlink()
                             and (parent / name) != project)
            platform = classify(parent, source_dir)
            for name in sorted(files):
                if not name.startswith("."):
                    consider(parent / name, platform)
    platforms = {p for _, p in found if p}
    selected = requested if requested != "auto" else (
        ("windows" if "windows" in platforms else "android" if "android" in platforms else "auto"))
    candidates = [path for path, platform in found if platform is None or selected == platform]
    return candidates, selected


def bool_env(name, default=False):
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    value = value.strip().casefold()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be 0/1, true/false, no/yes, or off/on")


def configuration():
    value = os.environ.get("ANIIMO_INPUT")
    if not value:
        raise ValueError("Set ANIIMO_INPUT to the bundle directory or an individual bundle")
    source = Path(value).expanduser().resolve()
    if not (source.is_file() or source.is_dir()):
        raise ValueError(f"ANIIMO_INPUT does not exist: {source}")
    project = Path(os.environ.get("ANIIMO_OUTPUT") or "project").expanduser().resolve()
    if source == project or project == source.parent:
        raise ValueError("ANIIMO_OUTPUT must be a project directory separate from the input")
    if source.is_relative_to(project / "cache") or source.is_relative_to(project / "Textures") or source.is_relative_to(project / "PlatformFix"):
        raise ValueError("ANIIMO_INPUT cannot be inside ANIIMO_OUTPUT's generated directories")
    platform = os.environ.get("ANIIMO_PLATFORM", "auto").strip().casefold()
    if platform not in {"auto", "windows", "android"}:
        raise ValueError("ANIIMO_PLATFORM must be auto, windows or android")
    jobs = int(os.environ.get("ANIIMO_JOBS") or min(os.cpu_count() or 1, 4))
    if not 1 <= jobs <= 32:
        raise ValueError("ANIIMO_JOBS must be 1–32")
    characters = set(filter(None, re.split(r"[,;\s]+", os.environ.get("ANIIMO_CHARACTERS", "").strip().lower())))
    characters = {value.removeprefix("parmon_") for value in characters}
    if any(not re.fullmatch(r"[0-9]{5,}", value) for value in characters):
        raise ValueError("ANIIMO_CHARACTERS must contain numeric IDs, optionally prefixed with Parmon_")
    return source, project, platform, jobs, characters, bool_env("ANIIMO_SNIFF")


def load_index(cache, source, platform, sniff):
    from .unitypy_branch import SCAN_VERSION

    path = cache / "scan_files.json"
    if not path.exists():
        raise ValueError("Run extract.py scan before this command")
    index = read(path)
    if (index["version"] != SCAN_VERSION or index["input"] != str(source) or index["sniff"] != sniff
            or (platform != "auto" and index["platform"] != platform)):
        raise ValueError("Scan index does not match this input/platform/sniff configuration; rerun scan")
    return index


def export(project, cache, index, jobs, filters):
    from .motion_sources import motion_group_ids
    from .slots import scan_renderers, write_slots
    from .unitypy_branch import all_rows, export_kind, group

    rows = list(all_rows(index))
    motion_groups = set().union(*(motion_group_ids(g) for g in filters)) if filters else set()

    def selected(row):
        if not row[-1]:
            return False
        if not filters:
            return True
        g = group(row[4], row[5])
        return g in (motion_groups if row[1] == 'clips' else filters)

    chosen = [row for row in rows if selected(row)]
    if filters:
        unknown = filters - {group(row[4], row[5]) for row in chosen if row[1] in {"meshes", "clips", "avatars"}}
        if unknown:
            raise ValueError(f"No mesh, clip, or avatar found for selected IDs: {', '.join(sorted(unknown))}")
    # Invalidate this marker until all compatible cache indices are published.
    (cache / "export_state.json").unlink(missing_ok=True)
    meshes = export_kind(project, cache, "meshes", (row for row in chosen if row[1] == "meshes"), jobs)
    if any(row[1] == "meshes" for row in chosen) and not meshes:
        raise ValueError("All selected mesh exports failed; check cache/meshes_errors.json")
    candidates = scan_renderers(cache, index, meshes, jobs)
    used_materials = {material for choices in candidates.values() for slots in choices for material in slots}
    materials = export_kind(project, cache, "materials", (row for row in rows if row[1] == "materials"
                            and (selected(row) or uid(row[2], row[3]) in used_materials)), jobs)
    write_slots(cache, candidates, materials)
    for kind in ("avatars", "clips"):
        export_kind(project, cache, kind, (row for row in chosen if row[1] == kind), jobs)
    if filters:
        exported_clips = read(cache / "clips.json")
        borrowed_groups = sorted({group(row[4], row[5]) for row in chosen if row[1] == "clips"} - set(filters))
        print("Selected motion export:", len(exported_clips), "clips;",
              ("parent/NPC groups: " + ", ".join(borrowed_groups)) if borrowed_groups else "own groups only", flush=True)
    references = {tex for row in materials.values() for tex in row[4].values()}
    textures = export_kind(project, cache, "textures", (row for row in rows if row[1] == "textures"
                           and (selected(row) or uid(row[2], row[3]) in references)), jobs)
    missing_textures = references - textures.keys()
    layers = export_kind(project, cache, "layers", (row for row in rows if row[1] == "layers"
                         and uid(row[2], row[3]) in missing_textures), jobs)
    unresolved = sorted(missing_textures - layers.keys())
    write(cache / "unresolved.json", unresolved)
    write(cache / "v5slots.json", {})
    write(cache / "v5slots_report.json", {"status": "not run; run extract.py platform to resolve platform slots"})
    write(cache / "export_state.json", dict(input=index["input"], platform=index["platform"],
                                            signature=index["signature"], characters=sorted(filters)))
    print(f"Export complete; {len(unresolved)} referenced textures unresolved", flush=True)


def platform(project, cache, index, jobs, filters):
    from .platform_scan import platform_scan
    from .resolve_v5 import resolve
    from .v4_platform import build_mapping

    marker = cache / "export_state.json"
    if not marker.exists():
        raise ValueError("Run extract.py export before resolving platform materials")
    state = read(marker)
    if (state["input"] != index["input"] or state["platform"] != index["platform"]
            or state.get("signature") != index["signature"] or state["characters"] != sorted(filters)):
        raise ValueError("Platform resolution requires an export from the current scan and character selection; rerun export")
    meshes, materials = read(cache / "meshes.json"), read(cache / "materials.json")
    configs, errors = platform_scan(cache, index, filters, jobs)
    mapping = build_mapping(project, cache, configs, meshes, materials, errors)
    resolve(cache, configs, meshes, materials, mapping)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=("Environment: ANIIMO_INPUT (required), "
        "ANIIMO_OUTPUT (project root; default ./project), ANIIMO_PLATFORM (auto/windows/android), "
        "ANIIMO_JOBS (1-32), ANIIMO_CHARACTERS (comma/space-separated IDs for export/platform), "
        "ANIIMO_SNIFF (1 to test unknown extensions for Unity bundle magic)."))
    parser.add_argument("command", choices=("scan", "export", "platform"))
    args = parser.parse_args(argv)
    try:
        source, project, requested, jobs, filters, sniff = configuration()
        cache = project / "cache"
        if args.command == "scan":
            from .unitypy_branch import scan

            paths, selected = discover(source, project, requested, sniff)
            if not paths:
                raise ValueError("No bundle files found; check ANIIMO_INPUT, ANIIMO_PLATFORM and ANIIMO_SNIFF")
            print(f"Scanning {len(paths)} {selected} bundle candidates into {project}", flush=True)
            scan(cache, source, selected, sniff, paths, jobs)
        else:
            index = load_index(cache, source, requested, sniff)
            (export if args.command == "export" else platform)(project, cache, index, jobs, filters)
    except ImportError as exc:
        parser.exit(2, f"extract: missing dependency ({exc}); install UnityPy, NumPy and Pillow\n")
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"extract: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
