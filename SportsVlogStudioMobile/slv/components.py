"""HUD components: sprite renderers + default layouts (all components are positionable)."""

import math

from PIL import Image, ImageDraw, ImageFont

from .fitcore import draw_shadow_text, load_cn_font, load_font
from . import weather as wx

WHITE = (248, 248, 248, 255)
LABEL = (215, 225, 222, 230)
UNIT = (235, 235, 235, 245)
MINT = (79, 244, 210, 255)
SOFT = (220, 232, 229, 235)

# (key, 中文名, 说明)
COMPONENTS = [
    ("distance", "距离", "当前累计距离 km"),
    ("pace", "配速", "当前配速 /km"),
    ("hr", "心率", "实时心率 bpm"),
    ("cadence", "步频", "实时步频 Spm（来自 FIT）"),
    ("power", "功率 / 步频", "功率 W（无功率计则显示步频）"),
    ("elevation", "海拔", "海拔 m + 高度条"),
    ("slope", "坡度", "当前坡度 % + 坡度计"),
    ("temp", "温度", "FIT 记录的气温"),
    ("weather", "天气", "图标 / 气温 / 体感 / 风 / 湿度"),
    ("minimap", "小地图", "GPS 轨迹 + 实时位置"),
    ("totaldist", "总距离进度条", "已跑 / 总距离，实时进度点"),
    ("timestamp", "时间", "拍摄日期时间"),
]
COMPONENT_KEYS = [c[0] for c in COMPONENTS]
COMPONENT_LABELS = {c[0]: c[1] for c in COMPONENTS}

MINIMAP_W, MINIMAP_H = 290, 195
TOTALDIST_W, TOTALDIST_H = 600, 88

DEFAULT_LAYOUTS = {
    "portrait": {
        "distance": {"x": 48, "y": 150, "scale": 1.0, "visible": True},
        "pace": {"x": 48, "y": 274, "scale": 1.0, "visible": True},
        "hr": {"x": 48, "y": 398, "scale": 1.0, "visible": True},
        "power": {"x": 48, "y": 522, "scale": 1.0, "visible": True},
        "timestamp": {"x": 48, "y": 650, "scale": 1.0, "visible": True},
        "cadence": {"x": 48, "y": 880, "scale": 1.0, "visible": True},
        "elevation": {"x": 920, "y": 150, "scale": 1.0, "visible": True},
        "slope": {"x": 920, "y": 252, "scale": 1.0, "visible": True},
        "temp": {"x": 928, "y": 354, "scale": 1.0, "visible": True},
        "weather": {"x": 48, "y": 730, "scale": 1.0, "visible": True},
        "minimap": {"x": 752, "y": 486, "scale": 1.0, "visible": True},
        "totaldist": {"x": 240, "y": 1748, "scale": 1.0, "visible": True},
    },
    "landscape": {
        "distance": {"x": 70, "y": 170, "scale": 1.0, "visible": True},
        "pace": {"x": 70, "y": 294, "scale": 1.0, "visible": True},
        "hr": {"x": 70, "y": 418, "scale": 1.0, "visible": True},
        "power": {"x": 70, "y": 542, "scale": 1.0, "visible": True},
        "timestamp": {"x": 70, "y": 672, "scale": 1.0, "visible": True},
        "cadence": {"x": 70, "y": 905, "scale": 1.0, "visible": True},
        "elevation": {"x": 1755, "y": 170, "scale": 1.0, "visible": True},
        "slope": {"x": 1755, "y": 272, "scale": 1.0, "visible": True},
        "temp": {"x": 1765, "y": 374, "scale": 1.0, "visible": True},
        "weather": {"x": 70, "y": 770, "scale": 1.0, "visible": True},
        "minimap": {"x": 1580, "y": 480, "scale": 1.0, "visible": True},
        "totaldist": {"x": 660, "y": 940, "scale": 1.0, "visible": True},
    },
}


def default_layout(orientation):
    base = DEFAULT_LAYOUTS.get(orientation, DEFAULT_LAYOUTS["portrait"])
    return {k: dict(v) for k, v in base.items()}


def normalize_layout(layout, orientation):
    """Merge a stored layout with defaults so new components always exist."""
    dft = default_layout(orientation)
    out = {}
    for k in COMPONENT_KEYS:
        cur = (layout or {}).get(k) or {}
        d = dft[k]
        out[k] = {
            "x": float(cur.get("x", d["x"])),
            "y": float(cur.get("y", d["y"])),
            "scale": float(cur.get("scale", d["scale"])),
            "visible": bool(cur.get("visible", d["visible"])),
        }
    return out


def _dummy_draw():
    return ImageDraw.Draw(Image.new("RGBA", (4, 4)))


def _bbox(d, text, font):
    return d.textbbox((0, 0), text, font=font, anchor="la")


