---
name: sports-vlog-editor
description: >-
  End-to-end sports (running, cycling, hiking) vlog editing workflow from raw Garmin / COROS / Stryd FIT telemetry and action-camera MP4 clips.
  Use when the user asks to edit a sports/running/cycling vlog, organize raw media into project folders, align clips with a .fit file,
  render 25fps HUD telemetry overlays (distance, pace, HR, power, wind, elevation, slope, temp, humidity, GPS route),
  add an animated firefly GPS intro, reduce sniffle/breathing noise while preserving footsteps (de-sniff),
  cut street-crossing head-turns, generate SRT subtitles with Gemini API, export clean/hard-sub versions,
  mix looped CC0 BGM, or create 16:9 + 4:3 vlog cover images.
  适用于从 Garmin / 高驰 COROS / Stryd FIT 文件与运动相机视频自动制作跑步/骑行等运动 Vlog 全流程（标准化目录整理、25fps 数据浮层、开场萤火虫轨迹、降吸鼻音、自动粗剪、Gemini 字幕及无字幕/硬字幕导出、CC0 BGM 混音与 16:9 + 4:3 双比例封面生成）。
---

# Sports Vlog Editor (`sports-vlog-editor`)

Turn raw action-camera MP4 clips + a `.fit` activity file into an organized, platform-ready sports vlog folder with smooth 25fps telemetry HUDs, clean audio, external/soft/burned-in subtitles, copyright-free BGM, and 16:9 + 4:3 cover images.

## Prerequisites

- `ffmpeg` and `ffprobe` on `PATH`
- `uv` (runs Python scripts cleanly via `uv run --with pillow --with fitparse` without polluting system Python)
- Optional (for Stage 5 subtitles / custom AI BGM): `gemini-api` CLI configured with an API key (see [references/subtitles-gemini.md](./references/subtitles-gemini.md))

---

## Standardized Project Directory Layout

Keep raw inputs and intermediate assets tucked inside `01_raw/` and `02_assets/`, while placing **final video deliverables, `.srt`, and both cover images directly at the project root** for instant drag-and-drop upload:

```text
<ActivityProject>/
├── 01_raw/                              # Original camera MP4 clips & raw .fit file (never modified)
├── 02_assets/                           # BGM loops, standalone HUD overlays, logs, manifests
├── 封面_<Title>_16x9.jpg                # 16:9 (1920x1080) cover image at root
├── 封面_<Title>_4x3.jpg                 # 4:3 (1440x1080) cover image at root
├── <Title>_无字幕版.mp4                 # Clean no-subtitle master at root
├── <Title>_硬字幕压制版.mp4             # Burned-in hard-subbed MP4 at root
└── <Title>.srt                          # Standalone external subtitle at root
```

---

## Workflow Overview

### Stage 1 — Organize Inputs, Inspect & Align FIT + Clips

Create `01_raw/` and `02_assets/`, place camera MP4s and `.fit` into `01_raw/`, then run [inspect_session.py](./scripts/inspect_session.py):

```bash
uv run --with pillow --with fitparse python3 scripts/inspect_session.py \
  --fit ./01_raw/activity.fit \
  --clips-dir ./01_raw \
  --tz-offset 8 \
  --auto-truncate \
  --out ./02_assets/session_manifest.json
```

Review `02_assets/session_manifest.json` with the user:
- Confirm clip order (optionally move an out-camera closing talk clip to `intro` as a hook).
- Confirm whether trailing FIT data after the last clip ends should be truncated (`truncate_end_utc`).

---

### Stage 2 — Preview & Verify HUD / Firefly Intro

Always test **1–2 single PNG frames** with [render_hud.py](./scripts/render_hud.py) before rendering full clips:

```bash
# Preview opening firefly GPS trajectory + flat 25fps km counter
uv run --with pillow --with fitparse python3 scripts/render_hud.py \
  --fit ./01_raw/activity.fit --mode firefly --duration 28.0 \
  --test-sec 16.0 --bg-png ./02_assets/intro_sample.png --test-png ./02_assets/preview_firefly.png

# Preview watermark-safe 25fps dual-strip HUD
uv run --with pillow --with fitparse python3 scripts/render_hud.py \
  --fit ./01_raw/activity.fit --mode hud --start-utc 2026-01-01T04:00:00Z --duration 60 \
  --test-sec 15.0 --bg-png ./02_assets/body_sample.png --test-png ./02_assets/preview_hud.png
```

HUD rules:
- **25fps sub-second interpolation**: Distance ticks fluidly at `.01 km`, while Pace / Power / HR / Wind / Altitude ease-out smoothly within 0.45s.
- **Watermark safety**: Left (`0..420`) and Right (`1560..1920`) strips start at `y=190`, leaving top-right watermarks and bottom subtitles clear.
- **Transparent firefly intro**: Pure alpha compositing at screen `(1240, 220)` with a clean flat centered `XX.XX km` readout (no translucent box).

---

### Stage 3 — Render & Assemble Rough Cut (with Optional De-Sniff)

