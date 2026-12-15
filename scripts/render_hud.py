#!/usr/bin/env python3
"""
Generic 25/30/60 FPS Sports Telemetry HUD, Firefly GPS Intro & Title Card Renderer.
Reads any Garmin / COROS / Stryd .fit activity file and emits RGBA streams (or preview PNGs)
for both 16:9 landscape (1920x1080) and 9:16 vertical phone/action-cam portrait (1080x1920):
  - landscape:
    * --mode firefly:        640x520 RGBA overlay at fps (composite at screen (1240, 220))
    * --mode hud / standalone_hud: 780x860 RGBA dual-strip ((0, 190) & (1560, 190))
    * --mode title_card:     1920x1080 RGBA transition card
  - portrait:
    * --mode firefly:        1080x1920 RGBA dark-slate animated firefly full-route card
    * --mode hud / standalone_hud: 1080x720 RGBA top overlay (composite at screen (0, 120))
    * --mode title_card:     1080x1920 RGBA transition card
"""

import argparse
import datetime
import math
import os
import sys
import fitparse
from PIL import Image, ImageDraw, ImageFilter, ImageFont

STRIP_Y0 = 190
LEFT_W, LEFT_H = 420, 860
RIGHT_X0, RIGHT_W, RIGHT_H = 1560, 360, 860
CANVAS_W, CANVAS_H = LEFT_W + RIGHT_W, LEFT_H  # 780 x 860

EN_FONT_CANDIDATES = [
    "/System/Library/Fonts/SFNS.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

CN_FONT_CANDIDATES = [
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", 2),
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
    ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", 0),
    ("C:/Windows/Fonts/msyhbd.ttc", 0),
    ("C:/Windows/Fonts/msyh.ttc", 0),
]


def load_font(size):
    for p in EN_FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def load_cn_font(size, bold=True):
    for p, idx in CN_FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                use_idx = idx if bold else 0
                return ImageFont.truetype(p, size, index=use_idx)
            except Exception:
                try:
                    return ImageFont.truetype(p, size)
                except Exception:
                    continue
    return load_font(size)


def parse_iso_utc(iso_str):
    if not iso_str:
        return None
    dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def load_fit_records(fit_path, end_utc=None):
    """Load FIT records, resample to 1 Hz table, and compute smoothed telemetry + sensor flags."""
    fit = fitparse.FitFile(fit_path)
    raw = []
    has_hr = False
    has_power = False
    has_air_power = False
    has_cad = False
    has_temp = False
    has_hum = False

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
            "ts": ts,
            "t": ts.timestamp(),
            "dist": float(d.get("distance") or 0.0),
            "alt": float(alt if alt is not None else 0.0),
            "speed": float(spd if spd is not None else 0.0),
            "hr": int(hr or 0),
            "cad": cad_spm,
            "lat": lat * (180.0 / 2**31),
            "lon": lon * (180.0 / 2**31),
            "temp": temp,
            "hum": hum,
            "power": float(pwr or 0.0),
            "air_power": float(air or 0.0),
        })

    if not raw:
        raise RuntimeError(f"No valid GPS records found in {fit_path} before {end_utc}.")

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
            "ts_sec": ts_sec,
            "dist": r["dist"],
            "alt": r["alt"],
            "speed": r["speed"],
            "hr": r["hr"],
            "cad": r["cad"],
            "lat": r["lat"],
            "lon": r["lon"],
            "temp": last_temp,
            "hum": last_hum,
            "power": r["power"],
            "air_power": r["air_power"],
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
        "has_hr": has_hr,
        "has_power": has_power,
        "has_wind": has_power and has_air_power,
        "has_cad": has_cad,
        "has_temp": has_temp,
        "has_hum": has_hum,
        "lat_ref_cos": lat_ref_cos,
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


def draw_flat_km(canvas, cx, cy, cur_km, f_num, f_unit):
    """Draw a clean flat continuous 'XX.XX km' counter centered at (cx, cy)."""
    num_str = f"{cur_km:.2f}"
    unit_str = " km"
    d = ImageDraw.Draw(canvas)
    num_w = d.textbbox((0, 0), num_str, font=f_num)[2]
    unit_w = d.textbbox((0, 0), unit_str, font=f_unit)[2]
    x0 = cx - (num_w + unit_w) / 2.0
    draw_shadow_text(d, (x0, cy), num_str, f_num, fill=(245, 255, 252, 255), anchor="lm", shadow=(0, 0, 0, 195))
    draw_shadow_text(d, (x0 + num_w, cy + 12), unit_str, f_unit, fill=(120, 245, 222, 245), anchor="lm", shadow=(0, 0, 0, 195))


