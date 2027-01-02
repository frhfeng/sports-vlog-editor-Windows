"""FFmpeg helpers: discovery, clip probing, frame grabbing and the final render pipeline."""

import datetime
import glob
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from PIL import Image

from .overlay import CANVAS, Scene

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

FFMPEG = None
FFPROBE = None

_NAME_TS_RE = re.compile(r"(\d{8})_(\d{6})")


class RenderCancelled(Exception):
    pass


def _app_dirs():
    dirs = []
    if getattr(sys, "frozen", False):
        dirs.append(os.path.dirname(sys.executable))
        if hasattr(sys, "_MEIPASS"):
            dirs.append(sys._MEIPASS)
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dirs.append(here)
    return dirs


def _is_android():
    return (sys.platform == "android" or os.environ.get("ANDROID_ARGUMENT")
            or os.environ.get("ANDROID_PRIVATE"))


def _android_native_dir():
    try:
        from jnius import autoclass
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        return str(act.getApplicationInfo().nativeLibraryDir)
    except Exception:
        return ""


def find_ffmpeg(refresh=False):
    """Locate ffmpeg/ffprobe; returns (ffmpeg_path, ffprobe_path) or (None, None)."""
    global FFMPEG, FFPROBE
    if FFMPEG and not refresh and os.path.exists(FFMPEG):
        return FFMPEG, FFPROBE

    if _is_android():
        # Android binaries shipped as jniLibs (libffmpeg.so / libffprobe.so); the
        # system extracts them to the readable+executable nativeLibraryDir.
        nd = _android_native_dir()
        if nd:
            ff = os.path.join(nd, "libffmpeg.so")
            fp = os.path.join(nd, "libffprobe.so")
            if os.path.exists(ff) and os.path.exists(fp):
                FFMPEG, FFPROBE = ff, fp
                return FFMPEG, FFPROBE

    cands = []
    envp = os.environ.get("SPORTSVLOG_FFMPEG")
    if envp:
        cands.append(os.path.join(envp, "ffmpeg.exe") if os.path.isdir(envp) else envp)
    for d in _app_dirs():
        cands.append(os.path.join(d, "bin", "ffmpeg.exe"))
        cands.append(os.path.join(d, "ffmpeg.exe"))
    w = shutil.which("ffmpeg")
    if w:
        cands.append(w)
    la = os.environ.get("LOCALAPPDATA") or ""
    if la:
        cands += glob.glob(os.path.join(la, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "**", "bin", "ffmpeg.exe"), recursive=True)
        cands += glob.glob(os.path.join(la, "Microsoft", "WinGet", "Links", "ffmpeg.exe"))
    cands += [r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\ProgramData\chocolatey\bin\ffmpeg.exe"]

    for c in cands:
        if c and os.path.exists(c):
            ff = c
            fp = os.path.join(os.path.dirname(ff), "ffprobe.exe")
            if not os.path.exists(fp):
                fp = shutil.which("ffprobe") or ""
            if fp and os.path.exists(fp):
                FFMPEG, FFPROBE = os.path.normpath(ff), os.path.normpath(fp)
                return FFMPEG, FFPROBE
    return None, None


def require_ffmpeg():
    ff, fp = find_ffmpeg()
    if not ff or not fp:
        raise RuntimeError("未找到 ffmpeg / ffprobe。请安装 FFmpeg 并加入 PATH，或把 ffmpeg.exe、ffprobe.exe 放到程序目录的 bin 文件夹。")
    return ff, fp


def _child_env():
    env = os.environ.copy()
    if (sys.platform == "android" or env.get("ANDROID_ARGUMENT") or env.get("ANDROID_PRIVATE")):
        # Never let the app's bundled libraries shadow the system libraries used by
        # the bundled ffmpeg / ffprobe executables.
        env.pop("LD_LIBRARY_PATH", None)
        env.pop("LD_PRELOAD", None)
    return env


def run_cmd(cmd, timeout=None, cwd=None):
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, cwd=cwd, env=_child_env(),
                          creationflags=_NO_WINDOW if os.name == "nt" else 0)
    return proc.returncode, proc.stdout, proc.stderr.decode("utf-8", errors="ignore")