Run [build_vlog.py](./scripts/build_vlog.py) to render the spoken intro (with firefly GPS, **never de-sniffed**), optional 2.5s fade transition card (`--title-card "正片开始"`), and running POV body clips (with 25fps HUD + optional 3-band sidechain `--desniff`):

```bash
uv run --with pillow --with fitparse python3 scripts/build_vlog.py \
  --manifest ./02_assets/session_manifest.json \
  --intro-clip ./01_raw/intro.mp4 \
  --intro-duration 28.0 \
  --title-card "正片开始" \
  --desniff \
  --workers 2 \
  --out ./02_assets/rough_cut_hud.mp4
```

Read [references/audio-desniff.md](./references/audio-desniff.md) for tuning guidance.

---

### Stage 4 — Auto-Detect & Trim Street-Crossing / Head-Turn Clips (Optional)

Run [detect_crossings.py](./scripts/detect_crossings.py) to combine low-speed FIT windows with 4fps pan-motion scoring, review the contact sheet, and cut losslessly:

```bash
uv run --with pillow --with fitparse python3 scripts/detect_crossings.py \
  --fit ./01_raw/activity.fit --video ./02_assets/rough_cut_hud.mp4 \
  --manifest ./02_assets/session_manifest.json --body-offset 30.5 \
  --out-json ./02_assets/crossings.json --contact-sheet ./02_assets/crossings_preview.png

uv run --with pillow --with fitparse python3 scripts/detect_crossings.py \
  --video ./02_assets/rough_cut_hud.mp4 --cuts-json ./02_assets/crossings.json \
  --apply-cuts ./vlog_无字幕版.mp4
```

---

### Stage 5 — Mix Copyright-Free (CC0) BGM Loop into Clean Master

See [references/bgm-sources.md](./references/bgm-sources.md), then use [make_bgm_loop.py](./scripts/make_bgm_loop.py) (keep `-c:v copy` lossless and `normalize=0` on `amix`):

```bash
python3 scripts/make_bgm_loop.py build-loop \
  --tracks ./02_assets/bgm/01.mp3 ./02_assets/bgm/02.mp3 \
  --crossfade 3.0 --out ./02_assets/bgm/bgm_loop.mp3

python3 scripts/make_bgm_loop.py mix \
  --video ./02_assets/rough_cut_trimmed.mp4 --bgm ./02_assets/bgm/bgm_loop.mp3 \
  --intro-end 28.0 --intro-vol 0.10 --body-vol 0.18 \
  --out ./vlog_无字幕版.mp4
```

---

### Stage 6 — Generate `.srt` Subtitles & Export Clean / Hard-Sub Deliverables

Follow [references/subtitles-gemini.md](./references/subtitles-gemini.md) to generate & clean `./vlog.srt`, then keep these crisp deliverables at the project root:

1. **Clean no-subtitle master** (`./<Title>_无字幕版.mp4`) — for re-editing or uploading with platform auto-captions.
2. **Standalone external subtitle** (`./<Title>.srt`) — for uploading separately to Bilibili / YouTube / Jianying.
3. **Burned-in hard-subtitle MP4** (`./<Title>_硬字幕压制版.mp4`) via [burn_subtitles.py](./scripts/burn_subtitles.py) (works even when FFmpeg lacks `libass` / `drawtext`, always preview 1 cue frame first). *(Soft-sub `mov_text` muxing is documented as an optional extra in `references/subtitles-gemini.md`.)*

```bash
# Preview 1 burned-in subtitle frame first
uv run --with pillow --with fitparse python3 scripts/burn_subtitles.py \
  --video ./vlog_无字幕版.mp4 --srt ./vlog.srt \
  --test-sec 5.0 --test-png ./02_assets/preview_sub.png

# Render hard-subbed version (audio copied losslessly)
uv run --with pillow --with fitparse python3 scripts/burn_subtitles.py \
  --video ./vlog_无字幕版.mp4 --srt ./vlog.srt \
  --out ./vlog_硬字幕压制版.mp4
```

---

### Stage 7 — Generate Both 16:9 & 4:3 Clean Cover Images

Extract a clean scenery/landmark frame (avoid awkward portrait expressions unless requested), visually inspect it, and render **both 16:9 (`1920×1080`) and 4:3 (`1440×1080`)** covers directly at the project root using [make_cover.py](./scripts/make_cover.py):

```bash
uv run --with pillow --with fitparse python3 scripts/make_cover.py \
  --fit ./01_raw/activity.fit \
  --bg ./02_assets/scenery.png \
  --title "你的运动Vlog标题" \
  --aspect both \
  --out ./封面_活动标题.jpg
```

---

## Verification Checklist Before Delivery

- [ ] Raw files and intermediates are cleanly tucked into `01_raw/` and `02_assets/`, with covers and final deliverables at the project root.
- [ ] Root contains both `_16x9.jpg` (`1920×1080`) and `_4x3.jpg` (`1440×1080`), both visually verified.
- [ ] Root contains `<Title>_无字幕版.mp4`, `<Title>_硬字幕压制版.mp4`, and `<Title>.srt`, all verified with `ffprobe` and 1 burned-in subtitle frame check.
- [ ] `ffmpeg -af volumedetect` confirms `max_volume < 0 dB` (zero clipping).
