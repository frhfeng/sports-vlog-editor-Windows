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

Turn raw phone or action-camera MP4/MOV clips (landscape 16:9 or vertical 9:16) + a `.fit` activity file into an organized, platform-ready sports vlog folder with smooth multi-fps telemetry HUDs, clean audio, external/burned-in subtitles, copyright-free BGM, and matching cover images.

## Prerequisites

- `ffmpeg` and `ffprobe` on `PATH`
- `uv` (runs Python scripts cleanly via `uv run --with pillow --with fitparse` without polluting system Python)
- Optional (for Stage 6 subtitles / custom AI BGM): `gemini-api` CLI configured with an API key (see [references/subtitles-gemini.md](./references/subtitles-gemini.md))

---

## Required & Optional User Inputs (用户输入清单)

| Type | Input | Notes & Requirements |
| :--- | :--- | :--- |
| **Required** | **Video Clips (`.mp4` / `.mov`)** | Supports **smartphone vertical 9:16** (auto-handles `rotation=90` metadata) and **action-camera 16:9** at any native FPS (`25 / 30 / 60 fps`). Keep original timestamped filenames (e.g. `VID_20261213_163105.mp4`) or original `creation_time` metadata so clips align accurately to the FIT timeline. *(Avoid forwarding originals via chat apps that strip timestamps.)* |
| **Required** | **Activity Telemetry File (`.fit`)** | Exported from Garmin / COROS / Stryd. Automatically reads available fields: Distance, Pace, Heart Rate, **Cadence (`Spm`)**, Power, Wind %, Elevation, Slope, Temp, Humidity, and GPS loop. |
| **Optional** | **Vlog Title & Cover Frame** | If omitted, derive a clean cover title from the activity date/distance and select the clearest scenery/runner frame automatically. |
| **Optional** | **Spoken Intro Hook Clip** | Specify an out-camera clip to promote to the opening with a firefly GPS overlay; if omitted on vertical edits, generate a 3.5s dark-slate firefly route intro card (`--intro-firefly-card 3.5`). |
| **Optional** | **Audio / Subtitle / BGM Preferences** | Whether to enable de-sniff (`--desniff`), transcribe `.srt` + burn hard subtitles, and mix looped CC0 BGM. |

---

## Standardized Project Directory Layout

Keep raw inputs and intermediate assets tucked inside `01_raw/` and `02_assets/`, while placing **final video deliverables, `.srt`, and both cover images directly at the project root** for instant drag-and-drop upload:

```text
<ActivityProject>/
├── 01_raw/                              # Original camera MP4 clips & raw .fit file (never modified)
├── 02_assets/                           # BGM loops, standalone HUD overlays, logs, manifests
├── 封面_<Title>_16x9.jpg                # 16:9 cover image (landscape projects)
├── 封面_<Title>_4x3.jpg                 # 4:3 cover image (landscape projects)
├── 封面_<Title>_9x16.jpg                # 9:16 vertical cover image (portrait phone projects)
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
- Inspect auto-detected `orientation` (`landscape` vs `portrait`), native `fps` (`25 / 30 / 60`), and available sensors (`Power/Wind` vs `Cadence`).
- **Smart FIT truncation**: `--auto-truncate` only trims trailing FIT records when the post-clip segment looks like an inactive cool-down stroll (`avg_speed < 1.8 m/s` after `50%+` progress). Mid-run highlight clips automatically preserve the full route on the minimap and intro card.
- Confirm clip order (optionally move an out-camera closing talk clip to `intro` as a hook).

---

### Stage 2 — Preview & Verify HUD / Firefly Intro

Always test **1–2 single PNG frames** with [render_hud.py](./scripts/render_hud.py) before rendering full clips:

```bash
# Landscape 16:9 previews (25fps)
uv run --with pillow --with fitparse python3 scripts/render_hud.py \
  --fit ./01_raw/activity.fit --orientation landscape --mode firefly --duration 28.0 \
  --test-sec 16.0 --bg-png ./02_assets/intro_sample.png --test-png ./02_assets/preview_firefly.png

uv run --with pillow --with fitparse python3 scripts/render_hud.py \
  --fit ./01_raw/activity.fit --orientation landscape --mode hud --start-utc 2026-01-01T04:00:00Z --duration 60 \
  --test-sec 15.0 --bg-png ./02_assets/body_sample.png --test-png ./02_assets/preview_hud.png

