#!/usr/bin/env python3
"""
Burn an .srt subtitle file cleanly into an MP4 (landscape or portrait) using Pillow + FFmpeg RGBA overlay.
Works on any FFmpeg build even without libass or libfreetype/drawtext.
Audio is copied losslessly (`-c:a copy`), and each unique subtitle cue is rasterized once.
"""

import argparse
import io
import json
import math
import os
import re
import subprocess
import sys
from PIL import Image, ImageDraw

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from render_hud import load_cn_font  # noqa: E402

SRT_TIME_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def parse_srt_time(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def parse_srt(srt_path):
    with open(srt_path, "r", encoding="utf-8-sig") as f:
        raw = f.read()
    blocks = re.split(r"\r?\n\r?\n+", raw.strip())
    cues = []
    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines:
            continue
        t_idx = next((i for i, ln in enumerate(lines) if SRT_TIME_RE.search(ln)), None)
        if t_idx is None:
            continue
        m = SRT_TIME_RE.search(lines[t_idx])
        start_s = parse_srt_time(*m.groups()[:4])
        end_s = parse_srt_time(*m.groups()[4:])
        text = "\n".join(lines[t_idx + 1 :]).strip()
        if text and end_s > start_s:
            cues.append((start_s, end_s, text))
    cues.sort(key=lambda x: x[0])
    return cues


def probe_video(video_path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-show_entries", "stream=codec_type,width,height,r_frame_rate,color_transfer",
        "-of", "json", video_path,
    ]).decode("utf-8")
    data = json.loads(out)
    dur = float(data["format"]["duration"])
    vs = next(s for s in data["streams"] if s["codec_type"] == "video")
    w, h = int(vs["width"]), int(vs["height"])
    num, den = vs["r_frame_rate"].split("/")
    fps = float(num) / float(den)
    trc = (vs.get("color_transfer") or "").lower()
    return w, h, fps, dur, trc