def metric_sprite(value, unit, label, value_color=WHITE, scale=1.0):
    """Big telemetry read-out: 62px bold value + unit + small label underneath."""
    s = max(0.2, scale)
    fv = load_font(60 * s)
    fu = load_font(29 * s)
    fl = load_font(19 * s)
    d0 = _dummy_draw()
    vb = _bbox(d0, value, fv)
    ub = _bbox(d0, unit, fu) if unit else (0, 0, 0, 0)
    lb = _bbox(d0, label, fl)
    vw, vh = vb[2] - vb[0], vb[3] - vb[1]
    uw, uh = ub[2] - ub[0], ub[3] - ub[1]
    lw, lh = lb[2] - lb[0], lb[3] - lb[1]
    gap = 7 * s
    pad = int(6 * s)
    W = int(math.ceil(max(vw + (gap + uw if unit else 0), lw))) + 2 * pad
    H = int(math.ceil(vh + 6 * s + lh)) + 2 * pad
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_shadow_text(d, (pad - vb[0], pad - vb[1]), value, fv, fill=value_color, anchor="la")
    if unit:
        ux = pad + vw + gap - ub[0]
        uy = pad + vh - uh - 5 * s - ub[1]
        draw_shadow_text(d, (ux, uy), unit, fu, fill=UNIT, anchor="la")
    draw_shadow_text(d, (pad - lb[0], pad + vh + 6 * s - lb[1]), label, fl, fill=LABEL, anchor="la")
    return img


def small_metric_sprite(value, label, indicator=None, frac=0.5, scale=1.0):
    """Smaller 38px value + label + optional 'bar' (altitude) / 'tri' (slope) meter."""
    s = max(0.2, scale)
    fv = load_font(38 * s)
    fl = load_font(19 * s)
    d0 = _dummy_draw()
    vb = _bbox(d0, value, fv)
    lb = _bbox(d0, label, fl)
    vw, vh = vb[2] - vb[0], vb[3] - vb[1]
    lw, lh = lb[2] - lb[0], lb[3] - lb[1]
    pad = int(6 * s)
    gap = 10 * s
    ind_w = 0
    if indicator == "bar":
        ind_w = int(11 * s)
    elif indicator == "tri":
        ind_w = int(19 * s)
    text_w = max(vw, lw)
    W = int(math.ceil(text_w + (gap + ind_w if indicator else 0))) + 2 * pad
    H = int(math.ceil(max(vh, ind_w and vh) + 6 * s + lh)) + 2 * pad
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_shadow_text(d, (pad - vb[0], pad - vb[1]), value, fv, fill=WHITE, anchor="la")
    draw_shadow_text(d, (pad - lb[0], pad + vh + 6 * s - lb[1]), label, fl, fill=LABEL, anchor="la")
    if indicator:
        ix0 = pad + text_w + gap
        iy0 = pad
        f = max(0.1, min(1.0, float(frac)))
        if indicator == "bar":
            ix1 = ix0 + ind_w
            iy1 = iy0 + vh
            d.rounded_rectangle((ix0, iy0, ix1, iy1), radius=ind_w / 2, fill=(255, 255, 255, 58))
            fy = iy1 - (iy1 - iy0) * max(0.12, f)
            d.rounded_rectangle((ix0, fy, ix1, iy1), radius=ind_w / 2, fill=MINT)
        elif indicator == "tri":
            ix1 = ix0 + ind_w
            iy1 = iy0 + vh * 0.92
            d.polygon([(ix0, iy1), (ix1, iy1), (ix1, iy0)], fill=(255, 255, 255, 62))
            sf = max(0.08, f)
            fx = ix0 + ind_w * sf
            fy = iy1 - (iy1 - iy0) * sf
            d.polygon([(ix0, iy1), (fx, iy1), (fx, fy)], fill=MINT)
    return img


