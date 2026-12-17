"""Interactive HUD layout canvas: drag components freely, wheel to scale, arrow keys to nudge."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


def pil_to_qpixmap(img):
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    data = img.tobytes("raw", "RGBA")
    qim = QImage(data, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qim)


class LayoutCanvas(QWidget):
    changed = Signal()               # drag / scale / nudge finished -> save layout
    selected_changed = Signal(str)   # component selected on canvas
    scale_requested = Signal(str, float)  # wheel zoom for a component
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
        self.sel = None
        self._drag = None         # (name, dx, dy)
        self._hover = None

    # ------------------------------------------------------------------ state
    def set_scene(self, canvas_w, canvas_h, bg_pix, sprites, layout):
        self.canvas_w, self.canvas_h = canvas_w, canvas_h
        self.bg = bg_pix
        self.sprites = sprites
        self.layout = layout
        if self.sel not in (layout or {}):
            self.sel = None
        self.update()

    def set_sprite(self, name, pix):
        self.sprites[name] = pix
        self.update()

    def set_selected(self, name):
        if name != self.sel:
            self.sel = name
            self.update()

    # ------------------------------------------------------------------ geometry
    def _view(self):
        k = min(self.width() / float(self.canvas_w), self.height() / float(self.canvas_h))
        ox = (self.width() - self.canvas_w * k) / 2.0
        oy = (self.height() - self.canvas_h * k) / 2.0
        return ox, oy, k

    def _hit(self, pos):
        ox, oy, k = self._view()
        cx = (pos.x() - ox) / k
        cy = (pos.y() - oy) / k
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

    # ------------------------------------------------------------------ events
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            name, dx, dy = self._hit(event.position())
            if name:
                self.sel = name
                self._drag = (name, dx, dy)
                self.selected_changed.emit(name)
                self.status.emit(f"已选中：{name}　拖动移动 · 滚轮缩放 · 方向键微调 · Shift+方向键 10px")
                self.update()
            else:
                if self.sel is not None:
                    self.sel = None
                    self.selected_changed.emit("")
                    self.update()

    def mouseMoveEvent(self, event):
        if self._drag and self.layout:
            name, dx, dy = self._drag
            ox, oy, k = self._view()
            cx = (event.position().x() - ox) / k
            cy = (event.position().y() - oy) / k
            x, y = self._clamp(name, cx - dx, cy - dy)
            self.layout[name]["x"] = x
            self.layout[name]["y"] = y
            self.update()
        else:
            name, _dx, _dy = self._hit(event.position())
            if name != self._hover:
                self._hover = name
                self.setCursor(Qt.CursorShape.OpenHandCursor if name else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._drag:
            self._drag = None
            self.changed.emit()

    def contextMenuEvent(self, event):
        name, _dx, _dy = self._hit(event.pos())
        if name:
            self.reset_requested.emit(name)
            event.accept()

    def wheelEvent(self, event):
        if not self.sel or not self.layout:
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        cur = float(self.layout[self.sel].get("scale", 1.0))
        new = round(max(0.35, min(2.5, cur + (0.05 if delta > 0 else -0.05))), 2)
        if abs(new - cur) > 1e-6:
            self.layout[self.sel]["scale"] = new
            self.scale_requested.emit(self.sel, new)
            self.status.emit(f"{self.sel} 缩放 {int(round(new * 100))}%")
        event.accept()

    def keyPressEvent(self, event):
        if not self.sel or not self.layout:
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
        lay = self.layout[self.sel]
        lay["x"], lay["y"] = self._clamp(self.sel, lay["x"] + dx, lay["y"] + dy)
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
        if self.sel and self.layout and self.sel in self.layout:
            lay = self.layout[self.sel]
            sp = self.sprites.get(self.sel)
            if sp is not None:
                r = QRectF(ox + lay["x"] * k - 3, oy + lay["y"] * k - 3,
                           sp.width() * k + 6, sp.height() * k + 6)
                pen = QPen(QColor("#4ff4d2"), 1.6, Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(r, 4, 4)
        # border
        p.setPen(QPen(QColor("#22374f"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(rect)
        p.end()