def wrap_line_by_width(draw, text, font, max_px):
    """Wrap text into visual lines fitting within max_px, preferring punctuation splits."""
    if draw.textbbox((0, 0), text, font=font)[2] <= max_px:
        return [text]

    parts = []
    cur = text
    while draw.textbbox((0, 0), cur, font=font)[2] > max_px and len(cur) > 2:
        # Find longest prefix <= max_px
        lo, hi = 1, len(cur)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if draw.textbbox((0, 0), cur[:mid], font=font)[2] <= max_px:
                lo = mid
            else:
                hi = mid - 1
        split_at = max(1, lo)
        # Prefer splitting at nearby punctuation or whitespace before split_at
        best_punc = -1
        for i in range(split_at - 1, max(1, split_at - 10), -1):
            if cur[i] in "，。！？、；：,.; ":
                best_punc = i + 1
                break
        if best_punc > max(2, len(cur) // 4):
            split_at = best_punc
        parts.append(cur[:split_at].strip())
        cur = cur[split_at:].strip()
    if cur:
        parts.append(cur)
    return parts


def wrap_cue(text, max_px, font):
    tmp = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(tmp)
    lines = []
    for raw_ln in text.splitlines():
        s = raw_ln.strip()
        if s:
            lines.extend(wrap_line_by_width(d, s, font, max_px))
    return lines


def render_cue_rgba(lines, bar_w, bar_h, font):
    """Render pre-wrapped subtitle lines into a BAR_W x BAR_H RGBA image."""
    img = Image.new("RGBA", (bar_w, bar_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    line_gap = 8
    heights = []
    for ln in lines:
        bb = d.textbbox((0, 0), ln, font=font)
        heights.append(bb[3] - bb[1])
    total_h = sum(heights) + max(0, len(lines) - 1) * line_gap
    y = (bar_h - total_h) / 2.0
    for ln, lh in zip(lines, heights):
        cy = y + lh / 2.0
        d.text((bar_w / 2.0 + 2, cy + 3), ln, font=font, fill=(0, 0, 0, 175), anchor="mm")
        d.text((bar_w / 2.0, cy), ln, font=font, fill=(255, 255, 255, 255), anchor="mm", stroke_width=3, stroke_fill=(12, 16, 20, 245))
        y += lh + line_gap
    return img


def detect_encoder(choice):
    if choice != "auto":
        return choice
    if sys.platform == "darwin":
        out = subprocess.check_output(["ffmpeg", "-hide_banner", "-encoders"], stderr=subprocess.DEVNULL).decode("utf-8", errors="ignore")
        if "h264_videotoolbox" in out:
            return "h264_videotoolbox"
    return "libx264"


def detect_hevc_10bit_encoder():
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


def main():
    parser = argparse.ArgumentParser(description="Burn .srt subtitles cleanly into landscape or portrait MP4 (SDR or HLG)")
    parser.add_argument("--video", required=True, help="Input MP4/MOV path")
    parser.add_argument("--srt", required=True, help="Input .srt path")
    parser.add_argument("--out", help="Output hardsub MP4 path")
    parser.add_argument("--hdr-mode", choices=["auto", "preserve", "sdr"], default="auto", help="auto=preserve HLG if 10-bit HEVC available else SDR BT.709")
    parser.add_argument("--encoder", choices=["auto", "h264_videotoolbox", "libx264"], default="auto")
    parser.add_argument("--bitrate", default="20M", help="Target video bitrate (default: 20M)")
    parser.add_argument("--font-size", type=int, default=44, help="Subtitle font size relative to 1080p short edge (default: 44)")
    parser.add_argument("--bottom-margin", type=int, default=-1, help="Bottom margin px at 1080p short edge (-1 = auto: 32 landscape, 160 portrait)")
    parser.add_argument("--test-png", help="Save a single preview PNG instead of full video encode")
    parser.add_argument("--test-sec", type=float, default=5.0, help="Timestamp (seconds) for --test-png preview")
    args = parser.parse_args()

    w, h, fps, dur, trc = probe_video(args.video)
    cues = parse_srt(args.srt)
    if not cues:
        raise RuntimeError(f"No valid SRT cues parsed from {args.srt}")

    is_portrait = h > w
    scale = min(w, h) / 1080.0
    font_px = max(20, int(round(args.font_size * scale)))
    font = load_cn_font(font_px, bold=True)

    bar_w = min(w - int(round(80 * scale)), int(round(1280 * scale)))
    bar_w -= bar_w % 2
    max_text_w = max(200, bar_w - int(round(56 * scale)))

    wrapped_cues = [(s, e, wrap_cue(txt, max_text_w, font)) for s, e, txt in cues]
    max_lines = max(len(lines) for _, _, lines in wrapped_cues)
    bar_h = max(int(round(140 * scale)), max_lines * (font_px + 14) + 32)
    bar_h += bar_h % 2

    margin_1080 = args.bottom_margin if args.bottom_margin >= 0 else (160 if is_portrait else 32)
    ox = (w - bar_w) // 2
    oy = max(0, h - bar_h - int(round(margin_1080 * scale)))

    if args.test_png:
        vf_args = []
        if trc in ("arib-std-b67", "smpte2084"):
            vf_args = ["-vf", "colorspace=all=bt709:iall=bt2020:itrc=bt2020-10:fast=1"]
        png_bytes = subprocess.check_output([
            "ffmpeg", "-v", "error", "-ss", f"{args.test_sec:.3f}", "-i", args.video,
            *vf_args, "-vframes", "1", "-f", "image2pipe", "-vcodec", "png", "-",
        ])
        bg = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
        active = next((lines for s, e, lines in wrapped_cues if s <= args.test_sec <= e), None)
        if active is not None:
            bar_img = render_cue_rgba(active, bar_w, bar_h, font)
            bg.alpha_composite(bar_img, (ox, oy))
        os.makedirs(os.path.dirname(os.path.abspath(args.test_png)), exist_ok=True)
        bg.save(args.test_png)
        print(f"Saved hardsub preview at t={args.test_sec:.2f}s (cue={'yes' if active else 'none'}, {w}x{h}, font={font_px}px) -> {args.test_png}")
        return

    if not args.out:
        parser.error("--out is required unless --test-png is specified")

    print(f"Pre-rendering {len(wrapped_cues)} subtitle cues ({bar_w}x{bar_h} @ ({ox},{oy}), font={font_px}px, fps={fps:.2f}, dur={dur:.2f}s)...")
    blank_bytes = b"\x00" * (bar_w * bar_h * 4)
    cue_buffers = [render_cue_rgba(lines, bar_w, bar_h, font).tobytes() for _, _, lines in wrapped_cues]

    use_hlg = False
    if trc == "arib-std-b67" and args.hdr_mode != "sdr":
        hevc_enc, pix10 = detect_hevc_10bit_encoder()
        if hevc_enc is not None:
            use_hlg = True
            enc_flags = (
                ["-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-tag:v", "hvc1", "-pix_fmt", pix10, "-b:v", args.bitrate]
                if hevc_enc == "hevc_videotoolbox"
                else ["-c:v", "libx265", "-profile:v", "main10", "-tag:v", "hvc1", "-pix_fmt", pix10, "-preset", "medium", "-b:v", args.bitrate]
            )
            color_flags = ["-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", "-color_range", "tv"]
            fc = f"[0:v][1:v]overlay={ox}:{oy}:format=yuv420p10:shortest=1[v]"
        else:
            print("[HDR] 10-bit HEVC unavailable; converting HLG -> SDR BT.709.", file=sys.stderr)

    if not use_hlg:
        encoder = detect_encoder(args.encoder)
        enc_flags = ["-c:v", "h264_videotoolbox", "-b:v", args.bitrate] if encoder == "h264_videotoolbox" else ["-c:v", "libx264", "-preset", "medium", "-b:v", args.bitrate]
        color_flags = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
        if trc in ("arib-std-b67", "smpte2084"):
            fc = f"[0:v]colorspace=all=bt709:iall=bt2020:itrc=bt2020-10:fast=1[sdr];[sdr][1:v]overlay={ox}:{oy}:format=yuv420:shortest=1[v]"
        else:
            fc = f"[0:v][1:v]overlay={ox}:{oy}:format=yuv420:shortest=1[v]"

    out_abs = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)

    cmd = [
        "ffmpeg", "-y", "-loglevel", "warning",
        "-i", args.video,
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{bar_w}x{bar_h}", "-r", f"{fps:.6g}", "-i", "pipe:0",
        "-filter_complex", fc,
        "-map", "[v]", "-map", "0:a:0",
        *enc_flags, *color_flags, "-r", f"{fps:.6g}",
        "-c:a", "copy", "-movflags", "+faststart", out_abs,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    total_frames = int(math.ceil(dur * fps)) + 2
    ci = 0
    n_cues = len(wrapped_cues)
    try:
        for fi in range(total_frames):
            t = fi / fps
            while ci < n_cues and wrapped_cues[ci][1] < t:
                ci += 1
            if ci < n_cues and wrapped_cues[ci][0] <= t <= wrapped_cues[ci][1]:
                proc.stdin.write(cue_buffers[ci])
            else:
                proc.stdin.write(blank_bytes)
        proc.stdin.close()
    except BrokenPipeError:
        pass

    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"FFmpeg hardsub encode exited with code {rc}")
    print(f"Burned subtitles cleanly -> {out_abs}")


if __name__ == "__main__":
    main()
