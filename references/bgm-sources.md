# Copyright-Free Running BGM Sources & Mixing Guide

## Option A: Public Domain (CC0) Music — Free for Commercial Use, No Attribution Required

Public-domain CC0 catalogs allow uploading to Bilibili, Douyin, WeChat Channels, and YouTube without copyright strikes or revenue claims.

- **FreePD CC0 Archive** (`https://en.freepd.cn`):
  - **Electronic** (`/music/electronic`): steady driving beats for GPS trajectory intros and night/rain runs (e.g., *Chronos*, *Arpent*, *Backbeat*, *3 am West End*).
  - **Upbeat** (`/music/upbeat`): energetic vlog-friendly tracks (e.g., *Motions*, *City Sunshine*, *Inspiration*, *Inventing Flight*, *Limit 70*).

Example direct download (using track hex IDs from the archive):

```bash
mkdir -p ./bgm
curl -fsSL -o ./bgm/Chronos.mp3 "https://en.freepd.cn/api/music/456c656374726f6e69632f4368726f6e6f732e6d7033"
curl -fsSL -o ./bgm/Motions.mp3 "https://en.freepd.cn/api/music/5570626561742f4d6f74696f6e732e6d7033"
curl -fsSL -o ./bgm/City_Sunshine.mp3 "https://en.freepd.cn/api/music/5570626561742f436974792053756e7368696e652e6d7033"
```

## Option B: Custom Instrumental BGM via `gemini-api music` (`lyria-3.5`)

Generate custom loopable instrumentals locally:

```bash
gemini-api music "Upbeat ambient synthwave electronic beat for a city running vlog, 125 BPM, clean percussion, no vocals" \
  --out ./bgm/custom_run.mp3
```

## Recommended Mixing Balance

- **Spoken intro (`t < intro_end`)**: `0.10` (~`-20 dB`) so voice narration stays effortless to hear.
- **POV running body (`t >= intro_end`)**: `0.16`–`0.20` (~`-15 dB`) so music supports footsteps and city ambience without drowning them out.
- **Multi-track loop**: Loudness-normalize every track to `-16 LUFS` before crossfading (`acrossfade=d=3:c1=tri:c2=tri`) so volume never jumps abruptly between songs.
- **FFmpeg `amix` rule**: Always include `normalize=0` and trail with `alimiter=limit=0.95`.
