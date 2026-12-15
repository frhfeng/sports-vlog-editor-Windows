#!/usr/bin/env python3
"""
Inspect and time-align a .fit activity file with camera MP4/MOV clips (landscape or portrait).
Probes display orientation (handling rotation=90 metadata), native FPS, FIT sensors,
and smartly truncates trailing FIT strolls only when post-clip data looks inactive.
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from render_hud import load_fit_records, parse_iso_utc  # noqa: E402

NAME_TS_RE = re.compile(r"(\d{8})_(\d{6})")


def parse_fps(rate_str):
    if not rate_str or rate_str == "0/0":
        return 25.0
    if "/" in rate_str:
        num, den = rate_str.split("/")
        return round(float(num) / max(1.0, float(den)), 3)
    return round(float(rate_str), 3)


def probe_clip(path):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:format_tags=creation_time",
        "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,codec_type,pix_fmt,color_transfer,color_space,color_primaries:stream_tags=rotate:stream_side_data=rotation",
        "-of", "json", path,
    ]
    data = json.loads(subprocess.check_output(cmd).decode("utf-8"))
    fmt = data.get("format", {})
    dur = float(fmt.get("duration") or 0.0)
    creation_time = (fmt.get("tags") or {}).get("creation_time")
    v_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})

    raw_w = int(v_stream.get("width") or 1920)
    raw_h = int(v_stream.get("height") or 1080)
    rot = 0
    if (v_stream.get("tags") or {}).get("rotate") is not None:
        rot = int(round(float(v_stream["tags"]["rotate"])))
    for sd in v_stream.get("side_data_list") or []:
        if "rotation" in sd:
            rot = int(round(float(sd["rotation"])))
            break

    if abs(rot) % 180 == 90:
        disp_w, disp_h = raw_h, raw_w
    else:
        disp_w, disp_h = raw_w, raw_h

    orientation = "portrait" if disp_h > disp_w else "landscape"
    fps = parse_fps(v_stream.get("r_frame_rate") or v_stream.get("avg_frame_rate"))
    trc = (v_stream.get("color_transfer") or "").lower()
    hdr = "hlg" if trc == "arib-std-b67" else ("pq" if trc == "smpte2084" else "sdr")
    return {
        "duration": dur,
        "creation_time": creation_time,
        "width": raw_w,
        "height": raw_h,
        "display_width": disp_w,
        "display_height": disp_h,
        "rotation": rot,
        "orientation": orientation,
        "fps": fps,
        "hdr": hdr,
        "color_transfer": trc or "bt709",
        "pix_fmt": v_stream.get("pix_fmt") or "yuv420p",
    }


def infer_start_utc(filename, creation_time, tz_offset):
    """Prefer VID_YYYYMMDD_HHMMSS filename timestamp (accurate clip start); fallback to MP4/MOV creation_time."""
    m = NAME_TS_RE.search(os.path.basename(filename))
    local_tz = datetime.timezone(datetime.timedelta(hours=tz_offset))
    if m:
        dt_local = datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=local_tz)
        return dt_local.astimezone(datetime.timezone.utc), "filename"
    if creation_time:
        return parse_iso_utc(creation_time), "metadata"
    raise RuntimeError(f"Cannot determine start timestamp for {filename}")


def compute_stats(sec_table, caps):
    total_km = sec_table[-1]["dist"] / 1000.0
    moving = [r for r in sec_table if r["speed"] > 0.6]
    avg_spd = (sum(r["speed"] for r in moving) / len(moving)) if moving else 0.0
    if avg_spd > 0.3:
        p_sec = int(round(1000.0 / avg_spd))
        avg_pace = f"{p_sec // 60}'{p_sec % 60:02d}\""
    else:
        avg_pace = "--'--\""

    hrs = [r["hr"] for r in sec_table if r["hr"] > 0]
    pwrs = [r["power"] for r in sec_table if r["power"] > 10]
    cads = [r["cad"] for r in sec_table if r["cad"] > 0]
    temps = [r["temp"] for r in sec_table if r["temp"] is not None]
    hums = [r["hum"] for r in sec_table if r["hum"] is not None]

    return {
        "distance_km": round(total_km, 2),
        "avg_pace": avg_pace,
        "avg_hr": int(round(sum(hrs) / len(hrs))) if hrs else None,
        "avg_power": int(round(sum(pwrs) / len(pwrs))) if pwrs else None,
        "avg_cadence_spm": int(round(sum(cads) / len(cads))) if cads else None,
        "avg_temp_c": int(round(sum(temps) / len(temps))) if temps else None,
        "avg_humidity_pct": int(round(sum(hums) / len(hums))) if hums else None,
        "sensors": {k: bool(v) for k, v in caps.items() if k.startswith("has_")},
    }


def main():
    parser = argparse.ArgumentParser(description="Align .fit telemetry with camera MP4/MOV clips and generate session manifest")
    parser.add_argument("--fit", required=True, help="Path to .fit activity file")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--clips-dir", help="Directory containing camera MP4/MOV clips")
    group.add_argument("--clips", nargs="+", help="Explicit list of MP4/MOV clip paths")
    parser.add_argument("--tz-offset", type=float, default=8.0, help="Camera filename local timezone UTC offset (default: 8)")
    parser.add_argument("--truncate-end-utc", help="Explicit ISO UTC cutoff for trailing FIT data")
    parser.add_argument("--auto-truncate", action="store_true", help="Truncate trailing post-run stroll after final clip when inactive")
    parser.add_argument("--out", help="Optional output JSON manifest path")
    args = parser.parse_args()

    if args.clips_dir:
        clip_paths = sorted(
            os.path.join(args.clips_dir, f)
            for f in os.listdir(args.clips_dir)
            if f.lower().endswith((".mp4", ".mov")) and not f.startswith("_") and not f.startswith("00_")
        )
    else:
        clip_paths = [os.path.abspath(p) for p in args.clips]

    if not clip_paths:
        raise RuntimeError("No MP4/MOV clips found.")

    full_table, fit_t0, fit_t1, full_caps = load_fit_records(args.fit)
    fit_end_dt = datetime.datetime.fromtimestamp(fit_t1, tz=datetime.timezone.utc)

    clips_info = []
    for p in clip_paths:
        meta = probe_clip(p)
        try:
            start_utc, ts_src = infer_start_utc(p, meta["creation_time"], args.tz_offset)
        except RuntimeError as exc:
            print(f"[Skip] {os.path.basename(p)}: {exc}", file=sys.stderr)
            continue
        end_utc = start_utc + datetime.timedelta(seconds=meta["duration"])
        clips_info.append({
            "path": os.path.abspath(p),
            "name": os.path.basename(p),
            "start_utc": start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_utc": end_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "duration": round(meta["duration"], 3),
            "ts_source": ts_src,
            "width": meta["width"],
            "height": meta["height"],
            "display_width": meta["display_width"],
            "display_height": meta["display_height"],
            "rotation": meta["rotation"],
            "orientation": meta["orientation"],
            "fps": meta["fps"],
            "hdr": meta["hdr"],
            "color_transfer": meta["color_transfer"],
            "_start_ts": start_utc.timestamp(),
            "_end_ts": end_utc.timestamp(),
        })

    if not clips_info:
        raise RuntimeError("No clips with valid timestamps found.")

    clips_info.sort(key=lambda c: c["_start_ts"])

    truncate_utc = parse_iso_utc(args.truncate_end_utc)
    if truncate_utc is None and args.auto_truncate:
        latest_end = max(c["_end_ts"] for c in clips_info)
        fit_span = max(1.0, fit_t1 - fit_t0)
        prog_frac = (latest_end - fit_t0) / fit_span
        recorded_ratio = sum(c["duration"] for c in clips_info) / fit_span
        if latest_end < fit_t1 - 5:
            after_recs = [r for r in full_table if r["ts_sec"] > latest_end]
            avg_spd_after = (sum(r["speed"] for r in after_recs) / len(after_recs)) if after_recs else 0.0
            if recorded_ratio >= 0.15 and (prog_frac >= 0.70 or (prog_frac >= 0.50 and avg_spd_after < 1.8)):
                truncate_utc = datetime.datetime.fromtimestamp(latest_end, tz=datetime.timezone.utc)
                print(f"[Auto-Truncate] Trimming trailing FIT activity after {truncate_utc.isoformat()} (recorded={recorded_ratio * 100:.0f}%, coverage={prog_frac * 100:.0f}%, after avg speed={avg_spd_after:.2f} m/s)")
            else:
                print(f"[Auto-Truncate] Keeping full FIT route — clips cover {recorded_ratio * 100:.1f}% of session (end at {prog_frac * 100:.0f}%, after avg speed={avg_spd_after:.2f} m/s).")

    if truncate_utc is not None:
        sec_table, t0, t1, caps = load_fit_records(args.fit, end_utc=truncate_utc)
    else:
        sec_table, t0, t1, caps = full_table, fit_t0, fit_t1, full_caps

    stats = compute_stats(sec_table, caps)
    local_tz = datetime.timezone(datetime.timedelta(hours=args.tz_offset))
    portrait_cnt = sum(1 for c in clips_info if c["orientation"] == "portrait")
    overall_orientation = "portrait" if portrait_cnt * 2 >= len(clips_info) else "landscape"
    fps_vals = sorted(set(c["fps"] for c in clips_info))
    overall_fps = fps_vals[0] if len(fps_vals) == 1 else max(set(c["fps"] for c in clips_info), key=lambda v: sum(1 for c in clips_info if c["fps"] == v))
    hdr_types = [c["hdr"] for c in clips_info]
    overall_hdr = "hlg" if "hlg" in hdr_types else ("pq" if "pq" in hdr_types else "sdr")

    print(f"Orientation : {overall_orientation} | Target FPS: {overall_fps} | Color: {overall_hdr.upper()}")
    print(f"FIT Start   : {datetime.datetime.fromtimestamp(t0, tz=local_tz).isoformat()}")
    print(f"FIT End     : {datetime.datetime.fromtimestamp(t1, tz=local_tz).isoformat()} (raw FIT end: {fit_end_dt.astimezone(local_tz).isoformat()})")
    print(f"Stats       : {stats['distance_km']:.2f} km | pace {stats['avg_pace']} | HR {stats['avg_hr']} | Cadence {stats['avg_cadence_spm']} spm | Power {stats['avg_power']}W | Temp {stats['avg_temp_c']}C")
    print("-" * 100)
    for idx, c in enumerate(clips_info, 1):
        in_fit = c["_start_ts"] <= t1 and c["_end_ts"] >= t0
        role = "running" if in_fit else "post_or_out_of_fit"
        c["suggested_role"] = role
        s_local = datetime.datetime.fromtimestamp(c["_start_ts"], tz=local_tz).strftime("%H:%M:%S")
        e_local = datetime.datetime.fromtimestamp(c["_end_ts"], tz=local_tz).strftime("%H:%M:%S")
        print(f"[{idx:02d}] {c['name']:28s} | {s_local}..{e_local} | {c['duration']:7.2f}s | {c['display_width']}x{c['display_height']} ({c['orientation']}, {c['fps']}fps, {c['hdr'].upper()}) | {role}")
        c.pop("_start_ts", None)
        c.pop("_end_ts", None)

    manifest = {
        "fit_path": os.path.abspath(args.fit),
        "tz_offset": args.tz_offset,
        "orientation": overall_orientation,
        "fps": overall_fps,
        "hdr": overall_hdr,
        "fit_start_utc": datetime.datetime.fromtimestamp(t0, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "truncate_end_utc": datetime.datetime.fromtimestamp(t1, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if truncate_utc is not None else None,
        "stats": stats,
        "clips": clips_info,
    }

    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        print(f"\nSaved manifest to {args.out}")


if __name__ == "__main__":
    main()
