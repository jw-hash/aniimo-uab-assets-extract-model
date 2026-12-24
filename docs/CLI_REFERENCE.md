# Command-line engines

The project keeps two layers of command-line tools. The **v5 pipeline** under `aniimo/pipeline/` is the default used by the workbench. Four descriptive **standalone engines** preserve the richer general asset dump and GLB/FBX/Blender export capabilities. They are independent Python scripts and can also be selected as Web UI workflows through `aniimo/engine_runner.py`.

The former short, version-prefixed filenames and their duplicate `.txt` usage notes were retired. Their implementations, call options and safety fixes are now under the names below; Git history preserves the rename.

## Engine responsibilities

| Script | Former version | Responsibility | Outputs |
|---|---|---|---|
| `extract_unity_assets.py` | general asset dumper | List, search or dump Unity objects from any readable bundle directory. | Typed assets, original binaries, optional `.mesh.json`, per-bundle `_index.json` |
| `export_rigged_models.py` | v4 | Rebuild rigged models with weights, blend shapes and animations. | GLB plus skeleton, variant and names metadata; optional FBX |
| `export_shellfur_models.py` | v4.4 | PBR texture reconstruction, hair cards and Blender Shell Fur geometry nodes. | GLB and optionally Blender/FBX outputs |
| `export_optimized_models.py` | v4.5 | Faster cached export with PBR texture handling and optional optimized Blender packaging. | GLB, skeleton/variant/material metadata; optional Blender/FBX |

`aniimo/pipeline/extract.py` and the `aniimo/pipeline/*_aligned.py` modules are the default v5 implementation: scan, export, PlatformData materials, game-facing models oriented once during assembly, 120 fps per-clip NLA tracks and verification. They are documented in the main [English README](../README.md) and [Chinese README](../README.zh-CN.md).

## Quick examples

Run these from the cloned repository root after installing `requirements.txt`; FBX and Blender output additionally require Blender 4.5 LTS.

### Dump or inspect generic Unity assets

```powershell
python -B extract_unity_assets.py .\CacheBundleFiles -o .\out --list
python -B extract_unity_assets.py .\CacheBundleFiles -o .\out -j 4 --skip-existing
python -B extract_unity_assets.py .\CacheBundleFiles --types Mesh,Texture2D,MonoBehaviour,Avatar -o .\out
python -B extract_unity_assets.py .\CacheBundleFiles --find Parmon_10011
```

`--list` only reports object types without writing extracted assets. `--find` searches container paths and object names. Common outputs include textures, meshes as OBJ when supported, text/audio/font assets, compiled shaders and TypeTree JSON for other serialized types. Unsupported or failed conversions can fall back to raw `.bin` unless disabled.

### Rebuild rigged GLB/FBX models

```powershell
python -B export_rigged_models.py .\CacheBundleFiles --list-characters
python -B export_rigged_models.py .\CacheBundleFiles -c Parmon_10011 --list-variants
python -B export_rigged_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --root-motion keep
python -B export_rigged_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --fbx --blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
python -B export_rigged_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --variant=-688515594 --clips "Idle|Walk" --lod 1
```

This exporter reconstructs the runtime Mesh, Skin/weights, BlendShape targets and animation clips into a portable model. It handles hierarchy recovery, component transforms and animation delta roots; `--root-motion keep` preserves motion, `xz` removes horizontal travel and `all` removes more root travel. `--list-characters` and `--list-variants` are read-only inspection modes.

### Rebuild PBR and Shell Fur Blender models

```powershell
python -B export_shellfur_models.py .\CacheBundleFiles --list-characters
python -B export_shellfur_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --shell-fur --blend --fur-layers 28 --fur-length 0.014
python -B export_shellfur_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --blend --pack-textures --fur-viewport-layers 16
python -B export_shellfur_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --fbx --fbx-bake-fur
```

This is the advanced material-preserving engine. It reconstructs PBR texture sets, separates transparent hair cards, and builds Shell Fur modifier layers when Blender output is requested. Fur tuning includes `--fur-density`, `--fur-taper`, `--fur-cutoff`, `--fur-gravity`, `--fur-comb`, `--fur-root-ao`, `--fur-parts`, `--fur-materials`, `--fur-mask-channel` and `--fur-f-preview`; defaults remain in `--help`. Blender output requires `--blender` or PATH detection.

