#!/usr/bin/env python3
"""
Build a loudness-normalized crossfaded BGM loop master (`build-loop`)
and losslessly mix looped BGM into the final MP4 (`mix`, keeping video & subtitles `-c copy`).
"""

import argparse
import os
import subprocess


def probe_duration(path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path,
    ]).decode("utf-8").strip()
    return float(out)


def cmd_build_loop(args):
    if not args.tracks:
        raise RuntimeError("At least one input track is required.")

    out_abs = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)

    inputs = []
    fc_parts = []
    n = len(args.tracks)
    for i, t in enumerate(args.tracks):
        inputs += ["-i", t]
        fc_parts.append(f"[{i}:a]loudnorm=I={args.lufs}:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo[a{i}]")

    if n == 1:
        fc_parts.append("[a0]afade=t=in:st=0:d=1.0[aout]")
    else:
        prev = "a0"
        for i in range(1, n):
            nxt = "aout" if i == n - 1 else f"c{i}"
            tail = ",afade=t=in:st=0:d=1.0" if i == n - 1 else ""
            fc_parts.append(f"[{prev}][a{i}]acrossfade=d={args.crossfade}:c1=tri:c2=tri{tail}[{nxt}]")
            prev = nxt

    raw_tmp = out_abs + ".raw_loop.mp3"
    subprocess.check_call([
        "ffmpeg", "-y", "-loglevel", "warning", *inputs,
        "-filter_complex", ";".join(fc_parts),
        "-map", "[aout]", "-c:a", "libmp3lame", "-b:a", "192k", raw_tmp,
    ])

    dur = probe_duration(raw_tmp)
    fade_st = max(0.0, dur - args.tail_fade)
    if args.tail_fade > 0 and dur > args.tail_fade:
        subprocess.check_call([
            "ffmpeg", "-y", "-loglevel", "warning", "-i", raw_tmp,
            "-af", f"afade=t=out:st={fade_st:.3f}:d={args.tail_fade}",
            "-c:a", "libmp3lame", "-b:a", "192k", out_abs,
        ])
        os.remove(raw_tmp)
    else:
        os.replace(raw_tmp, out_abs)

    final_dur = probe_duration(out_abs)
    print(f"Built BGM loop ({n} tracks, {final_dur:.2f}s) -> {out_abs}")


def cmd_mix(args):
    vid_dur = probe_duration(args.video)
    fade_st = max(0.0, vid_dur - args.fade_out)
    ramp_end = args.intro_end + 2.5

    if args.intro_end > 0:
        vol_expr = (
            f"if(lt(t,{args.intro_end:.3f}),{args.intro_vol:.4f},"
            f"if(lt(t,{ramp_end:.3f}),{args.intro_vol:.4f}+(t-{args.intro_end:.3f})/2.5*({args.body_vol - args.intro_vol:.4f}),"
            f"{args.body_vol:.4f}))"
        )
    else:
        vol_expr = f"{args.body_vol:.4f}"

    fc = (
        f"[1:a]volume='{vol_expr}':eval=frame,"
        f"afade=t=in:st=0:d=1.5,afade=t=out:st={fade_st:.3f}:d={args.fade_out:.3f}[bgm];"
        "[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[aout]"
    )

    out_abs = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)

    cmd = [
        "ffmpeg", "-y", "-loglevel", "warning",
        "-i", args.video, "-stream_loop", "-1", "-i", args.bgm,
    ]
    maps = ["-map", "0:v", "-map", "[aout]"]
    sub_codec = []
    if args.srt:
        cmd += ["-i", args.srt]
        maps += ["-map", "2:0"]
        sub_codec = ["-c:s", "mov_text", "-metadata:s:s:0", f"language={args.srt_lang}"]

    cmd += [
        "-filter_complex", fc, *maps,
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        *sub_codec, "-movflags", "+faststart", out_abs,
    ]
    subprocess.check_call(cmd)
    print(f"Mixed looped BGM losslessly -> {out_abs}")


def main():
    parser = argparse.ArgumentParser(description="Build crossfaded BGM loops and mix losslessly into running vlogs")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_loop = sub.add_parser("build-loop", help="Normalize & crossfade multiple BGM tracks into one loop file")
    p_loop.add_argument("--tracks", nargs="+", required=True, help="Ordered list of BGM audio files")
    p_loop.add_argument("--out", required=True, help="Output MP3 path")
    p_loop.add_argument("--crossfade", type=float, default=3.0, help="Crossfade seconds between tracks (default: 3.0)")
    p_loop.add_argument("--lufs", type=float, default=-16.0, help="Target integrated loudness LUFS (default: -16)")
    p_loop.add_argument("--tail-fade", type=float, default=1.5, help="Fade-out seconds at loop end (default: 1.5)")

    p_mix = sub.add_parser("mix", help="Mix looped BGM into video while keeping video & subtitles lossless")
    p_mix.add_argument("--video", required=True, help="Input compiled vlog MP4")
    p_mix.add_argument("--bgm", required=True, help="Input BGM track or loop MP3")
    p_mix.add_argument("--out", required=True, help="Output MP4 path")
    p_mix.add_argument("--intro-end", type=float, default=28.0, help="Seconds where spoken intro ends (0 disables ducking)")
    p_mix.add_argument("--intro-vol", type=float, default=0.10, help="BGM linear gain during intro (default: 0.10)")
    p_mix.add_argument("--body-vol", type=float, default=0.18, help="BGM linear gain during running body (default: 0.18)")
    p_mix.add_argument("--fade-out", type=float, default=3.5, help="Outro fade duration in seconds (default: 3.5)")
    p_mix.add_argument("--srt", help="Optional .srt file to re-mux losslessly as mov_text")
    p_mix.add_argument("--srt-lang", default="zho", help="ISO 639-2 subtitle language code (default: zho)")

    args = parser.parse_args()
    if args.cmd == "build-loop":
        cmd_build_loop(args)
    else:
        cmd_mix(args)


if __name__ == "__main__":
    main()
