"""Run the descriptive export engines with the Aniimo Web UI environment contract."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Mapping


ROOT = Path(__file__).resolve().parent.parent
ENGINES = {
    "assets": "extract_unity_assets.py",
    "v4": "export_rigged_models.py",
    "v44": "export_shellfur_models.py",
    "v45": "export_optimized_models.py",
    "glb": "export_optimized_models.py",
}

_BAD_COMPONENT = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])$", re.I)


def safe_component(value: object, max_length: int = 120) -> str:
    """Return one portable filename component, including Windows device names."""
    name = _BAD_COMPONENT.sub("_", str(value)).strip(" .")[:max_length].rstrip(" .") or "_"
    if _RESERVED.fullmatch(name.split(".", 1)[0].rstrip()):
        name = "_" + name
    return name


def separate_output(inputs: list[str], output: str | Path) -> Path:
    root = Path(output).resolve()
    if root.exists() and not root.is_dir():
        raise ValueError(f"Output must be a directory: {root}")
    for value in inputs:
        source = Path(value).resolve()
        if root == source or (source.is_dir() and (root.is_relative_to(source) or source.is_relative_to(root))):
            raise ValueError(f"Output must be separate from the input: {source}")
        if source.is_file() and source.is_relative_to(root):
            raise ValueError(f"Output must not contain the input file: {source}")
    return root


def output_path(root: str | Path, *parts: str | Path) -> Path:
    """Keep outputs under the configured directory; reject existing links and junctions."""
    root = Path(root).absolute()
    target = root.joinpath(*parts)
    if not target.is_relative_to(root) or ".." in target.relative_to(root).parts or target.resolve() != target:
        raise ValueError(f"Unsafe output path: {target}")
    # An unresolved dangling link may not reveal its destination on every platform.
    for path in (target, *target.parents):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError(f"Output path uses a link: {path}")
        if path == root:
            break
    return target


def output_file(root: str | Path, *parts: str | Path, allow_hardlink: bool = False) -> Path:
    path = output_path(root, *parts)
    if path.exists() and (not path.is_file() or (not allow_hardlink and path.stat().st_nlink > 1)):
        raise ValueError(f"Unsafe output file: {path}")
    return path


def write_scan_cache(path: Path, payload: bytes) -> None:
    """Publish a complete cache atomically, including when another job scans concurrently."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".uab_scan_cache.", delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _as_bool(value: object, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    if type(value) is int and value in {0, 1}:
        return bool(value)
    raise ValueError(f"{name} must be a boolean")


def _as_text(value: object, name: str) -> str:
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError(f"{name} cannot contain a null character")
        return value.strip()
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return str(value)
    raise ValueError(f"{name} must be text or a finite number")


def _csv(value: object, name: str) -> str:
    values = value if isinstance(value, list) else [value]
    return ",".join(part.strip() for item in values for part in _as_text(item, name).split(",") if part.strip())


def _character(token: str) -> str:
    return f"Parmon_{token}" if re.fullmatch(r"[0-9]+", token) else token


def _bundle_input(source: Path, platform: str) -> Path:
    """Narrow a known installation layout; still accept a flat extracted cache."""
    if not source.is_dir():
        return source
    base = [source, source / "game", *source.glob("*_Data"), *(source / "game").glob("*_Data")]
    platform_names = {"windows": ("win", "windows"), "android": ("android",)}
    selected = (platform,) if platform in platform_names else ("windows", "android")
    for kind in selected:
        for directory in base:
            for name in platform_names[kind]:
                for prefix in (Path("cvs/res/uab"), Path("res/uab"), Path("uab"), Path()):
                    platform_dir = directory / prefix / name
                    cache = platform_dir / "DefaultPackage" / "CacheBundleFiles"
                    if cache.is_dir():
                        return cache.resolve()
                    if platform_dir.is_dir():
                        return platform_dir.resolve()
    return source


