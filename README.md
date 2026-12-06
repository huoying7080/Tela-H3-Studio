# Tela Studio v0.3.4

[![Language: English | 简体中文](https://img.shields.io/badge/Language-English%20%7C%20%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-blue)](#language-support--多语言支持)
[![Release: v0.3.4](https://img.shields.io/badge/Release-v0.3.4-2563EB)](https://github.com/panxxpan/Tela-H3-Studio/releases)

**English** | [简体中文](./README.zh-CN.md)

Tela Studio is an unofficial local web workbench for [sfumato-ai/tela](https://github.com/sfumato-ai/tela). `tela` is a native C++/CUDA CLI engine for running MiniMax-H3 models (Ref2VA, FL2VA, and H3-Image) locally. Tela Studio wraps it in a clean desktop UI with dedicated **Beginner Mode** and **Pro Mode** workspaces, full **English / Simplified Chinese** switching, and **Multi-GPU** selection.

![Tela Studio v0.3.4 Main Interface](./docs/screenshots/tela-studio-main.png)

> This repository contains only the interface layer (`studio/`, `启动Tela创作中台.bat`, localization assets, and tools). The `tela` engine, CUDA runtime libraries, and model weights are not bundled. This project is independent and not affiliated with Sfumato AI.

---

## Language Support / 多语言支持

**English and Simplified Chinese** are available in **Beginner** and **Pro** workspaces, including **Character Swap, Video Generation, High-Resolution Images, and Video Upscale**.

- Click **中文** or **English** in the top bar to switch instantly without restarting.
- Your preference is stored in the browser (`tela.ui.language`) and restored automatically on future visits.
- Switching languages affects presentation only — model identifiers, user prompts, CLI flags, and generation payloads stay 100% identical.
- See the [localization guide](./docs/I18N.md) for the i18n architecture, `tools/audit_i18n.py` maintenance workflow, and adding new languages.

## New in this fork: ReCaVSR video upscaling

The fork's `main` branch adds **Upscale** alongside Image while retaining the upstream v0.3.4 bilingual UI and multi-GPU controls. Use **Code → Download ZIP** on this fork (or clone it); the upstream v0.3.4 release ZIP does not include this feature.

1. Open **Upscale**, then upload a clip or select a saved video or character swap. You can also click **Send to Video Upscale** next to **Download Video** on the video stage to preselect the current result.
2. Choose **1080P**, **2K (QHD)**, or **4K (UHD)**. Studio displays the actual output size before submission: the source is fitted inside 1920×1080, 2560×1440, or 3840×2160, with the bounds transposed for portrait.
3. Click **Start Upscale**. Settings stay on the left and the video stage and Recent Works are on the right; narrow screens stack these panels. The new MP4 can be played or downloaded without overwriting the source.

**Setup:** Use an existing ComfyUI instance with ReCaVSR and its INT8 model, FFmpeg/FFprobe on Studio's PATH, a shared dedicated input directory, and the `RECAVSR_BASE_URL` and `RECAVSR_INPUT_DIR` settings. ReCaVSR runs on ComfyUI's GPU, not the Tela GPU selected in Studio. Uploads default to 1 GiB per clip, and remote jobs cannot be cancelled from Studio. See the [ReCaVSR setup guide](./docs/recavsr-upscale.md) for configuration, limits, and tests.

## What's New in Upstream v0.3.4

- **Bilingual UI (Chinese / English)** ([PR #2](https://github.com/panxxpan/Tela-H3-Studio/pull/2)): Instant top-bar language switching, localized native folder dialogs, bilingual startup console, automated JS/Python i18n tests, and `tools/audit_i18n.py`.
- **Multi-GPU Selection (`--device`)** ([Issue #1](https://github.com/panxxpan/Tela-H3-Studio/issues/1)): Detects all CUDA-visible NVIDIA GPUs (respecting and displaying `CUDA_VISIBLE_DEVICES`), lets you pick the active GPU in **Models** or **Settings**, persists `gpu_device` in `studio_config.json`, forwards `--device N` to `tela doctor`, `render`, and `quantize`, and recalculates recommended precision (`NVFP4` / `INT4` / `INT8`), L0 hardware gates, and VRAM safety lines for the chosen GPU.
- **Reproducible Release Packager**: Added `tools/build_release.py` to build clean versioned release archives with all localization files included.

## Requirements

- **OS & GPU**: Windows 10 or 11 with an NVIDIA GPU (6 GB VRAM minimum). Prebuilt `tela` binaries target `sm_86`, `sm_89`, and `sm_120` (RTX 30, 40, and 50 series). Multi-GPU systems (e.g., RTX 40 + RTX 50) are supported via the built-in `--device` selector.
- **Driver**: NVIDIA driver supporting CUDA 12.8+ (`572+` recommended on Windows).
- **Disk Space**: 50 GB+ free space for models (existing ComfyUI models can be reused via zero-space H3-only hardlinks in **Models**).
- **System Memory**: On machines with 32 GB RAM or less, set a 45–65 GB Windows page file on SSD. Tela Studio reads real available commit memory and VRAM for live OOM protection.
- **Python**: Python 3.9+ (portable Python 3.12 is downloaded automatically on first launch if missing).
- **Tela Engine**: Download `tela-windows-x86_64.zip` from [tela Releases](https://github.com/sfumato-ai/tela/releases) and extract it. Use **tela v0.4.10+** for this fork's INT8 ConvRot-only VAE setup. With older Tela builds that require a separate FP16 video encoder, install it explicitly.

## Installation

1. To get video upscaling, download the [fork's `main` source ZIP](https://github.com/huoying7080/Tela-H3-Studio/archive/refs/heads/main.zip) and extract it. The [upstream Releases](https://github.com/panxxpan/Tela-H3-Studio/releases) are available if you want the original build without this fork's changes.
2. Copy `studio/` and `启动Tela创作中台.bat` into your extracted `tela` folder alongside `bin`:

   ```text
   D:\Tela\
   ├── bin\tela.exe           from the official tela release
   ├── assets\                from the official tela release
   ├── presets\               from the official tela release
   ├── studio\                from this repository
   └── 启动Tela创作中台.bat    from this repository
   ```

3. Double-click `启动Tela创作中台.bat`. Keep the background console window open while using the workbench.
4. Click **Models** (模型管家) in the top bar:
   - **Multi-GPU users**: Pick your preferred GPU from **Active GPU Device (`--device`)** first so precision recommendations (e.g., `NVFP4` on RTX 50 series vs. `INT4` on RTX 30/40 series) match that card.
   - **Existing ComfyUI users**: Point to your ComfyUI models folder and click **Link / Scan** to reuse MiniMax-H3 weights with zero extra disk usage.
   - **Fresh setup**: Pick a model directory, select the features you want, and click **Download Bundle** to automatically set up CUDA 12 runtime libraries, FFmpeg, and model weights.

## Key Features

- **Dual Workspaces & L0–L6 Pipeline Guard**: Seamless sync between **Beginner Mode** and **Pro Mode** (`01 Pipeline & Models → 02 Media & Audio → 03 Canvas & Windowing → 04 Sampling & Checks`), uniform 6-card pipeline presets (LightX2V 8-step, Pika Flex 6-step, CZX 15-step, Native 25-step + TeaCache, pi-H3 4-step DWD, Auto Reset), live conflict diagnostics with one-click fixes, and a mandatory Pre-Flight Check before every render.
- **Multi-GPU Selection & `CUDA_VISIBLE_DEVICES` Support**: Switch GPUs on the fly from **Models** or **Settings**. Automatically passes `--device N` to `tela doctor`, `render`, and `quantize`, and aligns hardware checks, precision recommendations, and VRAM budgets to the selected GPU.
- **Single-Pass Default & Adaptive 6 GB–32 GB+ Block Streaming**: Video generation renders in one continuous pass by default (only splitting into windows when explicit `||` beats are written, avoiding unwanted scene repetition). Adaptive `--vram-budget` 50-layer block streaming protects 6 GB–32 GB+ GPUs (with `--preload-codecs off` on ≤12 GB cards), plus manual **Conservative / Recommended / Aggressive / Custom GB** VRAM safety lines in **Settings**.
- **Character Swap**: Frame-locked side-by-side and draggable curtain comparison, aspect-preserving center crop, 5-second preview or unlimited full-length swap, and anti-bleed controls.
- **Video Generation**: Standard T2V/I2V, Multi-Reference (`≤9 images + 1 video + 1 audio`), and First/Last Frame (FL2VA). Official `0.4 / 0.5 / 0.7 / 0.98 / 1.5 / 2.0 MP` resolution ladder, fractional durations (e.g. `2.5s`) snapping to `17k+5` frames, prompt-driven `||` Context Window beat sizing, and `v0.4.7` `--crf` / `--pix-fmt` / `--cuda-graph` / `vae-video-enc` controls.
- **Sampling Recipes, ComfyUI Importer & Official H3 AI Prompting**: Interactive SVG `--knots` Sigmas editor, ComfyUI JSON parameter extractor (ignoring bypassed `strength=0` nodes), and optional OpenAI-compatible AI prompt assistant following official MiniMax-H3 formatting (`[Shot 1]`, verbatim `<d>` dialogue, `N/A` default music).
- **16 MP Still Images**: Uses native **H3-Image** by default (6-step PDD with `--audio none` and Ostris 2D Image VAE), gracefully falling back to single-frame video checkpoints only if H3-Image is absent; supports `4 MP / 8 MP / 16 MP` grids and one-click handoff to Swap or Video.

Generated outputs are saved under `outputs/` alongside `.meta.json` parameter snapshots for one-click gallery playback and parameter reuse.

## Acknowledgments

Thank you to the community members and upstream authors who helped shape Tela Studio:

- **[@aigc-unclejoel](https://github.com/aigc-unclejoel)** — Contributed the full Simplified Chinese / English bilingual UI, automated localization tests, and `tools/audit_i18n.py` ([PR #2](https://github.com/panxxpan/Tela-H3-Studio/pull/2)).
- **[@jammyjaccy](https://github.com/jammyjaccy)** — Proposed and detailed the multi-GPU device selection (`--device`) and `CUDA_VISIBLE_DEVICES` workflow ([Issue #1](https://github.com/panxxpan/Tela-H3-Studio/issues/1)).
- **[sfumato-ai/tela](https://github.com/sfumato-ai/tela)** — Built the upstream native C++/CUDA inference engine powering MiniMax-H3.

## License

[Source-Available Community License v1.0](./LICENSE). Free for personal, non-commercial use. Organizations at or above USD 1 million in annual revenue or cumulative funding require a commercial license. Redistributions must retain the license and document modifications.