def _parse_fps(s):
    if not s or s == "0/0":
        return 30.0
    if "/" in s:
        a, b = s.split("/")
        try:
            return round(float(a) / max(1.0, float(b)), 3)
        except Exception:
            return 30.0
    try:
        return round(float(s), 3)
    except Exception:
        return 30.0


def probe_clip(path):
    """ffprobe a video clip -> duration / orientation / fps / audio / creation_time."""
    ff, fp = require_ffmpeg()
    cmd = [
        fp, "-v", "error",
        "-show_entries", "format=duration,bit_rate:format_tags=creation_time",
        "-show_entries", "stream=codec_type,width,height,r_frame_rate,avg_frame_rate,codec_name,pix_fmt,color_transfer,bit_rate:stream_tags=rotate:stream_side_data=rotation",
        "-of", "json", path,
    ]
    rc, out, err = run_cmd(cmd, timeout=60)
    if rc != 0:
        raise RuntimeError(f"无法读取视频信息: {os.path.basename(path)} — {err.strip()[:200]}")
    data = json.loads(out.decode("utf-8", errors="ignore") or "{}")
    fmt = data.get("format") or {}
    try:
        dur = float(fmt.get("duration") or 0.0)
    except Exception:
        dur = 0.0
    creation = (fmt.get("tags") or {}).get("creation_time")
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None) or {}
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    raw_w, raw_h = int(v.get("width") or 1920), int(v.get("height") or 1080)
    rot = 0
    try:
        if (v.get("tags") or {}).get("rotate") is not None:
            rot = int(round(float(v["tags"]["rotate"])))
    except Exception:
        pass
    for sd in v.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rot = int(round(float(sd["rotation"])))
            except Exception:
                pass
            break
    if abs(rot) % 180 == 90:
        disp_w, disp_h = raw_h, raw_w
    else:
        disp_w, disp_h = raw_w, raw_h
    fps = _parse_fps(v.get("r_frame_rate") or v.get("avg_frame_rate"))
    trc = (v.get("color_transfer") or "").lower()
    bitrate = 0
    try:
        bitrate = int(float(v.get("bit_rate") or 0))
    except Exception:
        bitrate = 0
    if bitrate <= 0:
        try:
            fmt_br = int(float(fmt.get("bit_rate") or 0))
        except Exception:
            fmt_br = 0
        audio_br = 0
        for st in streams:
            if st.get("codec_type") == "audio":
                try:
                    audio_br += int(float(st.get("bit_rate") or 0))
                except Exception:
                    pass
        bitrate = max(0, fmt_br - audio_br) if fmt_br else 0
    return {
        "bitrate": bitrate,
        "duration": dur, "creation_time": creation, "has_audio": has_audio,
        "width": raw_w, "height": raw_h, "display_width": disp_w, "display_height": disp_h,
        "rotation": rot, "orientation": "portrait" if disp_h > disp_w else "landscape",
        "fps": fps, "codec": v.get("codec_name"), "pix_fmt": v.get("pix_fmt"),
        "hdr": "hlg" if trc == "arib-std-b67" else ("pq" if trc == "smpte2084" else "sdr"),
    }


