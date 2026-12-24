# Aniimo Asset Workbench · UAB / Parmon WebUI

[English](README.md) · [简体中文](README.zh-CN.md)

[![WebUI tests](https://github.com/jw-hash/aniimo-uab-assets-extract-model/actions/workflows/webui.yml/badge.svg)](https://github.com/jw-hash/aniimo-uab-assets-extract-model/actions/workflows/webui.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](#quick-start)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Aniimo Asset Workbench** brings UnityPy resource scanning, GLB/FBX export and Blender Parmon builders into one browser interface running on your own computer. Choose a game directory, an output directory outside the game, and characters; submit a job; then follow the detailed log on the right and inspect the results.

> [!IMPORTANT]
> Use only resource copies that you are authorised to access and use. This repository contains no game models, textures, caches or keys. It does not bypass directory permissions, modify the game directory, or expose a public-network server. See [Verification and limitations](#verification-and-limitations) for the tested scope, especially for Android resources and Termux.

![Desktop workbench with node canvas and live log on the right](docs/screenshots/desktop.png)

<p align="center"><img src="docs/screenshots/mobile.png" width="31%" alt="Mobile layout with vertically stacked nodes"> <img src="docs/screenshots/mobile-log.png" width="31%" alt="Mobile task and log drawer"></p>

![Standalone GLB export, zoomed character grid and automatic GLB validation log](docs/screenshots/character-grid.png)

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Android resources and Termux](#android-resources-and-termux)
- [Workflows and operation](#workflows-and-operation)
- [Options and legacy CLI](#options-and-legacy-cli)
- [Outputs, recovery and security](#outputs-recovery-and-security)
- [Verification and limitations](#verification-and-limitations)
- [Project structure](#project-structure)

## Features

- **ComfyUI-inspired workspace.** A dark dotted canvas with colour-coded ports, dependency lines and node cards. Desktop nodes can be collapsed and dragged; double-click a header to reset its position. Narrow screens switch to a single-column sequence of step cards, so the workflow does not require horizontal panning.
- **Resizable nodes and character preview grid.** Every desktop node has a bottom-right grip for adjusting its width and height; double-click the grip to reset. The character node supports a list/grid switch and a thumbnail zoom slider, with larger preview tiles in grid view. View choice, thumbnail size and per-node dimensions are remembered in this browser. On narrow screens the workflow stays single-column.
- **Standalone GLB export.** Choose **Export GLB model** to write self-contained binary glTF models containing the mesh geometry, skeleton, skin weights, blend-shape targets and sampled animation clips. It reuses the improved v4.5 optimised engine without requiring Blender, preserves root motion by default and skips texture sidecars for speed. After export, a structural validator checks the binary and writes `glb_report.json`; a GLB without an animation fails validation instead of being reported as complete.
- **Complete English and Simplified Chinese interfaces.** The workbench starts in English. Use **中文** in the top bar to switch immediately to the complete Chinese interface (or open `/?lang=zh-CN`; use `/?lang=en` or the **English** button to switch back). The choice is remembered in the browser. Controls, placeholders, accessibility labels, validation, job statuses, log chrome, search and results are localised; the new WebUI service, scheduler and v5 pipeline emit English messages.
- **Independent input and output paths.** Enter each path, browse directories visible to the local service, and check permissions and free space. Sniffing recognises `.uab`, `.bundle`, and files beginning with UnityFS, UnityWeb or UnityRaw headers. Both fields start empty and are never prefilled with a local username.
- **Live log on the right.** On desktop the log stays docked on the right. Drag its left edge (or use the arrow keys / Home) to resize it, or collapse it. On phones, **任务与日志** (*Tasks and logs*) opens a full-screen drawer. Entries include time, stage, severity, elapsed time, real tool output and errors. Auto-scroll can be paused and the complete log downloaded.
- **Characters and presets.** Load the bundled character illustrations before a scan, or the real mesh/animation index after scanning. Search or batch-select IDs, choose the asset platform and workflow, and adjust workers, LOD, variants, parts, animation regex, root motion and fur options.
- **Persistent tasks.** SQLite stores the queue and log events. Refresh resumes the view; SSE event streams resume from their last sequence number; running child process groups can be cancelled; tasks interrupted by a service restart can be retried.
- **Preserved root motion by default.** The default is `--root-motion keep`; `xz` is available to remove horizontal travel. Blender output keeps bone-axis compensation, PlatformData materials, transparent hair-card masking, Shell Fur, blend shapes, 120 fps independent NLA tracks (each starting at frame 1), and the original game-facing X direction. The coordinate orientation is applied once while assembling each model; the NLA stage no longer reopens and reflects completed projects.
- **Derived characters export their animation sources.** When scanning/exporting only a seven-digit variant ID (for example `1059403`), export also keeps the matching five-digit parent clips (`10594`). The NPC-linked `10781`/`10784` set includes `10783`. Character selection therefore no longer turns borrowed animations into an empty NLA project.

## Requirements

- **Python 3.11 or newer.**
- Scanning and extraction need `UnityPy`, `NumPy` and `Pillow`. Install [requirements.txt](requirements.txt) inside a virtual environment. `orjson` is an optional accelerator; the pipeline falls back to the standard-library JSON implementation.
- **Blender 4.5 LTS** is needed only for workflows that build Blender projects. Without Blender you can still scan, inspect assets, run traditional asset exports and read results; the UI refuses or reports Blender-dependent steps instead of pretending they ran.
- A current browser: Chrome, Edge, Firefox or Safari. The HTML, CSS and JavaScript are served locally. No Node.js, Docker or CDN is required at runtime.

## Quick start

Run the following from the root of the cloned repository. A virtual environment keeps the project dependencies separate from your system Python.

### Windows (PowerShell)

```powershell
git clone https://github.com/jw-hash/aniimo-uab-assets-extract-model.git
cd aniimo-uab-assets-extract-model
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe webui.py
```

`start.cmd` also works; it prefers `.venv\Scripts\python.exe`. Blender is detected from `PATH` or the default `C:\Program Files\Blender Foundation` location. You can specify it explicitly with `--blender "C:\path\blender.exe"`.

### Linux

```bash
git clone https://github.com/jw-hash/aniimo-uab-assets-extract-model.git
cd aniimo-uab-assets-extract-model
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./start.sh
```

### macOS

```bash
git clone https://github.com/jw-hash/aniimo-uab-assets-extract-model.git
cd aniimo-uab-assets-extract-model
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./start.sh --open
```

Blender is detected from `PATH` and `/Applications/Blender.app`. Install Blender 4.5 LTS from the official package if you want Blender output. Downloading dependencies the first time requires network access; normal operation and asset processing do not upload your resources to an external service.

Open the address printed by the server. The default is **<http://127.0.0.1:8765/>**. If that port is occupied, pass `--port 0` and the operating system will select an available port; use the address printed in the terminal.

| Start-up option | Meaning |
|---|---|
| `--port 8765` | Loopback port; `0` asks the OS for a free port |
| `--blender /path/to/blender` | Explicit Blender executable (`.exe` on Windows) |
| `--allow-root /path` | Add a root to the server directory browser; repeatable. Typing an absolute path does not require this option |
| `--state-dir /path` | Queue database, lock and recovery state; default `~/.aniimo-webui` |
| `--open` | Open the desktop browser automatically; not used on Termux or headless systems |

The server binds only to `127.0.0.1`. There is no remote-listen option. If you need access from another device, use a carefully secured forwarding mechanism and do not expose this local management service to the public Internet.

## Android resources and Termux

The **asset platform** and the **machine running the UI** are independent concepts. A WebUI on Windows, Linux or macOS can scan an Android client resource copy that is readable on that machine. Termux runs the same browser interface on the phone itself.

### Selecting the Android client directory

The Android client stores its assets under `/data/data/<package>/...`. Enter the actual readable directory or one of its subdirectories in **游戏资源目录** (*Game resource directory*). For example:

```text
/data/data/<your.game.package>/files/...
```

1. Enter an absolute path, not a shell wildcard. `*` is neither required nor interpreted by the server. The scanner recursively walks the directory you explicitly chose. After `termux-setup-storage`, shared storage is usually visible at `~/storage/shared/...`.
2. Only the selected directory is scanned. No package name is assumed, `/data/data` is not enumerated automatically, unrelated files are not copied, and nothing is written into the input directory. The directory may contain hierarchical or flat Unity assets. Set **资源平台** (*Asset platform*) to **Android**, or leave it at **自动** (*Auto*). Cache and output are isolated by input path and platform.
3. **Ordinary, unrooted Termux processes cannot read another Android app's private data.** `termux-setup-storage` grants shared-storage access only. The program never elevates privileges or bypasses permissions. If access is denied, the preflight and log report the error; select a readable copy that you legally obtained, or run the service in an environment that already has access.
4. Android resources may use ASTC, ETC2 or other compressed texture formats. UnityPy being able to open the container does not mean the local decoder can reconstruct every image. Failed conversions are recorded in `cache/*_errors.json` and `unresolved.json`; they are not reported as successful textures. Platform selection, extensionless bundles, header sniffing and path isolation are tested. **Full compatibility with real Android client resources has not been verified**, and no claim is made that every game version or texture format works.

### Running the UI in Termux

```bash
pkg update
pkg install python git rust clang pkg-config libjpeg-turbo libpng zlib
git clone https://github.com/jw-hash/aniimo-uab-assets-extract-model.git
cd aniimo-uab-assets-extract-model
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
termux-setup-storage   # only when shared-storage access is required
.venv/bin/python webui.py
```

Open `http://127.0.0.1:8765/` in the phone's browser. Native build requirements for the Python packages can change between versions; install whatever `pip` reports as missing. The server automatically lowers worker limits in Termux and presents the mobile layout. It does not open a browser automatically. Blender normally has no native Termux build, so use the phone for scanning and extract the portable `cache/`, ZIP shards and `Textures/` for a desktop machine with Blender 4.5 to finish with `build`. Do not bind the service to `0.0.0.0` to work around a localhost problem.

## Workflows and operation

1. Enter the game directory and an independent output directory, then click **检查目录** (*Check directories*). The directories cannot be nested inside one another, and output cannot overwrite the project source. The environment node lists missing dependencies.
2. Both directory fields are blank on first load: existing paths are not prefilled. Choose a **处理场景** (*Processing scenario*). Before the first scan, **读取角色** (*Load characters*) can display bundled illustrations. After scanning, the same control reads the current project's real character index, mesh counts and animation counts. Select individual characters, clear selection, or select all visible entries. No selected character means all characters supported by the workflow. Full extraction is slow; start with one character for a smoke test.
3. Submit the job and read the real stages in the right-hand log. Refresh the page and the selected task remains available. Cancel from the task panel while a job is running; retry failed or interrupted jobs. Results include final `.blend` files, GLB/FBX/ZIP assets, and character/animation lists. Download links are restricted to generated results in that project.

| Pipeline | Actual work |
|---|---|
| `scan` | Recursively discover bundles and write Unity resource indexes and the character table |
| `export` | Scan, then export caches and textures for the selected characters/assets |
| `platform` | Scan and export, read PlatformData, and resolve default material slots |
| `all` | The steps above plus Blender assembly, 120 fps NLA, optional verification and catalog indexes |
| `build` | Assemble Blender projects from matching existing caches, then create NLA tracks and indexes |
| `actions` | Reuse a valid base project or reassemble, generate 120 fps NLA tracks and update the index |
| `verify` | Reopen the built project in Blender and isolate each track while sampling its first, middle and last frames |
| `catalog` | Rebuild animation and character indexes from existing final projects |
| `assets` | Generic asset extractor: export, list, or search by keyword |
| `v4` / `v44` / `v45` | Traditional GLB/FBX exporters, including v4.4 shell fur and v4.5 optimised Blend options |
| `glb` | **Standalone GLB:** model geometry + skeleton/weights + animations; default `keep` root motion, no Blender or sidecar textures, automatic post-export GLB validation |

The first scan builds the index; later scans reuse entries incrementally by file size and modification time. Changing the input, platform or sniff setting isolates or invalidates incompatible state. Do not manually mix ZIP shards from different client versions with an old cache. If a project has caches but is missing an intermediate, run the proper stage first or choose `all`; the log identifies the failed stage and exit code.

## Options and legacy CLI

Advanced WebUI fields include workers, the `clips` regular expression, `fps`, `lod`, `variant`, `parts`, `anim_from`, `root_motion`, `sample`, `sniff`, `verify`, `skip_existing`, `fbx`, `no_anim` and `render`.

For generic assets, `asset_mode` accepts `export`, `list` or `find`. Related options are `types`, `keyword`, `mesh_json`, `split`, `raw_fallback` and `unity_version`.

The `glb` workflow uses the optimised v4.5 GLB writer. For that workflow `no_anim` and Blender/FBX options (`fbx`, `blend`, `shell_fur`, `fbx_bake_fur`, `pack_textures`, `compress_blend`) are rejected or disabled in the UI. Useful options are `clips` (regular-expression animation filter), `fps`, `lod`, `variant`, `parts`, `anim_from`, `no_textures` (always on for this dedicated path), `no_tos`, `no_guess` and `root_motion` (`keep` default; `xz` or `all` available). Output lands in the project as `<character>_<variant>/*.glb` plus lightweight `skeleton.json`, `variant.json`, `names_template.json` and `materials.json` metadata. `glb_report.json` records SHA-256, mesh/skin/joint counts, animation/sampler/channel counts, names and any validation errors. External URIs, invalid references, missing geometry or unskinned meshes, and empty animation lists fail verification.

The v4.4/v4.5 exporters additionally accept:

- Output and cache: `blend`, `pack_textures`, `no_textures`, `all_char_textures`, `no_cache`, `fast_png`, `compress_blend`.
- Shell fur: `shell_fur`, `fbx_bake_fur`, `fur_layers`, `fur_viewport_layers`, `fur_length`, `fur_density`, `fur_taper`, `fur_cutoff`, `fur_gravity`, `fur_comb`, `fur_root_ao`, `fur_parts`, `fur_materials`, `fur_mask_channel`, `fur_f_channels`, `fur_f_preview`.
- v4 family: `list_characters`, `list_variants`, `lod_hash`, `no_tos`, `no_guess`, `no_verify`, `root_motion_threshold`.

Omitted options keep the original exporters' defaults; explicit selections take precedence. `root_motion=all` is accepted only by traditional exporters, not the v5 Blender path.

For safety, arbitrary local-file arguments such as `--tos-json`, `--names` and `--tex-dir`, plus debugging switches, are not exposed to the browser. The renamed command-line engines expose those advanced options directly:

```powershell
python export_rigged_models.py .\CacheBundleFiles -c Parmon_10011 -o .\out --root-motion keep
python extract_unity_assets.py .\CacheBundleFiles --find Parmon_10011
python export_shellfur_models.py --help
python export_optimized_models.py --help
python -B aniimo/engine_runner.py --help
python -B aniimo/pipeline/extract.py --help
```

Descriptive engine names follow their responsibilities: [extract_unity_assets.py](extract_unity_assets.py) dumps general Unity object types; [export_rigged_models.py](export_rigged_models.py) rebuilds rigged GLB/FBX models; [export_shellfur_models.py](export_shellfur_models.py) adds PBR and Shell Fur Blender output; and [export_optimized_models.py](export_optimized_models.py) builds the faster cache/PBR Blender workflow. The v5 WebUI pipelines are the default; the `assets`, `v4`, `v44` and `v45` workflows call these named engines through [aniimo/engine_runner.py](aniimo/engine_runner.py). Engine tasks validate options and paths, redirect caches into the output workspace, then invoke the selected engine. Their environment contract is:

| Variable | Meaning |
|---|---|
| `ANIIMO_INPUT`, `ANIIMO_OUTPUT` | Game input directory and separate project root (absolute paths) |
| `ANIIMO_PLATFORM` | `auto`, `windows` or `android` |
| `ANIIMO_CHARACTERS`, `ANIIMO_JOBS`, `ANIIMO_SNIFF` | Comma-separated IDs or `all`, worker count, and header sniffing |
| `ANIIMO_OPTIONS`, `ANIIMO_PIPELINE`, `BLENDER_BIN` | Options JSON, pipeline name and Blender executable |

The core stages can also be called manually. Set the environment variables above, with `ANIIMO_OUTPUT` pointing to the project root and `ANIIMO_INPUT` to the game directory:

```text
python -B -u aniimo/pipeline/extract.py scan
python -B -u aniimo/pipeline/extract.py export
python -B -u aniimo/pipeline/extract.py platform
blender -b -t 4 --factory-startup --python-exit-code 1 -P aniimo/pipeline/assemble_v5_aligned.py -- 10011
blender -b -t 4 --factory-startup --python-exit-code 1 -P aniimo/pipeline/tracks120_aligned.py -- 10011 sample
python -B aniimo/pipeline/index120_aligned.py
```

Blender preserves root motion by default. Set `PARMON_ROOT=xz` for the in-place variant. Rebuilding by ID replaces that project's corresponding output, so save a copy of any project you edited by hand first. These environment variables are the same ones the job scheduler sets; the browser never executes a user-supplied command string.

See [the CLI reference](docs/CLI_REFERENCE.md) for engine responsibilities, examples, outputs and safety rules. The model engines retain their model-format options while applying the path and cache containment described above. The old prefixed script and usage-text filenames were removed; their code and Git history remain available under the descriptive names.

## Outputs, recovery and security

The chosen output parent gets an isolated project directory named `aniimo-<platform>-<12-character path identifier>/`:

```text
cache/                         Resource indexes, character table, material references and errors
Textures/                     Extracted textures for references that decoded successfully
PlatformFix/                  PlatformData archive and mappings
*.zip                         UnityPy resource shards
V5/NLA120/                    Final game-oriented 120 fps projects with independent NLA tracks and reports
V5/.work/base/Blender/        Hidden incremental-build cache; not a second deliverable or downloadable result
glb_report.json               Structural verification of standalone GLB exports
<character>_<variant>/*.glb   Standalone models with skins and animations (dedicated GLB / v4.5 pipeline)
.tmp/                         Per-job temporary directory; not exposed for download
```

Every scan index, cache and temporary file belongs in the output project; the input directory is read-only. To move a project to another computer, select the new project path and install the dependencies there. Missing tools are rejected before a Blender job starts. It is not necessary to keep or export `V5/.work` as a separate result: it only enables incremental reuse, while `V5/NLA120` is the final output. Already generated old directories, including legacy `NLA120_MirrorX`, are not deleted automatically.

Task state lives under `--state-dir`. Cancelling terminates the running child process group. A service restart marks unfinished tasks as interrupted, and retrying resumes with the selected workflow. SSE events have sequence numbers, so reconnect can skip already received lines. The UI retains a bounded number of log lines; the full log can be downloaded. Result downloads exclude caches, base projects, hidden temporary files, symbolic links and directory traversal.

Only `127.0.0.1` is bound. Write requests require JSON and the random per-launch token injected into the page; Host and Origin are validated and cross-site requests are refused. The scheduler accepts only whitelisted pipeline names and an options object whose keys, types and ranges are validated. It never evaluates browser-provided code or concatenates a shell command. Log lines shown in the browser are escaped as text. Before sharing logs, inspect them for local usernames or paths. When reporting an error, include the stage from the live log, a sanitised error message and the game/client version; do not upload the game bundles.

## Verification and limitations

The repository records these concrete checks:

- Python unit tests cover directory nesting, path and option validation, browse boundaries, cross-site rejection, launch-token authentication, queuing, event cursors and interruption recovery. They also assert that intermediates live under the hidden `.work` path.
- On Windows, a small real fixture of **47 bundles** was scanned through UnityPy and incrementally rescanned. A WebUI task completed scan → export → PlatformData resolution. Selecting character `10011` yielded a cache with 10 meshes, 158 materials, one Avatar, 129 source clips and four textures. This is a subset extracted from the fixture, not the full game library.
- A fresh extraction cache was built into `10011` through the WebUI. Reopening the result verified **123 independent NLA tracks**, 120 fps, every track starting at frame 1. The direct game-orientation path was verified on `1059403`: selective export recovered the 105 parent-source clips, assembly produced 98 actions, all 98 tracks passed frame sampling, the local mesh coordinates matched the previously corrected orientation exactly, and a Walk track changed evaluated vertices by about 1.50 scene units. Cancelling a traditional asset search was followed by confirmation that the child process exited.
- The standalone GLB path was executed on real character `10011`: the binary contained 2 meshes, 2 skins, 56 joints, 123 animations and 8.24 MB of embedded data. The validator accepted it with no external URIs and rejected deliberately broken references and missing animations in unit tests.
- A real browser completed the desktop 1440 px and mobile 390 px checks of the right-hand live log, mobile drawer, path preflight, node collapse, results list and API loading. Node dragging was checked against pointer displacement on consecutive drags and double-click reset. The configured CI matrix covers Windows, Linux and macOS with Python 3.11 and 3.13; consult the Actions page for the result of the latest commit.

**Not verified:** complete extraction of real Android client resources, every ASTC/ETC2 texture variant, a complete Termux dependency installation on a physical Android device, starting Blender on macOS, or every option combination in v4.4/v4.5. No Blender output is fabricated when Blender is absent. This is an extendable local tool and does not promise that every game version, device or asset part behaves identically.

## Project structure

```text
webui.py                         Local workbench entry point
start.cmd / start.sh             Windows and Unix/Termux launchers
requirements.txt                 Python runtime dependencies
aniimo/
  __init__.py                    Package version
  server.py                      Loopback HTTP/SSE server, token and file boundaries
  jobs.py                        Durable queue, process-group supervision and stage dispatch
  settings.py                    Path, platform and option validation; environment report
  engine_runner.py               Validated adapter for the four descriptive export engines
  static/
    index.html                   Local workbench markup (localised at runtime)
    i18n.js                      English/Simplified Chinese interface dictionary and switch
    styles.css                   Desktop node canvas and mobile drawer layout
    app.js                       Character browser, job/log stream, node interaction
  pipeline/
    extract.py                   UnityPy scan/export/platform command entry
    unitypy_branch.py            Bundle discovery and sharded object export
    io_utils.py                  Atomic writes and optional orjson fallback
    slots.py, layers.py, recover_hdr.py
    platform_scan.py, v4_platform.py, resolve_v5.py
    assemble_v5_aligned.py       Base Blender project assembly
    rigmotion.py, rigmotion_v5.py, motion_sources.py, fix_coat.py
    orientation.py               One-pass game-facing X orientation during assembly
    shellfur.py                  Hair cards, materials and geometry nodes
    tracks120_aligned.py         120 fps independent NLA, replay and sampling checks
    index120_aligned.py          Final project and action catalog indexes
    pipeline_paths.py            Project outputs and private intermediate location
tests/test_webui.py              Local API, validation, queue and path tests
docs/CLI_REFERENCE.md            Engine names, options, examples and output rules
docs/screenshots/                Browser screenshots used in both READMEs
Aniimo_UI_Img_ResearchBook_Enter/  Original character illustrations
extract_unity_assets.py          General Unity asset listing/export/find CLI
export_rigged_models.py          Rigged GLB/FBX model builder
export_shellfur_models.py        PBR and Shell Fur Blender model builder
export_optimized_models.py       Faster cached Blender model builder
```

The browser interface defaults to English and includes a complete Simplified Chinese switch in the top bar. Server-side validation, scheduler events and the v5 pipeline emit English messages. The descriptive model engines are the former v4/v4.4/v4.5 implementations, renamed and rewired for their actual responsibilities; their internal historical console messages remain Chinese. For a complete Simplified Chinese guide, see [README.zh-CN.md](README.zh-CN.md). The repository's CLI code, illustrations and current usage notes are retained; see [LICENSE](LICENSE) for the MIT licence and [the CLI reference](docs/CLI_REFERENCE.md). No game assets or user caches are included in this project.
