"""Sports Vlog Studio - core FIT parsing & drawing helpers.

Fonts, FIT -> 1 Hz table resampling, GPS projection, shadow text and marker
compositing are adapted from the MIT-licensed `sports-vlog-editor` scripts
(render_hud.py / make_cover.py) so the desktop app renders the exact same look.
"""

import datetime
import math
import os
import sys

import fitparse
from PIL import Image, ImageDraw, ImageFilter, ImageFont

LANCZOS = getattr(Image, "Resampling", Image).LANCZOS

EN_FONT_CANDIDATES = [
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/SFNS.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/system/fonts/RobotoCondensed-Bold.ttf",
    "/system/fonts/Roboto-Bold.ttf",
    "/system/fonts/Roboto-Regular.ttf",
]
CN_FONT_CANDIDATES = [
    ("C:/Windows/Fonts/msyhbd.ttc", 0),
    ("C:/Windows/Fonts/msyh.ttc", 0),
    ("C:/Windows/Fonts/simhei.ttf", 0),
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", 2),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
    ("/system/fonts/NotoSansCJK-Bold.ttc", 0),
    ("/system/fonts/NotoSansCJK-Regular.ttc", 0),
]

# Runtime-injected font files (filled by the Android bootstrap with bundled assets).
EXTRA_CN_FONTS = []
EXTRA_EN_FONTS = []

_FONT_CACHE = {}


def _fonts_dir():
    root = os.environ.get("WINDIR", "C:/Windows")
    return os.path.join(root, "Fonts")