def command_from_env(env: Mapping[str, str]) -> list[str]:
    """Translate UI settings into an argv vector without shell interpolation."""
    pipeline = (env.get("ANIIMO_PIPELINE") or "assets").strip().lower()
    if pipeline not in ENGINES:
        raise ValueError(f"Unknown ANIIMO_PIPELINE: {pipeline}")
    source = env.get("ANIIMO_INPUT", "").strip()
    dest = env.get("ANIIMO_OUTPUT", "").strip()
    if not source or not dest:
        raise ValueError("ANIIMO_INPUT and ANIIMO_OUTPUT are required")
    source_path = Path(source).resolve(strict=True)
    if not (source_path.is_file() or source_path.is_dir()):
        raise ValueError(f"Input must be a file or directory: {source_path}")
    jobs = int(env.get("ANIIMO_JOBS") or "1")
    if not 0 <= jobs <= (61 if os.name == "nt" else 256):
        raise ValueError("ANIIMO_JOBS is outside the supported range")
    sniff = _as_bool(env.get("ANIIMO_SNIFF") or "true", "ANIIMO_SNIFF")
    platform = env.get("ANIIMO_PLATFORM", "").strip()
    platform_choice = platform.lower() or "auto"
    input_path = _bundle_input(source_path, platform_choice)
    opts = json.loads(env.get("ANIIMO_OPTIONS") or "{}")
    if not isinstance(opts, dict):
        raise ValueError("ANIIMO_OPTIONS must be a JSON object")

    flags: list[str] = []

    def boolean(name: str, default: bool = False) -> bool:
        value = opts.get(name)
        return default if value is None or value == "" else _as_bool(value, name)

    def switch(name: str) -> None:
        if boolean(name):
            flags.append("--" + name.replace("_", "-"))

    def named(name: str, *, csv: bool = False) -> str:
        value = opts.get(name)
        if value is None or value == "":
            return ""
        return (_csv if csv else _as_text)(value, name)

    def values(*names: str, csv: tuple[str, ...] = ()) -> None:
        for name in names:
            value = named(name, csv=name in csv)
            if value:
                flags.append(f"--{name.replace('_', '-')}={value}")

    if pipeline == "glb":
        if boolean("no_anim"):
            raise ValueError("Standalone GLB export must include animations; turn off no_anim")
        conflicts = [name for name in ("fbx", "blend", "shell_fur", "fbx_bake_fur", "pack_textures", "compress_blend")
                     if boolean(name)]
        if conflicts:
            raise ValueError("Standalone GLB export does not accept Blender/FBX options: " + ", ".join(conflicts))
        # Reuse the optimised v4.5 model writer for its single-file GLB path.
        pipeline = "v45"
        opts = dict(opts)
        opts["no_textures"] = True  # dedicated GLB path is geometry, skin and animation only

    if pipeline == "assets":
        mode = named("asset_mode").lower() or "export"
        if mode == "list":
            flags.append("--list")
        elif mode == "find":
            keyword = named("keyword", csv=True)
            if not keyword:
                raise ValueError("Asset search requires a keyword")
            flags.append(f"--find={keyword}")
        elif mode != "export":
            raise ValueError(f"Unknown asset_mode: {mode}")
        writes_output = mode == "export"
        values("types", "unity_version", csv=("types",))
        for name in ("mesh_json", "skip_existing"):
            switch(name)
        for name in ("split", "raw_fallback"):
            if not boolean(name, True):
                flags.append("--no-" + name.replace("_", "-"))
    else:
        characters = ",".join(_character(token) for token in _csv(
            env.get("ANIIMO_CHARACTERS") or "all", "ANIIMO_CHARACTERS").split(",") if token) or "all"
        flags.append(f"--character={characters}")
        writes_output = not (boolean("list_characters") or boolean("list_variants"))
        if fps := named("fps"):
            if not math.isfinite(float(fps)) or float(fps) <= 0:
                raise ValueError("fps must be finite and positive")
        if clips := named("clips"):
            try:
                re.compile(clips)
            except re.error as exc:
                raise ValueError(f"Invalid clips regular expression: {exc}") from exc
        values("lod", "lod_hash", "variant", "parts", "clips", "fps", "root_motion",
               "root_motion_threshold", "tos_json", "names", csv=("variant", "parts"))
        if not named("root_motion"):
            flags.append("--root-motion=keep")
        if anim_from := named("anim_from"):
            flags.append(f"--anim-from={_character(anim_from)}")
        for name in ("no_anim", "fbx", "no_tos", "no_guess", "list_characters", "list_variants"):
            switch(name)
        if not boolean("verify", True) or boolean("no_verify"):
            flags.append("--no-verify")
        if pipeline in {"v44", "v45"}:
            values("tex_dir")
            for name in ("blend", "pack_textures", "no_textures", "all_char_textures", "no_cache"):
                switch(name)
        if pipeline == "v44":
            values("fur_layers", "fur_viewport_layers", "fur_mask_cull_threshold", "fur_length", "fur_density",
                   "fur_taper", "fur_cutoff", "fur_gravity", "fur_comb", "fur_root_ao", "fur_parts",
                   "fur_materials", "fur_mask_channel", "fur_f_channels", "fur_f_preview",
                   csv=("fur_parts", "fur_materials", "fur_f_channels"))
            for name in ("shell_fur", "fbx_bake_fur"):
                switch(name)
        if pipeline == "v45":
            for name in ("compress_blend", "fast_png"):
                switch(name)
        if platform_choice not in {"auto", "windows", "android"}:
            metadata_paths = [str(Path(path.strip()).resolve()) for path in platform.split(os.pathsep) if path.strip()]
            if metadata_paths:
                flags.extend(("--platform", *metadata_paths))
        if blender := env.get("BLENDER_BIN", "").strip():
            if os.name == "nt" and Path(blender).suffix.lower() not in {"", ".exe"}:
                raise ValueError("BLENDER_BIN must point to a Blender executable (.exe)")
            flags.append(f"--blender={blender}")

    if not sniff:
        flags.append("--no-sniff")
    output = separate_output([str(source_path), str(input_path)], dest) if writes_output else Path(dest).resolve()
    return [sys.executable, "-B", "-u", str(ROOT / ENGINES[pipeline]), str(input_path),
            f"--output={output}", f"--jobs={jobs}", *flags]


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__, epilog="Configure the child process through ANIIMO_* variables.").parse_args(argv)
    try:
        command = command_from_env(os.environ)
        return subprocess.run(command, shell=False, check=False).returncode
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as exc:
        print(f"Aniimo engine: {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
