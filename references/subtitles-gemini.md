# Subtitle Generation & Multi-Variant Export Guide (Gemini API)

Generating accurate Chinese/multilingual `.srt` subtitles for a 60+ minute sports vlog is fast and inexpensive when you extract an audio-only proxy first instead of uploading multi-gigabyte video.

## 1. Setup `gemini-api` CLI

```bash
curl -fsSL https://raw.githubusercontent.com/google-gemini/gemini-api-cli/main/scripts/install.sh | bash
gemini-api configure --api-key "<YOUR_GEMINI_API_KEY>"
gemini-api whoami
```

## 2. Extract Compact Audio Proxy

Downmix to 16 kHz mono MP3 (`48 kbps`, ~22 MB per 60 minutes):

```bash
ffmpeg -y -i ./vlog_无字幕版.mp4 -vn -ac 1 -ar 16000 -b:a 48k ./02_assets/audio_proxy.mp3
```

## 3. Transcribe to `.srt`

- **`gemini-4-hydrogen`** (Recommended for long videos > 30 min): Handles long context cleanly, strong Chinese punctuation/context understanding, low token cost.
- **`gemini-3.5-transcribe`**: Good for crisp speech clips under ~30 minutes; avoid older `gemini-2.5-*` models.

```bash
FILE_URI=$(gemini-api files upload ./02_assets/audio_proxy.mp3 --wait)
gemini-api transcribe -m gemini-4-hydrogen -i "$FILE_URI" --format srt --out ./vlog.srt
```

## 4. Clean & Clamp the `.srt`

1. Remove unwanted interjections or hallucinated text during long silent running stretches.
2. Re-number sequential indices (`1, 2, 3...`) cleanly if entries were deleted.
3. Ensure the final subtitle `end` timestamp is strictly `<=` the video duration (clamp it 0.3s before EOF if needed).

## 5. Export Deliverables at Project Root

### Variant A — Clean No-Subtitle Master (`_无字幕版.mp4`)

If starting from an already soft-subbed MP4, strip subtitle streams losslessly:

```bash
ffmpeg -y -i ./vlog_in.mp4 -map 0:v -map 0:a -c copy -sn -movflags +faststart \
  ./vlog_无字幕版.mp4
```

### Variant B — Burned-In Hard Subtitle MP4 (`_硬字幕压制版.mp4`)

Ideal for Douyin / WeChat Channels / Bilibili uploads so captions display everywhere identically. Uses `scripts/burn_subtitles.py` (works on any FFmpeg build even without `libass` or `drawtext`, keeping audio copied losslessly):

```bash
uv run --with pillow --with fitparse python3 scripts/burn_subtitles.py \
  --video ./vlog_无字幕版.mp4 --srt ./vlog.srt \
  --test-sec 5.0 --test-png ./02_assets/preview_sub.png

uv run --with pillow --with fitparse python3 scripts/burn_subtitles.py \
  --video ./vlog_无字幕版.mp4 --srt ./vlog.srt \
  --out ./vlog_硬字幕压制版.mp4
```

### Optional Extra — Lossless `mov_text` Soft Subtitle MP4

If a toggleable subtitle track is ever needed for QuickTime/IINA/YouTube without burning captions:

```bash
ffmpeg -y -i ./vlog_无字幕版.mp4 -i ./vlog.srt \
  -map 0:v -map 0:a -map 1:0 \
  -c:v copy -c:a copy -c:s mov_text \
  -metadata:s:s:0 language=zho \
  -movflags +faststart \
  ./vlog_内封软字幕版.mp4
```
