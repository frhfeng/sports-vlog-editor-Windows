"""Cover generator: video frame + pan/zoom base, with every cover element as a movable component.

Cover components (22):
  - original cover elements (4): cover_title, cover_distance, cover_rule, cover_route
  - split original data-bar items (4, each independent): cover_stat_pace, cover_stat_hr,
    cover_stat_power, cover_stat_temp
  - summary HUD metrics (14): distance, pace, hr, cadence, power, fastest_pace, max_hr, elevation,
    slope, temp, weather, minimap, totaldist, duration — all use whole-activity summary definitions
    from summary.py (not frame-live values).

Every component has {x, y, scale, visible} in full cover px for each aspect ratio and is drawn by the
interactive LayoutCanvas (drag, multi-select, wheel scale, 10px grid + alignment guides, all editor-only).
"""

import math
import os

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from .fitcore import LANCZOS, load_cn_font, load_font, make_firefly_sprite, project_points

ASPECTS = {
    "9:16": (1080, 1920),
    "3:4": (1080, 1440),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
    "2:3": (1080, 1620),
    "4:3": (1440, 1080),
    "3:2": (1620, 1080),
    "16:9": (1920, 1080),
    "21:9": (2520, 1080),
}

# Per-aspect default composition (all values in px at the aspect's native size; render_scale multiplies everything).
LAYOUTS = {
    "9:16": dict(route_box=(470, 415, 1008, 705), left_x=68, max_title_w=944, title_candidates=[86, 78, 70, 62],
                 title_y=108, dist_num_sz=104, dist_unit_sz=50, dist_y=224, unit_dy=42,
                 rule_y=354, rule_w=944, lbl_sz=25, val_sz=28, tel_y=390, vig_reach=0.48, vig_str=0.62),
    "3:4": dict(route_box=(470, 382, 1008, 656), left_x=68, max_title_w=944, title_candidates=[86, 78, 70, 62],
                title_y=86, dist_num_sz=104, dist_unit_sz=50, dist_y=198, unit_dy=42,
                rule_y=330, rule_w=944, lbl_sz=25, val_sz=28, tel_y=364, vig_reach=0.56, vig_str=0.62),
    "4:5": dict(route_box=(470, 370, 1008, 644), left_x=68, max_title_w=944, title_candidates=[86, 78, 70, 62],
                title_y=76, dist_num_sz=104, dist_unit_sz=50, dist_y=188, unit_dy=42,
                rule_y=320, rule_w=944, lbl_sz=25, val_sz=28, tel_y=354, vig_reach=0.60, vig_str=0.62),
    "2:3": dict(route_box=(470, 398, 1008, 680), left_x=68, max_title_w=944, title_candidates=[86, 78, 70, 62],
                title_y=98, dist_num_sz=104, dist_unit_sz=50, dist_y=212, unit_dy=42,
                rule_y=342, rule_w=944, lbl_sz=25, val_sz=28, tel_y=376, vig_reach=0.52, vig_str=0.62),
    "1:1": dict(route_box=(618, 296, 1014, 516), left_x=68, max_title_w=944, title_candidates=[82, 74, 66, 58],
                title_y=60, dist_num_sz=92, dist_unit_sz=46, dist_y=162, unit_dy=38,
                rule_y=280, rule_w=474, lbl_sz=22, val_sz=24, tel_y=314, vig_reach=0.66, vig_str=0.66),
    "4:3": dict(route_box=(985, 64, 1380, 326), left_x=68, max_title_w=845, title_candidates=[76, 70, 64, 58],
                title_y=84, dist_num_sz=92, dist_unit_sz=46, dist_y=194, unit_dy=36,
                rule_y=316, rule_w=610, lbl_sz=24, val_sz=26, tel_y=352, vig_reach=0.56, vig_str=0.56),
    "3:2": dict(route_box=(1190, 68, 1560, 338), left_x=80, max_title_w=1050, title_candidates=[84, 78, 72, 64],
                title_y=86, dist_num_sz=100, dist_unit_sz=50, dist_y=206, unit_dy=40,
                rule_y=336, rule_w=700, lbl_sz=26, val_sz=29, tel_y=372, vig_reach=0.56, vig_str=0.56),
    "16:9": dict(route_box=(1245, 72, 1810, 402), left_x=96, max_title_w=1060, title_candidates=[94, 86, 78, 70],
                 title_y=92, dist_num_sz=108, dist_unit_sz=54, dist_y=222, unit_dy=42,
                 rule_y=360, rule_w=695, lbl_sz=28, val_sz=31, tel_y=398, vig_reach=0.56, vig_str=0.56),
    "21:9": dict(route_box=(1900, 84, 2430, 360), left_x=112, max_title_w=1500, title_candidates=[108, 98, 90, 82],
                 title_y=96, dist_num_sz=118, dist_unit_sz=56, dist_y=238, unit_dy=46,
                 rule_y=400, rule_w=900, lbl_sz=30, val_sz=34, tel_y=408, vig_reach=0.56, vig_str=0.56),
}

