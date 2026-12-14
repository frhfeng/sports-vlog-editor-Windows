#!/usr/bin/env python3
"""
Detect street-crossing / pause / head-turn intervals in a compiled running vlog using:
  1. Low-speed FIT windows (speed < threshold)
  2. Center-frame 4fps grayscale pan-motion scoring
Outputs confirmed cut intervals JSON + thumbnail contact sheet for human review,
and optionally applies lossless cuts via `--cuts-json ... --apply-cuts ...`.
"""

import argparse
import datetime
import json
import os
import subprocess
import sys
import fitparse
from PIL import Image, ImageDraw

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from render_hud import load_cn_font, parse_iso_utc  # noqa: E402


def load_fit_speeds(fit_path, end_utc=None):
    fit = fitparse.FitFile(fit_path)
    recs = []
    for m in fit.get_messages("record"):
        d = m.get_values()
        ts = d.get("timestamp")
        if not ts:
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=datetime.timezone.utc)
        if end_utc is not None and ts > end_utc:
            continue
        spd = d.get("enhanced_speed") if d.get("enhanced_speed") is not None else (d.get("speed") or 0)
        recs.append((ts.timestamp(), float(spd), float(d.get("distance") or 0)))
    return recs


def extract_gray_frames(video_path, start_s, end_s):
    dur = max(0.5, end_s - start_s)
    cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{start_s:.2f}", "-t", f"{dur:.2f}",
        "-i", video_path, "-vf", "fps=4,scale=160:90,format=gray",
        "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ]
    raw = subprocess.check_output(cmd)
    fsize = 160 * 90
    n = len(raw) // fsize
    return [raw[i * fsize : (i + 1) * fsize] for i in range(n)]


def center_pan_diff(f1, f2):
    tot = 0
    for y in range(15, 75):
        row = y * 160
        for x in range(40, 120):
            tot += abs(f1[row + x] - f2[row + x])
    return tot / 4800.0


def extract_thumb(video_path, t_sec):
    cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{t_sec:.2f}", "-i", video_path,
        "-vframes", "1", "-vf", "scale=320:180", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    raw = subprocess.check_output(cmd)
    return Image.frombytes("RGB", (320, 180), raw)


def probe_duration(video_path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video_path,
    ]).decode("utf-8").strip()
    return float(out)


def detect_cuts(args):
    with open(args.manifest, encoding="utf-8") as f:
        manifest = json.load(f)

    end_utc = parse_iso_utc(manifest.get("truncate_end_utc"))
    recs = load_fit_speeds(args.fit, end_utc=end_utc)
    total_vid_dur = probe_duration(args.video)

    raw_cands = []
    vid_offset = args.body_offset
    for c in manifest["clips"]:
        if c.get("suggested_role", "running") != "running":
            continue
        if args.ignore_clip and (c["name"] == args.ignore_clip or os.path.abspath(c["path"]) == os.path.abspath(args.ignore_clip)):
            continue
        t_s = parse_iso_utc(c["start_utc"]).timestamp()
        t_e = t_s + float(c["duration"])
        in_slow = False
        s0 = 0.0
        for ts, spd, _ in recs:
            if t_s <= ts <= t_e:
                if spd < args.speed_threshold:
                    if not in_slow:
                        in_slow = True
                        s0 = ts
                elif in_slow:
                    if ts - s0 >= 2.0:
                        va = max(args.body_offset, vid_offset + (s0 - t_s) - 1.0)
                        vb = min(total_vid_dur, vid_offset + (ts - t_s) + 1.0)
                        raw_cands.append((va, vb, c["name"]))
                    in_slow = False
        if in_slow and (t_e - s0 >= 2.0):
            va = max(args.body_offset, vid_offset + (s0 - t_s) - 1.0)
            vb = min(total_vid_dur, vid_offset + (t_e - t_s) + 1.0)
            raw_cands.append((va, vb, c["name"]))
        vid_offset += float(c["duration"])

    merged = []
    for va, vb, cname in sorted(raw_cands):
        if merged and va <= merged[-1][1] + 3.0:
            merged[-1] = (merged[-1][0], max(merged[-1][1], vb), merged[-1][2])
        else:
            merged.append((va, vb, cname))

    confirmed = []
    for va, vb, cname in merged:
        frames = extract_gray_frames(args.video, va, vb)
        if len(frames) < 4:
            continue
        diffs = [center_pan_diff(frames[i], frames[i + 1]) for i in range(len(frames) - 1)]
        max_pan = max(diffs)
        avg_pan = sum(diffs) / len(diffs)
        if max_pan >= args.pan_threshold:
            confirmed.append({
                "start": round(va, 2),
                "end": round(vb, 2),
                "dur": round(vb - va, 2),
                "clip": cname,
                "max_pan": round(max_pan, 2),
                "avg_pan": round(avg_pan, 2),
            })

    if args.out_json:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
        with open(args.out_json, "w", encoding="utf-8") as f:
            json.dump(confirmed, f, ensure_ascii=False, indent=2)
        print(f"Detected {len(confirmed)} candidate cuts -> {args.out_json}")

    if args.contact_sheet and confirmed:
        cols = 4
        rows = (len(confirmed) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 320, rows * 210), (18, 22, 28))
        draw = ImageDraw.Draw(sheet)
        font = load_cn_font(16, bold=False)
        for i, item in enumerate(confirmed):
            mid = (item["start"] + item["end"]) / 2.0
            thumb = extract_thumb(args.video, mid)
            r, col = divmod(i, cols)
            x0, y0 = col * 320, r * 210
            sheet.paste(thumb, (x0, y0))
            draw.text((x0 + 6, y0 + 184), f"#{i+1} {item['start']}s..{item['end']}s (pan {item['max_pan']})", fill=(235, 245, 240), font=font)
        os.makedirs(os.path.dirname(os.path.abspath(args.contact_sheet)), exist_ok=True)
        sheet.save(args.contact_sheet)
        print(f"Saved contact sheet to {args.contact_sheet}")


