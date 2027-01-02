"""Overlay scene: samples FIT/weather at any timestamp and composites component sprites.

Every HUD component is a standalone RGBA sprite placed at its own layout (x, y, scale),
so all components are freely positionable in the GUI and the same code renders both
editor previews and final video frames.
"""

import datetime
import math

from PIL import Image, ImageDraw

from . import components as C
from . import weather as wx
from .fitcore import (
    LANCZOS, composite_live_marker_3x, draw_shadow_text, lerp_angle,
    load_cn_font, load_fit_records, load_font, make_firefly_sprite, project_points,
)

CANVAS = {"portrait": (1080, 1920), "landscape": (1920, 1080)}


class Scene:
    def __init__(self, fit_path, orientation="portrait", layout=None, weather_samples=None,
                 tz_offset=8.0, city="", native_size=None):
        self.orientation = orientation
        self.city = city or ""
        self.design_w, self.design_h = CANVAS[orientation]
        # native_size: render at the source video's own WxH; layout is scaled uniformly & centered
        self.native_size = (int(native_size[0]), int(native_size[1])) if native_size else None
        if self.native_size:
            W, H = self.native_size
            self.k = min(W / float(self.design_w), H / float(self.design_h))
            self.ox = (W - self.design_w * self.k) / 2.0
            self.oy = (H - self.design_h * self.k) / 2.0
            self.W, self.H = W, H
        else:
            self.k = 1.0
            self.ox = self.oy = 0.0
            self.W, self.H = self.design_w, self.design_h
        self.sec_table, self.t0, self.t1, self.caps = load_fit_records(fit_path)
        self.tz_offset = float(tz_offset)
        self.layout = C.normalize_layout(layout, orientation)
        self.weather_samples = weather_samples or []
        self.total_km = self.sec_table[-1]["dist"] / 1000.0
        alts = [r["alt"] for r in self.sec_table]
        self.min_alt = min(alts)
        self.max_alt = max(alts)
        self.alt_span = max(self.max_alt - self.min_alt, 5.0)
        self._init_minimap()
        self._sprite_cache = {}
        self._card_cache = {}

    # ------------------------------------------------------------------ minimap
    def _init_minimap(self):
        pad_x, pad_y = 16, 12
        self.map_w, self.map_h = C.MINIMAP_W, C.MINIMAP_H
        self.map_pts = project_points(
            self.sec_table, (pad_x, pad_y, self.map_w - pad_x, self.map_h - pad_y),
            self.caps["lat_ref_cos"],
        )
        self.map_ss = 3
        hi = Image.new("RGBA", (self.map_w * self.map_ss, self.map_h * self.map_ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(hi)
        pts_hi = [(x * self.map_ss, y * self.map_ss) for x, y in self.map_pts]
        self.map_pts_hi = pts_hi
        d.line([(x + self.map_ss, y + self.map_ss) for x, y in pts_hi], fill=(0, 0, 0, 115),
               width=18, joint="curve")
        d.line(pts_hi, fill=(220, 232, 236, 185), width=12, joint="curve")
        self.map_base_hi = hi

    def _minimap_sprite(self, st, scale):
        ss = self.map_ss
        buf = self.map_base_hi.copy()
        i0 = st["idx0"]
        if i0 >= 1:
            d = ImageDraw.Draw(buf)
            cur_hi = (st["cur"][0] * ss, st["cur"][1] * ss)
            pts = self.map_pts_hi[: i0 + 1] + [cur_hi]
            d.line(pts, fill=(34, 227, 212, 105), width=30, joint="curve")
            d.line(pts, fill=(255, 255, 255, 245), width=12, joint="curve")
        res = buf.resize((self.map_w, self.map_h), LANCZOS)
        composite_live_marker_3x(
            res, st["prev"], st["cur"], st["angle"],
            fg_fill=(255, 255, 255, 240), stroke_width=4.0,
            halo_fill=(88, 232, 182, 215), halo_r=15,
            arrow_len=9, arrow_wing=7, arrow_tail=3, scale=3,
        )
        if abs(scale - 1.0) > 1e-3:
            res = res.resize((max(4, int(round(self.map_w * scale))), max(4, int(round(self.map_h * scale)))), LANCZOS)
        return res

    # ------------------------------------------------------------------ sampling
    def values_at(self, abs_ts):
        n = len(self.sec_table)
        frac = abs_ts - self.t0
        if frac <= 0:
            idx0, u, e = 0, 0.0, 0.0
        elif frac >= n - 1:
            idx0, u, e = n - 1, 0.0, 1.0
        else:
            idx0 = int(math.floor(frac))
            u = frac - idx0
            tu = min(1.0, u / 0.45)
            e = 1.0 - (1.0 - tu) ** 2.2
        idx1 = min(n - 1, idx0 + 1)
        r0, r1 = self.sec_table[idx0], self.sec_table[idx1]

        def mix(a, b):
            return a * (1.0 - e) + b * e

        dist_km = mix(r0["dist"], r1["dist"]) / 1000.0
        ps0, ps1 = r0["pace_sec"], r1["pace_sec"]
        if ps0 > 0 and ps1 > 0:
            p_sec = int(round(mix(ps0, ps1)))
            pace_str = f"{p_sec // 60}'{p_sec % 60:02d}\""
        elif ps1 > 0:
            p_sec = int(round(ps1))
            pace_str = f"{p_sec // 60}'{p_sec % 60:02d}\""
        else:
            pace_str = "--'--\""

        hr = int(round(mix(r0["hr"], r1["hr"])))
        power = int(round(mix(r0["power"], r1["power"])))
        cad = int(round(mix(r0["cad"], r1["cad"])))
        alt = mix(r0["alt"], r1["alt"])
        slope = mix(r0["slope"], r1["slope"])

        local_tz = datetime.timezone(datetime.timedelta(hours=self.tz_offset))
        dt_local = datetime.datetime.fromtimestamp(abs_ts, tz=local_tz)
        time_str = f"{dt_local.strftime('%Y/ %m/ %d')}   {dt_local.strftime('%H:%M:%S')}"

        weather = wx.nearest_sample(self.weather_samples, abs_ts, max_gap=45 * 60) if self.weather_samples else None

        p0 = self.map_pts[idx0]
        p1 = self.map_pts[idx1]
        uu = max(0.0, min(1.0, frac - idx0)) if 0 <= frac - idx0 <= 1 else 0.0
        cur = (p0[0] * (1 - uu) + p1[0] * uu, p0[1] * (1 - uu) + p1[1] * uu)
        angle = lerp_angle(r0["angle"], r1["angle"], uu)

        return {
            "dist_km": dist_km, "pace_str": pace_str, "hr": hr, "power": power, "cad": cad,
            "alt": alt, "slope": slope, "temp": r0["temp"], "time_str": time_str,
            "weather": weather, "idx0": idx0, "u": uu, "cur": cur, "prev": p0, "angle": angle,
        }

    # ------------------------------------------------------------------ components
    def render_comp(self, name, st):
        lay = self.layout.get(name, {})
        s = float(lay.get("scale", 1.0)) * self.k
        caps = self.caps
        if name == "distance":
            return C.metric_sprite(f"{st['dist_km']:.2f}", " Km", "Distance", scale=s)
        if name == "pace":
            return C.metric_sprite(st["pace_str"], "", "Pace", scale=s)
        if name == "hr":
            return C.metric_sprite(str(st["hr"]) if st["hr"] > 0 else "--", " Bpm", "Heart rate", scale=s)
        if name == "cadence":
            return C.metric_sprite(str(st["cad"]) if st["cad"] > 0 else "--", " Spm", "Cadence", scale=s)
        if name == "power":
            if caps.get("has_power"):
                return C.metric_sprite(str(st["power"]) if st["power"] > 0 else "--", " W", "Power", scale=s)
            return C.metric_sprite(str(st["cad"]) if st["cad"] > 0 else "--", " Spm", "Cadence",
                                   value_color=C.MINT, scale=s)
        if name == "elevation":
            frac = (st["alt"] - self.min_alt) / self.alt_span
            return C.small_metric_sprite(f"{int(round(st['alt']))} M", "Elevation", "bar", frac, scale=s)
        if name == "slope":
            return C.small_metric_sprite(f"{int(round(st['slope']))}%", "Slope", "tri",
                                         abs(st["slope"]) / 12.0, scale=s)
        if name == "temp":
            tv = f"{st['temp']}°C" if st["temp"] is not None else "--°C"
            return C.small_metric_sprite(tv, "Temp", None, 0, scale=s)
        if name == "timestamp":
            return C.timestamp_sprite(st["time_str"], scale=s)
        if name == "weather":
            return C.weather_sprite(st.get("weather"), scale=s, city=self.city)
        if name == "minimap":
            return self._minimap_sprite(st, s)
        if name == "totaldist":
            return C.totaldist_sprite(st["dist_km"], self.total_km, scale=s)
        raise KeyError(name)

    def render_frame(self, clip_start_ts, tau):
        """Return (full-canvas RGBA overlay, state) for a body clip at local time tau."""
        st = self.values_at(clip_start_ts + tau)
        canvas = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        for name in C.COMPONENT_KEYS:
            lay = self.layout.get(name) or {}
            if not lay.get("visible", True):
                continue
            sp = self.render_comp(name, st)
            px = self.ox + float(lay.get("x", 0)) * self.k
            py = self.oy + float(lay.get("y", 0)) * self.k
            canvas.alpha_composite(sp, (int(round(px)), int(round(py))))
        return canvas, st

    def comp_rect(self, name, st=None):
        """Sprite dimension at current scale (for layout bounds)."""
        if st is None:
            st = self.values_at(self.t0)
        return self.render_comp(name, st).size

    # ------------------------------------------------------------------ intro card
    def _card_layout(self):
        if self.orientation == "portrait":
            return dict(S=2, RX0=100, RY0=380, RX1=980, RY1=1220, box=(140, 420, 940, 1180),
                        num_y=1300, sub_y=1412)
        return dict(S=2, RX0=430, RY0=110, RX1=1490, RY1=840, box=(500, 160, 1420, 790),
                    num_y=905, sub_y=1015)

    def _card_base(self):
        if "base" in self._card_cache:
            return self._card_cache
        W, H = self.design_w, self.design_h
        cl = self._card_layout()
        S = cl["S"]
        RX0, RY0, RX1, RY1 = cl["RX0"], cl["RY0"], cl["RX1"], cl["RY1"]
        RW, RH = RX1 - RX0, RY1 - RY0
        pts_raw = project_points(self.sec_table, cl["box"], self.caps["lat_ref_cos"])
        # static background route is drawn once at full detail
        pts_raw_hi = [((x - RX0) * S, (y - RY0) * S) for x, y in pts_raw]
        base = Image.new("RGBA", (W, H), (8, 12, 20, 255))
        base_hi = Image.new("RGBA", (RW * S, RH * S), (0, 0, 0, 0))
        ImageDraw.Draw(base_hi).line(pts_raw_hi, fill=(140, 165, 170, 95), width=6 * S, joint="curve")
        base.alpha_composite(base_hi.resize((RW, RH), LANCZOS), (RX0, RY0))
        # animated trail uses a thinned polyline (<= 360 pts): visually identical at 880px,
        # but avoids tens of thousands of segment draws per frame on long runs
        if len(pts_raw) > 360:
            step = len(pts_raw) / 360.0
            pts = [pts_raw[min(len(pts_raw) - 1, int(i * step))] for i in range(360)]
            pts.append(pts_raw[-1])
        else:
            pts = list(pts_raw)
        pts_hi_box = [((x - RX0) * S, (y - RY0) * S) for x, y in pts]

        hrs = [r["hr"] for r in self.sec_table if r["hr"] > 0]
        temps = [r["temp"] for r in self.sec_table if r["temp"] is not None]
        avg_hr = int(round(sum(hrs) / len(hrs))) if hrs else None
        avg_temp = int(round(sum(temps) / len(temps))) if temps else None
        f_cn = load_cn_font(28, bold=False)
        f_en = load_font(30)
        sub = [(f_cn, "全程轨迹")]
        if avg_hr:
            sub += [(f_en, "  ·  "), (f_cn, "平均心率 "), (f_en, str(avg_hr))]
        if avg_temp is not None:
            sub += [(f_en, "  ·  "), (f_en, f"{avg_temp}°C")]
        self._card_cache.update(dict(
            base=base, pts=pts, pts_hi_box=pts_hi_box, cl=cl, sub=sub,
            f_num=load_font(94), f_unit=load_font(46),
            sprite=make_firefly_sprite(64),
        ))
        return self._card_cache

    def card_frames(self, duration=3.5, fps=30.0):
        """Yield full-canvas RGBA frames of the dark-slate firefly route intro card."""
        cc = self._card_base()
        W, H = self.design_w, self.design_h
        base, pts, pts_hi_box, cl = cc["base"], cc["pts"], cc["pts_hi_box"], cc["cl"]
        RX0, RY0, RX1, RY1 = cl["RX0"], cl["RY0"], cl["RX1"], cl["RY1"]
        RW, RH, S = RX1 - RX0, RY1 - RY0, cl["S"]
        f_num, f_unit, sprite, sub = cc["f_num"], cc["f_unit"], cc["sprite"], cc["sub"]
        sr = sprite.width // 2
        pts1 = [(x / float(S), y / float(S)) for (x, y) in pts_hi_box]
        n_pts = len(pts)
        total_frames = max(1, int(round(duration * fps)))
        anim_start = min(0.25, duration * 0.08)
        anim_end = max(anim_start + 0.5, duration - min(0.55, duration * 0.16))
        fade = min(0.35, duration * 0.15)
        num_y, sub_y = cl["num_y"], cl["sub_y"]
        # subtitle + labels never change during the intro: render once into a transparent layer
        sub_img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sub_img)
        tot_w = sum(sd.textbbox((0, 0), txt, font=fnt)[2] for fnt, txt in sub)
        sx0 = (W - tot_w) / 2.0
        for fnt, txt in sub:
            draw_shadow_text(sd, (sx0, sub_y), txt, fnt, fill=(195, 220, 215, 230), anchor="lm")
            sx0 += sd.textbbox((0, 0), txt, font=fnt)[2]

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
            if i0 >= 1:
                # draw the travelled route directly at 1x (no per-frame 2x supersample + resize)
                hi = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
                hd = ImageDraw.Draw(hi)
                trav = pts1[: i0 + 1] + [(hx - RX0, hy - RY0)]
                hd.line(trav, fill=(34, 227, 212, 95), width=16, joint="curve")
                hd.line(trav, fill=(88, 240, 198, 245), width=6, joint="curve")
                frame.alpha_composite(hi, (RX0, RY0))
            frame.alpha_composite(sprite, (int(hx - sr), int(hy - sr)))
            d = ImageDraw.Draw(frame)

            cur_km = (self.sec_table[i0]["dist"] * (1.0 - frac) + self.sec_table[i1]["dist"] * frac) / 1000.0
            num_str, unit_str = f"{cur_km:.2f}", " KM"
            nw = d.textbbox((0, 0), num_str, font=f_num)[2]
            uw = d.textbbox((0, 0), unit_str, font=f_unit)[2]
            x0 = (W - (nw + uw)) / 2.0
            draw_shadow_text(d, (x0, num_y), num_str, f_num, fill=(245, 255, 252, 255), anchor="lm")
            draw_shadow_text(d, (x0 + nw, num_y + 14), unit_str, f_unit, fill=(79, 244, 210, 245), anchor="lm")
            frame.alpha_composite(sub_img)

            alpha_mul = 1.0
            if t < fade:
                alpha_mul = t / fade
            elif t > duration - fade:
                alpha_mul = max(0.0, (duration - t) / fade)
            if alpha_mul < 0.999:
                dark = Image.new("RGBA", (W, H), (8, 12, 20, int((1.0 - alpha_mul) * 255)))
                frame = Image.alpha_composite(frame, dark)
            yield frame

    def card_preview(self, tau, duration=3.5, fps=30.0):
        target = int(round(tau * fps))
        last = None
        for i, fr in enumerate(self.card_frames(duration, fps)):
            last = fr
            if i == target:
                return fr
        return last