ASPECT_LABELS = {
    "9:16": "9:16 · 1080×1920 竖屏 / 抖音",
    "3:4": "3:4 · 1080×1440 小红书",
    "4:5": "4:5 · 1080×1350 竖图 / 社交媒体",
    "1:1": "1:1 · 1080×1080 方形",
    "2:3": "2:3 · 1080×1620 竖版海报",
    "4:3": "4:3 · 1440×1080 横图 / 哔哩哔哩",
    "3:2": "3:2 · 1620×1080 摄影横图",
    "16:9": "16:9 · 1920×1080 横屏 / 视频号",
    "21:9": "21:9 · 2520×1080 宽银幕",
}


def default_aspect(orientation):
    return "9:16" if orientation == "portrait" else "16:9"


# ----------------------------------------------------------------------------
# Cover components registry
# ----------------------------------------------------------------------------
COVER_ORIG_KEYS = ["cover_title", "cover_distance", "cover_rule", "cover_route"]
COVER_STAT_KEYS = ["cover_stat_pace", "cover_stat_hr", "cover_stat_power", "cover_stat_temp"]
COVER_HUD_KEYS = ["distance", "pace", "hr", "cadence", "power", "fastest_pace", "max_hr",
                  "elevation", "slope", "temp", "weather", "minimap", "totaldist", "duration"]
COVER_COMP_KEYS = COVER_ORIG_KEYS + COVER_STAT_KEYS + COVER_HUD_KEYS

COVER_ORIG_LABELS = {
    "cover_title": "封面标题",
    "cover_distance": "距离大数字",
    "cover_rule": "分隔线",
    "cover_route": "轨迹光效",
}
COVER_STAT_LABELS = {
    "cover_stat_pace": "配速（平均）",
    "cover_stat_hr": "心率（平均）",
    "cover_stat_power": "功率（平均）/ 步频",
    "cover_stat_temp": "气温（平均）",
}
COVER_HUD_LABELS = {
    "distance": "总距离",
    "pace": "平均配速",
    "hr": "平均心率",
    "cadence": "平均步频",
    "power": "平均功率 / 步频",
    "fastest_pace": "最快配速",
    "max_hr": "最高心率",
    "elevation": "最高海拔",
    "slope": "平均坡度",
    "temp": "平均气温",
    "weather": "活动时段天气",
    "minimap": "完整轨迹小地图",
    "totaldist": "总距离进度条",
    "duration": "运动时长",
}
COVER_COMP_LABELS = {**COVER_ORIG_LABELS, **COVER_STAT_LABELS, **COVER_HUD_LABELS}

_ELEM_PAD = 14            # soft-shadow padding around title / distance sprites
_STAT_PAD = 10            # soft-shadow padding around split data-bar item sprites
_ROUTE_PAD = 92           # room for the firefly glow so the route sprite is never clipped


