#!/usr/bin/env python3
"""
Generate clean documentary-style cover images for a sports vlog:
  - 16:9 (1920x1080) landscape cover
  - 4:3  (1440x1080) feed cover
  - 9:16 (1080x1920) vertical portrait cover
Combines a real scenery/landmark frame with a smooth top sky vignette,
2x supersampled glowing cyan-green GPS route, and FIT telemetry stats.
"""

import argparse
import os
import sys
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from render_hud import (  # noqa: E402
    load_cn_font,
    load_fit_records,
    load_font,
    make_firefly_sprite,
    parse_iso_utc,
    project_points,
)


def draw_soft_text(draw, pos, text, font, fill, anchor="la", shadow=(0, 0, 0, 200), offset=(4, 5), blur_layer=None):
    x, y = pos
    if blur_layer is not None:
        bd = ImageDraw.Draw(blur_layer)
        bd.text((x + offset[0], y + offset[1]), text, font=font, fill=shadow, anchor=anchor)
    else:
        draw.text((x + offset[0], y + offset[1]), text, font=font, fill=shadow, anchor=anchor)
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)


def center_crop_resize(img, target_w, target_h):
    """Aspect-preserving cover-fit center crop & high-quality Lanczos resize."""
    src_w, src_h = img.size
    target_ratio = target_w / target_h
    src_ratio = src_w / src_h
    if src_ratio > target_ratio:
        new_w = int(round(src_h * target_ratio))
        left = (src_w - new_w) // 2
        img = img.crop((left, 0, left + new_w, src_h))
    elif src_ratio < target_ratio:
        new_h = int(round(src_w / target_ratio))
        top = (src_h - new_h) // 2
        img = img.crop((0, top, src_w, top + new_h))
    return img.resize((target_w, target_h), Image.Resampling.LANCZOS)