def load_font(size):
    size = max(6, int(round(size)))
    key = ("en", size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    cands = list(EXTRA_EN_FONTS) + [os.path.join(_fonts_dir(), "arialbd.ttf"), os.path.join(_fonts_dir(), "arial.ttf")] + EN_FONT_CANDIDATES
    font = None
    for p in cands:
        if os.path.exists(p):
            try:
                font = ImageFont.truetype(p, size)
                break
            except Exception:
                continue
    if font is None:
        try:
            font = ImageFont.load_default(size)
        except Exception:
            font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def load_cn_font(size, bold=True):
    size = max(6, int(round(size)))
    key = ("cn", size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    fd = _fonts_dir()
    cands = [(p, 0) for p in EXTRA_CN_FONTS] + [(os.path.join(fd, "msyhbd.ttc"), 0), (os.path.join(fd, "msyh.ttc"), 0),
             (os.path.join(fd, "simhei.ttf"), 0)] + CN_FONT_CANDIDATES
    font = None
    for p, idx in cands:
        if os.path.exists(p):
            try:
                font = ImageFont.truetype(p, size, index=idx if bold else 0)
                break
            except Exception:
                try:
                    font = ImageFont.truetype(p, size)
                    break
                except Exception:
                    continue
    if font is None:
        font = load_font(size)
    _FONT_CACHE[key] = font
    return font


def parse_iso_utc(iso_str):
    if not iso_str:
        return None
    dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def load_fit_records(fit_path, end_utc=None):
    """Load FIT records, resample to 1 Hz table, compute smoothed telemetry + sensor flags."""
    fit = fitparse.FitFile(fit_path)
    raw = []
    has_hr = has_power = has_air_power = has_cad = has_temp = has_hum = False

    for m in fit.get_messages("record"):
        d = m.get_values()
        ts = d.get("timestamp")
        if ts is None:
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=datetime.timezone.utc)
        if end_utc is not None and ts > end_utc:
            continue
        lat = d.get("position_lat")
        lon = d.get("position_long")
        if lat is None or lon is None:
            continue

        alt = d.get("enhanced_altitude")
        if alt is None:
            alt = d.get("altitude")
        spd = d.get("enhanced_speed")
        if spd is None:
            spd = d.get("speed")

        hr = d.get("heart_rate")
        if hr is not None and hr > 0:
            has_hr = True

        pwr = d.get("Power") if d.get("Power") is not None else d.get("power")
        if pwr is not None and float(pwr) > 0:
            has_power = True

        air = d.get("Air Power") if d.get("Air Power") is not None else d.get("air_power")
        if air is not None and float(air) > 0:
            has_air_power = True

        cad_raw = d.get("cadence")
        frac_cad = d.get("fractional_cadence") or 0.0
        cad_spm = int(round((float(cad_raw) + float(frac_cad)) * 2.0)) if cad_raw is not None and cad_raw > 0 else 0
        if cad_spm > 0:
            has_cad = True

        temp = d.get("Stryd Temperature") if d.get("Stryd Temperature") is not None else d.get("temperature")
        if temp is not None:
            has_temp = True

        hum = d.get("Stryd Humidity") if d.get("Stryd Humidity") is not None else d.get("humidity")
        if hum is not None:
            has_hum = True

        raw.append({
            "ts": ts, "t": ts.timestamp(),
            "dist": float(d.get("distance") or 0.0),
            "alt": float(alt if alt is not None else 0.0),
            "speed": float(spd if spd is not None else 0.0),
            "hr": int(hr or 0), "cad": cad_spm,
            "lat": lat * (180.0 / 2 ** 31), "lon": lon * (180.0 / 2 ** 31),
            "temp": temp, "hum": hum,
            "power": float(pwr or 0.0), "air_power": float(air or 0.0),
        })

    if not raw:
        raise RuntimeError(f"FIT 文件中没有有效的 GPS 记录: {fit_path}")

    lat_ref_cos = math.cos(math.radians(sum(r["lat"] for r in raw) / len(raw)))
    t0 = int(raw[0]["t"])
    t1 = int(end_utc.timestamp()) if end_utc is not None else int(raw[-1]["t"])
    t1 = max(t0, min(t1, int(raw[-1]["t"])))

    sec_table = []
    idx = 0
    n = len(raw)
    last_temp = next((int(round(r["temp"])) for r in raw if r["temp"] is not None), None)
    last_hum = next((int(round(r["hum"])) for r in raw if r["hum"] is not None), None)

    for ts_sec in range(t0, t1 + 1):
        while idx + 1 < n and abs(raw[idx + 1]["t"] - ts_sec) <= abs(raw[idx]["t"] - ts_sec):
            idx += 1
        r = raw[idx]
        if r["temp"] is not None:
            last_temp = int(round(r["temp"]))
        if r["hum"] is not None:
            last_hum = int(round(r["hum"]))
        sec_table.append({
            "ts_sec": ts_sec, "dist": r["dist"], "alt": r["alt"], "speed": r["speed"],
            "hr": r["hr"], "cad": r["cad"], "lat": r["lat"], "lon": r["lon"],
            "temp": last_temp, "hum": last_hum, "power": r["power"], "air_power": r["air_power"],
        })

    m_len = len(sec_table)
    for i in range(m_len):
        lo = max(0, i - 1)
        hi = min(m_len - 1, i + 1)
        avg_spd = sum(sec_table[j]["speed"] for j in range(lo, hi + 1)) / (hi - lo + 1)
        sec_table[i]["pace_speed"] = avg_spd
        sec_table[i]["pace_sec"] = min(1800.0, 1000.0 / avg_spd) if avg_spd > 0.6 else 0.0

        pwr = sec_table[i]["power"]
        air = sec_table[i]["air_power"]
        sec_table[i]["wind_pct"] = (100.0 * air / pwr) if pwr > 10.0 else 0.0

        slo = max(0, i - 5)
        shi = min(m_len - 1, i + 5)
        dd = sec_table[shi]["dist"] - sec_table[slo]["dist"]
        da = sec_table[shi]["alt"] - sec_table[slo]["alt"]
        slope = (100.0 * da / dd) if dd >= 5.0 else 0.0
        sec_table[i]["slope"] = max(-15.0, min(15.0, slope))

        hlo = max(0, i - 2)
        hhi = min(m_len - 1, i + 2)
        dx = (sec_table[hhi]["lon"] - sec_table[hlo]["lon"]) * lat_ref_cos
        dy = -(sec_table[hhi]["lat"] - sec_table[hlo]["lat"])
        if abs(dx) + abs(dy) > 1e-9:
            sec_table[i]["angle"] = math.atan2(dy, dx)
        else:
            sec_table[i]["angle"] = sec_table[i - 1]["angle"] if i > 0 else 0.0

    caps = {
        "has_hr": has_hr, "has_power": has_power, "has_wind": has_power and has_air_power,
        "has_cad": has_cad, "has_temp": has_temp, "has_hum": has_hum, "lat_ref_cos": lat_ref_cos,
    }
    return sec_table, t0, t1, caps


def project_points(sec_table, box, lat_ref_cos=None):
    """Project (lat, lon) points into (x0, y0, x1, y1) preserving geographic aspect."""
    if lat_ref_cos is None:
        lat_ref_cos = math.cos(math.radians(sum(r["lat"] for r in sec_table) / len(sec_table)))
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    xs = [r["lon"] * lat_ref_cos for r in sec_table]
    ys = [-r["lat"] for r in sec_table]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 1e-6)
    span_y = max(max_y - min_y, 1e-6)
    scale = min(w / span_x, h / span_y)
    ox = x0 + (w - span_x * scale) / 2.0
    oy = y0 + (h - span_y * scale) / 2.0
    return [(ox + (x - min_x) * scale, oy + (y - min_y) * scale) for x, y in zip(xs, ys)]