def _stat_visibility_and_value(key, sec_table, caps):
    """Default visible flag + (label, value) text for one split data-bar item."""
    from . import summary as sm
    s = sm.compute_summary(sec_table, caps)
    if key == "cover_stat_pace":
        return bool(s["avg_pace_sec"] > 0), ("配速 ", s["avg_pace"])
    if key == "cover_stat_hr":
        ok = bool(caps.get("has_hr") and s["avg_hr"] is not None)
        return ok, ("心率 ", str(s["avg_hr"]) if s["avg_hr"] is not None else "--")
    if key == "cover_stat_power":
        if caps.get("has_power") and s["avg_power"] is not None:
            return True, ("功率 ", f"{s['avg_power']}W")
        if caps.get("has_cad") and s["avg_cad"] is not None:
            return True, ("步频 ", str(s["avg_cad"]))
        return False, ("功率 ", "--")
    if key == "cover_stat_temp":
        ok = bool(caps.get("has_temp") and s["avg_temp"] is not None)
        return ok, ("气温 ", f"{s['avg_temp']}°C" if s["avg_temp"] is not None else "--°C")
    return False, ("", "")


def default_comp_layout(aspect, ctx=None):
    """Default cover layout: original elements + available data-bar items visible; 14 summary HUDs hidden.

    ctx (optional): {"title", "sec_table", "caps"} — used to measure the split data-bar item widths and
    decide default visibility from available sensors. Without ctx, estimated widths are used.
    """
    W0, H0 = ASPECTS.get(aspect, ASPECTS["9:16"])
    cfg = LAYOUTS.get(aspect, LAYOUTS["9:16"])
    d = {}
    d["cover_title"] = {"x": cfg["left_x"] - _ELEM_PAD, "y": cfg["title_y"] - _ELEM_PAD, "scale": 1.0, "visible": True}
    d["cover_distance"] = {"x": cfg["left_x"] - _ELEM_PAD, "y": cfg["dist_y"] - _ELEM_PAD, "scale": 1.0, "visible": True}
    d["cover_rule"] = {"x": float(cfg["left_x"]), "y": float(cfg["rule_y"] - 1), "scale": 1.0, "visible": True}
    rb = cfg["route_box"]
    d["cover_route"] = {"x": float(rb[0] - _ROUTE_PAD), "y": float(rb[1] - _ROUTE_PAD), "scale": 1.0, "visible": True}

    # split original data-bar items: laid out left-to-right at the original telemetry line
    x = float(cfg["left_x"] - _STAT_PAD)
    tel_y = float(cfg["tel_y"])
    for k in COVER_STAT_KEYS:
        vis = True
        w_px, h_px = 120.0, 40.0
        if ctx is not None:
            try:
                vis, _lv = _stat_visibility_and_value(k, ctx["sec_table"], ctx["caps"])
                sp = render_cover_element(k, aspect, ctx.get("title") or "", ctx["sec_table"], ctx["caps"], out_scale=1.0)
                w_px, h_px = float(sp.width), float(sp.height)
            except Exception:
                w_px, h_px = 120.0, 40.0
        d[k] = {"x": x, "y": tel_y - h_px / 2.0, "scale": 1.0, "visible": bool(vis)}
        x += w_px + 4.0

    # 14 summary HUD components: hidden by default, parked in two bottom columns (7 rows each)
    base_y = max(120.0, H0 - 740.0)
    row_h = 100.0
    for i, k in enumerate(COVER_HUD_KEYS):
        col, r = divmod(i, 7)
        cx = 60.0 if col == 0 else round(W0 * 0.48, 1)
        d[k] = {"x": float(cx), "y": float(base_y + r * row_h), "scale": 1.0, "visible": False}
    return d


