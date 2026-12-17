"""Cover generator with selectable video frame + free pan / zoom positioning.

Adapted from sports-vlog-editor make_cover.py (MIT) — same documentary look
(sky vignette, 2x supersampled glowing GPS route, FIT telemetry bar), plus
`zoom / offx / offy` background transform and scaled preview rendering.
"""

import math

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

# Per-aspect composition (all values in px at the aspect's native size; render_scale multiplies everything).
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
    "4:5": "4:5 · 1080×1350 Instagram",
    "1:1": "1:1 · 1080×1080 方形",
    "2:3": "2:3 · 1080×1620 竖版海报",
    "4:3": "4:3 · 1440×1080 横图 / B站",
    "3:2": "3:2 · 1620×1080 摄影横图",
    "16:9": "16:9 · 1920×1080 横屏 / 视频号",
    "21:9": "21:9 · 2520×1080 宽银幕",
}


def default_aspect(orientation):
    return "9:16" if orientation == "portrait" else "16:9"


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


def render_cover(src_img, aspect, title, stats_override, sec_table, caps,
                 zoom=1.0, offx=0.0, offy=0.0, render_scale=1.0, out_path=None):
    """Render cover; returns RGB PIL image. aspect in ASPECTS keys."""
    if aspect not in ASPECTS:
        aspect = "9:16"
    W0, H0 = ASPECTS[aspect]
    cfg = LAYOUTS.get(aspect) or LAYOUTS["9:16"]
    rs = float(render_scale)
    W, H = max(64, int(round(W0 * rs))), max(64, int(round(H0 * rs)))
    total_km = sec_table[-1]["dist"] / 1000.0

    route_box = cfg["route_box"]
    left_x = cfg["left_x"]
    max_title_w = cfg["max_title_w"]
    title_candidates = cfg["title_candidates"]
    title_y = cfg["title_y"]
    dist_num_sz, dist_unit_sz, dist_y, unit_dy = cfg["dist_num_sz"], cfg["dist_unit_sz"], cfg["dist_y"], cfg["unit_dy"]
    rule_y, rule_w = cfg["rule_y"], cfg["rule_w"]
    lbl_sz, val_sz, tel_y = cfg["lbl_sz"], cfg["val_sz"], cfg["tel_y"]
    vig_reach, vig_str = cfg["vig_reach"], cfg["vig_str"]

    def S(v):
        return v * rs

    base = build_bg(src_img, W, H, zoom, offx, offy)
    base = ImageEnhance.Contrast(base).enhance(1.14)
    base = ImageEnhance.Color(base).enhance(1.16)
    canvas = base.convert("RGBA")

    canvas = Image.alpha_composite(canvas, build_sky_vignette(W, H, top_reach=vig_reach, top_strength=vig_str))
    rbox = tuple(int(round(c * rs)) for c in route_box)
    canvas = Image.alpha_composite(canvas, render_route_overlay(W, H, rbox, sec_table, caps["lat_ref_cos"], rs=rs))

    shadow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fg_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(fg_layer)

    f_hero = load_cn_font(max(10, int(round(title_candidates[-1] * rs))), bold=True)
    for sz in title_candidates:
        cand = load_cn_font(max(10, int(round(sz * rs))), bold=True)
        tw = draw.textbbox((0, 0), title, font=cand)[2]
        if tw <= S(max_title_w):
            f_hero = cand
            break
    off = (max(1, int(round(4 * rs))), max(2, int(round(5 * rs))))
    draw_soft_text(draw, (S(left_x), S(title_y)), title, f_hero, fill=(255, 255, 255, 255), anchor="la",
                   shadow=(0, 0, 0, 210), offset=off, blur_layer=shadow_layer)

    f_dist_num = load_font(max(10, S(dist_num_sz)))
    f_dist_unit = load_font(max(10, S(dist_unit_sz)))
    num_str = f"{total_km:.2f}"
    unit_str = " KM"
    nw = draw.textbbox((0, 0), num_str, font=f_dist_num)[2]
    draw_soft_text(draw, (S(left_x), S(dist_y)), num_str, f_dist_num, fill=(79, 244, 210, 255), anchor="la",
                   shadow=(0, 0, 0, 215), offset=off, blur_layer=shadow_layer)
    draw_soft_text(draw, (S(left_x) + nw, S(dist_y + unit_dy)), unit_str, f_dist_unit, fill=(210, 255, 245, 245),
                   anchor="la", shadow=(0, 0, 0, 200), offset=(max(1, int(round(3 * rs))), max(2, int(round(4 * rs)))),
                   blur_layer=shadow_layer)

    draw.line((S(left_x), S(rule_y), S(left_x + rule_w), S(rule_y)), fill=(79, 244, 210, 140), width=max(1, int(round(2 * rs))))

    f_tel_lbl = load_cn_font(max(10, S(lbl_sz)), bold=False)
    f_tel_val = load_font(max(10, S(val_sz)))
    if stats_override:
        draw_soft_text(draw, (S(left_x), S(tel_y)), stats_override, f_tel_lbl, fill=(240, 248, 246, 250), anchor="lm",
                       shadow=(0, 0, 0, 200), offset=(2, 3), blur_layer=shadow_layer)
    else:
        items = derive_telemetry_items(sec_table, caps)
        sep = "  ·  "
        cur_x = S(left_x)
        for idx, (lbl, val) in enumerate(items):
            if idx > 0:
                draw_soft_text(draw, (cur_x, S(tel_y)), sep, f_tel_val, fill=(79, 244, 210, 210), anchor="lm",
                               shadow=(0, 0, 0, 195), offset=(2, 2), blur_layer=shadow_layer)
                cur_x += draw.textbbox((0, 0), sep, font=f_tel_val)[2]
            draw_soft_text(draw, (cur_x, S(tel_y) + 1), lbl, f_tel_lbl, fill=(215, 232, 228, 240), anchor="lm",
                           shadow=(0, 0, 0, 195), offset=(2, 2), blur_layer=shadow_layer)
            cur_x += draw.textbbox((0, 0), lbl, font=f_tel_lbl)[2]
            draw_soft_text(draw, (cur_x, S(tel_y)), val, f_tel_val, fill=(255, 255, 255, 255), anchor="lm",
                           shadow=(0, 0, 0, 205), offset=(2, 3), blur_layer=shadow_layer)
            cur_x += draw.textbbox((0, 0), val, font=f_tel_val)[2]

    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=max(1.0, 7 * rs)))
    canvas = Image.alpha_composite(canvas, shadow_layer)
    canvas = Image.alpha_composite(canvas, fg_layer)
    out = canvas.convert("RGB")
    if out_path:
        import os
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        if str(out_path).lower().endswith(".png"):
            out.save(out_path, "PNG")
        else:
            out.save(out_path, "JPEG", quality=95, subsampling=0)
    return out
