#!/usr/bin/env python3
"""
Batch-render and assemble a sports vlog (16:9 landscape or 9:16 portrait) from session_manifest.json:
  1. Optional spoken intro clip with firefly GPS overlay OR standalone dark-slate firefly intro card
  2. Optional 2.5s fade transition title card
  3. POV running body clips with smooth multi-fps HUD overlay + optional 3-band sidechain de-sniff
  4. Preserves 10-bit HLG HDR (`arib-std-b67`) natively when supported, or automatically falls back to SDR BT.709
  5. Safely maps primary stereo audio (`0:a:0`) so iPhone MOV spatial tracks (`apple_apac`) never break FFmpeg
  6. Lossless concatenation into final rough cut MP4
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RENDER_HUD = os.path.join(SCRIPT_DIR, "render_hud.py")

DESNIFF_AUDIO_FILTER = (
    "[0:a:0]asplit=3[a_low][a_hi][a_det];"
    "[a_low]lowpass=f=250[low];"
    "[a_hi]highpass=f=250[hi];"
    "[a_det]highpass=f=900[det];"
    "[hi][det]sidechaincompress=threshold=0.004:ratio=20:attack=2:release=220:knee=2.8[hi_ducked];"
    "[low][hi_ducked]amix=inputs=2:normalize=0[a]"
)


def detect_encoder(choice):
    if choice != "auto":
        return choice
    if sys.platform == "darwin":
        out = subprocess.check_output(["ffmpeg", "-hide_banner", "-encoders"], stderr=subprocess.DEVNULL).decode("utf-8", errors="ignore")
        if "h264_videotoolbox" in out:
            return "h264_videotoolbox"
    return "libx264"


def detect_hevc_10bit_encoder():
    """Return (encoder_name, pix_fmt) if a 10-bit HEVC encoder is available, else (None, None)."""
    if sys.platform == "darwin":
        try:
            out = subprocess.check_output(["ffmpeg", "-hide_banner", "-h", "encoder=hevc_videotoolbox"], stderr=subprocess.DEVNULL).decode("utf-8", errors="ignore")
            if "p010le" in out:
                return "hevc_videotoolbox", "p010le"
        except Exception:
            pass
    try:
        out = subprocess.check_output(["ffmpeg", "-hide_banner", "-h", "encoder=libx265"], stderr=subprocess.DEVNULL).decode("utf-8", errors="ignore")
        if "yuv420p10le" in out:
            return "libx265", "yuv420p10le"
    except Exception:
        pass
    return None, None


def resolve_color_pipeline(manifest_hdr, hdr_mode, sdr_encoder, bitrate):
    """
    Decide whether to preserve 10-bit HLG HDR or convert to SDR BT.709.
    Returns dict with mode ('hlg' | 'sdr'), overlay_fmt, enc_args, color_args, card_vf, prep_hdr_vf(clip_hdr).
    """
    want_hlg = (manifest_hdr == "hlg" and hdr_mode != "sdr")
    if want_hlg:
        hevc_enc, pix10 = detect_hevc_10bit_encoder()
        if hevc_enc is not None:
            if hevc_enc == "hevc_videotoolbox":
                e_args = ["-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-tag:v", "hvc1", "-pix_fmt", pix10, "-b:v", bitrate]
            else:
                e_args = ["-c:v", "libx265", "-profile:v", "main10", "-tag:v", "hvc1", "-pix_fmt", pix10, "-preset", "medium", "-b:v", bitrate]
            c_args = ["-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", "-color_range", "tv"]
            return {
                "mode": "hlg",
                "encoder_label": f"{hevc_enc} (10-bit HLG)",
                "overlay_fmt": "yuv420p10",
                "enc_args": e_args,
                "color_args": c_args,
                "card_vf": "format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc",
                "prep_clip_vf": lambda clip_hdr: (
                    "" if clip_hdr == "hlg" else ",setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,colorspace=all=bt2020:trc=arib-std-b67:fast=1"
                ),
            }
        print("[HDR] 10-bit HEVC encoder unavailable; falling back to SDR BT.709 conversion.", file=sys.stderr)
    elif manifest_hdr in ("hlg", "pq"):
        print(f"[HDR] Converting {manifest_hdr.upper()} -> SDR BT.709 (--hdr-mode={hdr_mode}).", file=sys.stderr)

    e_args = ["-c:v", "h264_videotoolbox", "-b:v", bitrate] if sdr_encoder == "h264_videotoolbox" else ["-c:v", "libx264", "-preset", "medium", "-b:v", bitrate]
    c_args = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]

    def sdr_prep(clip_hdr):
        if clip_hdr in ("hlg", "pq"):
            return ",colorspace=all=bt709:iall=bt2020:itrc=bt2020-10:fast=1"
        return ""

    return {
        "mode": "sdr",
        "encoder_label": f"{sdr_encoder} (SDR BT.709)",
        "overlay_fmt": "yuv420",
        "enc_args": e_args,
        "color_args": c_args,
        "card_vf": "format=yuv420p",
        "prep_clip_vf": sdr_prep,
    }


def render_firefly_card_intro(fit_path, truncate_utc, tz_offset, orientation, duration, out_path, pipe, fps):
    W, H = ("1080", "1920") if orientation == "portrait" else ("1920", "1080")
    mode = "firefly" if orientation == "portrait" else "title_card"
    cmd_hud = [
        "uv", "run", "--with", "pillow", "--with", "fitparse", "python3", RENDER_HUD,
        "--fit", fit_path, "--orientation", orientation, "--mode", mode,
        "--duration", str(duration), "--fps", str(fps), "--tz-offset", str(tz_offset),
    ]
    if truncate_utc:
        cmd_hud += ["--truncate-end-utc", truncate_utc]

    cmd_ff = [
        "ffmpeg", "-y", "-loglevel", "warning",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", f"{fps:g}", "-i", "pipe:0",
        "-f", "lavfi", "-t", str(duration), "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-vf", pipe["card_vf"], "-map", "0:v", "-map", "1:a",
        *pipe["enc_args"], *pipe["color_args"], "-r", f"{fps:g}",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest", out_path,
    ]
    p1 = subprocess.Popen(cmd_hud, stdout=subprocess.PIPE)
    p2 = subprocess.Popen(cmd_ff, stdin=p1.stdout)
    p1.stdout.close()
    if p2.wait() != 0 or p1.wait() != 0:
        raise RuntimeError("Failed rendering standalone firefly intro card")


def render_intro(fit_path, truncate_utc, tz_offset, orientation, clip, duration, out_path, pipe, fps):
    dur = duration if duration is not None else clip["duration"]
    fade_st = max(0.0, dur - 0.3)
    clip_hdr = clip.get("hdr", "sdr")
    cmd_hud = [
        "uv", "run", "--with", "pillow", "--with", "fitparse", "python3", RENDER_HUD,
        "--fit", fit_path, "--orientation", orientation, "--mode", "firefly",
        "--duration", str(dur), "--fps", str(fps), "--tz-offset", str(tz_offset),
    ]
    if truncate_utc:
        cmd_hud += ["--truncate-end-utc", truncate_utc]

    prep = pipe["prep_clip_vf"](clip_hdr)
    ov_fmt = pipe["overlay_fmt"]
    if orientation == "portrait":
        hud_size = "1080x1920"
        bg_scale = f"scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1{prep}"
        fc = f"[0:v]{bg_scale}[bg];[bg][1:v]overlay=0:0:format={ov_fmt}:shortest=1[v];[0:a:0]afade=t=out:st={fade_st:.3f}:d=0.3[a]"
    else:
        hud_size = "640x520"
        bg_scale = f"scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1{prep}"
        fc = f"[0:v]{bg_scale}[bg];[bg][1:v]overlay=1240:220:format={ov_fmt}:shortest=1[v];[0:a:0]afade=t=out:st={fade_st:.3f}:d=0.3[a]"

    cmd_ff = [
        "ffmpeg", "-y", "-loglevel", "warning", "-t", str(dur), "-i", clip["path"],
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", hud_size, "-r", f"{fps:g}", "-i", "pipe:0",
        "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
        *pipe["enc_args"], *pipe["color_args"], "-r", f"{fps:g}",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-t", str(dur), out_path,
    ]
    p1 = subprocess.Popen(cmd_hud, stdout=subprocess.PIPE)
    p2 = subprocess.Popen(cmd_ff, stdin=p1.stdout)
    p1.stdout.close()
    if p2.wait() != 0 or p1.wait() != 0:
        raise RuntimeError(f"Failed rendering intro {clip['name']}")


def render_title_card(fit_path, truncate_utc, orientation, title_text, out_path, pipe, fps, duration=2.5):
    W, H = ("1080", "1920") if orientation == "portrait" else ("1920", "1080")
    cmd_tc = [
        "uv", "run", "--with", "pillow", "--with", "fitparse", "python3", RENDER_HUD,
        "--fit", fit_path, "--orientation", orientation, "--mode", "title_card", "--title-text", title_text,
        "--duration", str(duration), "--fps", str(fps),
    ]
    if truncate_utc:
        cmd_tc += ["--truncate-end-utc", truncate_utc]

    cmd_ff = [
        "ffmpeg", "-y", "-loglevel", "warning",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", f"{fps:g}", "-i", "pipe:0",
        "-f", "lavfi", "-t", str(duration), "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-vf", pipe["card_vf"], "-map", "0:v", "-map", "1:a",
        *pipe["enc_args"], *pipe["color_args"], "-r", f"{fps:g}",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest", out_path,
    ]
    p1 = subprocess.Popen(cmd_tc, stdout=subprocess.PIPE)
    p2 = subprocess.Popen(cmd_ff, stdin=p1.stdout)
    p1.stdout.close()
    if p2.wait() != 0 or p1.wait() != 0:
        raise RuntimeError("Failed rendering title card")


def render_body_clip(fit_path, truncate_utc, tz_offset, orientation, clip, out_path, desniff, pipe, fps):
    clip_hdr = clip.get("hdr", "sdr")
    cmd_hud = [
        "uv", "run", "--with", "pillow", "--with", "fitparse", "python3", RENDER_HUD,
        "--fit", fit_path, "--orientation", orientation, "--mode", "hud", "--start-utc", clip["start_utc"],
        "--duration", str(clip["duration"]), "--fps", str(fps), "--tz-offset", str(tz_offset),
    ]
    if truncate_utc:
        cmd_hud += ["--truncate-end-utc", truncate_utc]

    prep = pipe["prep_clip_vf"](clip_hdr)
    ov_fmt = pipe["overlay_fmt"]
    if orientation == "portrait":
        hud_size = "1080x720"
        v_chain = (
            f"[0:v]scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1{prep}[bg];"
            f"[bg][1:v]overlay=0:120:format={ov_fmt}:shortest=1[v]"
        )
    else:
        hud_size = "780x860"
        v_chain = (
            f"[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1{prep}[bg];"
            "[1:v]split=2[h1][h2];"
            "[h1]crop=420:860:0:0[hl];"
            "[h2]crop=360:860:420:0[hr];"
            f"[bg][hl]overlay=0:190:format={ov_fmt}:shortest=1[tmp];"
            f"[tmp][hr]overlay=1560:190:format={ov_fmt}:shortest=1[v]"
        )

    if desniff:
        fc = f"{v_chain};{DESNIFF_AUDIO_FILTER}"
        map_a = "[a]"
    else:
        fade_out_st = max(0.0, float(clip["duration"]) - 0.3)
        fc = f"{v_chain};[0:a:0]afade=t=in:st=0:d=0.25,afade=t=out:st={fade_out_st:.3f}:d=0.3[a]"
        map_a = "[a]"

    cmd_ff = [
        "ffmpeg", "-y", "-loglevel", "warning", "-i", clip["path"],
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", hud_size, "-r", f"{fps:g}", "-i", "pipe:0",
        "-filter_complex", fc, "-map", "[v]", "-map", map_a,
        *pipe["enc_args"], *pipe["color_args"], "-r", f"{fps:g}",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", out_path,
    ]
    p1 = subprocess.Popen(cmd_hud, stdout=subprocess.PIPE)
    p2 = subprocess.Popen(cmd_ff, stdin=p1.stdout)
    p1.stdout.close()
    if p2.wait() != 0 or p1.wait() != 0:
        raise RuntimeError(f"Failed rendering body clip {clip['name']}")
    return out_path


def main():
    parser = argparse.ArgumentParser(description="Batch-render landscape or portrait sports HUD vlog (SDR or HLG 10-bit)")
    parser.add_argument("--manifest", required=True, help="Path to session_manifest.json from inspect_session.py")
    parser.add_argument("--out", required=True, help="Output rough-cut MP4 path")
    parser.add_argument("--orientation", choices=["auto", "landscape", "portrait"], default="auto")
    parser.add_argument("--hdr-mode", choices=["auto", "preserve", "sdr"], default="auto", help="auto=preserve HLG if 10-bit HEVC available else convert SDR; sdr=force BT.709")
    parser.add_argument("--fps", type=float, default=0.0, help="Target FPS (0 = auto from manifest)")
    parser.add_argument("--intro-clip", help="Optional clip filename or path to move to start with firefly GPS intro")
    parser.add_argument("--intro-duration", type=float, help="Optional trim duration (seconds) for intro clip")
    parser.add_argument("--intro-firefly-card", type=float, default=0.0, help="Seconds for standalone dark-slate firefly route intro card")
    parser.add_argument("--title-card", help="Optional 2.5s transition title text between intro and body")
    parser.add_argument("--desniff", action="store_true", help="Apply 3-band sidechain de-sniff to running body clips")
    parser.add_argument("--bitrate", default="", help="Target video bitrate (default: 20M landscape, 16M portrait)")
    parser.add_argument("--encoder", choices=["auto", "h264_videotoolbox", "libx264"], default="auto")
    parser.add_argument("--workers", type=int, default=2, help="Parallel render workers for body clips (default: 2)")
    parser.add_argument("--keep-temps", action="store_true", help="Keep intermediate segment MP4s")
    args = parser.parse_args()

    with open(args.manifest, encoding="utf-8") as f:
        manifest = json.load(f)

    fit_path = manifest["fit_path"]
    truncate_utc = manifest.get("truncate_end_utc")
    tz_offset = manifest.get("tz_offset", 8.0)
    orientation = manifest.get("orientation", "landscape") if args.orientation == "auto" else args.orientation
    fps = float(args.fps) if args.fps > 0 else float(manifest.get("fps", 25.0))
    bitrate = args.bitrate or ("16M" if orientation == "portrait" else "20M")
    sdr_encoder = detect_encoder(args.encoder)
    pipe = resolve_color_pipeline(manifest.get("hdr", "sdr"), args.hdr_mode, sdr_encoder, bitrate)
    print(f"[Pipeline] {orientation}, {fps:g}fps, {pipe['encoder_label']}, bitrate={bitrate}")

    out_abs = os.path.abspath(args.out)
    work_dir = os.path.dirname(out_abs)
    os.makedirs(work_dir, exist_ok=True)

    intro_obj = None
    body_clips = []
    for c in manifest["clips"]:
        if args.intro_clip and (os.path.abspath(c["path"]) == os.path.abspath(args.intro_clip) or c["name"] == args.intro_clip):
            intro_obj = c
        elif c.get("suggested_role", "running") == "running":
            body_clips.append(c)

    if args.intro_clip and intro_obj is None:
        raise RuntimeError(f"Intro clip '{args.intro_clip}' not found in manifest.")

    ordered_segments = []
    temp_files = []

    if intro_obj is not None:
        intro_seg = os.path.join(work_dir, "_rve_00_intro.mp4")
        print(f"[Intro] Rendering {orientation} firefly overlay on {intro_obj['name']} (clean voice, {fps:g}fps)...")
        render_intro(fit_path, truncate_utc, tz_offset, orientation, intro_obj, args.intro_duration, intro_seg, pipe, fps)
        ordered_segments.append(intro_seg)
        temp_files.append(intro_seg)
    elif args.intro_firefly_card > 0:
        card_seg = os.path.join(work_dir, "_rve_00_firefly_card.mp4")
        print(f"[Intro] Rendering {args.intro_firefly_card:.1f}s standalone {orientation} firefly route card ({fps:g}fps)...")
        render_firefly_card_intro(fit_path, truncate_utc, tz_offset, orientation, args.intro_firefly_card, card_seg, pipe, fps)
        ordered_segments.append(card_seg)
        temp_files.append(card_seg)

    if args.title_card:
        tc_seg = os.path.join(work_dir, "_rve_01_title_card.mp4")
        print(f"[Card] Rendering 2.5s {orientation} title card '{args.title_card}'...")
        render_title_card(fit_path, truncate_utc, orientation, args.title_card, tc_seg, pipe, fps)
        ordered_segments.append(tc_seg)
        temp_files.append(tc_seg)

    body_outs = [None] * len(body_clips)
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {}
        for idx, c in enumerate(body_clips):
            seg_path = os.path.join(work_dir, f"_rve_seg_{idx + 1:02d}_{os.path.splitext(c['name'])[0]}.mp4")
            temp_files.append(seg_path)
            print(f"[Body {idx + 1}/{len(body_clips)}] Queueing {c['name']} ({c['duration']:.1f}s, {orientation}, {fps:g}fps, desniff={args.desniff})...")
            fut = pool.submit(render_body_clip, fit_path, truncate_utc, tz_offset, orientation, c, seg_path, args.desniff, pipe, fps)
            futs[fut] = (idx, seg_path, c["name"])
        for fut in as_completed(futs):
            idx, seg_path, name = futs[fut]
            fut.result()
            body_outs[idx] = seg_path
            print(f"[Body] Finished {name}")

    ordered_segments.extend(body_outs)

    if len(ordered_segments) == 1 and not args.keep_temps:
        os.replace(ordered_segments[0], out_abs)
    else:
        concat_txt = os.path.join(work_dir, "_rve_concat.txt")
        temp_files.append(concat_txt)
        with open(concat_txt, "w", encoding="utf-8") as f:
            for p in ordered_segments:
                safe_p = p.replace("'", "'\\''")
                f.write(f"file '{safe_p}'\n")

        print(f"[Concat] Merging {len(ordered_segments)} segments -> {out_abs}")
        subprocess.check_call([
            "ffmpeg", "-y", "-loglevel", "warning",
            "-f", "concat", "-safe", "0", "-i", concat_txt,
            "-c", "copy", "-movflags", "+faststart", out_abs,
        ])

    if not args.keep_temps:
        for p in temp_files:
            if os.path.exists(p):
                os.remove(p)

    print(f"Done: {out_abs}")


if __name__ == "__main__":
    main()