def normalize_comp_layout(layout, aspect, ctx=None):
    dft = default_comp_layout(aspect, ctx=ctx)
    out = {}
    for k in COVER_COMP_KEYS:
        cur = (layout or {}).get(k) or {}
        d = dft[k]
        out[k] = {
            "x": float(cur.get("x", d["x"])),
            "y": float(cur.get("y", d["y"])),
            "scale": float(cur.get("scale", d["scale"])),
            "visible": bool(cur.get("visible", d["visible"])),
        }
    return out


def draw_soft_text(draw, pos, text, font, fill, anchor="la", shadow=(0, 0, 0, 200), offset=(4, 5), blur_layer=None):
    x, y = pos
    if blur_layer is not None:
        bd = ImageDraw.Draw(blur_layer)
        bd.text((x + offset[0], y + offset[1]), text, font=font, fill=shadow, anchor=anchor)
    else:
        draw.text((x + offset[0], y + offset[1]), text, font=font, fill=shadow, anchor=anchor)
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)


def build_sky_vignette(w, h, top_reach=0.56, top_strength=0.56):
    pw, ph = max(60, w // 8), max(48, h // 8)
    small = Image.new("RGBA", (pw, ph), (6, 12, 16, 0))
    px = small.load()
    for y in range(ph):
        ny = y / (ph - 1)
        if ny < top_reach:
            t = 1.0 - (ny / top_reach)
            top_a = (t * t * (3.0 - 2.0 * t)) * top_strength
        else:
            top_a = 0.0
        bot_a = max(0.0, (ny - 0.80) / 0.20) ** 1.4 * 0.28
        a = int(min(0.68, top_a + bot_a) * 255)
        for x in range(pw):
            px[x, y] = (7, 13, 18, a)
    return small.resize((w, h), Image.Resampling.BILINEAR)


def render_route_overlay(w, h, route_box, sec_table, lat_ref_cos, rs=1.0):
    SS = 2
    W2, H2 = w * SS, h * SS
    route_layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    box_2x = tuple(c * SS for c in route_box)
    pts = project_points(sec_table, box_2x, lat_ref_cos=lat_ref_cos)
    sd = ImageDraw.Draw(route_layer)
    sd.line([(x + 4, y + 5) for x, y in pts], fill=(0, 0, 0, 135), width=18, joint="curve")

    glow = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.line(pts, fill=(34, 227, 212, 125), width=26, joint="curve")
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(2, 9 * rs)))
    route_layer = Image.alpha_composite(route_layer, glow)

    cd = ImageDraw.Draw(route_layer)
    cd.line(pts, fill=(72, 240, 200, 248), width=max(3, int(round(10 * rs))), joint="curve")
    cd.line(pts, fill=(228, 255, 248, 235), width=max(2, int(round(4 * rs))), joint="curve")

    sprite_r = max(28, int((86 if w >= 1800 else 74) * rs))
    sprite = make_firefly_sprite(sprite_r)
    sr = sprite.width // 2
    fx, fy = pts[-1]
    route_layer.alpha_composite(sprite, (int(fx - sr), int(fy - sr)))
    return route_layer.resize((w, h), Image.Resampling.LANCZOS)


def derive_telemetry_items(sec_table, caps):
    moving = [r for r in sec_table if r["speed"] > 0.6]
    avg_spd = (sum(r["speed"] for r in moving) / len(moving)) if moving else 0.0
    items = []
    if avg_spd > 0.3:
        p_sec = int(round(1000.0 / avg_spd))
        items.append(("配速 ", f"{p_sec // 60}'{p_sec % 60:02d}\""))
    if caps["has_hr"]:
        hrs = [r["hr"] for r in sec_table if r["hr"] > 0]
        if hrs:
            items.append(("心率 ", str(int(round(sum(hrs) / len(hrs))))))
    if caps["has_power"]:
        pwrs = [r["power"] for r in sec_table if r["power"] > 10]
        if pwrs:
            items.append(("功率 ", f"{int(round(sum(pwrs) / len(pwrs)))}W"))
    elif caps.get("has_cad"):
        cads = [r["cad"] for r in sec_table if r["cad"] > 0]
        if cads:
            items.append(("步频 ", str(int(round(sum(cads) / len(cads))))))
    if caps["has_temp"]:
        temps = [r["temp"] for r in sec_table if r["temp"] is not None]
        if temps:
            items.append(("气温 ", f"{int(round(sum(temps) / len(temps)))}°C"))
    return items


