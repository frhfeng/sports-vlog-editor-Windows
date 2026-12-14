#!/usr/bin/env python3
"""
Inspect and time-align a .fit activity file with action-camera MP4 clips.
Generates a JSON session manifest containing clip start timestamps, durations,
overlap intervals with FIT records, sensor availability, and aggregate activity stats.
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


def probe_clip(path):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:format_tags=creation_time",
        "-show_entries", "stream=width,height,r_frame_rate,codec_type",
        "-of", "json", path,
    ]
    data = json.loads(subprocess.check_output(cmd).decode("utf-8"))
    fmt = data.get("format", {})
    dur = float(fmt.get("duration") or 0.0)
    creation_time = (fmt.get("tags") or {}).get("creation_time")
    v_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "duration": dur,
        "creation_time": creation_time,
        "width": v_stream.get("width"),
        "height": v_stream.get("height"),
        "r_frame_rate": v_stream.get("r_frame_rate"),
    }


def infer_start_utc(filename, creation_time, tz_offset):
    """Prefer VID_YYYYMMDD_HHMMSS filename timestamp (accurate clip start); fallback to MP4 creation_time."""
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
    temps = [r["temp"] for r in sec_table if r["temp"] is not None]
    hums = [r["hum"] for r in sec_table if r["hum"] is not None]

    return {
        "distance_km": round(total_km, 2),
        "avg_pace": avg_pace,
        "avg_hr": int(round(sum(hrs) / len(hrs))) if hrs else None,
        "avg_power": int(round(sum(pwrs) / len(pwrs))) if pwrs else None,
        "avg_temp_c": int(round(sum(temps) / len(temps))) if temps else None,
        "avg_humidity_pct": int(round(sum(hums) / len(hums))) if hums else None,
        "sensors": {k: bool(v) for k, v in caps.items() if k.startswith("has_")},
    }


def main():
    parser = argparse.ArgumentParser(description="Align .fit telemetry with MP4 clips and generate session manifest")
    parser.add_argument("--fit", required=True, help="Path to .fit activity file")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--clips-dir", help="Directory containing camera MP4 clips")
    group.add_argument("--clips", nargs="+", help="Explicit list of MP4 clip paths")
    parser.add_argument("--tz-offset", type=float, default=8.0, help="Camera filename local timezone UTC offset (default: 8)")
    parser.add_argument("--truncate-end-utc", help="Explicit ISO UTC cutoff for trailing FIT data")
    parser.add_argument("--auto-truncate", action="store_true", help="Truncate FIT at end of latest running clip")
    parser.add_argument("--out", help="Optional output JSON manifest path")
    args = parser.parse_args()

    if args.clips_dir:
        clip_paths = sorted(
            os.path.join(args.clips_dir, f)
            for f in os.listdir(args.clips_dir)
            if f.lower().endswith(".mp4") and not f.startswith("_") and not f.startswith("00_")
        )
    else:
        clip_paths = [os.path.abspath(p) for p in args.clips]

    if not clip_paths:
        raise RuntimeError("No MP4 clips found.")

    # Load full FIT first to know raw FIT start/end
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
            "fps": meta["r_frame_rate"],
            "_start_ts": start_utc.timestamp(),
            "_end_ts": end_utc.timestamp(),
        })

    if not clips_info:
        raise RuntimeError("No MP4 clips with valid timestamps found.")

    clips_info.sort(key=lambda c: c["_start_ts"])

    truncate_utc = parse_iso_utc(args.truncate_end_utc)
    if truncate_utc is None and args.auto_truncate:
        latest_end = max(c["_end_ts"] for c in clips_info)
        if latest_end < fit_t1 - 5:
            truncate_utc = datetime.datetime.fromtimestamp(latest_end, tz=datetime.timezone.utc)

    if truncate_utc is not None:
        sec_table, t0, t1, caps = load_fit_records(args.fit, end_utc=truncate_utc)
    else:
        sec_table, t0, t1, caps = full_table, fit_t0, fit_t1, full_caps

    stats = compute_stats(sec_table, caps)
    local_tz = datetime.timezone(datetime.timedelta(hours=args.tz_offset))

    print(f"FIT Start : {datetime.datetime.fromtimestamp(t0, tz=local_tz).isoformat()}")
    print(f"FIT End   : {datetime.datetime.fromtimestamp(t1, tz=local_tz).isoformat()} (raw FIT end: {fit_end_dt.astimezone(local_tz).isoformat()})")
    print(f"Stats     : {stats['distance_km']:.2f} km | pace {stats['avg_pace']} | HR {stats['avg_hr']} | Power {stats['avg_power']}W | Temp {stats['avg_temp_c']}C")
    print("-" * 88)
    for idx, c in enumerate(clips_info, 1):
        in_fit = c["_start_ts"] <= t1 and c["_end_ts"] >= t0
        role = "running" if in_fit else "post_or_out_of_fit"
        c["suggested_role"] = role
        s_local = datetime.datetime.fromtimestamp(c["_start_ts"], tz=local_tz).strftime("%H:%M:%S")
        e_local = datetime.datetime.fromtimestamp(c["_end_ts"], tz=local_tz).strftime("%H:%M:%S")
        print(f"[{idx:02d}] {c['name']:30s} | {s_local}..{e_local} | {c['duration']:7.2f}s | {c['width']}x{c['height']} | {role}")
        c.pop("_start_ts", None)
        c.pop("_end_ts", None)

    manifest = {
        "fit_path": os.path.abspath(args.fit),
        "tz_offset": args.tz_offset,
        "fit_start_utc": datetime.datetime.fromtimestamp(t0, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "truncate_end_utc": datetime.datetime.fromtimestamp(t1, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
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
