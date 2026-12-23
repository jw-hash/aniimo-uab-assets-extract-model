# Aniimo 资源工作台 · UAB / Parmon WebUI

[![WebUI tests](https://github.com/jw-hash/aniimo-uab-assets-extract-model/actions/workflows/webui.yml/badge.svg)](https://github.com/jw-hash/aniimo-uab-assets-extract-model/actions/workflows/webui.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](#quick-start)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Aniimo Asset Workbench** 把 UnityPy 资源扫描、GLB/FBX 导出和 Blender Parmon 构建器接入一个本机运行的浏览器界面。选择游戏目录、游戏目录外的输出目录和角色，提交任务，在右侧实时查看详细日志与结果。

> [!IMPORTANT]
> 只处理你有权访问和使用的资源副本；仓库不包含游戏资源、模型、贴图、缓存或密钥。程序不绕过权限、不修改游戏目录、不提供公网服务。Android 客户端和桌面端的支持程度见[验证与限制](#验证与限制)。

![桌面端：节点画布、任务与右侧实时日志](docs/screenshots/desktop.png)

<p align="center"><img src="docs/screenshots/mobile.png" width="31%" alt="移动端：纵向节点"> <img src="docs/screenshots/mobile-log.png" width="31%" alt="移动端：日志抽屉"></p>

## 功能

- **ComfyUI 风格工作区**：暗色点阵背景、彩色端口和依赖线的节点卡片；桌面可折叠、拖动节点，双击标题复位。窄屏自动变为纵向步骤卡，不要求横向拖动。
- **独立输入/输出**：分别填写路径、浏览服务端本机目录、检查权限与空间；“自动识别资源”支持 `.uab`、`.bundle` 和带 UnityFS/UnityWeb/UnityRaw 头的文件。
- **右侧实时日志**：桌面常驻右侧，可拖动左边缘或方向键调宽，支持折叠。手机通过底部“任务与日志”打开全屏滑出层。日志包含时间、阶段、级别、耗时、真实工具输出和错误，支持暂停滚动、下载完整日志。
- **人物与预设**：读取图鉴或扫描索引、搜索和批量选择编号、选择平台和流程，调整并发、LOD、变体、部件、正则动画筛选、根运动和毛发高级参数。
- **持久任务**：SQLite 保存队列和日志事件；刷新后恢复，SSE 断线续传，取消运行中子进程，重启后显示“已中断”并允许重试。
- **默认保留根运动**：`--root-motion keep`；可选 `xz` 清除水平位移。Blender 输出版保留骨轴补偿、PlatformData 材质、毛片裁切、Shell Fur、表情、120 fps 独立 NLA（每条从第 1 帧开始）及 X 轴镜像修正。

## 环境要求

Python **3.11+**；扫描/导出需要 `UnityPy`、`NumPy`、`Pillow`，`orjson` 可选且有标准库回退。**Blender 4.5 LTS** 仅用于需要 Blender 的流程；未安装时仍可扫描、查看资源、导出传统资产和查看结果，但不提供无法执行的 Blender 步骤。浏览器为现代 Chrome、Edge、Firefox 或 Safari；前端完全本地加载，不需要 Node.js、Docker 或 CDN。

## Quick start

在克隆后的仓库根目录执行，下一步的虚拟环境能隔离项目依赖：

### Windows PowerShell

```powershell
git clone https://github.com/jw-hash/aniimo-uab-assets-extract-model.git
cd aniimo-uab-assets-extract-model
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe webui.py
```

也可以运行 `start.cmd`，它优先使用 `.venv\Scripts\python.exe`。Blender 默认在 PATH 或 `C:\Program Files\Blender Foundation` 下自动寻找，可用 `--blender "C:\path\blender.exe"` 指定。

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

打开终端打印的地址，默认 **<http://127.0.0.1:8765/>**。端口被占用时用 `--port 0` 让系统分配空闲端口，终端和浏览器地址保持一致。`--allow-root` 增加目录浏览器的可见根；在路径框输入绝对路径不要求加入浏览根。`--state-dir` 自定义任务数据库目录，默认 `~/.aniimo-webui`。服务只绑定回环地址，没有远程公开选项；如需远程访问请自行采用安全端口转发，不要暴露到公网。

## Android 客户端与 Termux

**资源平台**与**运行平台**是两个独立概念。Windows、Linux、macOS 的 WebUI 都可以扫描可读的 Android 客户端资源副本；Termux 则可直接在手机本机启动网页服务。

### 指定 Android 客户端目录

1. 在“游戏资源目录”输入实际可读的绝对目录，例如 `/data/data/<包名>/files/...` 或其子目录。`*` 不需要也不能填入，程序递归扫描你明确选择的目录；`termux-setup-storage` 后共享存储常见位置为 `~/storage/shared/...`。
2. 只扫描所选目录，不预设包名、不自动枚举 `/data/data`，不复制无关文件，不写入输入目录。选择包含 Unity 资源的分层或扁平目录，并设置“资源平台”为 **Android** 或保留 **自动**。平台可选 Windows、Android、自动；缓存和输出按输入路径与平台标识隔离。
3. **普通未 root 的 Termux 进程不能读取另一个 Android 应用的私有数据**。`termux-setup-storage` 只给共享存储权限；程序不会自动提权或绕过权限。若目录不可读，预检/日志会报访问错误；请使用你合法获得的可读副本，或在本来就有权限的环境运行。
4. 安卓资源可能使用 ASTC、ETC2 等压缩贴图。UnityPy 能打开容器并不等于本机解码器能还原全部图像；失败资源会进入 `cache/*_errors.json`、`unresolved.json`，不能当作完整贴图成功。界面和管线对平台标记、无扩展名包、文件头识别、路径隔离有测试；**真实 Android 客户端全量兼容尚未实测**，不承诺所有游戏版本和贴图格式可用。

### 在 Termux 中启动

```bash
pkg update
pkg install python git rust clang pkg-config libjpeg-turbo libpng zlib
git clone https://github.com/jw-hash/aniimo-uab-assets-extract-model.git
cd aniimo-uab-assets-extract-model
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
termux-setup-storage   # 仅在需要读共享存储时执行并授权
.venv/bin/python webui.py
```

在手机浏览器打开 `http://127.0.0.1:8765/`。依赖的系统构建包随版本可能变化，按 pip 错误补齐。Termux 自动降低并发并显示手机布局；服务不会自动打开浏览器。Blender 通常没有 Termux 原生版本，此时可扫描、查找和提取可迁移的缓存/ZIP/贴图，再把项目目录交给桌面端有 Blender 4.5 的环境继续 `build`。不要把服务绑定到 `0.0.0.0` 规避 localhost 问题。

## 工作流与操作

1. 填写游戏资源目录和独立输出目录，点击“检查目录”。不能互相嵌套，也不能覆盖源码。未安装依赖时环境节点会显示缺失项。
2. 填写输入和输出目录（两者首次打开均留空，不会预填当前用户路径），再选择 **处理场景**。尚未扫描时可直接点“读取角色”看内置图鉴；扫描完成后会读取当前项目的真实角色索引、网格及动作数量。可单选、清除或勾选可见角色。未选角色表示流程支持的全部角色，全量导出耗时较长，先选一个角色验证。
3. 提交任务，右侧读取真实日志；刷新页面可继续查看。运行中可在任务面板取消；失败/中断后可重试。结果为最终 `.blend`、GLB/FBX/ZIP、角色和动作清单；下载链接有项目范围限制。

| pipeline | 实际动作 |
|---|---|
| `scan` | 递归发现并将 Unity 资源写入索引、角色表 |
| `export` | 扫描后导出所选角色/资产的缓存与贴图 |
| `platform` | 扫描、导出、读取 PlatformData 并解析默认材质槽 |
| `all` | 以上步骤加 Blender 装配、120 fps NLA、验证可选、目录索引 |
| `build` | 使用已有匹配缓存装配 Blender 工程并建立 NLA/索引 |
| `actions` | 复用已有基础工程或重新装配，生成 120 fps NLA 并索引 |
| `verify` | 用 Blender 重新打开工程，逐轨隔离抽查首/中/末帧曲线 |
| `catalog` | 从已有最终工程重建动作索引 |
| `assets` | 通用资产提取：导出、列出或按关键词查找 |
| `v4` / `v44` / `v45` | 传统 GLB/FBX 导出；v44 壳体毛发、v45 优化 Blend 等功能 |

第一次扫描自动建立索引；再次扫描按文件大小和修改时间增量复用，改变输入、平台或识别策略会自动隔离/失效。不要手动混用不同客户端版本的 ZIP 与旧缓存。项目有缓存但缺少某项中间产物时，先运行合适的阶段或选择 `all`，日志会指出失败阶段与退出代码。

## 参数与旧版 CLI

界面高级选项包括并发数、`clips` 正则、`fps`、`lod`、`variant`、`parts`、`anim_from`、`root_motion`、`sample`、`sniff`、`verify`、`skip_existing`、`fbx`、`no_anim`、`render`。通用资产可选择 `asset_mode=export/list/find`、`types`、`keyword`、`mesh_json`、`split`、`raw_fallback`、`unity_version`。传统 v44/v45 还接受 `blend`、`pack_textures`、`no_textures`、`all_char_textures`、`no_cache`、`fast_png`、`compress_blend`、`shell_fur`、`fbx_bake_fur`、`fur_layers`、`fur_viewport_layers`、`fur_length`、`fur_density`、`fur_taper`、`fur_cutoff`、`fur_gravity`、`fur_comb`、`fur_root_ao`、`fur_parts`、`fur_materials`、`fur_mask_channel`、`fur_f_channels`、`fur_f_preview`。v4 系列另有 `list_characters`、`list_variants`、`lod_hash`、`no_tos`、`no_guess`、`no_verify`、`root_motion_threshold`。默认值沿用原实现；显式选择优先。

`--tos-json`、`--names`、`--tex-dir`、任意本机文件及调试开关不开放给浏览器，需要时直接使用原 CLI。原命令行继续保留：

```powershell
python uab_to_model_v4.py .\CacheBundleFiles -c Parmon_10011 -o .\out --root-motion keep
python -B aniimo/legacy.py --help
```

通过 WebUI 的旧版任务会校验参数和路径、把缓存放在输出工作区，再调用原导出器。服务器运行环境变量：

| 变量 | 含义 |
|---|---|
| `ANIIMO_INPUT`, `ANIIMO_OUTPUT` | 输入目录与独立项目目录（绝对路径） |
| `ANIIMO_PLATFORM` | `auto` / `windows` / `android` |
| `ANIIMO_CHARACTERS`, `ANIIMO_JOBS`, `ANIIMO_SNIFF` | 逗号分隔编号或 `all`、并发、是否文件头识别 |
| `ANIIMO_OPTIONS`, `ANIIMO_PIPELINE`, `BLENDER_BIN` | 选项 JSON、流程及 Blender 可执行文件 |

也可以手动运行扫描、导出、平台阶段，然后由 Blender 调用；在受支持的 shell 中：

```text
python -B -u aniimo/pipeline/extract.py scan
python -B -u aniimo/pipeline/extract.py export
python -B -u aniimo/pipeline/extract.py platform
blender -b -t 4 --factory-startup --python-exit-code 1 -P aniimo/pipeline/assemble_v5_aligned.py -- 10011
blender -b -t 4 --factory-startup --python-exit-code 1 -P aniimo/pipeline/tracks120_aligned.py -- 10011 sample
python -B aniimo/pipeline/index120_aligned.py
```

手动运行时自行设置上述环境变量，`ANIIMO_OUTPUT` 为项目根，`ANIIMO_INPUT` 为游戏目录。Blender 默认保留根运动；`PARMON_ROOT=xz` 选择清除水平位移。重建按编号会替换该项目对应输出，手改工程请另存。

## 输出目录、恢复和安全

输出父目录下自动生成 `<output_dir>/aniimo-<platform>-<12位路径标识>/` 项目：

```text
cache/                     资源索引、角色表、材质引用、错误清单
Textures/                 提取贴图（有成功解码的引用）
PlatformFix/              PlatformData 归档与映射
*.zip                     UnityPy 分片资源
V5/NLA120_MirrorX/        最终 X 镜像 120 fps 独立 NLA 工程及报告
V5/.work/base/Blender/    隐藏的增量构建缓存，不单独发布或提供下载
.tmp/                     单任务临时目录，不提供下载
```

所有扫描索引、缓存和临时文件都在输出项目，输入目录只读。复制项目到另一台机器时，重新填入项目路径并安装依赖；缺少的工具会在任务前报错。任务状态在 `--state-dir`，取消终止子进程组，重启将未完成任务标记为中断，重试可继续。SSE 有事件序号；界面保留有限行数，完整日志可下载。结果下载排除缓存、基础工程、隐藏临时文件、符号链接和目录穿越。

默认只监听 `127.0.0.1`。写接口只接受 JSON 和当前页面注入的随机 `X-Token`，校验 Host/Origin，禁止跨站；运行固定白名单阶段和参数数组，不接受任意命令。分享日志前仍请人工检查本机路径和用户名。遇到错误先看“实时日志”定位阶段，再核对环境、读写权限、资源平台和缓存是否完整。上传 issue 时提供脱敏日志与游戏版本，不要上传游戏包。

## 验证与限制

已完成的验收记录：

- 单元测试覆盖路径嵌套、参数类型/范围、目录浏览限制、跨站拒绝、本地令牌、排队、事件游标和中断恢复。
- Windows 上用真实 UnityPy 处理 **47 个实际样本包**：首次扫描与增量复用经管线测试，WebUI 的扫描→导出→平台材质任务完成；选择角色 `10011` 得到 10 网格、158 材质、1 Avatar、129 段动作、4 张纹理的缓存（这是从 47 个样本包提取的子集，不是客户端全库）。
- 从这个新提取缓存构建 `10011`，经 WebUI 回读验证 **123 条** 120 fps NLA，均从第 1 帧开始，镜像蒙皮最大误差约 4.17e-7；结果中 `.blend` 为 43,268,849 字节，下载大小与文件一致。取消传统资源搜索后确认子进程退出。
- 用真实浏览器验收 1440 px 桌面、390 px 手机、右侧日志、移动端抽屉、目录预检、节点折叠、结果列表和接口加载。CI 配置覆盖 Windows/Linux/macOS 的 Python 3.11/3.13；实际 CI 状态以推送后的 Actions 页面为准。

**未验证：**真实 Android 客户端完整资源、全部 ASTC/ETC2 贴图、Android 真机上的 Termux 完整依赖安装、macOS 实际 Blender 启动、所有 v4.4/v4.5 参数组合。没有可运行的 Blender 时不会伪造 Blender 输出。定位为可扩展的本地工具，不保证所有游戏版本、设备或资源部件完全相同。更详细的原始 CLI 说明在 [docs/ORIGINAL_CLI.md](docs/ORIGINAL_CLI.md)，入口是 [webui.py](webui.py)、[aniimo/server.py](aniimo/server.py)、[aniimo/jobs.py](aniimo/jobs.py) 和 [aniimo/pipeline](aniimo/pipeline)。

---

## English guide

**Aniimo Asset Workbench** is a local browser UI for inspecting and extracting authorised Aniimo Unity bundles, exporting GLB/FBX, and building corrected Blender projects. It ships no game assets, caches or keys, does not bypass directory permissions, and provides no public-network listener.

1. **Start:** Install Python 3.11+ and `pip install -r requirements.txt`. Blender 4.5 LTS is only needed for Blender outputs. Run `python webui.py` (or `start.cmd` / `./start.sh`) and open **http://127.0.0.1:8765/**. `--port 0` picks a free port. No Node.js, Docker or CDN is required.
2. **Use:** Enter independent game input and output directories, check them, select Windows/Android/auto asset platform and a workflow, optionally choose characters, submit, and inspect the **right-hand live stage log**. On phones the workflow becomes a single-column step layout with a task/log drawer and adjustable desktop sidebar. Scan → export → platform → full build include real UnityPy and Blender stages, not a mock progress bar.
3. **Android:** Choose a readable explicit `/data/data/<package>/...` folder (or a legally exported copy) and select Android or auto. Ordinary Termux cannot access another app’s private data; `termux-setup-storage` only grants shared storage. ASTC/ETC2 textures may be unsupported by decoders. The UI can run in Termux at localhost; Blender is usually unavailable there, so pass extracted caches to a Blender-capable desktop for final builds. Full real Android-client compatibility is **not claimed as verified**.
4. **Outputs:** The chosen parent gets an isolated `aniimo-<platform>-<hash>/` workspace with caches, textures, legacy exports, and final mirrored 120 fps NLA projects under `V5/NLA120_MirrorX/`. Tasks persist under `--state-dir`, support cancellation and retry after restart, replayable SSE logs, and restricted download links. The original v4/v4.4/v4.5 CLI stays available and can also be launched as compatibility workflows.
5. **Verification:** Python tests, CI for Windows/Linux/macOS, live API checks with 47 real sample bundles, and a browser-verified three-stage build of 10011 (123 mirrored NLA clips, 120 fps) are documented above. macOS Blender launch, real Android resources, Termux installation, and every legacy option remain explicitly unverified.

Original CLI reference: [docs/ORIGINAL_CLI.md](docs/ORIGINAL_CLI.md). Licensed under the repository’s [MIT License](LICENSE).