def render_firefly_frames(sec_table, lat_ref_cos, duration=28.0, fps=25.0, bg_image=None):
    """Yield 640x520 RGBA frames (landscape overlay for screen (1240, 220))."""
    OUT_W, OUT_H = 640, 520
    SS = 2
    W2, H2 = OUT_W * SS, OUT_H * SS
    pts = project_points(sec_table, (80, 80, W2 - 80, H2 - 80), lat_ref_cos=lat_ref_cos)
    n_pts = len(pts)

    f_num = load_font(84)
    f_unit = load_font(46)

    base = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    bd = ImageDraw.Draw(base)
    bd.line([(x + 4, y + 4) for x, y in pts], fill=(0, 0, 0, 120), width=10, joint="curve")
    bd.line(pts, fill=(225, 242, 244, 135), width=8, joint="curve")

    sprite = make_firefly_sprite(84)
    sr = sprite.width // 2

    total_frames = int(round(duration * fps))
    anim_start_t = min(0.5, duration * 0.05)
    anim_end_t = max(anim_start_t + 0.5, duration - min(2.5, duration * 0.12))

    for fi in range(total_frames):
        t = fi / fps
        if t <= anim_start_t:
            p = 0.0
        elif t >= anim_end_t:
            p = 1.0
        else:
            p = (t - anim_start_t) / (anim_end_t - anim_start_t)

        f_idx = p * (n_pts - 1)
        i0 = int(f_idx)
        i1 = min(n_pts - 1, i0 + 1)
        frac = f_idx - i0
        hx = pts[i0][0] * (1.0 - frac) + pts[i1][0] * frac
        hy = pts[i0][1] * (1.0 - frac) + pts[i1][1] * frac

        frame2x = base.copy()
        glow_layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow_layer)

        if i0 >= 1:
            traversed = pts[: i0 + 1] + [(hx, hy)]
            gd.line(traversed, fill=(34, 227, 212, 95), width=24, joint="curve")
            gd.line(traversed, fill=(88, 240, 198, 245), width=9, joint="curve")

            tail = traversed[-min(len(traversed), 360):]
            steps = 4
            for s in range(steps):
                seg_start = int(len(tail) * s / steps)
                seg_end = int(len(tail) * (s + 1) / steps) + 1
                sub = tail[seg_start:seg_end]
                if len(sub) >= 2:
                    alpha = int(140 + 115 * (s + 1) / steps)
                    gd.line(sub, fill=(215, 255, 245, alpha), width=10 + s * 2, joint="curve")

        if 0.01 < p < 1.0:
            for k in range(3):
                back_idx = max(0, i0 - (k + 1) * 18)
                px, py = pts[back_idx]
                jx = math.sin(fi * 0.45 + k * 2.1) * 9.0
                jy = math.cos(fi * 0.37 + k * 1.7) * 9.0
                a = int(140 + 80 * math.sin(fi * 0.5 + k))
                gd.ellipse((px + jx - 5, py + jy - 5, px + jx + 5, py + jy + 5),
                           fill=(180, 255, 238, max(40, min(255, a))))

        frame2x = Image.alpha_composite(frame2x, glow_layer)

        if p >= 1.0:
            pulse = 0.78 + 0.22 * math.sin((t - anim_end_t) * 4.0)
            sp = sprite.copy()
            r_ch, g_ch, b_ch, a_ch = sp.split()
            a_ch = a_ch.point(lambda v: int(v * pulse))
            sp = Image.merge("RGBA", (r_ch, g_ch, b_ch, a_ch))
            frame2x.alpha_composite(sp, (int(hx - sr), int(hy - sr)))
        else:
            frame2x.alpha_composite(sprite, (int(hx - sr), int(hy - sr)))

        cur_km = (sec_table[i0]["dist"] * (1.0 - frac) + sec_table[i1]["dist"] * frac) / 1000.0
        draw_flat_km(frame2x, W2 // 2, int(H2 * 0.57), cur_km, f_num, f_unit)

        out_box = frame2x.resize((OUT_W, OUT_H), Image.Resampling.LANCZOS)
        if bg_image is not None:
            comp = bg_image.convert("RGBA")
            comp.alpha_composite(out_box, (1240, 220))
            yield comp
        else:
            yield out_box


LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


class SupersampledMinimap:
    """Renders GPS routes at 3x resolution and caches a LANCZOS-downsampled 1x layer."""

    def __init__(
        self,
        width,
        height,
        pts_map,
        bg_fill,
        bg_width,
        fg_fill,
        fg_width,
        shadow_fill=(0, 0, 0, 110),
        shadow_width=None,
        scale=3,
    ):
        self.size = (width, height)
        self.scale = scale
        self.pts_1x = pts_map
        self.pts_hi = [(x * scale, y * scale) for x, y in pts_map]
        self.fg_fill = fg_fill
        self.fg_width_1x = fg_width
        self.fg_w_hi = max(1, int(round(fg_width * scale)))

        self.buf_hi = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
        self.draw_hi = ImageDraw.Draw(self.buf_hi)

        sh_w_hi = max(1, int(round((shadow_width if shadow_width is not None else bg_width + 2.0) * scale)))
        bg_w_hi = max(1, int(round(bg_width * scale)))
        self.draw_hi.line(
            [(x + scale, y + scale) for x, y in self.pts_hi],
            fill=shadow_fill,
            width=sh_w_hi,
            joint="curve",
        )
        self.draw_hi.line(self.pts_hi, fill=bg_fill, width=bg_w_hi, joint="curve")
        self.last_idx = 0
        self.buf_1x = self.buf_hi.resize(self.size, LANCZOS)

    def advance_to(self, idx):
        """Draw newly traversed segments up to `idx` onto the 3x buffer and refresh 1x cache."""
        if idx > self.last_idx:
            self.draw_hi.line(
                self.pts_hi[self.last_idx : idx + 1],
                fill=self.fg_fill,
                width=self.fg_w_hi,
                joint="curve",
            )
            self.last_idx = idx
            self.buf_1x = self.buf_hi.resize(self.size, LANCZOS)


def composite_live_marker_3x(
    frame,
    prev_xy,
    cur_xy,
    angle,
    fg_fill=(255, 255, 255, 240),
    stroke_width=4.5,
    halo_fill=(88, 232, 182, 200),
    halo_r=17,
    arrow_len=10,
    arrow_wing=8,
    arrow_tail=3,
    scale=3,
):
    """Composite a 3x supersampled live track tip, halo, and directional arrow onto `frame`."""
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


def render_portrait_firefly_card(sec_table, caps, duration=3.5, fps=30.0):
    """Yield 1080x1920 RGBA frames: dark-slate animated cyan-green firefly full-route intro card."""
    W, H = 1080, 1920
    S = 2
    RX0, RY0, RX1, RY1 = 100, 380, 980, 1220
    RW, RH = RX1 - RX0, RY1 - RY0
    pts = project_points(sec_table, (140, 420, 940, 1180), caps["lat_ref_cos"])
    pts_box_hi = [((x - RX0) * S, (y - RY0) * S) for x, y in pts]
    n_pts = len(pts)

    base = Image.new("RGBA", (W, H), (8, 12, 20, 255))
    base_hi = Image.new("RGBA", (RW * S, RH * S), (0, 0, 0, 0))
    ImageDraw.Draw(base_hi).line(pts_box_hi, fill=(140, 165, 170, 95), width=6 * S, joint="curve")
    base.alpha_composite(base_hi.resize((RW, RH), LANCZOS), (RX0, RY0))

    f_num = load_font(94)
    f_unit = load_font(46)
    f_sub_cn = load_cn_font(28, bold=False)
    f_sub_en = load_font(30)

    hrs = [r["hr"] for r in sec_table if r["hr"] > 0]
    temps = [r["temp"] for r in sec_table if r["temp"] is not None]
    avg_hr = int(round(sum(hrs) / len(hrs))) if hrs else None
    avg_temp = int(round(sum(temps) / len(temps))) if temps else None
    sub_pieces = [(f_sub_cn, "全程轨迹")]
    if avg_hr:
        sub_pieces += [(f_sub_en, "  ·  "), (f_sub_cn, "平均心率 "), (f_sub_en, str(avg_hr))]
    if avg_temp is not None:
        sub_pieces += [(f_sub_en, "  ·  "), (f_sub_en, f"{avg_temp}°C")]

    sprite = make_firefly_sprite(64)
    sr = sprite.width // 2

    total_frames = int(round(duration * fps))
    anim_start = min(0.25, duration * 0.08)
    anim_end = max(anim_start + 0.5, duration - min(0.55, duration * 0.16))

    for fi in range(total_frames):
        t = fi / fps
        if t <= anim_start:
            p = 0.0
        elif t >= anim_end:
            p = 1.0
        else:
            p = (t - anim_start) / (anim_end - anim_start)

        f_idx = p * (n_pts - 1)
        i0 = int(f_idx)
        i1 = min(n_pts - 1, i0 + 1)
        frac = f_idx - i0
        hx = pts[i0][0] * (1.0 - frac) + pts[i1][0] * frac
        hy = pts[i0][1] * (1.0 - frac) + pts[i1][1] * frac

        frame = base.copy()
        d = ImageDraw.Draw(frame)

        if i0 >= 1:
            hx_hi, hy_hi = (hx - RX0) * S, (hy - RY0) * S
            trav_hi = pts_box_hi[: i0 + 1] + [(hx_hi, hy_hi)]
            glow_hi = Image.new("RGBA", (RW * S, RH * S), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_hi)
            gd.line(trav_hi, fill=(34, 227, 212, 95), width=16 * S, joint="curve")
            gd.line(trav_hi, fill=(88, 240, 198, 245), width=6 * S, joint="curve")
            frame.alpha_composite(glow_hi.resize((RW, RH), LANCZOS), (RX0, RY0))
            d = ImageDraw.Draw(frame)

        frame.alpha_composite(sprite, (int(hx - sr), int(hy - sr)))

        cur_km = (sec_table[i0]["dist"] * (1.0 - frac) + sec_table[i1]["dist"] * frac) / 1000.0
        num_str = f"{cur_km:.2f}"
        unit_str = " KM"
        nw = d.textbbox((0, 0), num_str, font=f_num)[2]
        uw = d.textbbox((0, 0), unit_str, font=f_unit)[2]
        x0 = (W - (nw + uw)) / 2.0
        draw_shadow_text(d, (x0, 1300), num_str, f_num, fill=(245, 255, 252, 255), anchor="lm")
        draw_shadow_text(d, (x0 + nw, 1314), unit_str, f_unit, fill=(79, 244, 210, 245), anchor="lm")

        tot_sub_w = sum(d.textbbox((0, 0), txt, font=fnt)[2] for fnt, txt in sub_pieces)
        sx = (W - tot_sub_w) / 2.0
        for fnt, txt in sub_pieces:
            draw_shadow_text(d, (sx, 1410), txt, fnt, fill=(195, 220, 215, 230), anchor="lm")
            sx += d.textbbox((0, 0), txt, font=fnt)[2]

        fade = min(0.35, duration * 0.15)
        alpha_mul = 1.0
        if t < fade:
            alpha_mul = t / fade
        elif t > duration - fade:
            alpha_mul = max(0.0, (duration - t) / fade)
        if alpha_mul < 0.999:
            dark = Image.new("RGBA", (W, H), (8, 12, 20, int((1.0 - alpha_mul) * 255)))
            frame = Image.alpha_composite(frame, dark)

        yield frame


def lerp_angle(a0, a1, u):
    diff = (a1 - a0 + math.pi) % (2.0 * math.pi) - math.pi
    return a0 + diff * u


def render_hud_strips_landscape(sec_table, t0, start_utc, duration_sec, caps, tz_offset=8.0, fps=25.0, single_sec=None):
    """Yield 780x860 RGBA landscape dual-strip frames ((0, 190) & (1560, 190))."""
    local_tz = datetime.timezone(datetime.timedelta(hours=tz_offset))
    MAP_BUF_Y = 520
    map_box_local = (25, 745 - STRIP_Y0 - MAP_BUF_Y, 290, 995 - STRIP_Y0 - MAP_BUF_Y)
    pts_map = project_points(sec_table, map_box_local, lat_ref_cos=caps["lat_ref_cos"])

    min_alt = min(r["alt"] for r in sec_table)
    max_alt = max(r["alt"] for r in sec_table)
    alt_span = max(max_alt - min_alt, 5.0)

    f_big = load_font(60)
    f_unit = load_font(30)
    f_lbl = load_font(21)
    f_tr_val = load_font(40)
    f_tr_lbl = load_font(20)
    f_env_val = load_font(34)
    f_env_lbl = load_font(19)
    f_ts = load_font(22)

    minimap = SupersampledMinimap(
        RIGHT_W,
        300,
        pts_map,
        bg_fill=(175, 185, 190, 160),
        bg_width=4.5,
        fg_fill=(255, 255, 255, 240),
        fg_width=4.5,
        shadow_fill=(0, 0, 0, 100),
        shadow_width=6.5,
        scale=3,
    )

    start_sec = int(start_utc.timestamp())
    start_idx = max(0, min(len(sec_table) - 1, start_sec - t0))
    minimap.advance_to(start_idx)

    total_frames = int(math.ceil(duration_sec * fps)) + 1
    if single_sec is not None:
        target_fi = int(round(single_sec * fps))
        t_idx = max(0, min(len(sec_table) - 1, start_sec + int(single_sec) - t0))
        minimap.advance_to(t_idx)
        frame_iter = [target_fi]
    else:
        frame_iter = range(total_frames)

    dy = -STRIP_Y0
    rx_off = LEFT_W - RIGHT_X0

    for fi in frame_iter:
        t = fi / fps
        rel_s = int(t)
        u = t - rel_s
        tu = min(1.0, u / 0.45)
        e = 1.0 - (1.0 - tu) ** 2.2

        abs_s = start_sec + rel_s
        idx0 = max(0, min(len(sec_table) - 1, abs_s - t0))
        idx1 = min(len(sec_table) - 1, idx0 + 1)
        r0, r1 = sec_table[idx0], sec_table[idx1]

        minimap.advance_to(idx0)

        frame = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
        frame.alpha_composite(minimap.buf_1x, (LEFT_W, MAP_BUF_Y))
        d = ImageDraw.Draw(frame)

        px = pts_map[idx0][0] * (1.0 - u) + pts_map[idx1][0] * u + LEFT_W
        py = pts_map[idx0][1] * (1.0 - u) + pts_map[idx1][1] * u + MAP_BUF_Y
        ang = lerp_angle(r0["angle"], r1["angle"], u)

        px0_c = pts_map[idx0][0] + LEFT_W
        py0_c = pts_map[idx0][1] + MAP_BUF_Y
        composite_live_marker_3x(
            frame,
            (px0_c, py0_c),
            (px, py),
            ang,
            fg_fill=(255, 255, 255, 240),
            stroke_width=4.5,
            halo_fill=(88, 232, 182, 200),
            halo_r=17,
            arrow_len=10,
            arrow_wing=8,
            arrow_tail=3,
            scale=3,
        )

        # --- LEFT STRIP ---
        y_slot = 265
        dist_km = (r0["dist"] * (1.0 - u) + r1["dist"] * u) / 1000.0
        dist_str = f"{dist_km:.2f}"
        draw_shadow_text(d, (75, y_slot + dy), dist_str, f_big, fill=(245, 245, 245, 255), anchor="ls")
        bx = d.textbbox((75, y_slot + dy), dist_str, font=f_big, anchor="ls")[2]
        draw_shadow_text(d, (bx + 10, y_slot + dy), "Km", f_unit, fill=(235, 235, 235, 245), anchor="ls")
        draw_shadow_text(d, (75, y_slot + 30 + dy), "Distance", f_lbl, fill=(215, 215, 215, 230), anchor="ls")

        y_slot += 135
        ps0, ps1 = r0["pace_sec"], r1["pace_sec"]
        if ps0 > 0 and ps1 > 0:
            p_sec = int(round(ps0 * (1.0 - e) + ps1 * e))
            pace_str = f"{p_sec // 60}'{p_sec % 60:02d}\""
        elif ps1 > 0:
            p_sec = int(round(ps1))
            pace_str = f"{p_sec // 60}'{p_sec % 60:02d}\""
        else:
            pace_str = "--'--\""
        draw_shadow_text(d, (75, y_slot + dy), pace_str, f_big, fill=(245, 245, 245, 255), anchor="ls")
        draw_shadow_text(d, (75, y_slot + 30 + dy), "Pace", f_lbl, fill=(215, 215, 215, 230), anchor="ls")

        if caps["has_hr"]:
            y_slot += 135
            hr_val = int(round(r0["hr"] * (1.0 - e) + r1["hr"] * e))
            hr_str = f"{hr_val}" if hr_val > 0 else "--"
            draw_shadow_text(d, (75, y_slot + dy), hr_str, f_big, fill=(245, 245, 245, 255), anchor="ls")
            bh = d.textbbox((75, y_slot + dy), hr_str, font=f_big, anchor="ls")[2]
            draw_shadow_text(d, (bh + 10, y_slot + dy), "Bpm", f_unit, fill=(235, 235, 235, 245), anchor="ls")
            draw_shadow_text(d, (75, y_slot + 30 + dy), "Heart rate", f_lbl, fill=(215, 215, 215, 230), anchor="ls")

        if caps["has_power"]:
            y_slot += 135
            pwr_val = int(round(r0["power"] * (1.0 - e) + r1["power"] * e))
            pwr_str = f"{pwr_val}" if pwr_val > 0 else "--"
            draw_shadow_text(d, (75, y_slot + dy), pwr_str, f_big, fill=(245, 245, 245, 255), anchor="ls")
            bp = d.textbbox((75, y_slot + dy), pwr_str, font=f_big, anchor="ls")[2]
            draw_shadow_text(d, (bp + 10, y_slot + dy), "W", f_unit, fill=(235, 235, 235, 245), anchor="ls")
            draw_shadow_text(d, (75, y_slot + 30 + dy), "Power", f_lbl, fill=(215, 215, 215, 230), anchor="ls")

        if caps["has_wind"]:
            y_slot += 135
            wind_pct = r0["wind_pct"] * (1.0 - e) + r1["wind_pct"] * e
            wind_col = (34, 227, 212, 255) if wind_pct >= 1.0 else (245, 245, 245, 255)
            draw_shadow_text(d, (75, y_slot + dy), f"{wind_pct:.1f}%", f_big, fill=wind_col, anchor="ls")
            draw_shadow_text(d, (75, y_slot + 30 + dy), "Wind", f_lbl, fill=(215, 215, 215, 230), anchor="ls")
        elif caps["has_cad"] and y_slot < 790:
            y_slot += 135
            cad_val = int(round(r0["cad"] * (1.0 - e) + r1["cad"] * e))
            cad_str = f"{cad_val}" if cad_val > 0 else "--"
            draw_shadow_text(d, (75, y_slot + dy), cad_str, f_big, fill=(88, 240, 198, 255), anchor="ls")
            bc = d.textbbox((75, y_slot + dy), cad_str, font=f_big, anchor="ls")[2]
            draw_shadow_text(d, (bc + 10, y_slot + dy), "Spm", f_unit, fill=(210, 245, 235, 245), anchor="ls")
            draw_shadow_text(d, (75, y_slot + 30 + dy), "Cadence", f_lbl, fill=(215, 215, 215, 230), anchor="ls")

        dt_local = datetime.datetime.fromtimestamp(abs_s, tz=local_tz)
        ts_str = f"{dt_local.strftime('%Y/ %m/ %d')}    {dt_local.strftime('%H:%M:%S')}"
        draw_shadow_text(d, (75, 1005 + dy), ts_str, f_ts, fill=(240, 240, 240, 245), anchor="ls")

        # --- RIGHT STRIP ---
        rx = 1850 + rx_off
        alt_val = r0["alt"] * (1.0 - e) + r1["alt"] * e
        draw_shadow_text(d, (rx, 235 + dy), f"{int(round(alt_val))} M", f_tr_val, fill=(245, 245, 245, 255), anchor="rs")
        draw_shadow_text(d, (rx, 263 + dy), "Elevation", f_tr_lbl, fill=(215, 215, 215, 230), anchor="rs")
        bx0, by0, bx1, by1 = 1838 + rx_off, 280 + dy, 1850 + rx_off, 350 + dy
        d.rectangle((bx0, by0, bx1, by1), fill=(110, 110, 110, 140))
        norm_alt = max(0.15, min(1.0, (alt_val - min_alt) / alt_span))
        fill_y0 = int(by1 - (by1 - by0) * norm_alt)
        d.rectangle((bx0, fill_y0, bx1, by1), fill=(34, 227, 212, 245))

        slope_val = r0["slope"] * (1.0 - e) + r1["slope"] * e
        draw_shadow_text(d, (rx, 430 + dy), f"{int(round(slope_val))}%", f_tr_val, fill=(245, 245, 245, 255), anchor="rs")
        draw_shadow_text(d, (rx, 458 + dy), "Slope", f_tr_lbl, fill=(215, 215, 215, 230), anchor="rs")
        tx0, ty0, tx1, ty1 = 1765 + rx_off, 478 + dy, 1850 + rx_off, 522 + dy
        d.polygon([(tx0, ty1), (tx1, ty1), (tx1, ty0)], fill=(125, 125, 125, 150))
        sf = max(0.08, min(1.0, abs(slope_val) / 12.0))
        fx = tx0 + (tx1 - tx0) * sf
        fy = ty1 - (ty1 - ty0) * sf
        d.polygon([(tx0, ty1), (fx, ty1), (fx, fy)], fill=(34, 227, 212, 245))

        if caps["has_temp"] and caps["has_hum"] and r0["temp"] is not None and r0["hum"] is not None:
            draw_shadow_text(d, (1590 + rx_off, 685 + dy), f"{r0['temp']}°C", f_env_val, fill=(245, 245, 245, 255), anchor="ls")
            draw_shadow_text(d, (1590 + rx_off, 712 + dy), "Temp", f_env_lbl, fill=(215, 215, 215, 230), anchor="ls")
            draw_shadow_text(d, (rx, 685 + dy), f"{r0['hum']}%", f_env_val, fill=(245, 245, 245, 255), anchor="rs")
            draw_shadow_text(d, (rx, 712 + dy), "Humidity", f_env_lbl, fill=(215, 215, 215, 230), anchor="rs")
        elif caps["has_temp"] and r0["temp"] is not None:
            draw_shadow_text(d, (rx, 685 + dy), f"{r0['temp']}°C", f_env_val, fill=(245, 245, 245, 255), anchor="rs")
            draw_shadow_text(d, (rx, 712 + dy), "Temp", f_env_lbl, fill=(215, 215, 215, 230), anchor="rs")

        yield frame


def render_hud_overlay_portrait(sec_table, t0, start_utc, duration_sec, caps, tz_offset=8.0, fps=30.0, single_sec=None):
    """Yield 1080x720 RGBA top overlay frames for 9:16 portrait video (composite at (0, 120))."""
    OW, OH = 1080, 720
    local_tz = datetime.timezone(datetime.timedelta(hours=tz_offset))

    MAP_X0, MAP_Y0 = 758, 322
    MAP_W, MAP_H = 290, 195
    map_box_local = (18, 12, MAP_W - 20, MAP_H - 12)
    pts_map = project_points(sec_table, map_box_local, caps["lat_ref_cos"])

    min_alt = min(r["alt"] for r in sec_table)
    max_alt = max(r["alt"] for r in sec_table)
    alt_span = max(max_alt - min_alt, 5.0)

    f_big = load_font(52)
    f_unit = load_font(26)
    f_lbl = load_font(19)
    f_tr_val = load_font(38)
    f_tr_lbl = load_font(19)
    f_ts = load_font(21)

    minimap = SupersampledMinimap(
        MAP_W,
        MAP_H,
        pts_map,
        bg_fill=(220, 232, 236, 175),
        bg_width=4.0,
        fg_fill=(255, 255, 255, 240),
        fg_width=4.0,
        shadow_fill=(0, 0, 0, 115),
        shadow_width=6.0,
        scale=3,
    )

    start_sec = int(start_utc.timestamp())
    start_idx = max(0, min(len(sec_table) - 1, start_sec - t0))
    minimap.advance_to(start_idx)

    total_frames = int(math.ceil(duration_sec * fps)) + 1
    if single_sec is not None:
        target_fi = int(round(single_sec * fps))
        t_idx = max(0, min(len(sec_table) - 1, start_sec + int(single_sec) - t0))
        minimap.advance_to(t_idx)
        frame_iter = [target_fi]
    else:
        frame_iter = range(total_frames)

    for fi in frame_iter:
        t = fi / fps
        rel_s = int(t)
        u = t - rel_s
        tu = min(1.0, u / 0.45)
        e = 1.0 - (1.0 - tu) ** 2.2

        abs_s = start_sec + rel_s
        idx0 = max(0, min(len(sec_table) - 1, abs_s - t0))
        idx1 = min(len(sec_table) - 1, idx0 + 1)
        r0, r1 = sec_table[idx0], sec_table[idx1]

        minimap.advance_to(idx0)

        frame = Image.new("RGBA", (OW, OH), (0, 0, 0, 0))
        frame.alpha_composite(minimap.buf_1x, (MAP_X0, MAP_Y0))
        d = ImageDraw.Draw(frame)

        px = pts_map[idx0][0] * (1.0 - u) + pts_map[idx1][0] * u + MAP_X0
        py = pts_map[idx0][1] * (1.0 - u) + pts_map[idx1][1] * u + MAP_Y0
        ang = lerp_angle(r0["angle"], r1["angle"], u)

        px0_c = pts_map[idx0][0] + MAP_X0
        py0_c = pts_map[idx0][1] + MAP_Y0
        composite_live_marker_3x(
            frame,
            (px0_c, py0_c),
            (px, py),
            ang,
            fg_fill=(255, 255, 255, 240),
            stroke_width=4.0,
            halo_fill=(88, 232, 182, 215),
            halo_r=15,
            arrow_len=9,
            arrow_wing=7,
            arrow_tail=3,
            scale=3,
        )

        # --- LEFT COLUMN ---
        lx = 52
        y_slot = 64
        dist_km = (r0["dist"] * (1.0 - u) + r1["dist"] * u) / 1000.0
        dist_str = f"{dist_km:.2f}"
        draw_shadow_text(d, (lx, y_slot), dist_str, f_big, fill=(248, 248, 248, 255), anchor="ls")
        bx = d.textbbox((lx, y_slot), dist_str, font=f_big, anchor="ls")[2]
        draw_shadow_text(d, (bx + 8, y_slot), "Km", f_unit, fill=(235, 235, 235, 245), anchor="ls")
        draw_shadow_text(d, (lx, y_slot + 26), "Distance", f_lbl, fill=(215, 225, 222, 230), anchor="ls")

        y_slot += 116
        ps0, ps1 = r0["pace_sec"], r1["pace_sec"]
        if ps0 > 0 and ps1 > 0:
            p_sec = int(round(ps0 * (1.0 - e) + ps1 * e))
            pace_str = f"{p_sec // 60}'{p_sec % 60:02d}\""
        elif ps1 > 0:
            p_sec = int(round(ps1))
            pace_str = f"{p_sec // 60}'{p_sec % 60:02d}\""
        else:
            pace_str = "--'--\""
        draw_shadow_text(d, (lx, y_slot), pace_str, f_big, fill=(248, 248, 248, 255), anchor="ls")
        draw_shadow_text(d, (lx, y_slot + 26), "Pace", f_lbl, fill=(215, 225, 222, 230), anchor="ls")

        if caps["has_hr"]:
            y_slot += 116
            hr_val = int(round(r0["hr"] * (1.0 - e) + r1["hr"] * e))
            hr_str = f"{hr_val}" if hr_val > 0 else "--"
            draw_shadow_text(d, (lx, y_slot), hr_str, f_big, fill=(248, 248, 248, 255), anchor="ls")
            bh = d.textbbox((lx, y_slot), hr_str, font=f_big, anchor="ls")[2]
            draw_shadow_text(d, (bh + 8, y_slot), "Bpm", f_unit, fill=(235, 235, 235, 245), anchor="ls")
            draw_shadow_text(d, (lx, y_slot + 26), "Heart rate", f_lbl, fill=(215, 225, 222, 230), anchor="ls")

        if caps["has_power"]:
            y_slot += 116
            pwr_val = int(round(r0["power"] * (1.0 - e) + r1["power"] * e))
            pwr_str = f"{pwr_val}" if pwr_val > 0 else "--"
            draw_shadow_text(d, (lx, y_slot), pwr_str, f_big, fill=(248, 248, 248, 255), anchor="ls")
            bp = d.textbbox((lx, y_slot), pwr_str, font=f_big, anchor="ls")[2]
            draw_shadow_text(d, (bp + 8, y_slot), "W", f_unit, fill=(235, 235, 235, 245), anchor="ls")
            draw_shadow_text(d, (lx, y_slot + 26), "Power", f_lbl, fill=(215, 225, 222, 230), anchor="ls")
        elif caps["has_cad"]:
            y_slot += 116
            cad_val = int(round(r0["cad"] * (1.0 - e) + r1["cad"] * e))
            cad_str = f"{cad_val}" if cad_val > 0 else "--"
            draw_shadow_text(d, (lx, y_slot), cad_str, f_big, fill=(88, 240, 198, 255), anchor="ls")
            bc = d.textbbox((lx, y_slot), cad_str, font=f_big, anchor="ls")[2]
            draw_shadow_text(d, (bc + 8, y_slot), "Spm", f_unit, fill=(210, 245, 235, 245), anchor="ls")
            draw_shadow_text(d, (lx, y_slot + 26), "Cadence", f_lbl, fill=(215, 225, 222, 230), anchor="ls")

        dt_local = datetime.datetime.fromtimestamp(abs_s, tz=local_tz)
        ts_str = f"{dt_local.strftime('%Y/ %m/ %d')}   {dt_local.strftime('%H:%M:%S')}"
        draw_shadow_text(d, (lx, y_slot + 88), ts_str, f_ts, fill=(240, 245, 243, 240), anchor="ls")

        # --- RIGHT COLUMN ---
        rx = 1028
        alt_val = r0["alt"] * (1.0 - e) + r1["alt"] * e
        draw_shadow_text(d, (rx, 46), f"{int(round(alt_val))} M", f_tr_val, fill=(248, 248, 248, 255), anchor="rs")
        draw_shadow_text(d, (rx, 70), "Elevation", f_tr_lbl, fill=(215, 225, 222, 230), anchor="rs")
        bx0, by0, bx1, by1 = rx - 12, 82, rx, 128
        d.rectangle((bx0, by0, bx1, by1), fill=(110, 110, 110, 145))
        norm_alt = max(0.15, min(1.0, (alt_val - min_alt) / alt_span))
        fill_y0 = int(by1 - (by1 - by0) * norm_alt)
        d.rectangle((bx0, fill_y0, bx1, by1), fill=(34, 227, 212, 245))

        slope_val = r0["slope"] * (1.0 - e) + r1["slope"] * e
        draw_shadow_text(d, (rx, 174), f"{int(round(slope_val))}%", f_tr_val, fill=(248, 248, 248, 255), anchor="rs")
        draw_shadow_text(d, (rx, 198), "Slope", f_tr_lbl, fill=(215, 225, 222, 230), anchor="rs")
        tx0, ty0, tx1, ty1 = rx - 76, 210, rx, 244
        d.polygon([(tx0, ty1), (tx1, ty1), (tx1, ty0)], fill=(125, 125, 125, 150))
        sf = max(0.08, min(1.0, abs(slope_val) / 12.0))
        fx = tx0 + (tx1 - tx0) * sf
        fy = ty1 - (ty1 - ty0) * sf
        d.polygon([(tx0, ty1), (fx, ty1), (fx, fy)], fill=(34, 227, 212, 245))

        if caps["has_temp"] and r0["temp"] is not None:
            temp_txt = f"{r0['temp']}°C" + (f" · {r0['hum']}%" if caps["has_hum"] and r0["hum"] is not None else "")
            lbl_txt = "Temp · Hum" if (caps["has_hum"] and r0["hum"] is not None) else "Temp"
            draw_shadow_text(d, (rx, 290), temp_txt, f_tr_val, fill=(248, 248, 248, 255), anchor="rs")
            draw_shadow_text(d, (rx, 314), lbl_txt, f_tr_lbl, fill=(215, 225, 222, 230), anchor="rs")

        yield frame


def composite_strips_on_bg(bg_image, strip_frame):
    comp = bg_image.convert("RGBA")
    left = strip_frame.crop((0, 0, LEFT_W, LEFT_H))
    right = strip_frame.crop((LEFT_W, 0, CANVAS_W, RIGHT_H))
    comp.alpha_composite(left, (0, STRIP_Y0))
    comp.alpha_composite(right, (RIGHT_X0, STRIP_Y0))
    return comp


def render_title_card_frames(sec_table, lat_ref_cos, orientation="landscape", title_text="正 片 开 始", subtitle_text=None, duration=2.5, fps=25.0):
    """Yield 1920x1080 (landscape) or 1080x1920 (portrait) RGBA transition card frames."""
    W, H = (1080, 1920) if orientation == "portrait" else (1920, 1080)
    f_title = load_cn_font(68 if orientation == "portrait" else 76)
    f_sub = load_cn_font(26 if orientation == "portrait" else 28, bold=False)

    total_km = sec_table[-1]["dist"] / 1000.0
    sub = subtitle_text if subtitle_text is not None else f"{total_km:.2f} KM"

    if orientation == "portrait":
        mini_pts = project_points(sec_table, (380, 700, 700, 860), lat_ref_cos=lat_ref_cos)
        rule_y, title_y, sub_y = 900, 975, 1055
    else:
        mini_pts = project_points(sec_table, (860, 290, 1060, 410), lat_ref_cos=lat_ref_cos)
        rule_y, title_y, sub_y = 445, 525, 610

    fg_base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fg_base)
    fd.line(mini_pts, fill=(34, 227, 212, 95), width=9, joint="curve")
    fd.line(mini_pts, fill=(88, 240, 198, 235), width=3, joint="curve")
    fd.line([(W // 2 - 170, rule_y), (W // 2 + 170, rule_y)], fill=(88, 240, 198, 95), width=2)
    draw_shadow_text(fd, (W // 2, title_y), title_text, f_title, fill=(255, 255, 255, 255), anchor="mm", shadow=(0, 0, 0, 220))
    if sub:
        draw_shadow_text(fd, (W // 2, sub_y), sub, f_sub, fill=(135, 248, 225, 235), anchor="mm", shadow=(0, 0, 0, 200))

    bg = Image.new("RGBA", (W, H), (8, 12, 20, 255))
    total_frames = int(round(duration * fps))
    fade = min(0.5, duration * 0.25)
    for fi in range(total_frames):
        t = fi / fps
        if t < fade:
            alpha = t / fade
        elif t > duration - fade:
            alpha = max(0.0, (duration - t) / fade)
        else:
            alpha = 1.0
        if alpha >= 0.999:
            yield Image.alpha_composite(bg, fg_base)
        else:
            fg = fg_base.copy()
            r_c, g_c, b_c, a_c = fg.split()
            a_c = a_c.point(lambda v: int(v * alpha))
            fg = Image.merge("RGBA", (r_c, g_c, b_c, a_c))
            yield Image.alpha_composite(bg, fg)


def stream_frames(frames_iter):
    out = sys.stdout.buffer
    try:
        for frame in frames_iter:
            out.write(frame.tobytes())
        out.flush()
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description="Render smooth multi-fps sports HUD, firefly GPS intro, or title card")
    parser.add_argument("--fit", required=True, help="Path to .fit activity file")
    parser.add_argument("--mode", choices=["firefly", "hud", "standalone_hud", "title_card"], required=True)
    parser.add_argument("--orientation", choices=["landscape", "portrait"], default="landscape")
    parser.add_argument("--start-utc", help="ISO UTC timestamp for clip start (required for hud/standalone_hud)")
    parser.add_argument("--duration", type=float, required=True, help="Duration in seconds")
    parser.add_argument("--truncate-end-utc", help="Optional ISO UTC cutoff for trailing FIT data")
    parser.add_argument("--tz-offset", type=float, default=8.0, help="Local timezone UTC offset in hours (default: 8)")
    parser.add_argument("--fps", type=float, default=25.0, help="Frame rate (e.g., 25, 29.97, 30, 60)")
    parser.add_argument("--title-text", default="正 片 开 始", help="Title text for --mode title_card")
    parser.add_argument("--subtitle-text", help="Subtitle text for --mode title_card")
    parser.add_argument("--test-png", help="Save single preview PNG instead of streaming raw RGBA")
    parser.add_argument("--test-sec", type=float, default=12.0, help="Timestamp offset for --test-png")
    parser.add_argument("--bg-png", help="Optional background PNG for --test-png preview")
    args = parser.parse_args()

    end_utc = parse_iso_utc(args.truncate_end_utc)
    sec_table, t0, _, caps = load_fit_records(args.fit, end_utc=end_utc)
    bg_img = Image.open(args.bg_png) if args.bg_png else None

    if args.mode == "title_card":
        frames = render_title_card_frames(sec_table, caps["lat_ref_cos"], args.orientation, args.title_text, args.subtitle_text, args.duration, args.fps)
        if args.test_png:
            target_fi = int(round(args.test_sec * args.fps))
            for fi, frame in enumerate(frames):
                if fi == target_fi:
                    frame.save(args.test_png)
                    print(f"Saved preview title card to {args.test_png}")
                    return
            return
        stream_frames(frames)
    elif args.mode == "firefly":
        if args.orientation == "portrait":
            frames = render_portrait_firefly_card(sec_table, caps, duration=args.duration, fps=args.fps)
        else:
            frames = render_firefly_frames(sec_table, caps["lat_ref_cos"], duration=args.duration, fps=args.fps, bg_image=bg_img)
        if args.test_png:
            target_fi = int(round(args.test_sec * args.fps))
            for fi, frame in enumerate(frames):
                if fi == target_fi:
                    frame.save(args.test_png)
                    print(f"Saved preview firefly frame to {args.test_png}")
                    return
            return
        stream_frames(frames)
    else:
        if not args.start_utc:
            parser.error("--start-utc is required for --mode hud and standalone_hud")
        start_utc = parse_iso_utc(args.start_utc)
        if args.orientation == "portrait":
            if args.test_png:
                for ov in render_hud_overlay_portrait(sec_table, t0, start_utc, args.duration, caps, args.tz_offset, args.fps, single_sec=args.test_sec):
                    comp = bg_img.convert("RGBA") if bg_img is not None else Image.new("RGBA", (1080, 1920), (0, 0, 0, 255))
                    comp.alpha_composite(ov, (0, 120))
                    comp.save(args.test_png)
                    print(f"Saved preview portrait HUD frame to {args.test_png}")
                    return
            stream_frames(render_hud_overlay_portrait(sec_table, t0, start_utc, args.duration, caps, args.tz_offset, args.fps))
        else:
            if args.test_png:
                for strip in render_hud_strips_landscape(sec_table, t0, start_utc, args.duration, caps, args.tz_offset, args.fps, single_sec=args.test_sec):
                    bg = bg_img if bg_img is not None else Image.new("RGBA", (1920, 1080), (0, 0, 0, 255))
                    composite_strips_on_bg(bg, strip).save(args.test_png)
                    print(f"Saved preview landscape HUD frame to {args.test_png}")
                    return
            stream_frames(render_hud_strips_landscape(sec_table, t0, start_utc, args.duration, caps, args.tz_offset, args.fps))


if __name__ == "__main__":
    main()
