# Audio De-Sniffing Guide (保留脚步声、抑制吸鼻音/高频气流声)

Outdoor winter running POV footage often picks up sharp, distracting nasal sniffles or microphone wind hiss close to the chest/head-mounted camera, while still needing the rhythmic low-end thud of footsteps (`<= 250 Hz`) to keep immersion.

## 3-Band Split Sidechain Filtergraph

`build_vlog.py --desniff` applies the following FFmpeg filtergraph to running segments:

```text
[0:a]asplit=3[a_low][a_hi][a_det];
[a_low]lowpass=f=250[low];
[a_hi]highpass=f=250[hi];
[a_det]highpass=f=900[det];
[hi][det]sidechaincompress=threshold=0.004:ratio=20:attack=2:release=220:knee=2.8[hi_ducked];
[low][hi_ducked]amix=inputs=2:normalize=0[a]
```

### How It Works

1. **`[low]` (`<= 250 Hz`)**: Preserves the natural footstep thump untouched.
2. **`[det]` (`>= 900 Hz`)**: Extracts high-frequency transient energy where nasal sniffles and sharp breaths spike.
3. **`sidechaincompress`**: Whenever `[det]` crosses `threshold=0.004`, it rapidly (`attack=2ms`) ducks `[hi]` (`ratio=20`, `release=220ms`), suppressing the sniffle without pumping the footsteps.
4. **`amix ... normalize=0`**: Recombines the untouched low band and ducked high band **without** halving overall gain.

## Tuning Parameters

- **Sniffles still noticeable**: Lower `threshold` to `0.0025` or raise `highpass` on `[a_det]` slightly to `1100 Hz` if wind/traffic keeps triggering false ducks.
- **Audio sounds muffled/pumping**: Raise `threshold` to `0.008` or lower `ratio` to `10`.
- **60-second A/B test command**:

```bash
ffmpeg -y -ss 120 -t 60 -i input.mp4 \
  -af "asplit=3[a_low][a_hi][a_det];[a_low]lowpass=f=250[low];[a_hi]highpass=f=250[hi];[a_det]highpass=f=900[det];[hi][det]sidechaincompress=threshold=0.004:ratio=20:attack=2:release=220:knee=2.8[hi_ducked];[low][hi_ducked]amix=inputs=2:normalize=0" \
  test_desniff.wav
```

## Golden Rule: Never De-Sniff Spoken Clips

Spoken voice clarity depends on `900 Hz–6 kHz` consonants (`s`, `sh`, `t`, `ch`). Always pass spoken intro/outro clips untouched (or with only `afade` at boundaries) and apply `--desniff` strictly to running POV segments.