def apply_cuts(args):
    with open(args.cuts_json, encoding="utf-8") as f:
        cuts = sorted(json.load(f), key=lambda x: x["start"])

    total_dur = probe_duration(args.video)
    keep_intervals = []
    cur = 0.0
    for c in cuts:
        if c["start"] > cur + 0.1:
            keep_intervals.append((cur, c["start"]))
        cur = max(cur, c["end"])
    if cur < total_dur - 0.1:
        keep_intervals.append((cur, total_dur))

    out_abs = os.path.abspath(args.apply_cuts)
    work_dir = os.path.dirname(out_abs)
    os.makedirs(work_dir, exist_ok=True)

    seg_paths = []
    for idx, (s, e) in enumerate(keep_intervals):
        seg_p = os.path.join(work_dir, f"_rve_cutkeep_{idx:03d}.mp4")
        subprocess.check_call([
            "ffmpeg", "-y", "-loglevel", "warning",
            "-ss", f"{s:.3f}", "-to", f"{e:.3f}", "-i", args.video,
            "-c", "copy", "-avoid_negative_ts", "make_zero", seg_p,
        ])
        seg_paths.append(seg_p)

    concat_txt = os.path.join(work_dir, "_rve_cuts_concat.txt")
    with open(concat_txt, "w", encoding="utf-8") as f:
        for p in seg_paths:
            safe_p = p.replace("'", "'\\''")
            f.write(f"file '{safe_p}'\n")

    subprocess.check_call([
        "ffmpeg", "-y", "-loglevel", "warning",
        "-f", "concat", "-safe", "0", "-i", concat_txt,
        "-c", "copy", "-movflags", "+faststart", out_abs,
    ])

    for p in seg_paths + [concat_txt]:
        if os.path.exists(p):
            os.remove(p)

    print(f"Applied {len(cuts)} cuts ({len(keep_intervals)} kept segments) -> {out_abs}")


def main():
    parser = argparse.ArgumentParser(description="Detect & losslessly trim slow head-turn / street-crossing intervals")
    parser.add_argument("--fit", help="Path to .fit activity file (detect mode)")
    parser.add_argument("--video", required=True, help="Compiled running vlog MP4")
    parser.add_argument("--manifest", help="Path to session_manifest.json (detect mode)")
    parser.add_argument("--body-offset", type=float, default=0.0, help="Seconds offset in --video where running clips begin")
    parser.add_argument("--ignore-clip", help="Optional intro clip name already moved out of body")
    parser.add_argument("--speed-threshold", type=float, default=2.1, help="Speed threshold m/s (default: 2.1)")
    parser.add_argument("--pan-threshold", type=float, default=16.0, help="Center-region pan diff threshold (default: 16.0)")
    parser.add_argument("--out-json", help="Output detected intervals JSON")
    parser.add_argument("--contact-sheet", help="Optional preview contact sheet PNG")
    parser.add_argument("--cuts-json", help="Confirmed cuts JSON (apply mode)")
    parser.add_argument("--apply-cuts", help="Output losslessly trimmed MP4 (apply mode)")
    args = parser.parse_args()

    if args.apply_cuts:
        if not args.cuts_json:
            parser.error("--cuts-json is required with --apply-cuts")
        apply_cuts(args)
    else:
        if not (args.fit and args.manifest):
            parser.error("--fit and --manifest are required for detection mode")
        detect_cuts(args)


if __name__ == "__main__":
    main()