def build_bg(src_img, W, H, zoom=1.0, offx=0.0, offy=0.0):
    """Cover-fit + zoom + pan (offx/offy in [-1, 1] of remaining margin from center)."""
    src = src_img.convert("RGB")
    sw, sh = src.size
    base_scale = max(W / sw, H / sh)
    scale = base_scale * max(1.0, float(zoom))
    nw, nh = max(W, int(round(sw * scale))), max(H, int(round(sh * scale)))
    r = src.resize((nw, nh), LANCZOS)
    mx, my = (nw - W) / 2.0, (nh - H) / 2.0
    cx = nw / 2.0 + max(-1.0, min(1.0, float(offx))) * mx
    cy = nh / 2.0 + max(-1.0, min(1.0, float(offy))) * my
    x0 = int(round(min(max(cx - W / 2.0, 0), nw - W)))
    y0 = int(round(min(max(cy - H / 2.0, 0), nh - H)))
    return r.crop((x0, y0, x0 + W, y0 + H))


def render_cover_base(src_img, aspect, zoom=1.0, offx=0.0, offy=0.0, render_scale=1.0):
    """Background only: video frame (cover-fit + pan/zoom) + contrast/color boost + top sky vignette."""
    if aspect not in ASPECTS:
        aspect = "9:16"
    W0, H0 = ASPECTS[aspect]
    cfg = LAYOUTS.get(aspect) or LAYOUTS["9:16"]
    rs = float(render_scale)
    W, H = max(64, int(round(W0 * rs))), max(64, int(round(H0 * rs)))
    base = build_bg(src_img, W, H, zoom, offx, offy)
    base = ImageEnhance.Contrast(base).enhance(1.14)
    base = ImageEnhance.Color(base).enhance(1.16)
    canvas = base.convert("RGBA")
    canvas = Image.alpha_composite(canvas, build_sky_vignette(W, H, top_reach=cfg["vig_reach"], top_strength=cfg["vig_str"]))
    return canvas.convert("RGB")


# ----------------------------------------------------------------------------
# Original cover elements as movable sprites (RGBA, rendered at out_scale)
# ----------------------------------------------------------------------------

def _blur_compose(fg, sh, s):
    sh = sh.filter(ImageFilter.GaussianBlur(radius=max(1.0, 7 * s)))
    return Image.alpha_composite(sh, fg)


def _has_cjk(text):
    return any("\u4e00" <= ch <= "\u9fff" for ch in (text or ""))


def _stat_ref_height(aspect, s):
    """Fixed text line height (px) for the original data-bar baseline typography at scale s."""
    c = LAYOUTS.get(aspect) or LAYOUTS["9:16"]
    f_lbl = load_cn_font(max(8, int(round(c["lbl_sz"] * s))), bold=False)
    f_val_cn = load_cn_font(max(10, int(round(c["val_sz"] * s))), bold=True)
    f_val_en = load_font(max(10, int(round(c["val_sz"] * s))))
    d0 = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    hs = []
    for txt, fnt in (("配速国", f_lbl), ("国阴", f_val_cn), ("0128W", f_val_en)):
        try:
            bb = d0.textbbox((0, 0), txt, font=fnt, anchor="lm")
            hs.append(bb[3] - bb[1])
        except Exception:
            pass
    return max(hs) if hs else int(round(c["val_sz"] * s * 1.25))


