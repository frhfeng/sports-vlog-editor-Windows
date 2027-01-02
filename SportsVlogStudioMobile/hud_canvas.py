"""Kivy touch canvas for HUD / cover component layout (mobile adaptation of desktop canvas.py).

Supports:
  - single-touch drag with 10px grid snap + canvas center / component alignment guides
  - multi-mode toggle to select multiple components and drag the whole group
  - two-finger pinch to scale the selected group around its bounding-box center
  - +/- scale buttons, select all, clear, reset via public methods
Guide lines are drawn only on this editor canvas; never passed to the renderer.
"""

from kivy.event import EventDispatcher
from kivy.graphics import Color, Line, Rectangle
from kivy.properties import BooleanProperty, ListProperty, NumericProperty, ObjectProperty
from kivy.utils import get_color_from_hex

GRID = 10.0
SNAP_TOL = 8.0
GUIDE_COLOR = get_color_from_hex("#FFD166")
CENTER_COLOR = (1.0, 0.84, 0.40, 0.42)
SEL_COLOR = get_color_from_hex("#4FF4D2")


def pil_to_texture(img, max_side=0, colorfmt="rgba"):
    from PIL import Image
    from kivy.graphics.texture import Texture

    im = img.convert("RGBA") if colorfmt == "rgba" else img.convert("RGB")
    if max_side and max(im.size) > max_side:
        im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    fmt = "rgba" if colorfmt == "rgba" else "rgb"
    tex = Texture.create(size=im.size, colorfmt=fmt)
    tex.blit_buffer(im.tobytes("raw", fmt.upper()), colorfmt=fmt, bufferfmt="ubyte")
    tex.flip_vertical()
    return tex


