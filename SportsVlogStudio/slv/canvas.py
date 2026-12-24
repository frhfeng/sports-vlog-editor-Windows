"""Interactive HUD layout canvas.

- Single or multi (Ctrl / Shift + click) selection: drag / arrow-key nudge the whole selection.
- Wheel: proportional group scaling around the selection's bounding-box center.
- Dragging snaps to a 10 px grid, canvas center lines and other components' edges/centers,
  drawing temporary guide lines (editor only - never rendered into the final video).
- Alt while dragging = free move (no snapping, no guides).
"""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

GRID = 10.0          # grid snap step (design px)
SNAP_TOL = 8.0       # alignment snap threshold (design px)
GUIDE_QCOLOR = QColor(255, 214, 102, 235)
CENTER_QCOLOR = QColor(255, 214, 102, 105)
SEL_QCOLOR = QColor("#4ff4d2")


def pil_to_qpixmap(img):
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qim = QImage(data, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qim)


class LayoutCanvas(QWidget):
    changed = Signal()                    # drag / scale / nudge finished -> save layout
    selected_changed = Signal(list)       # list[str] selected component names
    scale_requested = Signal(str, float)  # wheel zoom: re-render this sprite at new scale
    reset_requested = Signal(str)         # right click -> restore default position/size
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(240, 420)
        self.canvas_w, self.canvas_h = 1080, 1920
        self.bg = None            # QPixmap at canvas resolution
        self.sprites = {}         # name -> QPixmap
        self.layout = None        # dict: name -> {x, y, scale, visible}
        self.selected = []        # ordered selected names (last = primary)
        self._drag = None
        self._guides = []         # [(axis 'v'|'h', position_in_canvas_px, kind)]
        self._hover = None

    @property
    def sel(self):
        return self.selected[-1] if self.selected else None

    # ------------------------------------------------------------------ state
    def set_scene(self, canvas_w, canvas_h, bg_pix, sprites, layout):
        self.canvas_w, self.canvas_h = canvas_w, canvas_h
        self.bg = bg_pix
        self.sprites = sprites
        self.layout = layout
        self.selected = [n for n in self.selected if n in (layout or {})]
        self._guides = []
        self.update()

    def set_sprite(self, name, pix):
        self.sprites[name] = pix
        self.update()

    def set_selected(self, name):
        self.set_selected_many([name] if name else [])

    def set_selected_many(self, names, emit=False):
        names = [n for n in (names or []) if self.layout and n in self.layout]
        if names != self.selected:
            self.selected = names
            self.update()
            if emit:
                self.selected_changed.emit(list(self.selected))

    # ------------------------------------------------------------------ geometry
    def _view(self):
        k = min(self.width() / float(self.canvas_w), self.height() / float(self.canvas_h))
        ox = (self.width() - self.canvas_w * k) / 2.0
        oy = (self.height() - self.canvas_h * k) / 2.0
        return ox, oy, k

    def _to_canvas(self, pos):
        ox, oy, k = self._view()
        return (pos.x() - ox) / k, (pos.y() - oy) / k

    def _hit(self, pos):
        cx, cy = self._to_canvas(pos)
        if not self.layout:
            return None, 0.0, 0.0
        for name in reversed(list(self.layout.keys())):
            lay = self.layout[name]
            if not lay.get("visible", True):
                continue
            sp = self.sprites.get(name)
            if sp is None:
                continue
            w, h = sp.width(), sp.height()
            if lay["x"] <= cx <= lay["x"] + w and lay["y"] <= cy <= lay["y"] + h:
                return name, cx - lay["x"], cy - lay["y"]
        return None, 0.0, 0.0

    def _clamp(self, name, x, y):
        sp = self.sprites.get(name)
        w = sp.width() if sp else 80
        h = sp.height() if sp else 40
        x = max(-w + 30, min(self.canvas_w - 30, x))
        y = max(-h + 20, min(self.canvas_h - 20, y))
        return int(round(x)), int(round(y))

    def _group_bounds(self, names, positions=None):
        """Bounding box (x0, y0, x1, y1) of `names` at current layout or given positions."""
        x0 = y0 = 1e18
        x1 = y1 = -1e18
        for n in names:
            lay = (self.layout or {}).get(n)
            sp = self.sprites.get(n)
            if lay is None or sp is None:
                continue
            x, y = lay["x"], lay["y"]
            if positions and n in positions:
                x, y = positions[n]
            x0 = min(x0, x)
            y0 = min(y0, y)
            x1 = max(x1, x + sp.width())
            y1 = max(y1, y + sp.height())
        if x0 > x1:
            return None
        return x0, y0, x1, y1

    def _snap_group(self, names, moved, dx, dy):
        """Return (fx, fy, guides): alignment snap has priority, else snap to GRID."""
        bounds = self._group_bounds(names, moved)
        if bounds is None:
            return dx, dy, []
        x0, y0, x1, y1 = bounds
        ax = [x0, (x0 + x1) / 2.0, x1]       # moved anchors: left / center / right
        ay = [y0, (y0 + y1) / 2.0, y1]       # top / center / bottom

        cands_x = [(self.canvas_w / 2.0, "center")]
        cands_y = [(self.canvas_h / 2.0, "center")]
        for other, lay in self.layout.items():
            if other in names or not lay.get("visible", True):
                continue
            sp = self.sprites.get(other)
            if sp is None:
                continue
            ox0, oy0 = lay["x"], lay["y"]
            w, h = sp.width(), sp.height()
            cands_x += [(ox0, "comp"), (ox0 + w / 2.0, "comp"), (ox0 + w, "comp")]
            cands_y += [(oy0, "comp"), (oy0 + h / 2.0, "comp"), (oy0 + h, "comp")]

        guides = []
        fx, fy = dx, dy

        best = None
        for a in ax:
            for cv, kind in cands_x:
                d = abs(cv - a)
                if d <= SNAP_TOL and (best is None or d < best[0]):
                    best = (d, cv, a, kind)
        if best is not None:
            fx = dx + (best[1] - best[2])
            guides.append(("v", best[1], best[3]))
        else:
            frm = x0 + dx
            fx = dx + (round(frm / GRID) * GRID - frm)

        best = None
        for a in ay:
            for cv, kind in cands_y:
                d = abs(cv - a)
                if d <= SNAP_TOL and (best is None or d < best[0]):
                    best = (d, cv, a, kind)
        if best is not None:
            fy = dy + (best[1] - best[2])
            guides.append(("h", best[1], best[3]))
        else:
            frm = y0 + dy
            fy = dy + (round(frm / GRID) * GRID - frm)
        return fx, fy, guides

    # ------------------------------------------------------------------ events
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        name, _dx, _dy = self._hit(pos)
        ctrl = bool(event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        if not name:
            if self.selected:
                self.selected = []
                self._guides = []
                self.update()
                self.selected_changed.emit([])
            return

        self.setFocus()
        if ctrl:
            if name in self.selected:
                self.selected.remove(name)
            else:
                self.selected.append(name)
            self._guides = []
            self.update()
            self.selected_changed.emit(list(self.selected))
            self.status.emit(f"多选：已选 {len(self.selected)} 个组件（Ctrl/Shift+单击 增减）")
            return

        if name not in self.selected:
            self.selected = [name]
            self.selected_changed.emit(list(self.selected))
        cx, cy = self._to_canvas(pos)
        orig = {n: (self.layout[n]["x"], self.layout[n]["y"]) for n in self.selected if n in self.layout}
        self._drag = {"names": list(self.selected), "orig": orig, "sx": cx, "sy": cy}
        self._guides = []
        self.update()
        if len(self.selected) > 1:
            self.status.emit(f"已选中 {len(self.selected)} 个组件：拖动整体移动 · 滚轮整体缩放 · 方向键微调")
        else:
            self.status.emit(f"已选中：{name}　拖动移动 · 滚轮缩放 · 方向键微调 · Ctrl/Shift+单击 多选 · Alt 拖动不吸附")

    def mouseMoveEvent(self, event):
        if self._drag and self.layout:
            drag = self._drag
            names = [n for n in drag["names"] if n in drag["orig"] and n in self.layout]
            cx, cy = self._to_canvas(event.position())
            dx, dy = cx - drag["sx"], cy - drag["sy"]

            # clamp the whole group inside the canvas so at least 30 px stays visible per component
            dx_lo, dx_hi, dy_lo, dy_hi = -1e18, 1e18, -1e18, 1e18
            for n in names:
                sp = self.sprites.get(n)
                if sp is None:
                    continue
                ox0, oy0 = drag["orig"][n]
                dx_lo = max(dx_lo, (-sp.width() + 30) - ox0)
                dx_hi = min(dx_hi, (self.canvas_w - 30) - ox0)
                dy_lo = max(dy_lo, (-sp.height() + 20) - oy0)
                dy_hi = min(dy_hi, (self.canvas_h - 20) - oy0)
            dx = max(dx_lo, min(dx_hi, dx))
            dy = max(dy_lo, min(dy_hi, dy))

            moved = {n: (drag["orig"][n][0] + dx, drag["orig"][n][1] + dy) for n in names}
            alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            if alt:
                fx, fy, guides = dx, dy, []
            else:
                fx, fy, guides = self._snap_group(names, moved, dx, dy)
            self._guides = guides
            for n in names:
                self.layout[n]["x"] = int(round(drag["orig"][n][0] + fx))
                self.layout[n]["y"] = int(round(drag["orig"][n][1] + fy))
            self.update()
        else:
            name, _dx, _dy = self._hit(event.position())
            if name != self._hover:
                self._hover = name
                self.setCursor(Qt.CursorShape.OpenHandCursor if name else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._drag:
            self._drag = None
            self._guides = []
            self.update()
            self.changed.emit()

    def contextMenuEvent(self, event):
        name, _dx, _dy = self._hit(event.pos())
        if not name:
            return
        if name not in self.selected:
            self.selected = [name]
            self.selected_changed.emit(list(self.selected))
        self._guides = []
        for n in list(self.selected):
            self.reset_requested.emit(n)
        self.update()
        event.accept()

    def wheelEvent(self, event):
        names = [n for n in self.selected if self.layout and n in self.layout and self.sprites.get(n) is not None]
        if not names:
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.05 if delta > 0 else 0.95
        scales = {n: float(self.layout[n].get("scale", 1.0)) for n in names}
        if factor > 1:
            factor = min(factor, 2.5 / max(scales.values()))
        else:
            factor = max(factor, 0.35 / min(scales.values()))
        if abs(factor - 1.0) < 1e-4:
            return

        bounds = self._group_bounds(names)
        if bounds is None:
            return
        x0, y0, x1, y1 = bounds
        px, py = (x0 + x1) / 2.0, (y0 + y1) / 2.0

        for n in names:
            lay = self.layout[n]
            sp = self.sprites[n]
            old_sc = scales[n]
            new_sc = round(max(0.35, min(2.5, old_sc * factor)), 3)
            real_f = new_sc / old_sc
            old_cx = lay["x"] + sp.width() / 2.0
            old_cy = lay["y"] + sp.height() / 2.0
            new_cx = px + (old_cx - px) * factor
            new_cy = py + (old_cy - py) * factor
            new_w, new_h = sp.width() * real_f, sp.height() * real_f
            lay["scale"] = new_sc
            lay["x"] = int(round(new_cx - new_w / 2.0))
            lay["y"] = int(round(new_cy - new_h / 2.0))
            self.scale_requested.emit(n, new_sc)
        self.update()
        self.status.emit(f"缩放 {len(names)} 个组件 ×{factor:.2f}（缩放比例 {int(round(self.layout[names[-1]].get('scale', 1.0) * 100))}%）")
        event.accept()

    def keyPressEvent(self, event):
        if not self.selected or not self.layout:
            super().keyPressEvent(event)
            return
        step = 10 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 1
        dx = dy = 0
        if event.key() == Qt.Key.Key_Left:
            dx = -step
        elif event.key() == Qt.Key.Key_Right:
            dx = step
        elif event.key() == Qt.Key.Key_Up:
            dy = -step
        elif event.key() == Qt.Key.Key_Down:
            dy = step
        else:
            super().keyPressEvent(event)
            return
        for n in self.selected:
            lay = self.layout.get(n)
            if lay is None:
                continue
            lay["x"], lay["y"] = self._clamp(n, lay["x"] + dx, lay["y"] + dy)
        self._guides = []
        self.update()
        self.changed.emit()

    # ------------------------------------------------------------------ paint
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), QColor("#070d17"))
        ox, oy, k = self._view()
        cw, ch = self.canvas_w * k, self.canvas_h * k
        rect = QRectF(ox, oy, cw, ch)
        p.fillRect(rect, QColor("#0a1220"))
        if self.bg is not None:
            p.drawPixmap(rect, self.bg, QRectF(0, 0, self.bg.width(), self.bg.height()))
        if self.layout:
            for name in self.layout.keys():
                lay = self.layout[name]
                if not lay.get("visible", True):
                    continue
                sp = self.sprites.get(name)
                if sp is None:
                    continue
                target = QRectF(ox + lay["x"] * k, oy + lay["y"] * k, sp.width() * k, sp.height() * k)
                p.drawPixmap(target, sp, QRectF(0, 0, sp.width(), sp.height()))

        # selection outlines (editor only)
        if self.layout and self.selected:
            p.setPen(QPen(SEL_QCOLOR, 1.6, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for name in self.selected:
                lay = self.layout.get(name)
                sp = self.sprites.get(name)
                if lay is None or sp is None:
                    continue
                r = QRectF(ox + lay["x"] * k - 3, oy + lay["y"] * k - 3,
                           sp.width() * k + 6, sp.height() * k + 6)
                p.drawRoundedRect(r, 4, 4)

        # temporary snapping guides while dragging (editor only, never rendered into output)
        if self._drag is not None:
            p.setPen(QPen(CENTER_QCOLOR, 1.0, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(ox + cw / 2.0, oy), QPointF(ox + cw / 2.0, oy + ch))
            p.drawLine(QPointF(ox, oy + ch / 2.0), QPointF(ox + cw, oy + ch / 2.0))
            p.setPen(QPen(GUIDE_QCOLOR, 1.6, Qt.PenStyle.DashLine))
            for axis, val, _kind in self._guides:
                if axis == "v":
                    gx = ox + val * k
                    p.drawLine(QPointF(gx, oy), QPointF(gx, oy + ch))
                else:
                    gy = oy + val * k
                    p.drawLine(QPointF(ox, gy), QPointF(ox + cw, gy))

        p.setPen(QPen(QColor("#22374f"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(rect)
        p.end()