def stat_item_sprite(aspect, label, value, out_scale=1.0):
    """Baseline data-bar text item: small CN label + white value, identical size/font/color/padding.

    Every text-type cover component (split data-bar items and all summary metric texts) uses this
    renderer so control height, font sizes, colors, shadow and padding match exactly.
    """
    if aspect not in ASPECTS:
        aspect = "9:16"
    c = LAYOUTS.get(aspect) or LAYOUTS["9:16"]
    s = max(0.05, float(out_scale))
    d0 = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    f_lbl = load_cn_font(max(8, int(round(c["lbl_sz"] * s))), bold=False)
    v_sz = max(10, int(round(c["val_sz"] * s)))
    f_val = load_cn_font(v_sz, bold=True) if _has_cjk(value) else load_font(v_sz)
    pad = max(4, int(round(_STAT_PAD * s)))
    label = label or ""
    value = value if value is not None else ""
    bl = d0.textbbox((0, 0), label, font=f_lbl, anchor="lm") if label else (0, 0, 0, 0)
    bv = d0.textbbox((0, 0), value, font=f_val, anchor="lm") if value else (0, 0, 0, 0)
    lw = (bl[2] - bl[0]) if label else 0
    vw = (bv[2] - bv[0]) if value else 0
    text_h = _stat_ref_height(aspect, s)
    W = int(math.ceil(lw + vw)) + 2 * pad
    H = int(math.ceil(text_h)) + 2 * pad
    fg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fg)
    cy = H / 2.0
    off_lbl = (max(1, int(round(2 * s))), max(1, int(round(2 * s))))
    off_val = (max(1, int(round(2 * s))), max(2, int(round(3 * s))))
    x = float(pad)
    if label:
        draw_soft_text(fd, (x - bl[0], cy), label, f_lbl, fill=(215, 232, 228, 240), anchor="lm",
                       shadow=(0, 0, 0, 195), offset=off_lbl, blur_layer=sh)
        x += lw
    if value:
        draw_soft_text(fd, (x - bv[0], cy), value, f_val, fill=(255, 255, 255, 255), anchor="lm",
                       shadow=(0, 0, 0, 205), offset=off_val, blur_layer=sh)
    return _blur_compose(fg, sh, s)