### Use the faster optimized exporter

```powershell
python -B export_optimized_models.py .\CacheBundleFiles --list-characters
python -B export_optimized_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out
python -B export_optimized_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --blend --compress-blend
python -B export_optimized_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --fbx --fast-png
```

This engine targets fast repeated batch conversions: scan caches, texture deduplication, PBR material reconstruction and optional compressed Blender files. It does not generate the newer v5 NLA layout or the assembly-time game-axis orientation; use `python -B -m aniimo.pipeline.extract ...` / the WebUI `all` workflow for those.

### Standalone GLB export and validation

The WebUI workflow `glb` (**Export GLB model**) is the dedicated single-file model path based on the optimised v4.5 writer. It reuses `export_optimized_models.py` with `--no-textures` (no sidecar PNGs) and default `--root-motion keep`, samples every compatible clip, and does not require Blender. The resulting GLB contains skinned meshes, rest skeleton, inverse bind matrices, morph targets when present and animation samplers/channels per clip.

The equivalent direct CLI call is:

```powershell
python -B export_optimized_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --no-textures --root-motion keep
python -B aniimo/pipeline/verify_glb.py --root .\out --report .\out\glb_report.json
```

The WebUI job runs the validator automatically as its second stage. `glb_report.json` records SHA-256, mesh/skin/joint/vertex counts, animation/sampler/channel totals, names and errors. A malformed GLB, external binary/image URI, invalid reference, missing geometry or skin, or empty animation set is a failed validation. Small JSON metadata (`skeleton.json`, `variant.json`, `names_template.json`, `materials.json`) accompanies each GLB; the textures are intentionally not embedded by this dedicated path. `no_anim`, `fbx`, `blend`, `shell_fur` and texture-packing options are rejected by the GLB workflow; use `v44` or `v45` for those advanced combinations. The `fps`, `clips`, `lod`, `variant`, `parts`, `anim_from` and `root_motion` choices remain available.

## Shared behavior and safety

- **Input separation.** Input paths are treated as read-only. Caches, temporary files and outputs are placed under the selected output directory. Keep outputs outside the game and source directories.
- **Cross-platform command lines.** Scripts use `pathlib` and accept normal Windows, macOS, Linux or Termux paths. Quote paths containing spaces or non-ASCII characters according to your shell. Automated setup and platform notes are in the main README.
- **Version differences are intentional.** The v5 pipeline named above is the recommended path for corrected bone axes, original-game-facing X orientation, transparent hair cards, PlatformData resolution, 120 fps independent NLA and verified Blender projects. The four standalone engines retain the broader original conversion and cooking options; they are not drop-in replacements for each other's outputs.
- **No network service.** These engines are local CLIs. There is no upload, account login or telemetry.
- **Dependencies.** Generic extraction and export use `UnityPy`, `NumPy` and `Pillow`; FBX conversion or Blender cooking needs Blender 4.5 LTS. `orjson` is optional for the v5 pipeline.

For all command switches, always inspect the authoritative `python -B <script> --help` output; this page summarizes responsibilities and common usage rather than duplicating every option default.

## Workbench integration

The workbench maps its workflow names to the descriptive engines:

| Workflow name | Engine invoked |
|---|---|
| `assets` | `extract_unity_assets.py` |
| `v4` | `export_rigged_models.py` |
| `v44` | `export_shellfur_models.py` |
| `v45` | `export_optimized_models.py` |
| `glb` | `export_optimized_models.py` with GLB-only options, followed by `aniimo/pipeline/verify_glb.py` |

`aniimo/engine_runner.py` translates validated UI options to engine arguments, sets the `ANIIMO_*` environment contract and launches without a shell. The v5 workflows (`all`, `scan`, `export`, `platform`, `build`, `actions`, `verify`, `catalog`) do not use these compatibility engines.

The original project's historical attribution (Claude Sonnet 5.5 development notes and shared dialogue link) is preserved in Git history. The workbench, its validation layer and the later v5 renderer are provided under the same repository MIT license; no game content is distributed.