def timestamp_sprite(text, scale=1.0):
    s = max(0.2, scale)
    f = load_font(21 * s)
    d0 = _dummy_draw()
    b = _bbox(d0, text, f)
    w, h = b[2] - b[0], b[3] - b[1]
    pad = int(4 * s)
    img = Image.new("RGBA", (int(math.ceil(w)) + 2 * pad + 4, int(math.ceil(h)) + 2 * pad + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_shadow_text(d, (pad - b[0], pad - b[1]), text, f, fill=(240, 245, 243, 240), anchor="la")
    return img


def totaldist_sprite(cur_km, total_km, scale=1.0, unit="km"):
    """Progress bar with fixed endpoints ("0.00km" -> total km) and a live marker + live distance bubble."""
    s = max(0.2, scale)
    W, H = int(round(TOTALDIST_W * s)), int(round(TOTALDIST_H * s))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f_live = load_font(26 * s)
    _unit_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in str(unit))
    f_live_u = load_cn_font(16 * s, bold=False) if _unit_cjk else load_font(16 * s)
    f_end = load_cn_font(18 * s, bold=False) if _unit_cjk else load_font(18 * s)
    d0 = _dummy_draw()
    pad = int(round(5 * s))
    bw = W - 2 * pad
    by0 = int(round(42 * s))
    by1 = by0 + int(round(14 * s))
    r = (by1 - by0) / 2.0

    total_km = max(0.0, float(total_km or 0.0))
    cur_km = max(0.0, float(cur_km or 0.0))
    frac = max(0.0, min(1.0, cur_km / total_km)) if total_km > 0 else 0.0

    # bar track + mint filled portion
    d.rounded_rectangle((pad, by0, pad + bw, by1), radius=r, fill=(255, 255, 255, 64))
    fw = bw * frac
    if fw > 0.5:
        fx1 = min(pad + bw, pad + max(fw, 2 * r))
        d.rounded_rectangle((pad, by0, fx1, by1), radius=r, fill=(79, 244, 210, 248))
        if fx1 - pad > 2 * r:
            d.line((pad + r, by0 + 2 * s, fx1 - r, by0 + 2 * s), fill=(200, 255, 242, 150),
                   width=max(1, int(round(2 * s))))

    # live marker (tracks the filled progress)
    mx = pad + r + (bw - 2 * r) * frac
    my = (by0 + by1) / 2.0
    mr = 10.0 * s
    d.ellipse((mx - mr - 1.5 * s, my - mr + 1 * s, mx + mr - 1.5 * s, my + mr + 2.5 * s), fill=(0, 0, 0, 130))
    d.ellipse((mx - mr, my - mr, mx + mr, my + mr), fill=(255, 255, 255, 255),
              outline=(79, 244, 210, 255), width=max(1, int(round(3.5 * s))))
    d.ellipse((mx - mr * 0.36, my - mr * 0.36, mx + mr * 0.36, my + mr * 0.36), fill=(79, 244, 210, 255))

    # live distance bubble above the marker
    live_txt, live_unit = f"{cur_km:.2f}", unit
    lb = _bbox(d0, live_txt, f_live)
    ub = _bbox(d0, live_unit, f_live_u)
    lw, uw = lb[2] - lb[0], ub[2] - ub[0]
    gap = 4 * s
    pill_px = 8 * s
    pill_h = 32 * s
    pill_w = lw + gap + uw + 2 * pill_px
    px0 = max(0.0, min(mx - pill_w / 2.0, W - pill_w))
    py0 = 0.0
    d.line((px0 + pill_w / 2.0, py0 + pill_h, mx, by0 - 1),
           fill=(79, 244, 210, 130), width=max(1, int(round(1.6 * s))))
    d.rounded_rectangle((px0, py0, px0 + pill_w, py0 + pill_h), radius=pill_h * 0.34, fill=(8, 14, 24, 150))
    d.rounded_rectangle((px0, py0, px0 + pill_w, py0 + pill_h), radius=pill_h * 0.34,
                        outline=(79, 244, 210, 120), width=max(1, int(round(1.2 * s))))
    cy_pill = py0 + pill_h / 2.0
    draw_shadow_text(d, (px0 + pill_px, cy_pill), live_txt, f_live, fill=WHITE, anchor="lm")
    draw_shadow_text(d, (px0 + pill_px + lw + gap, cy_pill + 3 * s), live_unit, f_live_u,
                     fill=(150, 250, 232, 245), anchor="lm")

    # fixed endpoints: 0.00km at start, total distance at end
    y_lbl = by1 + 6 * s
    start_txt = f"0.00{unit}"
    end_txt = f"{total_km:.2f}{unit}"
    draw_shadow_text(d, (pad, y_lbl), start_txt, f_end, fill=(222, 234, 234, 235), anchor="la")
    eb = _bbox(d0, end_txt, f_end)
    ew = eb[2] - eb[0]
    draw_shadow_text(d, (pad + bw - ew, y_lbl), end_txt, f_end, fill=(140, 250, 228, 250), anchor="la")
    return img


def _wind_arrow(size, deg):
    """Small arrow pointing where the wind blows TO (deg = direction wind comes FROM)."""
    S = max(12, int(size)) * 3
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = S / 2.0
    # arrow pointing right (0 rad = east) = blowing direction
    dir_rad = math.radians(((deg + 180.0) % 360.0) - 90.0)
    ux, uy = math.cos(dir_rad), math.sin(dir_rad)
    px, py = -uy, ux
    L = S * 0.34
    tip = (c + ux * L, c + uy * L)
    tail = (c - ux * L, c - uy * L)
    w = S * 0.085
    d.line((tail[0], tail[1], tip[0], tip[1]), fill=(255, 255, 255, 235), width=max(2, int(S * 0.075)))
    d.polygon([tip,
               (c + ux * L * 0.35 + px * w * 1.9, c + uy * L * 0.35 + py * w * 1.9),
               (c + ux * L * 0.35 - px * w * 1.9, c + uy * L * 0.35 - py * w * 1.9)],
              fill=(255, 255, 255, 245))
    d.ellipse((c - S * 0.07, c - S * 0.07, c + S * 0.07, c + S * 0.07), fill=(79, 244, 210, 255))
    return img.resize((int(size), int(size)), Image.Resampling.LANCZOS)


def weather_sprite(sample, scale=1.0, city=""):
    """Weather widget: icon + temp + description + city / feels-like / humidity / wind."""
    s = max(0.2, scale)
    has_data = bool(sample)
    city_txt = (city or "").strip()
    if has_data:
        desc, kind = wx.describe_code(sample.get("code"))
        temp = sample.get("temp")
        feels = sample.get("feels")
        hum = sample.get("hum")
        wkmh = sample.get("wind_kmh")
        wdeg = sample.get("wind_deg")
        temp_txt = f"{int(round(temp))}°" if temp is not None else "--°"
        feels_txt = f"体感 {int(round(feels))}°" if feels is not None else "体感 --°"
        hum_txt = f"湿度 {int(round(hum))}%" if hum is not None else "湿度 --"
        wind_txt = wx.wind_text(wkmh, wdeg) + (f" {wkmh:.0f}km/h" if wkmh is not None else "")
    else:
        desc, kind = "天气未获取", "unknown"
        temp_txt, feels_txt, hum_txt, wind_txt = "--°", "体感 --°", "湿度 --", "--风 --级"
        city_txt = ""

    icon_sz = int(88 * s)
    f_temp = load_font(46 * s)
    f_desc = load_cn_font(23 * s)
    f_city = load_cn_font(20 * s, bold=False)
    f_sub = load_cn_font(18 * s, bold=False)
    f_small = load_cn_font(17 * s, bold=False)
    d0 = _dummy_draw()
    tb = _bbox(d0, temp_txt, f_temp)
    db = _bbox(d0, desc, f_desc)
    city_part = ("· " + city_txt) if city_txt else ""
    cb = _bbox(d0, city_part, f_city) if city_txt else (0, 0, 0, 0)
    l2 = f"{feels_txt}  ·  {hum_txt}"
    l3 = wind_txt
    b2 = _bbox(d0, l2, f_sub)
    b3 = _bbox(d0, l3, f_small)

    tx = icon_sz + int(10 * s)
    pad = int(4 * s)
    vh = tb[3] - tb[1]
    dh, ch = db[3] - db[1], cb[3] - cb[1]
    line1_w = (tb[2] - tb[0]) + 8 * s + (db[2] - db[0]) + ((6 * s + (cb[2] - cb[0])) if city_txt else 0)
    text_w = max(line1_w, b2[2] - b2[0], (b3[2] - b3[0]) + 26 * s)
    W = int(math.ceil(tx + text_w)) + 2 * pad + 4
    H = int(math.ceil(max(icon_sz + 4 * s, vh + 6 * s + (b2[3] - b2[1]) + 6 * s + (b3[3] - b3[1]) + 4 * s))) + 2 * pad
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    icon = wx.weather_icon(kind, icon_sz)
    img.alpha_composite(icon, (int(pad), int(pad + 2 * s)))
    d = ImageDraw.Draw(img)
    draw_shadow_text(d, (pad + tx - tb[0], pad - tb[1]), temp_txt, f_temp, fill=WHITE, anchor="la")
    desc_x = pad + tx + (tb[2] - tb[0]) + 8 * s - db[0]
    bottom1 = pad + vh - 6 * s
    draw_shadow_text(d, (desc_x, bottom1 - dh - db[1]), desc, f_desc, fill=MINT, anchor="la")
    if city_txt:
        city_x = desc_x + (db[2] - db[0]) + 6 * s - cb[0]
        draw_shadow_text(d, (city_x, bottom1 - ch - cb[1]), city_part, f_city, fill=(200, 224, 220, 240), anchor="la")
    y2 = pad + vh + 6 * s
    draw_shadow_text(d, (pad + tx - b2[0], y2 - b2[1]), l2, f_sub, fill=SOFT, anchor="la")
    y3 = y2 + (b2[3] - b2[1]) + 6 * s
    arrow_sz = int(24 * s)
    img.alpha_composite(_wind_arrow(arrow_sz, wdeg if (has_data and wdeg is not None) else 0),
                        (int(round(pad + tx)), int(round(y3 - 2 * s))))
    draw_shadow_text(d, (pad + tx + arrow_sz + 2 * s - b3[0], y3 - b3[1]), l3, f_small, fill=SOFT, anchor="la")
    return img