def draw_shadow_text(draw, pos, text, font, fill=(255, 255, 255, 255), anchor="la", shadow=(0, 0, 0, 195)):
    x, y = pos
    draw.text((x + 2, y + 2), text, font=font, fill=shadow, anchor=anchor)
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)


def make_firefly_sprite(radius=84):
    """2x supersampled cyan-green / mint firefly glow sprite."""
    size = radius * 2 + 1
    sprite = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(sprite)
    c = radius
    d.ellipse((c - 44, c - 44, c + 44, c + 44), fill=(34, 227, 212, 150))
    d.ellipse((c - 24, c - 24, c + 24, c + 24), fill=(120, 255, 225, 230))
    sprite = sprite.filter(ImageFilter.GaussianBlur(radius=14))
    d2 = ImageDraw.Draw(sprite)
    d2.ellipse((c - 12, c - 12, c + 12, c + 12), fill=(220, 255, 245, 255))
    d2.ellipse((c - 6, c - 6, c + 6, c + 6), fill=(255, 255, 255, 255))
    return sprite


def lerp_angle(a0, a1, u):
    diff = (a1 - a0 + math.pi) % (2.0 * math.pi) - math.pi
    return a0 + diff * u


def composite_live_marker_3x(
    frame, prev_xy, cur_xy, angle,
    fg_fill=(255, 255, 255, 240), stroke_width=4.0,
    halo_fill=(88, 232, 182, 215), halo_r=15,
    arrow_len=9, arrow_wing=7, arrow_tail=3, scale=3,
):
    """Composite a supersampled live track tip, halo and directional arrow onto `frame` (in place)."""
    px0, py0 = prev_xy
    px, py = cur_xy
    pad = int(math.ceil(max(halo_r, arrow_len) + stroke_width + 6))
    x0 = max(0, int(math.floor(min(px0, px))) - pad)
    y0 = max(0, int(math.floor(min(py0, py))) - pad)
    x1 = min(frame.width, int(math.ceil(max(px0, px))) + pad)
    y1 = min(frame.height, int(math.ceil(max(py0, py))) + pad)
    pw, ph = x1 - x0, y1 - y0
    if pw <= 0 or ph <= 0:
        return

    patch = Image.new("RGBA", (pw * scale, ph * scale), (0, 0, 0, 0))
    pd = ImageDraw.Draw(patch)
    hx0, hy0 = (px0 - x0) * scale, (py0 - y0) * scale
    hx, hy = (px - x0) * scale, (py - y0) * scale
    if abs(px - px0) > 0.01 or abs(py - py0) > 0.01:
        pd.line([(hx0, hy0), (hx, hy)], fill=fg_fill, width=max(1, int(round(stroke_width * scale))))
    hr = halo_r * scale
    pd.ellipse((hx - hr, hy - hr, hx + hr, hy + hr), fill=halo_fill)
    tip = (hx + math.cos(angle) * arrow_len * scale, hy + math.sin(angle) * arrow_len * scale)
    lw = (hx + math.cos(angle + 2.4) * arrow_wing * scale, hy + math.sin(angle + 2.4) * arrow_wing * scale)
    rw = (hx + math.cos(angle - 2.4) * arrow_wing * scale, hy + math.sin(angle - 2.4) * arrow_wing * scale)
    tail = (hx - math.cos(angle) * arrow_tail * scale, hy - math.sin(angle) * arrow_tail * scale)
    pd.polygon([tip, lw, tail, rw], fill=(255, 255, 255, 255))
    frame.alpha_composite(patch.resize((pw, ph), LANCZOS), (x0, y0))


def app_data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "SportsVlogStudio")
    os.makedirs(d, exist_ok=True)
    return d