def render_cover_element(kind, aspect, title, sec_table, caps, stats_override=None, out_scale=1.0):
    """Render one original cover element as a tight RGBA sprite at `out_scale` (1.0 = native px)."""
    if aspect not in ASPECTS:
        aspect = "9:16"
    c = LAYOUTS.get(aspect) or LAYOUTS["9:16"]
    s = max(0.05, float(out_scale))
    d0 = ImageDraw.Draw(Image.new("RGBA", (4, 4)))

    if kind == "cover_title":
        title = title or ""
        f = load_cn_font(max(8, int(round(c["title_candidates"][-1] * s))), bold=True)
        for sz in c["title_candidates"]:
            cand = load_cn_font(max(8, int(round(sz * s))), bold=True)
            if d0.textbbox((0, 0), title, font=cand, anchor="la")[2] <= c["max_title_w"] * s:
                f = cand
                break
        b = d0.textbbox((0, 0), title, font=f, anchor="la")
        pad = max(4, int(round(_ELEM_PAD * s)))
        W = int(math.ceil(b[2] - b[0])) + 2 * pad
        H = int(math.ceil(b[3] - b[1])) + 2 * pad
        fg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fg)
        off = (max(1, int(round(4 * s))), max(2, int(round(5 * s))))
        draw_soft_text(fd, (pad - b[0], pad - b[1]), title, f, fill=(255, 255, 255, 255), anchor="la",
                       shadow=(0, 0, 0, 210), offset=off, blur_layer=sh)
        return _blur_compose(fg, sh, s)

    if kind == "cover_distance":
        total_km = sec_table[-1]["dist"] / 1000.0
        f_num = load_font(max(10, int(round(c["dist_num_sz"] * s))))
        f_unit = load_cn_font(max(10, int(round(c["dist_unit_sz"] * s))), bold=True)
        num_str, unit_str = f"{total_km:.2f}", " 公里"
        bn = d0.textbbox((0, 0), num_str, font=f_num, anchor="la")
        bu = d0.textbbox((0, 0), unit_str, font=f_unit, anchor="la")
        nw, uw = bn[2] - bn[0], bu[2] - bu[0]
        unit_dy = int(round(c["unit_dy"] * s))
        pad = max(4, int(round(_ELEM_PAD * s)))
        W = pad * 2 + nw + uw
        H = pad * 2 + max(bn[3] - bn[1], unit_dy + (bu[3] - bu[1]))
        fg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fg)
        off = (max(1, int(round(4 * s))), max(2, int(round(5 * s))))
        draw_soft_text(fd, (pad - bn[0], pad - bn[1]), num_str, f_num, fill=(79, 244, 210, 255), anchor="la",
                       shadow=(0, 0, 0, 215), offset=off, blur_layer=sh)
        draw_soft_text(fd, (pad + nw - bu[0], pad + unit_dy - bu[1]), unit_str, f_unit, fill=(210, 255, 245, 245),
                       anchor="la", shadow=(0, 0, 0, 200),
                       offset=(max(1, int(round(3 * s))), max(2, int(round(4 * s)))), blur_layer=sh)
        return _blur_compose(fg, sh, s)

    if kind == "cover_rule":
        w = max(4, int(round(c["rule_w"] * s)))
        h = max(2, int(round(3 * s)))
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(img).line((0, h // 2, w, h // 2), fill=(79, 244, 210, 140), width=max(1, int(round(2 * s))))
        return img

    if kind in COVER_STAT_KEYS:
        _vis, (lbl, val) = _stat_visibility_and_value(kind, sec_table, caps)
        if stats_override:
            lbl, val = "", stats_override
        return stat_item_sprite(aspect, lbl, val, out_scale=s)

    if kind == "cover_route":
        rb = c["route_box"]
        rw, rh = rb[2] - rb[0], rb[3] - rb[1]
        p = _ROUTE_PAD
        w = max(16, int(round((rw + 2 * p) * s)))
        h = max(16, int(round((rh + 2 * p) * s)))
        box = (p * s, p * s, (p + rw) * s, (p + rh) * s)
        return render_route_overlay(w, h, box, sec_table, caps["lat_ref_cos"], rs=s)

    raise KeyError(kind)


def compose_cover(src_img, aspect, zoom=1.0, offx=0.0, offy=0.0, render_scale=1.0,
                  overlays=None, out_path=None):
    """Compose final cover: base + overlays [(RGBA sprite sized at full-res px, x, y) in full cover px]."""
    if aspect not in ASPECTS:
        aspect = "9:16"
    W0, H0 = ASPECTS[aspect]
    rs = float(render_scale)
    W, H = max(64, int(round(W0 * rs))), max(64, int(round(H0 * rs)))
    canvas = render_cover_base(src_img, aspect, zoom, offx, offy, rs).convert("RGBA")
    for ov in overlays or []:
        try:
            im, ox, oy = ov
        except Exception:
            continue
        if im is None:
            continue
        if im.mode != "RGBA":
            im = im.convert("RGBA")
        if abs(rs - 1.0) > 1e-4:
            im = im.resize((max(1, int(round(im.width * rs))), max(1, int(round(im.height * rs)))),
                           Image.Resampling.LANCZOS)
        dx, dy = int(round(ox * rs)), int(round(oy * rs))
        if dx < 0:
            im = im.crop((-dx, 0, im.width, im.height))
            dx = 0
        if dy < 0:
            im = im.crop((0, -dy, im.width, im.height))
            dy = 0
        if im.width > 0 and im.height > 0 and dx < W and dy < H:
            canvas.alpha_composite(im, (dx, dy))
    out = canvas.convert("RGB")
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        if str(out_path).lower().endswith(".png"):
            out.save(out_path, "PNG")
        else:
            out.save(out_path, "JPEG", quality=95, subsampling=0)
    return out