def infer_start_ts(filename, creation_time, tz_offset=8.0, fallback_ts=None):
    """Infer absolute clip start (epoch seconds UTC) from filename VID_YYYYMMDD_HHMMSS or creation_time."""
    m = _NAME_TS_RE.search(os.path.basename(filename))
    local_tz = datetime.timezone(datetime.timedelta(hours=float(tz_offset)))
    if m:
        try:
            dt = datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=local_tz)
            return dt.timestamp(), "filename"
        except Exception:
            pass
    if creation_time:
        try:
            dt = datetime.datetime.fromisoformat(creation_time.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.timestamp(), "metadata"
        except Exception:
            pass
    return fallback_ts, "fallback"


def extract_frame_png(path, t, vf=None, timeout=60):
    """Grab one frame as PIL RGB image (BMP through ffmpeg pipe: internal encoder, no zlib needed)."""
    ff, fp = require_ffmpeg()
    cmd = [ff, "-v", "error", "-ss", f"{max(0.0, float(t)):.3f}", "-i", path, "-frames:v", "1"]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-f", "image2pipe", "-vcodec", "bmp", "-"]
    rc, out, err = run_cmd(cmd, timeout=timeout)
    if rc != 0 or not out:
        raise RuntimeError(f"视频取帧失败: {err.strip()[:200]}")
    return Image.open(io.BytesIO(out)).convert("RGB")


def extract_canvas_frame(path, t, orientation):
    """Frame fitted to the HUD canvas (cover-fit + black pad, same as render pipeline)."""
    W, H = CANVAS[orientation]
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
          f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    return extract_frame_png(path, t, vf=vf)


def _fps_str(fps):
    fps = float(fps)
    return str(int(round(fps))) if abs(fps - round(fps)) < 1e-3 else f"{fps:.3f}"


def _is_android_runtime():
    return bool(sys.platform == "android" or os.environ.get("ANDROID_ARGUMENT") or os.environ.get("ANDROID_PRIVATE"))


def _x264_preset(W, H):
    """Software x264 preset tuned for mobile SoCs (speed first, target bitrate kept)."""
    if _is_android_runtime():
        # Hardware-less x264: superfast is ~2x faster than veryfast at the same target bitrate,
        # which matters most on phone SoCs (especially 4K / native output).
        return "superfast"
    return "medium"


def _encode_segment(out_path, W, H, fps, bitrate, frames_iter, total_frames,
                    video_input=None, duration=None, has_audio=False, gain_db=0.0,
                    progress_cb=None, cancel=None, label="", desniff=False,
                    overlay_rate=None, seg_progress=None, raw_size=None):
    """Encode one H.264/AAC segment.

    overlay_rate=None: frames_iter yields one full RGBA frame per output frame (intro cards).
    overlay_rate=1.0 : frames_iter yields RGBA overlays at that rate and ffmpeg's overlay
                       filter repeats each overlay over the 30fps background stream. Python
                       then only renders ~1 overlay/second instead of 30 full 4K frames/s.
    """
    ff, _ = require_ffmpeg()
    preset = _x264_preset(W, H)
    ov_rate = float(overlay_rate) if overlay_rate else float(fps)
    cmd = [ff, "-y", "-loglevel", "error"]
    if overlay_rate is not None:
        cmd += ["-nostats", "-progress", "pipe:1"]
    if video_input:
        cmd += ["-i", video_input]
        cmd += ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", _fps_str(ov_rate), "-i", "pipe:0"]
        if not has_audio:
            cmd += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        fc = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,"
              f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={_fps_str(fps)}[bg];")
        if overlay_rate is not None:
            fc += "[bg][1:v]overlay=0:0:format=auto:repeatlast=1[v];"
        else:
            fc += "[bg][1:v]overlay=0:0:format=auto[v];"
        if has_audio:
            if desniff:
                fc += ("[0:a:0]asplit=3[a_low][a_hi][a_det];[a_low]lowpass=f=250[low];"
                       "[a_hi]highpass=f=250[hi];[a_det]highpass=f=900[det];"
                       "[hi][det]sidechaincompress=threshold=0.004:ratio=20:attack=2:release=220:knee=2.8[hi_ducked];"
                       f"[low][hi_ducked]amix=inputs=2:normalize=0,volume={gain_db:.2f}dB,"
                       "alimiter=level=disabled:limit=0.85[a]")
            else:
                fc += f"[0:a:0]volume={gain_db:.2f}dB,alimiter=level=disabled:limit=0.85[a]"
        else:
            fc += "[2:a]anull[a]"
        maps = ["-map", "[v]", "-map", "[a]"]
    else:
        rw, rh = (int(raw_size[0]), int(raw_size[1])) if raw_size else (W, H)
        cmd += ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{rw}x{rh}", "-r", _fps_str(fps), "-i", "pipe:0"]
        cmd += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        if (rw, rh) != (W, H):
            # intro card is drawn at design resolution and upscaled by ffmpeg (fast bilinear)
            fc = f"[0:v]scale={W}:{H}:flags=bilinear,format=yuv420p[v]"
        else:
            fc = "[0:v]format=yuv420p[v]"
        maps = ["-map", "[v]", "-map", "1:a"]
    cmd += ["-filter_complex", fc, *maps,
            "-c:v", "libx264", "-preset", preset, "-b:v", str(bitrate), "-pix_fmt", "yuv420p",
            "-threads", "0",
            "-r", _fps_str(fps), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart"]
    if duration:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += [out_path]

    logf = tempfile.TemporaryFile()
    use_prog = overlay_rate is not None and seg_progress is not None
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE if use_prog else subprocess.DEVNULL,
                            stderr=logf, creationflags=_NO_WINDOW if os.name == "nt" else 0)
    reader = None
    if use_prog:
        def _reader():
            last = -1
            buf = b""
            try:
                while True:
                    chunk = proc.stdout.read(1024)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        line = line.strip()
                        if line.startswith(b"out_time_us=") or line.startswith(b"out_time_ms="):
                            try:
                                us = int(line.split(b"=", 1)[1])
                                done = int(round(us / 1000000.0 * fps))
                                done = max(0, min(int(total_frames), done))
                                if done != last:
                                    last = done
                                    seg_progress(done, total_frames, label)
                            except Exception:
                                pass
            except Exception:
                pass
        reader = threading.Thread(target=_reader, daemon=True)
        reader.start()
    done = 0
    try:
        for fr in frames_iter:
            if cancel is not None and cancel.is_set():
                raise RenderCancelled()
            if fr.mode != "RGBA":
                fr = fr.convert("RGBA")
            _want = (int(raw_size[0]), int(raw_size[1])) if (raw_size and overlay_rate is None and not video_input) else (W, H)
            if fr.size != _want:
                fr = fr.resize(_want, Image.Resampling.BILINEAR)
            try:
                proc.stdin.write(fr.tobytes())
            except (BrokenPipeError, OSError):
                break
            done += 1
            if progress_cb and overlay_rate is None:
                progress_cb(done, total_frames, label)
    except RenderCancelled:
        try:
            proc.stdin.close()
        except Exception:
            pass
        proc.kill()
        proc.wait()
        logf.close()
        raise
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
    rc = proc.wait()
    if reader is not None:
        try:
            reader.join(timeout=2.0)
        except Exception:
            pass
    if rc != 0:
        logf.seek(0)
        msg = logf.read().decode("utf-8", errors="ignore").strip()[-600:]
        logf.close()
        raise RuntimeError(f"ffmpeg 编码失败（{label}）: {msg}")
    logf.close()
    if use_prog:
        try:
            seg_progress(total_frames, total_frames, label)
        except Exception:
            pass
    return done


def render_video(fit_path, orientation, layout, weather_samples, tz_offset, clips, options,
                 out_path, progress_cb=None, cancel=None, city="", native_size=None):
    """Render the whole vlog: optional firefly intro card + body clip(s) with draggable HUD.

    clips: [{"path","name","duration","start_ts","has_audio","fps"}]
    options: {"intro_card": bool, "intro_seconds": float, "gain_db": float, "bitrate": str}
    progress_cb(done_frames, total_frames, label)
    Returns out_path.
    """
    ff, _ = require_ffmpeg()
    if not clips:
        raise RuntimeError("项目中没有视频片段。")
    if native_size:
        nw, nh = int(native_size[0]), int(native_size[1])
        if orientation == "portrait" and nw > nh:
            nw, nh = nh, nw
        elif orientation == "landscape" and nh > nw:
            nw, nh = nh, nw
        native_size = (nw - nw % 2, nh - nh % 2)
    scene = Scene(fit_path, orientation, layout, weather_samples, tz_offset, city=city,
                  native_size=native_size)
    W, H = scene.W, scene.H
    fps = float(options.get("fps") or clips[0].get("fps") or 30.0)
    if fps <= 1:
        fps = 30.0
    bitrate = str(options.get("bitrate") or ("16M" if orientation == "portrait" else "20M"))
    if bitrate.strip().lower() in ("source", "src", "original"):
        # follow the source clip's own video bitrate (no manual number needed)
        src_bps = 0
        for c in clips:
            try:
                src_bps = max(src_bps, int(c.get("bitrate") or 0))
            except Exception:
                pass
        if src_bps >= 100000:
            bitrate = str(int(src_bps))
        else:
            bitrate = "16M" if orientation == "portrait" else "20M"
    elif native_size:
        # follow source resolution: scale the target bitrate by sqrt(pixel ratio) (4K ≈ ×2)
        try:
            raw = bitrate.strip().upper()
            mult = 1.0
            if raw.endswith("K"):
                mult = 1.0 / 1000.0
                num = float(raw[:-1]) * mult
            else:
                num = float(raw.replace("MBPS", "").replace("M", ""))
            design_px = float(scene.design_w * scene.design_h)
            factor = max(1.0, math.sqrt((W * H) / design_px))
            bitrate = f"{max(1, int(round(num * factor)))}M"
        except Exception:
            pass
    gain_db = float(options.get("gain_db", 0.0))
    intro_sec = float(options.get("intro_seconds", 3.5)) if options.get("intro_card") else 0.0
    intro_sec = max(0.0, min(8.0, intro_sec))

    out_abs = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    workdir = tempfile.mkdtemp(prefix="svs_render_")
    segs = []
    try:
        plan = []
        if intro_sec > 0:
            plan.append(("intro", None, int(round(intro_sec * fps))))
        for ci, c in enumerate(clips):
            nf = max(1, int(math.ceil(float(c["duration"]) * fps)))
            plan.append(("body", ci, nf))
        total_frames = sum(p[2] for p in plan)
        done_base = 0

        for kind, ci, nf in plan:
            seg_path = os.path.join(workdir, f"seg_{len(segs):02d}.mp4")
            if kind == "intro":
                label = f"轨迹开场卡 {intro_sec:.1f}s"
                frames = scene.card_frames(intro_sec, fps)
                dur = intro_sec
                counter = {"n": 0}

                def cb(done, total, lab, base=done_base, counter=counter):
                    if progress_cb:
                        progress_cb(base + counter["n"], total_frames, lab)

                def wrapped(frames=frames, counter=counter):
                    for f in frames:
                        counter["n"] += 1
                        yield f

                _encode_segment(seg_path, W, H, fps, bitrate, wrapped(), nf, video_input=None,
                                duration=dur, progress_cb=cb, cancel=cancel, label=label,
                                raw_size=(scene.design_w, scene.design_h))
            else:
                c = clips[ci]
                label = f"正片 {ci + 1}/{len(clips)} {c['name']}"
                start_ts = float(c["start_ts"])
                dur = float(c["duration"])

                def gen(start_ts=start_ts, nf=nf, fps=fps, dur=dur):
                    # HUD values update at 1 Hz (FIT sample rate): emit one overlay per second and
                    # let ffmpeg's overlay filter repeat it over the 30 fps background stream.
                    n_ov = max(1, int(math.ceil(nf / float(fps))))
                    for si in range(n_ov):
                        if cancel is not None and cancel.is_set():
                            raise RenderCancelled()
                        tau = min(float(si), max(0.0, dur - 0.02))
                        overlay, _st = scene.render_frame(start_ts, tau)
                        yield overlay

                def seg_cb(done_n, total_n, lab, base=done_base):
                    if progress_cb:
                        progress_cb(base + done_n, total_frames, lab)

                _encode_segment(seg_path, W, H, fps, bitrate, gen(), nf, video_input=c["path"],
                                duration=dur, has_audio=bool(c.get("has_audio")), gain_db=gain_db,
                                progress_cb=None, seg_progress=seg_cb, cancel=cancel, label=label,
                                desniff=bool(options.get("desniff", True)), overlay_rate=1.0)
            segs.append(seg_path)
            done_base += nf

        if len(segs) == 1:
            if os.path.exists(out_abs):
                os.remove(out_abs)
            try:
                os.replace(segs[0], out_abs)
            except OSError:
                # os.replace fails with WinError 17 when temp dir (C:) and output (D:/E:) are on different drives
                shutil.copyfile(segs[0], out_abs)
                try:
                    os.remove(segs[0])
                except OSError:
                    pass
        else:
            list_path = os.path.join(workdir, "concat.txt")
            with open(list_path, "w", encoding="utf-8") as f:
                for p in segs:
                    sp = os.path.abspath(p).replace("\\", "/").replace("'", "'\\''")
                    f.write(f"file '{sp}'\n")
            rc, out, err = run_cmd([ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                                    "-i", list_path, "-c", "copy", "-movflags", "+faststart", out_abs],
                                   timeout=180)
            if rc != 0:
                raise RuntimeError(f"分段合并失败: {err.strip()[-400:]}")
        if progress_cb:
            progress_cb(total_frames, total_frames, "完成")
        return out_abs
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