class HUDTouchCanvas(EventDispatcher):
    """Logic mixin; attach to a Kivy Widget by calling bind_canvas(widget)."""

    canvas_w = NumericProperty(1080)
    canvas_h = NumericProperty(1920)
    bg_texture = ObjectProperty(None)
    layout = ObjectProperty(None, allownone=True)
    selected = ListProperty([])
    multi_mode = BooleanProperty(False)
    snap_enabled = BooleanProperty(True)

    __events__ = ("on_changed", "on_selection", "on_status", "on_need_sprites", "on_reset")

    def __init__(self, widget, **kwargs):
        super().__init__(**kwargs)
        self.widget = widget
        self.sprites = {}
        self.sprite_sizes = {}
        self._drag = None
        self._touches = []
        self._pinch = None
        self._pending = None
        self._guides = []
        widget.bind(size=lambda *a: self.redraw(), pos=lambda *a: self.redraw())

    def on_changed(self, *args):
        pass

    def on_selection(self, names):
        pass

    def on_status(self, text):
        pass

    def on_need_sprites(self, names):
        pass

    def on_reset(self, name):
        pass

    # ------------------------------------------------------------------ view geometry
    def _view(self):
        w, h = self.widget.width, self.widget.height
        k = min(w / float(self.canvas_w), h / float(self.canvas_h))
        ox = (w - self.canvas_w * k) / 2.0
        oy = (h - self.canvas_h * k) / 2.0
        return ox, oy, k

    def _to_canvas(self, local_xy):
        ox, oy, k = self._view()
        return (local_xy[0] - ox) / k, (local_xy[1] - oy) / k

    def _touch_xy(self, touch):
        """Window touch position -> HUD canvas coordinates (widget-local, then canvas)."""
        w = self.widget
        return self._to_canvas((touch.pos[0] - w.x, touch.pos[1] - w.y))

    def _hit(self, cx, cy):
        lay = self.layout
        if not lay:
            return None
        for name in reversed(list(lay.keys())):
            item = lay[name]
            if not item.get("visible", True):
                continue
            w, h = self.sprite_sizes.get(name, (0, 0))
            if item["x"] <= cx <= item["x"] + w and item["y"] <= cy <= item["y"] + h:
                return name
        return None

    def _group_bounds(self, names, positions=None):
        lay = self.layout or {}
        x0 = y0 = 1e18
        x1 = y1 = -1e18
        for n in names:
            item = lay.get(n)
            if item is None:
                continue
            x, y = positions[n] if (positions and n in positions) else (item["x"], item["y"])
            w, h = self.sprite_sizes.get(n, (0, 0))
            x0, y0 = min(x0, x), min(y0, y)
            x1, y1 = max(x1, x + w), max(y1, y + h)
        return None if x0 > x1 else (x0, y0, x1, y1)

    def set_scene(self, cw, ch, bg_pil, sprites_pil, layout):
        self.canvas_w, self.canvas_h = float(cw), float(ch)
        self.bg_texture = pil_to_texture(bg_pil, max_side=960, colorfmt="rgb") if bg_pil is not None else None
        self.sprites = {k: pil_to_texture(v, max_side=1200) for k, v in (sprites_pil or {}).items()}
        self.sprite_sizes = {k: (v.width, v.height) for k, v in self.sprites.items()}
        self.layout = layout
        self.selected = [n for n in self.selected if n in (layout or {})]
        self._guides = []
        self.redraw()

    def set_sprite(self, name, pil_img):
        tex = pil_to_texture(pil_img, max_side=1200)
        self.sprites[name] = tex
        self.sprite_sizes[name] = (tex.width, tex.height)
        self.redraw()

    # ------------------------------------------------------------------ snapping
    def _snap_group(self, names, moved, dx, dy):
        bounds = self._group_bounds(names, moved)
        if bounds is None:
            return dx, dy, []
        x0, y0, x1, y1 = bounds
        ax = [x0, (x0 + x1) / 2.0, x1]
        ay = [y0, (y0 + y1) / 2.0, y1]
        cx_v, cy_v = [(self.canvas_w / 2.0, "center")], [(self.canvas_h / 2.0, "center")]
        for other, item in self.layout.items():
            if other in names or not item.get("visible", True):
                continue
            w, h = self.sprite_sizes.get(other, (0, 0))
            ox, oy = item["x"], item["y"]
            cx_v += [(ox, "comp"), (ox + w / 2.0, "comp"), (ox + w, "comp")]
            cy_v += [(oy, "comp"), (oy + h / 2.0, "comp"), (oy + h, "comp")]
        guides = []
        fx, fy = dx, dy
        best = None
        for a in ax:
            for cv, kind in cx_v:
                d = abs(cv - a)
                if d <= SNAP_TOL and (best is None or d < best[0]):
                    best = (d, cv, a, kind)
        if best:
            fx = dx + (best[1] - best[2])
            guides.append(("v", best[1]))
        else:
            frm = x0 + dx
            fx = dx + (round(frm / GRID) * GRID - frm)
        best = None
        for a in ay:
            for cv, kind in cy_v:
                d = abs(cv - a)
                if d <= SNAP_TOL and (best is None or d < best[0]):
                    best = (d, cv, a, kind)
        if best:
            fy = dy + (best[1] - best[2])
            guides.append(("h", best[1]))
        else:
            frm = y0 + dy
            fy = dy + (round(frm / GRID) * GRID - frm)
        return fx, fy, guides

    def _clamp_group_delta(self, names, orig, dx, dy):
        dx_lo, dx_hi, dy_lo, dy_hi = -1e18, 1e18, -1e18, 1e18
        for n in names:
            w, h = self.sprite_sizes.get(n, (80, 40))
            ox, oy = orig[n]
            dx_lo = max(dx_lo, (-w + 30) - ox)
            dx_hi = min(dx_hi, (self.canvas_w - 30) - ox)
            dy_lo = max(dy_lo, (-h + 20) - oy)
            dy_hi = min(dy_hi, (self.canvas_h - 20) - oy)
        return max(dx_lo, min(dx_hi, dx)), max(dy_lo, min(dy_hi, dy))

    def _scale_group(self, factor, commit=False):
        names = [n for n in self.selected if n in (self.layout or {}) and n in self.sprite_sizes]
        if not names or self.layout is None:
            return
        scales = {n: float(self.layout[n].get("scale", 1.0)) for n in names}
        factor = min(factor, 2.5 / max(scales.values())) if factor > 1 else max(factor, 0.35 / min(scales.values()))
        if abs(factor - 1.0) < 1e-4:
            return
        bounds = self._group_bounds(names)
        if bounds is None:
            return
        px, py = (bounds[0] + bounds[2]) / 2.0, (bounds[1] + bounds[3]) / 2.0
        for n in names:
            item = self.layout[n]
            w, h = self.sprite_sizes[n]
            old_sc = scales[n]
            new_sc = round(max(0.35, min(2.5, old_sc * factor)), 3)
            real_f = new_sc / old_sc
            old_cx, old_cy = item["x"] + w / 2.0, item["y"] + h / 2.0
            ncx, ncy = px + (old_cx - px) * factor, py + (old_cy - py) * factor
            item["scale"] = new_sc
            item["x"] = int(round(ncx - (w * real_f) / 2.0))
            item["y"] = int(round(ncy - (h * real_f) / 2.0))
        if commit:
            self.dispatch("on_need_sprites", names)
            self.dispatch("on_changed")
        self.redraw()

    def scale_by(self, factor):
        self._scale_group(float(factor), commit=True)

    def select_all(self):
        if self.layout:
            self.selected = [n for n in self.layout.keys() if self.layout[n].get("visible", True)]
            self.dispatch("on_selection", list(self.selected))
            self.redraw()

    def clear_selection(self):
        self.selected = []
        self.dispatch("on_selection", [])
        self.redraw()

    def reset_selected(self):
        for n in list(self.selected):
            self.dispatch("on_reset", n)
        self.redraw()

    # ------------------------------------------------------------------ touches
    def on_touch_down(self, touch):
        if not self.widget.collide_point(*touch.pos):
            return False
        cx, cy = self._touch_xy(touch)
        self._touches.append(touch)
        if len(self._touches) == 2:
            self._drag = None
            self._pending = None
            t1, t2 = self._touches
            p1 = self._touch_xy(t1)
            p2 = self._touch_xy(t2)
            dist = ((p1[0] - p2[0]) ** 2 + (p1[1] - p2[1]) ** 2) ** 0.5
            self._pinch = {"dist": max(1.0, dist), "factor": 1.0}
            return True
        if len(self._touches) > 2:
            return True
        name = self._hit(cx, cy)
        if self.multi_mode:
            # Resolve on release: a tap toggles selection, a drag moves the selected group.
            self._pending = None
            if name and self.layout:
                in_sel = name in self.selected
                names = list(self.selected) if in_sel else [name]
                orig = {n: (self.layout[n]["x"], self.layout[n]["y"]) for n in names if n in self.layout}
                if orig:
                    self._pending = {"name": name, "sx": cx, "sy": cy, "orig": orig, "single": (not in_sel)}
            return True
        self._pending = None
        if not name:
            self.clear_selection()
            return True
        if name not in self.selected:
            self.selected = [name]
            self.dispatch("on_selection", list(self.selected))
        orig = {n: (self.layout[n]["x"], self.layout[n]["y"]) for n in self.selected if n in self.layout}
        self._drag = {"names": list(self.selected), "orig": orig, "sx": cx, "sy": cy}
        self._guides = []
        self.dispatch("on_status", f"已选中：{name}；拖动移动，双指缩放")
        self.redraw()
        return True

    def _start_drag_from_pending(self):
        pend = self._pending
        self._pending = None
        if not pend or not self.layout:
            return
        if pend["single"]:
            nm = pend["name"]
            self.selected = [nm]
            self.dispatch("on_selection", list(self.selected))
        names = [n for n in pend["orig"].keys() if n in self.layout]
        if not names:
            return
        self._drag = {"names": names, "orig": dict(pend["orig"]), "sx": pend["sx"], "sy": pend["sy"]}
        self._guides = []
        self.dispatch("on_status", f"拖动 {len(names)} 个组件…")

    def on_touch_move(self, touch):
        if touch not in self._touches:
            return False
        if len(self._touches) >= 2 and self._pinch:
            t1, t2 = self._touches[0], self._touches[1]
            p1 = self._touch_xy(t1)
            p2 = self._touch_xy(t2)
            dist = ((p1[0] - p2[0]) ** 2 + (p1[1] - p2[1]) ** 2) ** 0.5
            self._pinch["factor"] = max(1.0, dist) / self._pinch["dist"]
            self._scale_group(self._pinch["factor"], commit=False)
            return True
        if self._pending is not None and self._drag is None and self.layout:
            cx0, cy0 = self._touch_xy(touch)
            dx0, dy0 = cx0 - self._pending["sx"], cy0 - self._pending["sy"]
            if (dx0 * dx0 + dy0 * dy0) ** 0.5 >= 6.0:
                self._start_drag_from_pending()
        if self._drag and self.layout:
            drag = self._drag
            names = [n for n in drag["names"] if n in drag["orig"] and n in self.layout]
            cx, cy = self._touch_xy(touch)
            dx, dy = cx - drag["sx"], cy - drag["sy"]
            dx, dy = self._clamp_group_delta(names, drag["orig"], dx, dy)
            moved = {n: (drag["orig"][n][0] + dx, drag["orig"][n][1] + dy) for n in names}
            if self.snap_enabled:
                fx, fy, guides = self._snap_group(names, moved, dx, dy)
            else:
                fx, fy, guides = dx, dy, []
            self._guides = guides
            for n in names:
                self.layout[n]["x"] = int(round(drag["orig"][n][0] + fx))
                self.layout[n]["y"] = int(round(drag["orig"][n][1] + fy))
            self.redraw()
            return True
        return False

    def on_touch_up(self, touch):
        if touch not in self._touches:
            return False
        self._touches.remove(touch)
        if self.multi_mode and self._pending is not None and self._drag is None:
            pend = self._pending
            self._pending = None
            nm = pend["name"]
            if nm in self.selected:
                self.selected = [n for n in self.selected if n != nm]
            else:
                self.selected = list(self.selected) + [nm]
            self.dispatch("on_selection", list(self.selected))
            self.dispatch("on_status", f"已选 {len(self.selected)} 个组件")
            self.redraw()
            return True
        if self._pinch and len(self._touches) < 2:
            self._pinch = None
            self.dispatch("on_need_sprites", list(self.selected))
            self.dispatch("on_changed")
            self.redraw()
        elif self._drag and not self._touches:
            self._drag = None
            self._pending = None
            self._guides = []
            self.dispatch("on_changed")
            self.redraw()
        return True

    # ------------------------------------------------------------------ draw
    def redraw(self, *args):
        w = self.widget
        w.canvas.clear()
        ox, oy, k = self._view()
        cw, ch = self.canvas_w * k, self.canvas_h * k
        bx, by = w.x, w.y
        ox += bx
        oy += by
        with w.canvas:
            Color(0.03, 0.05, 0.09, 1)
            Rectangle(pos=(bx, by), size=(w.width, w.height))
            Color(0.04, 0.07, 0.12, 1)
            Rectangle(pos=(ox, oy), size=(cw, ch))
            if self.bg_texture is not None:
                Color(1, 1, 1, 1)
                Rectangle(texture=self.bg_texture, pos=(ox, oy), size=(cw, ch))
            if self.layout:
                for name, item in self.layout.items():
                    if not item.get("visible", True):
                        continue
                    tex = self.sprites.get(name)
                    if tex is None:
                        continue
                    sw, sh = self.sprite_sizes[name]
                    Color(1, 1, 1, 1)
                    Rectangle(texture=tex, pos=(ox + item["x"] * k, oy + item["y"] * k), size=(sw * k, sh * k))
            if self.layout and self.selected:
                Color(*SEL_COLOR)
                for name in self.selected:
                    item = self.layout.get(name)
                    sw, sh = self.sprite_sizes.get(name, (0, 0))
                    if item is None or sw <= 0:
                        continue
                    x, y = ox + item["x"] * k - 3, oy + item["y"] * k - 3
                    Line(rectangle=(x, y, sw * k + 6, sh * k + 6), width=1.6, dash_offset=4, dash_length=6)
            if self._drag is not None:
                Color(*CENTER_COLOR)
                Line(points=[ox + cw / 2, oy, ox + cw / 2, oy + ch], width=1.0, dash_offset=4, dash_length=6)
                Line(points=[ox, oy + ch / 2, ox + cw, oy + ch / 2], width=1.0, dash_offset=4, dash_length=6)
                Color(*GUIDE_COLOR)
                for axis, val in self._guides:
                    if axis == "v":
                        gx = ox + val * k
                        Line(points=[gx, oy, gx, oy + ch], width=1.6, dash_offset=4, dash_length=6)
                    else:
                        gy = oy + val * k
                        Line(points=[ox, gy, ox + cw, gy], width=1.6, dash_offset=4, dash_length=6)
            Color(0.13, 0.22, 0.31, 1)
            Line(rectangle=(ox, oy, ox + cw, oy + ch), width=1)