# Portrait 9:16 phone previews (e.g. 30fps, top HUD avoiding center runner & bottom buttons)
uv run --with pillow --with fitparse python3 scripts/render_hud.py \
  --fit ./01_raw/activity.fit --orientation portrait --mode hud --fps 30 \
  --start-utc 2026-01-01T08:31:05Z --duration 60 --test-sec 15.0 \
  --bg-png ./02_assets/portrait_sample.png --test-png ./02_assets/preview_portrait_hud.png
```

HUD rules:
- **Sub-second multi-fps interpolation**: Runs natively at `25 / 30 / 60 fps` — Distance ticks fluidly at `.01 km`, while Pace / Heart Rate / Cadence / Power / Wind / Altitude ease-out smoothly within 0.45s.
- **HDR preservation with SDR fallback**: Automatically detects iPhone 10-bit HLG HDR (`arib-std-b67`); preserves 10-bit `hevc Main 10` (`hvc1` + `bt2020nc`) when supported (`--hdr-mode auto`), or gracefully converts to SDR BT.709 on systems without 10-bit HEVC (or pass `--hdr-mode sdr`). Also safely selects primary stereo audio (`0:a:0`) so secondary `apple_apac` spatial tracks never break FFmpeg.
- **Orientation-aware watermark safety**:
  - *Landscape (`1920×1080`)*: Left (`0..420`) and Right (`1560..1920`) strips start at `y=190`.
  - *Portrait (`1080×1920`)*: Compact top dual-column overlay (`1080×720` at `(0, 120)`) keeps the center runner/scenery and bottom platform UI completely clear.
- **Sensor graceful fallback**: Shows Power + Wind % when Stryd metrics exist, or **Cadence (`Spm`, `cadence × 2`)** cleanly when using Garmin/COROS watch-only FIT files.

---

### Stage 3 — Render & Assemble Rough Cut (with Optional De-Sniff)

Run [build_vlog.py](./scripts/build_vlog.py) (auto-reads `orientation` and `fps` from `session_manifest.json`, handles `rotation=90` portrait footage automatically):

```bash
# Landscape vlog with spoken intro + title card + de-sniff
uv run --with pillow --with fitparse python3 scripts/build_vlog.py \
  --manifest ./02_assets/session_manifest.json \
  --intro-clip ./01_raw/intro.mp4 --intro-duration 28.0 \
  --title-card "正片开始" --desniff --workers 2 \
  --out ./02_assets/rough_cut_hud.mp4

# Portrait phone vlog with 3.5s standalone firefly route intro card (clean original audio)
uv run --with pillow --with fitparse python3 scripts/build_vlog.py \
  --manifest ./02_assets/session_manifest.json \
  --intro-firefly-card 3.5 --workers 2 \
  --out ./02_assets/rough_cut_portrait.mp4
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

### Stage 7 — Generate Matching Cover Images (`16:9` / `4:3` / `9:16`)

Extract a clean scenery/runner frame (avoid awkward portrait expressions unless requested), visually inspect it, and render matching covers directly at the project root using [make_cover.py](./scripts/make_cover.py):

```bash
# Landscape project: generate both 16:9 (1920x1080) and 4:3 (1440x1080)
uv run --with pillow --with fitparse python3 scripts/make_cover.py \
  --fit ./01_raw/activity.fit --bg ./02_assets/scenery.png \
  --title "你的运动Vlog标题" --aspect both --out ./封面_活动标题.jpg

# Vertical phone project: generate 9:16 (1080x1920)
uv run --with pillow --with fitparse python3 scripts/make_cover.py \
  --fit ./01_raw/activity.fit --bg ./02_assets/portrait_scenery.png \
  --title "你的竖屏跑步Vlog标题" --aspect 9:16 --out ./封面_活动标题_9x16.jpg
```

---

## Verification Checklist Before Delivery

- [ ] Raw files and intermediates are cleanly tucked into `01_raw/` and `02_assets/`, with covers and final deliverables at the project root.
- [ ] Root contains matching cover image(s) (`_16x9.jpg` / `_4x3.jpg` or `_9x16.jpg`), visually verified.
- [ ] Root contains `<Title>_无字幕版.mp4`, `<Title>_硬字幕压制版.mp4`, and `<Title>.srt`, all verified with `ffprobe` (matching native fps & upright orientation) and 1 burned-in subtitle frame check.
- [ ] `ffmpeg -af volumedetect` confirms `max_volume < 0 dB` (zero clipping).