def build_sky_vignette(w, h, top_reach=0.56, top_strength=0.56):
    """Smooth continuous top-sky gradient so title & route stand out cleanly without seams."""
    pw, ph = max(120, w // 8), max(90, h // 8)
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


def render_route_overlay(w, h, route_box, sec_table, lat_ref_cos):
    """Render 2x supersampled glowing cyan-green GPS route into route_box=(x0,y0,x1,y1)."""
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
    glow = glow.filter(ImageFilter.GaussianBlur(radius=9))
    route_layer = Image.alpha_composite(route_layer, glow)

    cd = ImageDraw.Draw(route_layer)
    cd.line(pts, fill=(72, 240, 200, 248), width=10, joint="curve")
    cd.line(pts, fill=(228, 255, 248, 235), width=4, joint="curve")

    sprite_r = 86 if w >= 1800 else 74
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


def render_cover(src_img, aspect, title, stats_override, sec_table, caps, out_path):
    total_km = sec_table[-1]["dist"] / 1000.0
    if aspect == "16:9":
        W, H = 1920, 1080
        route_box = (1245, 72, 1810, 402)
        left_x = 96
        max_title_w = 1060
        title_candidates = [94, 86, 78, 70]
        title_y = 92
        dist_num_sz, dist_unit_sz, dist_y, unit_dy = 108, 54, 222, 42
        rule_y, rule_w = 360, 695
        lbl_sz, val_sz, tel_y = 28, 31, 398
        vig_reach, vig_str = 0.56, 0.56
    elif aspect == "4:3":
        W, H = 1440, 1080
        route_box = (985, 64, 1380, 326)
        left_x = 68
        max_title_w = 845
        title_candidates = [76, 70, 64, 58]
        title_y = 84
        dist_num_sz, dist_unit_sz, dist_y, unit_dy = 92, 46, 194, 36
        rule_y, rule_w = 316, 610
        lbl_sz, val_sz, tel_y = 24, 26, 352
        vig_reach, vig_str = 0.56, 0.56
    else:  # 9:16 (1080x1920)
        W, H = 1080, 1920
        route_box = (470, 415, 1008, 705)
        left_x = 68
        max_title_w = 944
        title_candidates = [86, 78, 70, 62]
        title_y = 108
        dist_num_sz, dist_unit_sz, dist_y, unit_dy = 104, 50, 224, 42
        rule_y, rule_w = 354, W - 136
        lbl_sz, val_sz, tel_y = 25, 28, 390
        vig_reach, vig_str = 0.48, 0.62

    base = center_crop_resize(src_img, W, H)
    base = ImageEnhance.Contrast(base).enhance(1.14)
    base = ImageEnhance.Color(base).enhance(1.16)
    canvas = base.convert("RGBA")

    canvas = Image.alpha_composite(canvas, build_sky_vignette(W, H, top_reach=vig_reach, top_strength=vig_str))
    canvas = Image.alpha_composite(canvas, render_route_overlay(W, H, route_box, sec_table, caps["lat_ref_cos"]))

    shadow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fg_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(fg_layer)

    f_hero = load_cn_font(title_candidates[-1], bold=True)
    for sz in title_candidates:
        cand = load_cn_font(sz, bold=True)
        tw = draw.textbbox((0, 0), title, font=cand)[2]
        if tw <= max_title_w:
            f_hero = cand
            break
    draw_soft_text(draw, (left_x, title_y), title, f_hero, fill=(255, 255, 255, 255), anchor="la", shadow=(0, 0, 0, 210), offset=(4, 5), blur_layer=shadow_layer)

    f_dist_num = load_font(dist_num_sz)
    f_dist_unit = load_font(dist_unit_sz)
    num_str = f"{total_km:.2f}"
    unit_str = " KM"
    nw = draw.textbbox((0, 0), num_str, font=f_dist_num)[2]
    draw_soft_text(draw, (left_x, dist_y), num_str, f_dist_num, fill=(79, 244, 210, 255), anchor="la", shadow=(0, 0, 0, 215), offset=(4, 5), blur_layer=shadow_layer)
    draw_soft_text(draw, (left_x + nw, dist_y + unit_dy), unit_str, f_dist_unit, fill=(210, 255, 245, 245), anchor="la", shadow=(0, 0, 0, 200), offset=(3, 4), blur_layer=shadow_layer)

    draw.line((left_x, rule_y, left_x + rule_w, rule_y), fill=(79, 244, 210, 140), width=2)

    f_tel_lbl = load_cn_font(lbl_sz, bold=False)
    f_tel_val = load_font(val_sz)
    if stats_override:
        draw_soft_text(draw, (left_x, tel_y), stats_override, f_tel_lbl, fill=(240, 248, 246, 250), anchor="lm", shadow=(0, 0, 0, 200), offset=(2, 3), blur_layer=shadow_layer)
    else:
        items = derive_telemetry_items(sec_table, caps)
        sep = "  ·  "
        cur_x = left_x
        for idx, (lbl, val) in enumerate(items):
            if idx > 0:
                draw_soft_text(draw, (cur_x, tel_y), sep, f_tel_val, fill=(79, 244, 210, 210), anchor="lm", shadow=(0, 0, 0, 195), offset=(2, 2), blur_layer=shadow_layer)
                cur_x += draw.textbbox((0, 0), sep, font=f_tel_val)[2]
            draw_soft_text(draw, (cur_x, tel_y + 1), lbl, f_tel_lbl, fill=(215, 232, 228, 240), anchor="lm", shadow=(0, 0, 0, 195), offset=(2, 2), blur_layer=shadow_layer)
            cur_x += draw.textbbox((0, 0), lbl, font=f_tel_lbl)[2]
            draw_soft_text(draw, (cur_x, tel_y), val, f_tel_val, fill=(255, 255, 255, 255), anchor="lm", shadow=(0, 0, 0, 205), offset=(2, 3), blur_layer=shadow_layer)
            cur_x += draw.textbbox((0, 0), val, font=f_tel_val)[2]

    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=7))
    canvas = Image.alpha_composite(canvas, shadow_layer)
    canvas = Image.alpha_composite(canvas, fg_layer)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if out_path.lower().endswith(".png"):
        canvas.save(out_path, "PNG")
    else:
        canvas.convert("RGB").save(out_path, "JPEG", quality=95, subsampling=0)
    print(f"Saved {aspect} ({W}x{H}) cover image to {out_path}")


def main():
    parser = argparse.ArgumentParser(description="Generate clean 16:9, 4:3, and/or 9:16 sports vlog cover images")
    parser.add_argument("--fit", required=True, help="Path to .fit activity file")
    parser.add_argument("--bg", required=True, help="Background scenery/landmark image path (PNG/JPG)")
    parser.add_argument("--title", required=True, help="Main cover title text")
    parser.add_argument("--out", required=True, help="Output JPEG/PNG path (prefix when --aspect both or all)")
    parser.add_argument("--aspect", choices=["16:9", "4:3", "9:16", "both", "all"], default="both", help="Cover aspect ratio: 16:9, 4:3, 9:16, both (16:9+4:3), all (all 3)")
    parser.add_argument("--truncate-end-utc", help="Optional ISO UTC cutoff for trailing FIT data")
    parser.add_argument("--stats", help="Optional custom telemetry bar text (overrides auto FIT metrics)")
    args = parser.parse_args()

    end_utc = parse_iso_utc(args.truncate_end_utc)
    sec_table, _, _, caps = load_fit_records(args.fit, end_utc=end_utc)
    src_img = Image.open(args.bg).convert("RGB")

    if args.aspect in ("both", "all"):
        stem, ext = os.path.splitext(args.out)
        if not ext:
            ext = ".jpg"
        targets = ["16:9", "4:3"] if args.aspect == "both" else ["16:9", "4:3", "9:16"]
        for asp in targets:
            tag = asp.replace(":", "x")
            render_cover(src_img, asp, args.title, args.stats, sec_table, caps, f"{stem}_{tag}{ext}")
    else:
        render_cover(src_img, args.aspect, args.title, args.stats, sec_table, caps, args.out)


if __name__ == "__main__":
    main()
