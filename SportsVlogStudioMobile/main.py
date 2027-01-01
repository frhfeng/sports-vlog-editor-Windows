"""Sports Vlog Studio — Kivy mobile port (Android / Windows desktop).

Reuses the full Python engine from slv/ (FIT, weather, HUD components, summary metrics,
FFmpeg render, cover, Garmin, layout presets) and replaces the PySide6 GUI with a
single-column, touch-first Kivy interface.
"""

import json
import os
import shutil
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kivy.animation import Animation
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.factory import Factory
from kivy.graphics import Color, Ellipse, RoundedRectangle
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.checkbox import CheckBox
from kivy.uix.label import Label
from kivy.uix.gridlayout import GridLayout
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import platform

from hud_canvas import HUDTouchCanvas
from slv import components as C
from slv import cover as cv
from slv import fitcore
from slv import garmin as gm
from slv import overlay
from slv import project as pj
from slv import summary as sm
from slv import video as vid
from slv import weather as wx

try:
    from plyer import filechooser
except Exception:
    filechooser = None

KV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui.kv")
ORIENT_MAP = {"自动（按视频方向）": "auto", "竖屏 9:16": "portrait",
              "横屏 16:9": "landscape", "跟随原视频分辨率": "native"}
ORIENT_REV = {v: k for k, v in ORIENT_MAP.items()}
BITRATE_MAP = {"8M（约 8 Mbps）": "8M", "12M（约 12 Mbps）": "12M",
               "16M（约 16 Mbps）": "16M", "20M（约 20 Mbps）": "20M",
               "原视频码率（跟随源视频）": "source"}
BITRATE_REV = {v: k for k, v in BITRATE_MAP.items()}


TAB_TITLES = {"material": "素材与数据", "layout": "HUD 布局", "cover": "封面", "export": "导出成片"}


class TapCard(ButtonBehavior, BoxLayout):
    """Rounded surface card that responds like a button (project list items)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("orientation", "vertical")
        kwargs.setdefault("size_hint_y", None)
        kwargs.setdefault("height", dp(76))
        kwargs.setdefault("padding", [dp(16), dp(12)])
        kwargs.setdefault("spacing", dp(2))
        super().__init__(**kwargs)
        with self.canvas.before:
            self._bgc = Color(0.082, 0.118, 0.173, 1)
            self._rr = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(16)] * 4)
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *a):
        self._rr.pos = self.pos
        self._rr.size = self.size

    def on_state(self, *a):
        try:
            self._bgc.rgba = (0.118, 0.165, 0.235, 1) if self.state == "down" else (0.082, 0.118, 0.173, 1)
        except Exception:
            pass


class ToggleSwitch(ButtonBehavior, Widget):
    """Minimal Material-style switch: pill track + knob, no ON/OFF text, crisp at any dp size."""

    active = BooleanProperty(False)

    def __init__(self, **kwargs):
        kwargs.setdefault("size_hint", (None, None))
        kwargs.setdefault("size", (dp(46), dp(26)))
        super().__init__(**kwargs)
        self.bind(pos=self._redraw, size=self._redraw, active=self._redraw, disabled=self._redraw)
        self._redraw()

    def on_release(self, *args):
        if not self.disabled:
            self.active = not self.active

    def _redraw(self, *args):
        try:
            self.canvas.clear()
            w, h = float(self.width), float(self.height)
            if w <= 1 or h <= 1:
                return
            x, y = float(self.x), float(self.y)
            rad = h / 2.0
            with self.canvas:
                if self.disabled:
                    Color(0.24, 0.28, 0.34, 1) if not self.active else Color(0.22, 0.5, 0.44, 1)
                elif self.active:
                    Color(0.18, 0.88, 0.72, 1)
                else:
                    Color(0.27, 0.34, 0.44, 1)
                RoundedRectangle(pos=(x, y), size=(w, h), radius=[rad, rad, rad, rad])
                kr = max(2.0, rad - dp(3))
                cx = (x + w - h / 2.0) if self.active else (x + h / 2.0)
                Color(1, 1, 1, 1) if self.active else Color(0.86, 0.9, 0.94, 1)
                Ellipse(pos=(cx - kr, y + h / 2.0 - kr), size=(kr * 2, kr * 2))
        except Exception:
            pass


class CanvasHost(Widget):
    """Widget that forwards touches (with grab) to a HUDTouchCanvas logic object."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.canvas_logic = None

    def on_touch_down(self, touch):
        c = self.canvas_logic
        if c is None or self.disabled or not self.collide_point(*touch.pos):
            return False
        try:
            if c.on_touch_down(touch):
                try:
                    touch.grab(self)
                except Exception:
                    pass
                return True
        except Exception:
            traceback.print_exc()
        return False

    def on_touch_move(self, touch):
        c = self.canvas_logic
        if c is None or touch.grab_current is not self:
            return False
        try:
            return bool(c.on_touch_move(touch))
        except Exception:
            traceback.print_exc()
        return False

    def on_touch_up(self, touch):
        c = self.canvas_logic
        if c is None or touch.grab_current is not self:
            return False
        try:
            touch.ungrab(self)
        except Exception:
            pass
        try:
            return bool(c.on_touch_up(touch))
        except Exception:
            traceback.print_exc()
        return False


class DismissLayer(Widget):
    """Transparent area above a bottom sheet; a tap dismisses the sheet."""

    def __init__(self, modal, **kwargs):
        super().__init__(**kwargs)
        self._modal = modal

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            try:
                self._modal.dismiss()
            except Exception:
                pass
            return True
        return False


class SheetHandle(Widget):
    """Small drag-handle pill drawn at the top of bottom sheets."""

    def __init__(self, **kwargs):
        kwargs.setdefault("size_hint", (None, None))
        kwargs.setdefault("size", (dp(40), dp(4)))
        kwargs.setdefault("pos_hint", {"center_x": 0.5})
        super().__init__(**kwargs)
        with self.canvas:
            Color(0.35, 0.42, 0.52, 1)
            self._rr = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(2)] * 4)
        self.bind(pos=lambda *a: setattr(self._rr, "pos", self.pos))


class SportsVlogMobileApp(App):
    top_safe = NumericProperty(0)
    bottom_safe = NumericProperty(0)
    cjk_font = StringProperty("SimHei")
    is_android = BooleanProperty(False)
    bottom_nav_visible = BooleanProperty(False)
    current_tab = StringProperty("")
    blank_png = StringProperty("")
    input_bg_png = StringProperty("")
    ime_px = NumericProperty(0)
    cover_panel_open = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.project = None
        self.layout_scene = None
        self.layout_scene_key = None
        self.layout_state = None
        self.cover_base_cache = (None, None)
        self.layout_canvas = None
        self.cover_canvas = None
        self.render_cancel = None
        self.popups = []
        self.mfa_event = None
        self.mfa_answer = ""
        self._hist = []
        self._snack_ev = None
        self._layout_chips = {}
        self.preset_spinner = None
        self.preset_sheet = None
        self.cover_comp_box = None
        self.cover_sheet = None
        self._pick_seq = 0
        self._pick_cb = None
        self._ime_classes = None
        self._ime_poll_last = -1
        self.is_android = platform == "android"
        self._asset_fonts = []
        if self.is_android:
            try:
                fp = self._find_asset("NotoSansSC.ttf")
                if fp:
                    self.cjk_font = fp
                    self._asset_fonts = [fp]
                else:
                    self.cjk_font = "DroidSansFallback"
            except Exception:
                self.cjk_font = "DroidSansFallback"
        else:
            self.cjk_font = "SimHei"
        self.blank_png = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "blank.png")
        self.input_bg_png = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "input_bg.png")
        self.cfg_path = os.path.join(self.user_data_dir, "config.json")

    def _find_asset(self, name):
        """Locate a bundled asset (fonts etc.) on Android and desktop."""
        cands = []
        for env in ("ANDROID_APP_PATH", "ANDROID_PRIVATE", "ANDROID_UNPACK"):
            b = os.environ.get(env)
            if b:
                cands += [os.path.join(b, name), os.path.join(b, "assets", name),
                          os.path.join(b, "app", "assets", name)]
        here = os.path.dirname(os.path.abspath(__file__))
        cands += [os.path.join(here, "assets", name), os.path.join(here, name)]
        for p in sys.path:
            if p:
                cands += [os.path.join(p, "assets", name), os.path.join(p, name)]
        try:
            cands.append(os.path.join(os.getcwd(), "assets", name))
        except Exception:
            pass
        for c in cands:
            if c and os.path.isfile(c):
                return c
        return ""

    # ------------------------------------------------------------------ lifecycle
    def build(self):
        # redirect app-data to Android private storage before project/weather/garmin use it
        data_dir = self.user_data_dir
        os.makedirs(data_dir, exist_ok=True)
        fitcore.app_data_dir = pj.app_data_dir = gm.app_data_dir = lambda: data_dir
        for fp in getattr(self, "_asset_fonts", []):
            if fp and fp not in fitcore.EXTRA_CN_FONTS:
                fitcore.EXTRA_CN_FONTS.insert(0, fp)

        try:
            Factory.register("CanvasHost", cls=CanvasHost)
            Factory.register("ToggleSwitch", cls=ToggleSwitch)
        except Exception:
            pass
        Builder.load_file(KV_FILE)
        root = Factory.RootWidget()
        # merge ids from every screen into root.ids for simple access
        for scr in root.ids.sm.screens:
            for key, widget in scr.ids.items():
                root.ids[key] = widget
        self.layout_canvas = HUDTouchCanvas(root.ids.layout_canvas_host)
        self.cover_canvas = HUDTouchCanvas(root.ids.cover_canvas_host)
        root.ids.layout_canvas_host.canvas_logic = self.layout_canvas
        root.ids.cover_canvas_host.canvas_logic = self.cover_canvas
        self._bind_canvas("layout", self.layout_canvas)
        self._bind_canvas("cover", self.cover_canvas)
        try:
            from kivy.uix.screenmanager import NoTransition
            root.ids.sm.transition = NoTransition()
        except Exception:
            pass
        root.ids.sm.bind(current=self._on_screen_change)
        self._apply_chrome("home", root=root)
        Window.bind(on_keyboard=self._on_key)
        self._detect_safe_area()
        if self.is_android:
            self._init_ime()
        Clock.schedule_once(lambda dt: self._startup(), 0.4)
        return root

    # ------------------------------------------------------------------ soft keyboard (IME) avoidance
    def _init_ime(self):
        def start(dt):
            Clock.schedule_interval(self._poll_ime, 0.12)
        Clock.schedule_once(start, 0.6)

    def _poll_ime(self, dt):
        try:
            if self._ime_classes is None:
                from jnius import autoclass
                self._ime_classes = {
                    "act": autoclass("org.kivy.android.PythonActivity"),
                    "Rect": autoclass("android.graphics.Rect"),
                    "Version": autoclass("android.os.Build$VERSION"),
                    "ImeType": autoclass("android.view.WindowInsets$Type"),
                }
            act = self._ime_classes["act"].mActivity
            if act is None:
                return True
            decor = act.getWindow().getDecorView()
            px = 0
            if self._ime_classes["Version"].SDK_INT >= 30:
                try:
                    ins = decor.getRootWindowInsets()
                    if ins is not None:
                        ime = ins.getInsets(self._ime_classes["ImeType"].ime())
                        px = int(ime.bottom)
                except Exception:
                    px = 0
            if px <= 0:
                r = self._ime_classes["Rect"]()
                decor.getWindowVisibleDisplayFrame(r)
                full_h = int(decor.getRootView().getHeight())
                diff = max(0, full_h - int(r.bottom))
                density = float(act.getResources().getDisplayMetrics().density or 1.0)
                px = diff if diff / max(1.0, density) >= 100 else 0
            if px != self._ime_poll_last:
                self._ime_poll_last = px
                Clock.schedule_once(lambda dt2, v=px: self._apply_ime(v), 0)
        except Exception:
            pass
        return True

    def _apply_ime(self, px):
        if px == self.ime_px:
            return
        self.ime_px = px
        for m in list(self.popups):
            self._fit_popup_for_ime(m)

    def toggle_cover_panel(self):
        self.cover_panel_open = not self.cover_panel_open

    # ------------------------------------------------------------------ navigation / chrome
    def _on_screen_change(self, sm, name):
        self._apply_chrome(name)

    def _apply_chrome(self, name, root=None):
        root = root or self.root
        if root is None:
            return
        ids = root.ids
        is_home = name == "home"
        self.bottom_nav_visible = (not is_home) and (self.project is not None)
        self.current_tab = name if name in TAB_TITLES else ""
        ids.appbar_back_btn.text = "" if is_home else "<"
        ids.appbar_back_btn.disabled = is_home
        ids.appbar_more_btn.text = "打开" if is_home else "..."
        if is_home:
            ids.appbar_title.text = "运动 Vlog"
            ids.appbar_sub.text = "把跑步数据剪进视频"
        else:
            ids.appbar_title.text = self.project.title if self.project else "项目"
            ids.appbar_sub.text = TAB_TITLES.get(name, "")

    def nav(self, name):
        sm = self.root.ids.sm
        cur = sm.current
        if name == cur:
            self._apply_chrome(name)
            return
        if name == "home":
            self._hist = []
        elif cur and cur != "home":
            self._hist.append(cur)
            if len(self._hist) > 12:
                self._hist = self._hist[-12:]
        sm.current = name

    def on_more(self):
        if self.root.ids.sm.current == "home":
            self.open_project_dialog()
        else:
            self.open_project_menu()

    def on_enter(self, which):
        if which == "home":
            self.refresh_home()
        elif which == "material":
            self._update_weather_label()
        elif which == "layout":
            if self.project and self.project.has_fit:
                self.refresh_layout_frame()
        elif which == "cover":
            p = self.project
            if p and p.has_fit and p.clip_infos():
                self.refresh_cover_frame()
        elif which == "export":
            self.refresh_export()

    def _detect_safe_area(self):
        if not self.is_android:
            return

        def job(dt):
            try:
                from jnius import autoclass
                act = autoclass("org.kivy.android.PythonActivity").mActivity
                insets = act.getWindow().getDecorView().getRootWindowInsets()
                cutout = insets.getDisplayCutout() if hasattr(insets, "getDisplayCutout") else None
                density = act.getResources().getDisplayMetrics().density or 1.0
                tp = (cutout.getSafeInsetTop() if cutout else 0) / density
                bt = (cutout.getSafeInsetBottom() if cutout else 0) / density
                self.top_safe = dp(tp + 6)
                self.bottom_safe = dp(bt + 6)
            except Exception:
                self.top_safe = dp(6)
                self.bottom_safe = dp(6)

        Clock.schedule_once(job, 0.6)

    def _on_key(self, window, key, scancode, codepoint, modifier):
        if key != 27:
            return False
        if self.popups:
            try:
                self.popups[-1].dismiss()
            except Exception:
                pass
            return True
        sm = self.root.ids.sm
        if sm.current != "home":
            target = self._hist.pop() if self._hist else "home"
            sm.current = target
            return True
        return False

    def go_back(self):
        self._on_key(Window, 27, 0, "", [])

    # ------------------------------------------------------------------ gallery export
    def _export_to_gallery(self, path, is_video):
        """Publish a finished file into MediaStore Movies/Pictures.

        Returns (display_path, error_text). Uses explicit Java types to avoid pyjnius overload issues.
        """
        if not self.is_android:
            return "", ""
        if not path or not os.path.isfile(path):
            return "", "文件不存在"
        uri = None
        try:
            from jnius import autoclass, cast
            act = autoclass("org.kivy.android.PythonActivity").mActivity
            cr = act.getContentResolver()
            ContentValues = autoclass("android.content.ContentValues")
            Environment = autoclass("android.os.Environment")
            Version = autoclass("android.os.Build$VERSION")
            Integer = autoclass("java.lang.Integer")
            sdk = int(Version.SDK_INT)

            def jint(v):
                v = int(v)
                try:
                    return Integer.valueOf(v)
                except Exception:
                    return Integer(v)

            if is_video:
                Media = autoclass("android.provider.MediaStore$Video$Media")
                mime = "video/mp4"
                rel = str(Environment.DIRECTORY_MOVIES) + "/SportsVlogStudio"
            else:
                Media = autoclass("android.provider.MediaStore$Images$Media")
                mime = "image/jpeg"
                rel = str(Environment.DIRECTORY_PICTURES) + "/SportsVlogStudio"
            col = Media.EXTERNAL_CONTENT_URI
            name = os.path.basename(path)
            vals = ContentValues()
            vals.put("_display_name", name)
            vals.put("mime_type", mime)
            if sdk >= 29:
                vals.put("relative_path", rel)
                vals.put("is_pending", jint(1))
            uri = cr.insert(col, vals)
            if uri is None:
                raise RuntimeError("MediaStore.insert 返回空")
            pfd = cr.openFileDescriptor(uri, "w")
            if pfd is None:
                raise RuntimeError("openFileDescriptor 返回空")
            fd = pfd.getFd()
            try:
                with open(path, "rb") as src, os.fdopen(os.dup(fd), "wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                    out.flush()
            finally:
                try:
                    pfd.close()
                except Exception:
                    pass
            if sdk >= 29:
                done_vals = ContentValues()
                done_vals.put("is_pending", jint(0))
                cr.update(uri, done_vals, None, None)
            return f"{rel}/{name}", ""
        except Exception as exc:
            traceback.print_exc()
            if uri is not None:
                try:
                    autoclass("org.kivy.android.PythonActivity").mActivity.getContentResolver().delete(uri, None, None)
                except Exception:
                    pass
            return "", str(exc)[:140]

    # ------------------------------------------------------------------ config / toast / threads
    def load_cfg(self):
        try:
            with open(self.cfg_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_cfg(self, cfg):
        try:
            with open(self.cfg_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def set_status(self, widget_id, text):
        try:
            self.root.ids[widget_id].text = str(text)
        except Exception:
            pass

    def toast(self, text, title="提示"):
        """Lightweight snackbar above the bottom navigation."""
        def job(dt):
            try:
                root = self.root
                if root is None:
                    return
                sb = root.ids.snackbar
                lbl = root.ids.snack_lbl
                msg = str(text)
                lbl.text = msg
                w = min(root.width - dp(28), dp(480))
                sb.width = w
                lbl.text_size = (w - dp(32), None)
                h = max(dp(46), lbl.texture_size[1] + dp(24))
                sb.height = h
                if self.bottom_nav_visible:
                    y = self.ime_px + dp(58) + self.bottom_safe + dp(10)
                else:
                    y = self.ime_px + self.bottom_safe + dp(20)
                sb.pos = ((root.width - w) / 2.0, y)
                sb.opacity = 1
                Animation.cancel_all(sb, "opacity")
                if self._snack_ev:
                    try:
                        self._snack_ev.cancel()
                    except Exception:
                        pass
                delay = 3.2 if len(msg) <= 34 else 5.2
                self._snack_ev = Clock.schedule_once(self._hide_snack, delay)
            except Exception:
                traceback.print_exc()
        Clock.schedule_once(job, 0)

    def _hide_snack(self, dt):
        try:
            sb = self.root.ids.snackbar
            Animation(opacity=0, d=0.25).start(sb)
        except Exception:
            pass

    def _blur_text_inputs(self, widget):
        try:
            if isinstance(widget, TextInput) and widget.focus:
                widget.focus = False
            for ch in list(widget.children):
                self._blur_text_inputs(ch)
        except Exception:
            pass

    def _fit_popup_for_ime(self, modal):
        try:
            outer = getattr(modal, "_outer", None)
            sheet = getattr(modal, "_sheet", None)
            base = getattr(modal, "_base_height", None)
            if outer is None or sheet is None:
                return
            if not base:
                base = dp(280)
            if self.ime_px > 0:
                avail = max(dp(220), Window.height - self.ime_px - dp(14))
                h = min(float(base), float(avail))
            else:
                h = float(base)
            sheet.height = h
            outer.padding = [0, 0, 0, self.ime_px]
        except Exception:
            traceback.print_exc()

    def bottom_sheet(self, title, content, height=None):
        """Bottom-anchored modal sheet; lifts above the soft keyboard when it is open."""
        win_h = Window.height or 800
        sheet = BoxLayout(orientation="vertical", size_hint=(1, None), height=height or dp(280),
                          padding=[dp(16), dp(10), dp(16), dp(16)], spacing=dp(10))
        with sheet.canvas.before:
            Color(0.086, 0.125, 0.184, 1)
            rr = RoundedRectangle(pos=sheet.pos, size=sheet.size, radius=[dp(20)] * 4)
        sheet.bind(pos=lambda w, *a: setattr(rr, "pos", w.pos),
                   size=lambda w, *a: setattr(rr, "size", w.size))
        sheet.add_widget(SheetHandle())
        row = BoxLayout(size_hint_y=None, height=dp(28), spacing=dp(8))
        row.add_widget(Factory.H2(text=title))
        b_close = Factory.GhostBtn(text="关闭", size_hint_x=None, width=dp(56), height=dp(28))
        row.add_widget(b_close)
        sheet.add_widget(row)
        try:
            content.size_hint_x = 1
            content.size_hint_y = None
            content.bind(minimum_height=content.setter("height"))
        except Exception:
            pass
        sv = ScrollView(do_mouse_wheel=True, bar_width=dp(3))
        sv.add_widget(content)
        sheet.add_widget(sv)
        modal = ModalView(size_hint=(1, 1), pos_hint={"x": 0, "y": 0},
                          background_color=(0, 0, 0, 0), overlay_color=(0, 0, 0, 0.55),
                          border=(0, 0, 0, 0), auto_dismiss=True)
        outer = BoxLayout(orientation="vertical", size_hint=(1, 1), padding=[0, 0, 0, self.ime_px])
        outer.add_widget(DismissLayer(modal, size_hint_y=1))
        outer.add_widget(sheet)
        modal.add_widget(outer)
        modal._outer = outer
        modal._sheet = sheet
        modal._base_height = height if height else dp(280)
        self.popups.append(modal)

        def on_pre_dismiss(inst):
            self._blur_text_inputs(inst)

        def on_dismiss(inst):
            if inst in self.popups:
                self.popups.remove(inst)

        modal.bind(on_pre_dismiss=on_pre_dismiss, on_dismiss=on_dismiss)
        b_close.bind(on_press=lambda *a: modal.dismiss())
        modal.open()

        def fit(dt):
            try:
                if height is None:
                    want = content.height + dp(112)
                    modal._base_height = min(win_h * 0.86, max(dp(210), want))
                self._fit_popup_for_ime(modal)
            except Exception:
                pass
        Clock.schedule_once(fit, 0.05)
        return modal

    def popup(self, title, content, size=None):
        """Backward-compatible helper: every popup is now a bottom sheet."""
        h = None
        if size:
            try:
                h = min(Window.height * 0.86, float(size[1]) + dp(70))
            except Exception:
                h = None
        return self.bottom_sheet(title, content, height=h)

    def input_dialog(self, title, hint, default="", on_ok=None):
        box = BoxLayout(orientation="vertical", spacing=dp(10))
        ti = Factory.MDInput(text=default or "", hint_text=hint)
        box.add_widget(ti)
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        b_no = Factory.MDButton(text="取消")
        b_ok = Factory.MDPrimary(text="确定")
        row.add_widget(b_no)
        row.add_widget(b_ok)
        box.add_widget(row)
        sheet = self.bottom_sheet(title, box, height=dp(230))
        b_ok.bind(on_press=lambda *a: (sheet.dismiss(), on_ok(ti.text.strip()) if on_ok else None))
        b_no.bind(on_press=lambda *a: sheet.dismiss())
        Clock.schedule_once(lambda dt: setattr(ti, "focus", True), 0.25)
        return sheet

    def confirm_dialog(self, title, message, on_yes):
        box = BoxLayout(orientation="vertical", spacing=dp(10))
        box.add_widget(Factory.MDLabel(text=message))
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        b_no = Factory.MDButton(text="取消")
        b_yes = Factory.MDPrimary(text="确定")
        row.add_widget(b_no)
        row.add_widget(b_yes)
        box.add_widget(row)
        sheet = self.bottom_sheet(title, box, height=dp(240))
        b_yes.bind(on_press=lambda *a: (sheet.dismiss(), on_yes()))
        b_no.bind(on_press=lambda *a: sheet.dismiss())
        return sheet

    def run_bg(self, fn, done=None, busy_status=None):
        def worker():
            try:
                res = fn()
                Clock.schedule_once(lambda dt: self._bg_done(done, res, None), 0)
            except Exception as exc:
                err = exc
                Clock.schedule_once(lambda dt, e=err: self._bg_done(done, None, e), 0)
        threading.Thread(target=worker, daemon=True).start()

    def _bg_done(self, done, res, err):
        if err is not None:
            self.toast(f"操作失败：{err}", "错误")
        if done:
            try:
                done(res, err)
            except Exception:
                traceback.print_exc()

    def _startup(self):
        cfg = self.load_cfg()
        last = cfg.get("last_project")
        if last and os.path.isdir(last):
            try:
                self.load_project(pj.Project.open(last))
                return
            except Exception:
                pass
        self.root.ids.sm.current = "home"
        self._apply_chrome("home")
        self.refresh_home()

    def refresh_welcome(self):
        self.refresh_home()

    def _center_label(self, text, size="13.5sp", color=(0.93, 0.95, 0.97, 1), h=None, bold=False):
        lbl = Label(text=text, font_name=self.cjk_font, font_size=size, color=color, bold=bold,
                    halign="center", valign="middle", size_hint_y=None,
                    height=h or dp(24))
        lbl.bind(size=lambda w, sz: setattr(w, "text_size", (sz[0], sz[1])))
        return lbl

    def refresh_home(self):
        lst = self.root.ids.home_list
        lst.clear_widgets()
        projs = []
        root = self.projects_root()
        try:
            names = os.listdir(root)
        except Exception:
            names = []
        for name in names:
            d = os.path.join(root, name)
            pjf = os.path.join(d, "project.json")
            if not os.path.isfile(pjf):
                continue
            try:
                with open(pjf, encoding="utf-8") as f:
                    data = json.load(f)
                title = data.get("title") or name
                clips = len(data.get("clips") or [])
                has_fit = bool(data.get("fit"))
                mtime = os.path.getmtime(pjf)
                projs.append((mtime, d, title, clips, has_fit))
            except Exception:
                continue
        projs.sort(key=lambda x: -x[0])
        if not projs:
            card = Factory.Card()
            card.padding = [dp(18), dp(24), dp(18), dp(24)]
            card.add_widget(self._center_label("还没有项目", "17sp", bold=True, h=dp(30)))
            card.add_widget(self._center_label("点右下角「新建项目」，导入视频和 FIT 后开始创作。",
                                               "13sp", color=(0.56, 0.64, 0.72, 1), h=dp(42)))
            lst.add_widget(card)
            return
        for mtime, d, title, clips, has_fit in projs:
            card = TapCard()
            card.add_widget(Factory.MDLabel(text=title, bold=True, font_size="16sp"))
            state = "FIT 已导入" if has_fit else "未导入 FIT"
            when = time.strftime("%m-%d %H:%M", time.localtime(mtime))
            card.add_widget(Factory.Muted(text=f"{clips} 段视频 · {state} · {when}"))
            card.bind(on_release=lambda *a, path=d: self._open_project_path(path))
            lst.add_widget(card)

    # ------------------------------------------------------------------ project
    def projects_root(self):
        d = os.path.join(self.user_data_dir, "projects")
        os.makedirs(d, exist_ok=True)
        return d

    def new_project_dialog(self):
        self.input_dialog("新建项目", "输入项目标题", on_ok=lambda name: self._create_project(name))

    def _create_project(self, name):
        if not name:
            return
        try:
            p = pj.Project.create(self.projects_root(), name)
            self.load_project(p)
        except Exception as exc:
            self.toast(str(exc))

    def open_project_dialog(self):
        if self.is_android:
            self._android_pick_project_tree()
            return
        self.input_dialog("打开项目", "输入项目文件夹完整路径", on_ok=self._open_project_path)

    def _open_project_path(self, path):
        if not path or not os.path.isdir(path):
            self.toast("文件夹不存在")
            return
        try:
            self.load_project(pj.Project.open(path))
        except Exception as exc:
            self.toast(str(exc))

    def open_project_menu(self):
        box = BoxLayout(orientation="vertical", spacing=dp(8))
        open_label = "从文件夹导入项目…" if self.is_android else "打开项目路径…"
        items = [("新建项目…", lambda: self.new_project_dialog()),
                 (open_label, lambda: self.open_project_dialog()),
                 ("返回首页", lambda: self.nav("home"))]
        holder = {}
        sheet = self.bottom_sheet("项目管理", box, height=dp(280))
        for label, cb in items:
            b = Factory.MDButton(text=label)
            b.bind(on_press=lambda *a, fn=cb: (sheet.dismiss(), Clock.schedule_once(lambda dt: fn(), 0.15)))
            box.add_widget(b)

    def load_project(self, project):
        self.project = project
        self.layout_scene = None
        self.layout_scene_key = None
        self.cover_base_cache = (None, None)
        self._hist = []
        cfg = self.load_cfg()
        cfg["last_project"] = project.root
        self.save_cfg(cfg)
        self.refresh_material()
        self.refresh_layout()
        self.refresh_cover()
        self.root.ids.sm.current = "material"
        self._hist = []
        self._apply_chrome("material")
        if project.has_fit and not project.weather_samples():
            self.fetch_weather(False)

    def update_title(self, text):
        if self.project and text.strip():
            self.project.set_title(text.strip())
            self.refresh_material()
            self._apply_chrome(self.root.ids.sm.current)

    def on_title_focus(self, focus):
        if not focus and self.project:
            txt = self.root.ids.title_input.text.strip()
            if txt and txt != self.project.title:
                self.update_title(txt)

    def refresh_material(self):
        p = self.project
        if not p:
            return
        ids = self.root.ids
        if ids.title_input.text != p.title:
            ids.title_input.text = p.title
        clips = p.clip_infos()
        box = ids.clip_list_box
        box.clear_widgets()
        ids.clip_count.text = f"{len(clips)} 段"
        ids.clip_empty.opacity = 0 if clips else 1
        for c in clips:
            row = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(8))
            row.add_widget(Factory.RowLabel(text=str(c["name"])))
            row.add_widget(Factory.RowValue(text=f"{c['duration']:.1f}s"))
            b = Factory.MDButton(text="移除", size_hint_x=None, width=dp(58), height=dp(34))
            b.bind(on_press=lambda *a, name=c["name"]: self.remove_clip(name))
            row.add_widget(b)
            box.add_widget(row)
        if p.has_fit:
            try:
                fs = p.fit_summary()
                ids.fit_summary.text = (
                    f"{fs['distance_km']:.2f} 公里 · 配速 {fs['pace']} · 心率 {fs['hr'] or '--'} · "
                    f"步频 {fs['cadence'] or '--'} · 功率 {fs['power'] or '--'}W\n{fs['date_local']}")
            except Exception as exc:
                ids.fit_summary.text = f"FIT 读取失败：{exc}"
        else:
            ids.fit_summary.text = "尚未导入 FIT 数据 — 选择 .fit 文件，或从 Garmin 账号读取活动。"
        ids.orient_spinner.text = ORIENT_REV.get(p.data.get("orientation", "auto"), ORIENT_MAP["自动（按视频方向）"])
        opt = p.options()
        ids.bitrate_spinner.text = BITRATE_REV.get(opt.get("bitrate", "16M"), BITRATE_REV["16M"])
        ids.intro_chk.active = bool(opt.get("intro_card", True))
        ids.intro_slider.value = float(opt.get("intro_seconds", 3.5))
        ids.desniff_chk.active = bool(opt.get("desniff", True))
        ids.gain_slider.value = float(opt.get("gain_db", 6.0))
        self.refresh_export()

    def remove_clip(self, name):
        if self.project:
            self.project.remove_clip(name)
            self.refresh_material(); self.refresh_layout(); self.refresh_cover()

    # ------------------------------------------------------------------ file picking (SAF on Android)
    def _safe_fname(self, name):
        bad = '<>:"/\\|?*'
        s2 = "".join("_" if ch in bad else ch for ch in (name or "").strip())
        return s2 or "import_file"

    def _doc_copy_to_file(self, cr, uri, dst):
        pfd = cr.openFileDescriptor(uri, "r")
        if pfd is None:
            raise RuntimeError("无法打开文件流")
        fd = pfd.getFd()
        try:
            with os.fdopen(os.dup(fd), "rb") as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
        finally:
            try:
                pfd.close()
            except Exception:
                pass

    def _display_name(self, cr, uri, fallback="import_file"):
        try:
            from jnius import autoclass
            OpenableColumns = autoclass("android.provider.OpenableColumns")
            cur = cr.query(uri, None, None, None, None)
            if cur is not None:
                try:
                    if cur.moveToFirst():
                        idx = cur.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if idx >= 0:
                            nm = cur.getString(idx)
                            if nm:
                                return str(nm)
                finally:
                    cur.close()
        except Exception:
            pass
        return fallback

    def _copy_uri_to_cache(self, uri_str, kind="file"):
        from jnius import autoclass
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        cr = act.getContentResolver()
        Uri = autoclass("android.net.Uri")
        u = Uri.parse(str(uri_str))
        name = self._safe_fname(self._display_name(cr, u, os.path.basename(str(uri_str)) or "import_file"))
        dst_dir = os.path.join(self.user_data_dir, "cache", kind)
        os.makedirs(dst_dir, exist_ok=True)
        dst = os.path.join(dst_dir, name)
        self._doc_copy_to_file(cr, u, dst)
        return dst

    def _resolve_android_uri(self, uri):
        if not str(uri).startswith("content://"):
            return uri
        try:
            return self._copy_uri_to_cache(uri, "file")
        except Exception as exc:
            raise RuntimeError(f"无法读取所选文件：{exc}")

    def _android_pick_files(self, kind, multiple, callback):
        """Launch system document picker (SAF); calls callback(local_paths) on success."""
        from android import activity
        from jnius import autoclass
        Intent = autoclass("android.content.Intent")
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
        intent.addCategory(Intent.CATEGORY_OPENABLE)
        intent.setType("video/*" if kind == "video" else "*/*")
        try:
            intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, bool(multiple))
            intent.putExtra(Intent.EXTRA_LOCAL_ONLY, False)
        except Exception:
            pass
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        self._pick_seq += 1
        req = 2000 + (self._pick_seq % 400)
        if self._pick_cb is not None:
            try:
                activity.unbind(on_activity_result=self._pick_cb)
            except Exception:
                pass
            self._pick_cb = None

        def on_result(request_code, result_code, data):
            if request_code != req:
                return
            try:
                activity.unbind(on_activity_result=on_result)
            except Exception:
                pass
            self._pick_cb = None
            if result_code != -1 or data is None:
                return
            uris = []
            try:
                clip = data.getClipData()
                if clip is not None and clip.getItemCount() > 0:
                    for i in range(clip.getItemCount()):
                        item = clip.getItemAt(i)
                        if item is not None and item.getUri() is not None:
                            uris.append(item.getUri().toString())
                else:
                    u = data.getData()
                    if u is not None:
                        uris.append(u.toString())
            except Exception:
                traceback.print_exc()
            if not uris:
                return
            self.toast("正在读取所选文件…")

            def job():
                out = []
                for us in uris:
                    try:
                        out.append(self._copy_uri_to_cache(us, kind))
                    except Exception:
                        traceback.print_exc()
                return out

            def done(paths, err):
                if err:
                    return
                if paths:
                    callback(paths)
                else:
                    self.toast("没有读取到可用文件，请换一个文件再试")

            self.run_bg(job, done)

        self._pick_cb = on_result
        activity.bind(on_activity_result=on_result)
        act.startActivityForResult(intent, req)

    def _android_pick_project_tree(self):
        from android import activity
        from jnius import autoclass
        Intent = autoclass("android.content.Intent")
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
        self._pick_seq += 1
        req = 2600 + (self._pick_seq % 400)
        if self._pick_cb is not None:
            try:
                activity.unbind(on_activity_result=self._pick_cb)
            except Exception:
                pass
            self._pick_cb = None

        def on_result(request_code, result_code, data):
            if request_code != req:
                return
            try:
                activity.unbind(on_activity_result=on_result)
            except Exception:
                pass
            self._pick_cb = None
            if result_code != -1 or data is None:
                return
            try:
                u = data.getData()
                if u is None:
                    return
                uri_s = u.toString()
            except Exception:
                return
            self.toast("正在导入项目文件夹…")

            def job():
                return self._import_tree_uri(uri_s)

            def done(local_root, err):
                if err or not local_root:
                    return
                try:
                    self.load_project(pj.Project.open(local_root))
                    self.toast("已从文件夹导入项目")
                except Exception as exc:
                    self.toast(f"打开项目失败：{exc}")

            self.run_bg(job, done)

        self._pick_cb = on_result
        activity.bind(on_activity_result=on_result)
        act.startActivityForResult(intent, req)

    def _import_tree_uri(self, uri_str):
        from jnius import autoclass
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        Uri = autoclass("android.net.Uri")
        DocumentFile = autoclass("androidx.documentfile.provider.DocumentFile")
        cr = act.getContentResolver()
        tree = DocumentFile.fromTreeUri(act, Uri.parse(uri_str))
        if tree is None:
            raise RuntimeError("无法访问所选文件夹")
        root_name = self._safe_fname(str(tree.getName() or "导入项目"))
        local_root = os.path.join(self.user_data_dir, "imported", root_name)
        os.makedirs(local_root, exist_ok=True)

        def walk(doc, rel, depth):
            if depth > 4:
                return
            kids = doc.listFiles()
            if kids is None:
                return
            for i in range(len(kids)):
                f = kids[i]
                if f is None:
                    continue
                try:
                    fn = str(f.getName() or "")
                    if not fn or fn.startswith("."):
                        continue
                    if f.isDirectory():
                        sub = os.path.join(rel, fn)
                        os.makedirs(os.path.join(local_root, sub), exist_ok=True)
                        walk(f, sub, depth + 1)
                    else:
                        ddir = os.path.join(local_root, rel)
                        os.makedirs(ddir, exist_ok=True)
                        self._doc_copy_to_file(cr, f.getUri(), os.path.join(ddir, fn))
                except Exception:
                    traceback.print_exc()

        walk(tree, "", 0)
        if not (os.path.isfile(os.path.join(local_root, "project.json")) or os.path.isdir(os.path.join(local_root, "01_raw"))):
            subs = []
            try:
                for nm in os.listdir(local_root):
                    sd = os.path.join(local_root, nm)
                    if os.path.isdir(sd) and (os.path.isfile(os.path.join(sd, "project.json")) or os.path.isdir(os.path.join(sd, "01_raw"))):
                        subs.append(sd)
            except Exception:
                pass
            if len(subs) == 1:
                local_root = subs[0]
            else:
                raise RuntimeError("所选文件夹不是项目（需要包含 project.json 或 01_raw 文件夹）")
        return local_root

    def pick_paths(self, multiple=True, fit=False):
        if filechooser is None:
            return []
        try:
            kw = {"multiple": multiple}
            if fit:
                kw["filters"] = [["FIT 文件", "*.fit"]]
            else:
                kw["filters"] = [["视频文件", "*.mp4", "*.mov"]]
            sel = filechooser.open_file(**kw) or []
            if isinstance(sel, str):
                sel = [sel]
            return [self._resolve_android_uri(u) for u in sel]
        except Exception as exc:
            self.toast(f"选择文件失败：{exc}", "错误")
            return []

    def pick_clips(self):
        if self.is_android:
            self._android_pick_files("video", True, self._on_clips_picked)
            return
        paths = self.pick_paths(multiple=True, fit=False)
        if paths:
            self._add_clips(paths)

    def _on_clips_picked(self, paths):
        if self.project and paths:
            self._add_clips(paths)

    def _on_fit_picked(self, paths):
        if self.project and paths:
            self._import_fit(paths[0])

    def add_clip_path(self, path):
        path = (path or "").strip()
        if path and os.path.exists(path):
            self._add_clips([path])
        else:
            self.toast("路径不存在，请检查后再试")

    def open_add_clip_sheet(self):
        if not self.project:
            self.toast("请先新建或打开项目")
            return
        box = BoxLayout(orientation="vertical", spacing=dp(10))
        b_pick = Factory.MDPrimary(text="从手机选择视频")
        if self.is_android:
            box.add_widget(Factory.Muted(text="会打开系统文件选择器，可一次选择多段视频（相册、「文件」里的视频都可以）。"))
            box.add_widget(b_pick)
            sheet = self.bottom_sheet("添加视频片段", box, height=dp(230))

            def do_pick(*a):
                sheet.dismiss()
                Clock.schedule_once(lambda dt: self.pick_clips(), 0.25)

            b_pick.bind(on_press=do_pick)
            return
        ti = Factory.MDInput(hint_text="或输入视频文件完整路径")
        b_add = Factory.MDButton(text="按路径添加")
        box.add_widget(b_pick)
        box.add_widget(ti)
        box.add_widget(b_add)
        sheet = self.bottom_sheet("添加视频片段", box, height=dp(270))

        def do_pick2(*a):
            sheet.dismiss()
            Clock.schedule_once(lambda dt: self.pick_clips(), 0.25)

        def do_add(*a):
            path = ti.text.strip()
            sheet.dismiss()
            self.add_clip_path(path)

        b_pick.bind(on_press=do_pick2)
        b_add.bind(on_press=do_add)

    def _add_clips(self, paths):
        if not self.project:
            self.toast("请先新建或打开项目")
            return
        p = self.project
        self.toast(f"正在添加 {len(paths)} 个视频片段…")

        def job():
            p.add_clips(paths)
            return len(paths)

        def done(res, err):
            if err:
                return
            self.refresh_material(); self.refresh_layout(); self.refresh_cover()
            self.toast(f"已添加 {res} 个视频片段")

        self.run_bg(job, done)

    def pick_fit(self):
        if self.is_android:
            self._android_pick_files("fit", False, self._on_fit_picked)
            return
        paths = self.pick_paths(multiple=False, fit=True)
        if paths:
            self._import_fit(paths[0])

    def import_fit_path(self, path):
        path = (path or "").strip()
        if path and os.path.exists(path):
            self._import_fit(path)
        else:
            self.toast("路径不存在，请检查后再试")

    def open_fit_path_sheet(self):
        if not self.project:
            self.toast("请先新建或打开项目")
            return
        box = BoxLayout(orientation="vertical", spacing=dp(10))
        box.add_widget(Factory.Muted(text="输入 .fit 文件的完整路径"))
        ti = Factory.MDInput(hint_text="/sdcard/Download/xxx.fit")
        b_ok = Factory.MDPrimary(text="导入")
        box.add_widget(ti)
        box.add_widget(b_ok)
        sheet = self.bottom_sheet("FIT 文件路径", box, height=dp(250))
        def do_ok(*a):
            path = ti.text.strip()
            sheet.dismiss()
            Clock.schedule_once(lambda dt: self.import_fit_path(path), 0.15)
        b_ok.bind(on_press=do_ok)

    def _import_fit(self, path):
        if not self.project:
            self.toast("请先新建或打开项目")
            return
        self.toast("正在解析 FIT…")
        def job():
            self.project.set_fit(path)
            self.project.load_fit()
            return True
        def done(res, err):
            if err:
                self.project.data["fit"] = None
                self.project.save()
                self.refresh_material()
                self.toast(f"FIT 解析失败：{err}")
                return
            self.refresh_material(); self.refresh_layout(); self.refresh_cover()
            self.fetch_weather(False)
            self.toast("FIT 导入成功，正在获取天气")
        self.run_bg(job, done)

    # ------------------------------------------------------------------ Garmin
    def _garmin_ask_mfa(self):
        self.mfa_event = threading.Event()
        self.mfa_answer = ""
        Clock.schedule_once(lambda dt: self._mfa_dialog(), 0)
        self.mfa_event.wait(180)
        return self.mfa_answer

    def garmin_dialog(self):
        """Opening Garmin import auto-resumes a saved session; only asks for credentials once."""
        if not self.project:
            self.toast("请先新建或打开项目")
            return
        cfg = self.load_cfg()
        is_cn = bool(cfg.get("garmin_cn", True))
        email = cfg.get("garmin_email", "") or ""
        if not gm.has_saved_login(is_cn):
            self._garmin_login_sheet(email, is_cn, "")
            return
        box = BoxLayout(orientation="vertical", spacing=dp(8))
        box.add_widget(Factory.Muted(text="已保存 Garmin 登录，正在自动登录并读取最近活动…"))
        sheet = self.bottom_sheet("Garmin 导入", box, height=dp(140))

        def job():
            c = gm.resume(email, is_cn=is_cn)
            acts = gm.list_activities(c, 20)
            return c, acts

        def done(res, err):
            try:
                sheet.dismiss()
            except Exception:
                pass
            if err:
                Clock.schedule_once(
                    lambda dt, msg=str(err): self._garmin_login_sheet(email, is_cn, msg), 0.2)
                return
            c, acts = res
            Clock.schedule_once(lambda dt: self._garmin_activities(c, acts), 0.2)

        self.run_bg(job, done)

    def _android_password_dialog(self, title, on_ok, on_fail=None):
        """Native AlertDialog with a TYPE_TEXT_VARIATION_PASSWORD EditText -> Android password keyboard.

        Uses only basic Android classes and polls Dialog.isShowing() (no Java interface proxies),
        so it is robust across ROMs.
        """
        try:
            from jnius import autoclass, cast
            act = autoclass("org.kivy.android.PythonActivity").mActivity
            Builder = autoclass("android.app.AlertDialog$Builder")
            EditText = autoclass("android.widget.EditText")
            InputType = autoclass("android.text.InputType")
            CharSequence = "java.lang.CharSequence"
            et = EditText(act)
            et.setInputType(int(InputType.TYPE_CLASS_TEXT) | int(InputType.TYPE_TEXT_VARIATION_PASSWORD))
            try:
                et.setSingleLine()          # no-arg overload: avoids boolean overload ambiguity
            except Exception:
                pass
            try:
                et.setHint(cast(CharSequence, "Garmin 密码"))
            except Exception:
                pass
            try:
                EditorInfo = autoclass("android.view.inputmethod.EditorInfo")
                et.setImeOptions(int(EditorInfo.IME_ACTION_DONE))
            except Exception:
                pass
            builder = Builder(act)
            try:
                builder.setTitle(cast(CharSequence, str(title)))
            except Exception:
                pass
            builder.setView(et)
            try:
                null_listener = cast("android.content.DialogInterface$OnClickListener", None)
            except Exception:
                null_listener = None
            for label in ("确定",):
                try:
                    builder.setPositiveButton(cast(CharSequence, label), null_listener)
                except Exception:
                    try:
                        builder.setPositiveButton(label, null_listener)
                    except Exception:
                        pass
            try:
                builder.setNegativeButton(cast(CharSequence, "取消"), null_listener)
            except Exception:
                pass
            dlg = builder.create()
            self._pwd_dlg = dlg
            self._pwd_et = et
            dlg.show()

            def poll(dt):
                try:
                    if dlg.isShowing():
                        return True
                except Exception:
                    pass
                self._pwd_dlg = None
                try:
                    val = str(et.getText().toString() or "")
                except Exception:
                    val = ""
                if val:
                    try:
                        on_ok(val)
                    except Exception:
                        traceback.print_exc()
                return False

            Clock.schedule_interval(poll, 0.15)
            return True
        except Exception as exc:
            traceback.print_exc()
            if on_fail:
                on_fail(str(exc))
            return False

    def _garmin_login_sheet(self, email_default="", cn_default=True, message=""):
        box = BoxLayout(orientation="vertical", spacing=dp(10))
        region = Factory.MDSpinner(text="中国区（garmin.cn）" if cn_default else "国际区（garmin.com）",
                                   values=["中国区（garmin.cn）", "国际区（garmin.com）"])
        email = Factory.MDInput(text=email_default, hint_text="Garmin 邮箱")
        pwd = Factory.MDInput(text="", hint_text="密码（仅首次需要，保存后下次自动登录）", password=True)
        status = Factory.MDLabel(text=message or "首次登录需输入账号密码；登录成功后会自动保存会话，下次打开直接进入活动列表。")
        b_login = Factory.MDPrimary(text="登录并读取活动")
        pwd_state = {"text": ""}

        box.add_widget(region)
        box.add_widget(email)
        if self.is_android:
            pwd.height = dp(0)
            pwd.opacity = 0
            pwd.disabled = True
            pwd_btn = Factory.MDButton(text="输入密码（系统密码键盘）", height=dp(46))

            def open_native_pwd(*a):
                def on_ok(val):
                    pwd_state["text"] = val
                    pwd.text = val
                    pwd_btn.text = "密码已输入（点此修改）"

                def on_fail(msg):
                    pwd_btn.height = dp(0)
                    pwd_btn.opacity = 0
                    pwd_btn.disabled = True
                    pwd.disabled = False
                    pwd.opacity = 1
                    pwd.height = dp(46)
                    pwd.focus = True
                    status.text = f"系统密码键盘不可用，请直接输入：{msg[:150]}"

                self._android_password_dialog("Garmin 密码", on_ok, on_fail)

            pwd_btn.bind(on_press=open_native_pwd)
            box.add_widget(pwd_btn)
        box.add_widget(pwd)
        box.add_widget(status)
        box.add_widget(b_login)
        sheet = self.bottom_sheet("Garmin 账号", box, height=dp(470))

        def login_job():
            is_cn = region.text.startswith("中国区")
            if self.is_android and pwd_state["text"] and pwd.disabled:
                pw = pwd_state["text"]
            else:
                pw = pwd.text
            c = gm.connect(email.text.strip(), pw, is_cn=is_cn, prompt_mfa=self._garmin_ask_mfa)
            acts = gm.list_activities(c, 20)
            return c, acts, is_cn

        def done(res, err):
            if err:
                status.text = f"登录失败：{err}"
                return
            c, acts, is_cn = res
            try:
                cfg2 = self.load_cfg()
                cfg2["garmin_email"] = email.text.strip()
                cfg2["garmin_cn"] = bool(is_cn)
                self.save_cfg(cfg2)
            except Exception:
                pass
            sheet.dismiss()
            Clock.schedule_once(lambda dt: self._garmin_activities(c, acts), 0.2)

        b_login.bind(on_press=lambda *a: (setattr(status, "text", "登录中…"), self.run_bg(login_job, done)))

    def _mfa_dialog(self):
        box = BoxLayout(orientation="vertical", spacing=dp(10))
        ti = Factory.MDInput(hint_text="输入两步验证码")
        b = Factory.MDPrimary(text="提交")
        box.add_widget(ti)
        box.add_widget(b)
        sheet = self.bottom_sheet("两步验证", box, height=dp(230))
        def submit(*a):
            self.mfa_answer = ti.text.strip()
            sheet.dismiss()
            if self.mfa_event:
                self.mfa_event.set()
        b.bind(on_press=submit)

    def _garmin_activities(self, client, acts, parent_pop=None):
        if parent_pop is not None:
            try:
                parent_pop.dismiss()
            except Exception:
                pass
        box = BoxLayout(orientation="vertical", spacing=dp(8))
        box.add_widget(Factory.Muted(text=f"最近 {len(acts)} 条活动，点选下载 FIT"))
        inner = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6))
        inner.bind(minimum_height=inner.setter("height"))
        holder = {}
        for a in acts:
            b = Factory.MDButton(text=f"{a['start_local']}  {a['name']}  {a['distance_km']:.2f} km", height=dp(46))
            b.bind(on_press=lambda *x, aid=a["id"]: self._download_garmin(client, aid, holder.get("sheet")))
            inner.add_widget(b)
        sc = ScrollView(size_hint_y=None, do_mouse_wheel=True, bar_width=dp(3),
                        height=min(dp(400), max(dp(120), len(acts) * dp(54) + dp(8))))
        sc.add_widget(inner)
        box.add_widget(sc)
        foot = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(8))
        b_switch = Factory.GhostBtn(text="切换 Garmin 账号", size_hint_x=None, width=dp(150))
        foot.add_widget(b_switch)
        box.add_widget(foot)
        sheet = self.bottom_sheet("选择活动", box, height=min(Window.height * 0.8, dp(560)))
        holder["sheet"] = sheet

        def do_switch(*a):
            try:
                cfg = self.load_cfg()
                gm.clear_saved_login(bool(cfg.get("garmin_cn", True)))
                self.toast("已清除保存的 Garmin 登录")
                sheet.dismiss()
                Clock.schedule_once(lambda dt: self._garmin_login_sheet(
                    cfg.get("garmin_email", ""), bool(cfg.get("garmin_cn", True)), "请重新登录 Garmin 账号"), 0.2)
            except Exception as exc:
                self.toast(f"操作失败：{exc}")

        b_switch.bind(on_press=do_switch)

    def _download_garmin(self, client, aid, pop):
        def job():
            fn, data = gm.download_fit(client, aid)
            path = os.path.join(self.user_data_dir, "cache", fn)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
            return path
        def done(res, err):
            if not err:
                try:
                    if pop is not None:
                        pop.dismiss()
                except Exception:
                    pass
                self._import_fit(res)
        self.toast("正在下载 FIT…")
        self.run_bg(job, done)

    def refresh_export(self):
        p = self.project
        if not p:
            return
        ids = self.root.ids
        try:
            clips = p.clip_infos()
        except Exception:
            clips = []
        has_fit = bool(p.has_fit)
        ok = (0.18, 0.88, 0.72, 1)
        dim = (0.56, 0.64, 0.72, 1)
        ids.export_check_clips.text = ("● " if clips else "○ ") + f"视频片段：{len(clips)} 段"
        ids.export_check_clips.color = ok if clips else dim
        ids.export_check_fit.text = "● 运动数据：FIT 已导入" if has_fit else "○ 运动数据：尚未导入 FIT"
        ids.export_check_fit.color = ok if has_fit else dim
        if clips and has_fit:
            dur = sum(float(c.get("duration") or 0.0) for c in clips)
            opt = p.options()
            if opt.get("intro_card", True):
                dur += float(opt.get("intro_seconds", 3.5))
            ids.export_summary.text = (
                f"预计成片时长 {int(dur // 60)}:{int(dur % 60):02d} · 生成后自动保存到相册 Movies/SportsVlogStudio")
        else:
            missing = []
            if not clips:
                missing.append("视频片段")
            if not has_fit:
                missing.append("FIT 运动数据")
            ids.export_summary.text = "还缺：" + "、".join(missing) + "。可回到「素材」页补充。"

    # ------------------------------------------------------------------ render options / render
    def on_orientation(self, text):
        if self.project and text in ORIENT_MAP:
            self.project.data["orientation"] = ORIENT_MAP[text]
            self.project.save()
            self.refresh_material(); self.refresh_layout(); self.refresh_cover()

    def on_bitrate(self, text):
        if self.project and text in BITRATE_MAP:
            self.project.options()["bitrate"] = BITRATE_MAP[text]
            self.project.save()

    def on_render_opts(self):
        if not self.project:
            return
        o = self.project.options()
        o["intro_card"] = self.root.ids.intro_chk.active
        o["intro_seconds"] = round(float(self.root.ids.intro_slider.value), 1)
        o["desniff"] = self.root.ids.desniff_chk.active
        o["gain_db"] = round(float(self.root.ids.gain_slider.value), 1)
        self.root.ids.intro_lbl.text = f"{o['intro_seconds']:.1f} 秒"
        self.root.ids.gain_lbl.text = f"{int(o['gain_db']):+d} dB"
        self.project.save()

    def start_render(self):
        p = self.project
        if not p or not p.has_fit or not p.clip_infos():
            self.toast("请先导入 FIT 与至少一个视频片段")
            return
        ff, fp = vid.find_ffmpeg()
        if not ff or not fp:
            self.toast("缺少 ffmpeg / ffprobe，无法渲染")
            return
        snap = p.snapshot_for_render()
        out = p.output_path_default()
        cancel = threading.Event()
        self.render_cancel = cancel
        self.root.ids.render_btn.disabled = True
        self.root.ids.cancel_btn.disabled = False
        self.root.ids.render_bar.value = 0
        self.set_status("render_status", "正在渲染…")

        def progress(done, total, label):
            Clock.schedule_once(lambda dt: self._render_progress(done, total, label), 0)

        def job():
            res = vid.render_video(snap["fit_path"], snap["orientation"], snap["layout"],
                                   snap["weather_samples"], snap["tz_offset"], snap["clips"],
                                   snap["options"], out, progress_cb=progress, cancel=cancel,
                                   city=snap.get("city", ""), native_size=snap.get("native_size"))
            saved, gerr = self._export_to_gallery(res, True) if res else ("", "")
            return res, saved, gerr

        def done(res, err):
            self.root.ids.render_btn.disabled = False
            self.root.ids.cancel_btn.disabled = True
            if not err and res:
                path, saved, gerr = res
                self.root.ids.render_bar.value = 100
                if saved:
                    self.set_status("render_status", f"完成，已保存到相册：{saved}")
                    self.toast(f"成片已保存到相册：\n{saved}", "渲染完成")
                else:
                    tail = f"（写入相册失败：{gerr}）" if gerr else ""
                    self.set_status("render_status", f"完成，文件位于应用目录：{path}\n{tail}".strip())
                    self.toast(f"已导出到应用目录：\n{path}\n{tail}", "渲染完成")
            else:
                self.set_status("render_status", "渲染已结束")
        self.run_bg(job, done)

    def _render_progress(self, done, total, label):
        pct = 100.0 * done / max(1, total)
        self.root.ids.render_bar.value = pct
        self.set_status("render_status", f"{label} · {done}/{total} 帧（{int(pct)}%）")

    def cancel_render(self):
        if self.render_cancel:
            self.render_cancel.set()
            self.set_status("render_status", "正在取消…")

    # ------------------------------------------------------------------ weather
    def fetch_weather(self, force=False):
        p = self.project
        if not p or not p.has_fit:
            return
        self.set_status("weather_info", "天气获取中…")
        def job():
            return p.fetch_weather_sync(force=bool(force))
        def done(res, err):
            if not err:
                self.layout_scene_key = None
                self._update_weather_label()
                self.refresh_layout_frame()
                if force:
                    self.toast("天气已更新")
        self.run_bg(job, done)

    def _update_weather_label(self):
        p = self.project
        if not p or not p.has_fit:
            self.set_status("weather_info", "天气：导入 FIT 后自动获取")
            return
        meta = p.weather_meta()
        city = meta.get("city") or p.weather_city()
        if not meta.get("fetched_at"):
            self.set_status("weather_info", "天气：待获取")
            return
        samples = p.weather_samples()
        fs = p.fit_summary()
        s = wx.nearest_sample(samples, (fs["start_ts"] + fs["end_ts"]) / 2.0, max_gap=36 * 3600) if samples else None
        txt = f"天气：{city + ' · ' if city else ''}{meta.get('granularity') or '?'} 粒度 · 每 10 分钟刷新"
        if s:
            desc, _ = wx.describe_code(s.get("code"))
            txt += f"\n{desc} {s.get('temp')}° · 体感 {s.get('feels')}° · 湿度 {s.get('hum')}% · {wx.wind_text(s.get('wind_kmh'), s.get('wind_deg'))}"
        self.set_status("weather_info", txt)

    # ------------------------------------------------------------------ canvas shared callbacks
    def _bind_canvas(self, which, canvas):
        canvas.bind(on_changed=lambda *a: self._canvas_changed(which))
        canvas.bind(on_selection=lambda inst, names: self._canvas_selected(which, names))
        canvas.bind(on_status=lambda inst, text: self._canvas_status(which, text))
        canvas.bind(on_need_sprites=lambda inst, names: self._canvas_need_sprites(which, names))
        canvas.bind(on_reset=lambda inst, name: self._canvas_reset(which, name))

    def _canvas_changed(self, which):
        if not self.project:
            return
        if which == "layout":
            self.project.data["layout"][self.project.resolved_orientation()] = self.layout_canvas.layout
        else:
            cfg = self.project.cover_cfg()
            cfg.setdefault("comp_layouts", {})[self.root.ids.cover_aspect_spinner.text] = self.cover_canvas.layout
        self.project.save()

    def _canvas_selected(self, which, names):
        try:
            s = max(1, int(round(float((self.layout_canvas.layout or {}).get((names or [None])[-1], {}).get("scale", 1.0)) * 100)) if which == "layout" else
                    int(round(float((self.cover_canvas.layout or {}).get((names or [None])[-1], {}).get("scale", 1.0)) * 100)))
            self.root.ids[which + "_scale_slider"].value = max(35, min(250, s))
            self.root.ids[which + "_scale_lbl"].text = f"{s}%"
        except Exception:
            pass

    def _canvas_status(self, which, text):
        self.set_status(which + "_status", text)

    def _canvas_need_sprites(self, which, names):
        if which == "layout":
            self._refresh_layout_sprites(names)
        else:
            self._refresh_cover_sprites(names)

    def _canvas_reset(self, which, name):
        if not self.project:
            return
        if which == "layout":
            dft = C.default_layout(self.project.resolved_orientation()).get(name)
            lay = self.layout_canvas.layout or {}
        else:
            aspect = self.root.ids.cover_aspect_spinner.text
            dft = cv.default_comp_layout(aspect, ctx=self._cover_defaults_ctx()).get(name)
            lay = self.cover_canvas.layout or {}
        if not dft or name not in lay:
            return
        vis = bool(lay[name].get("visible", False))
        lay[name] = {"x": float(dft["x"]), "y": float(dft["y"]), "scale": float(dft["scale"]), "visible": vis}
        self._canvas_need_sprites(which, [name])
        self._canvas_changed(which)

    def set_multi(self, which, state):
        c = self.layout_canvas if which == "layout" else self.cover_canvas
        on = state == "down"
        if c.multi_mode == on:
            return
        c.multi_mode = on
        self.toast("多选已开启：依次点选组件后可一起拖动 / 缩放" if on else "已切回单选模式")

    def toggle_snap(self, which):
        c = self.layout_canvas if which == "layout" else self.cover_canvas
        chk = self.root.ids[which + "_snap_chk"]
        c.snap_enabled = chk.state == "down"

    def scale_selected(self, which, factor):
        c = self.layout_canvas if which == "layout" else self.cover_canvas
        c.scale_by(float(factor))
        self._canvas_selected(which, c.selected)

    def select_all(self, which):
        (self.layout_canvas if which == "layout" else self.cover_canvas).select_all()

    def clear_selection(self, which):
        (self.layout_canvas if which == "layout" else self.cover_canvas).clear_selection()

    def reset_selected(self, which):
        (self.layout_canvas if which == "layout" else self.cover_canvas).reset_selected()

    def on_scale_slider(self, which, val):
        c = self.layout_canvas if which == "layout" else self.cover_canvas
        names = list(c.selected)
        if not names:
            return
        for n in names:
            if n in (c.layout or {}):
                c.layout[n]["scale"] = round(float(val) / 100.0, 2)
        self.root.ids[which + "_scale_lbl"].text = f"{int(val)}%"
        self._canvas_need_sprites(which, names)
        self._canvas_changed(which)

    # ------------------------------------------------------------------ layout screen
    def _ensure_layout_scene(self):
        p = self.project
        if not p or not p.has_fit:
            return None
        ori = p.resolved_orientation()
        key = (p.path_of(p.data["fit"]), ori, p.weather_city(), float(p.options().get("tz_offset", 8.0)), len(p.weather_samples()))
        if self.layout_scene is None or self.layout_scene_key != key:
            self.layout_scene = overlay.Scene(key[0], ori, p.layout_for(ori), p.weather_samples(), key[3], city=p.weather_city())
            self.layout_scene_key = key
        self.layout_scene.layout = p.layout_for(ori)
        return self.layout_scene

    def refresh_layout(self):
        p = self.project
        if not p:
            return
        clips = p.clip_infos()
        sp = self.root.ids.layout_clip_spinner
        sp.values = [c["name"] for c in clips] or ["（无片段）"]
        sp.text = clips[0]["name"] if clips else "（无片段）"
        box = self.root.ids.layout_comp_box
        box.clear_widgets()
        lay = p.layout_for(p.resolved_orientation())
        self._layout_chips = {}
        for key in C.COMPONENT_KEYS:
            chip = Factory.Chip(text=C.COMPONENT_LABELS[key])
            chip.state = "down" if lay[key].get("visible", True) else "normal"
            chip.bind(state=lambda inst, st, k=key: self._toggle_layout_comp(k, st == "down"))
            box.add_widget(chip)
            self._layout_chips[key] = chip
        self.refresh_presets()
        self.refresh_layout_frame()

    def _toggle_layout_comp(self, key, active):
        p = self.project
        if not p:
            return
        ori = p.resolved_orientation()
        lay = p.layout_for(ori)
        lay[key]["visible"] = bool(active)
        p.data["layout"][ori] = lay
        p.save()
        if self.layout_scene is not None:
            self.layout_scene.layout = lay
        self.layout_canvas.layout = lay
        self._refresh_layout_sprites([key])
        self.layout_canvas.redraw()

    def _current_layout_clip(self):
        p = self.project
        if not p:
            return None
        name = self.root.ids.layout_clip_spinner.text
        for c in p.clip_infos():
            if c["name"] == name:
                return c
        return p.clip_infos()[0] if p.clip_infos() else None

    def on_layout_clip(self):
        clip = self._current_layout_clip()
        if clip:
            self.root.ids.layout_time_slider.max = max(1.0, float(clip["duration"]) * 100.0)
            self.root.ids.layout_time_slider.value = min(self.root.ids.layout_time_slider.max,
                                                         float(clip["duration"]) * 40.0)
        self.refresh_layout_frame()

    def on_layout_time(self):
        clip = self._current_layout_clip()
        if clip:
            self.root.ids.layout_time_lbl.text = f"{self.root.ids.layout_time_slider.value / 100.0:.1f}s"
        self.refresh_layout_frame()

    def _layout_frame_data(self):
        p = self.project
        clip = self._current_layout_clip()
        sc = self._ensure_layout_scene()
        if not p or not clip or not sc:
            return None
        tau = min(self.root.ids.layout_time_slider.value / 100.0, max(0.0, clip["duration"] - 0.02))
        bg = vid.extract_canvas_frame(clip["path"], tau, sc.orientation)
        st = sc.values_at(clip["start_ts"] + tau)
        self.layout_state = st
        sprites = {k: sc.render_comp(k, st) for k in C.COMPONENT_KEYS}
        return (p.root, sc.orientation, sc.W, sc.H, bg, sprites)

    def refresh_layout_frame(self, *args):
        def job():
            return self._layout_frame_data()

        def done(res, err):
            if not res:
                return
            p = self.project
            if p is None:
                return
            root, ori, W, H, bg, sprites = res
            # discard results produced for another project / orientation
            if p.root != root or p.resolved_orientation() != ori:
                return
            lay = p.layout_for(ori)
            if self.layout_scene is not None:
                self.layout_scene.layout = lay
            self.layout_canvas.set_scene(W, H, bg, sprites, lay)

        self.run_bg(job, done)

    def _refresh_layout_sprites(self, names):
        sc = self._ensure_layout_scene()
        if not sc or not self.layout_state:
            return
        for n in names:
            try:
                self.layout_canvas.set_sprite(n, sc.render_comp(n, self.layout_state))
            except Exception:
                pass

    # ------------------------------------------------------------------ layout presets
    def _preset_items(self):
        p = self.project
        if not p:
            return []
        ori = p.resolved_orientation()
        return [x for x in pj.load_layout_presets() if x.get("orientation") == ori]

    def refresh_presets(self):
        sp = getattr(self, "preset_spinner", None)
        if sp is None:
            return
        items = self._preset_items()
        names = [x["name"] for x in items] or ["（暂无已保存方案）"]
        sp.values = names
        if sp.text not in names:
            sp.text = names[0]

    def open_preset_sheet(self):
        if not self.project:
            return
        box = BoxLayout(orientation="vertical", spacing=dp(10))
        box.add_widget(Factory.Muted(text="保存当前布局，或加载已保存的方案（按屏幕方向区分）。"))
        sp = Factory.MDSpinner()
        box.add_widget(sp)
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        b_save = Factory.MDButton(text="保存当前布局")
        b_load = Factory.MDPrimary(text="加载所选")
        row.add_widget(b_save)
        row.add_widget(b_load)
        box.add_widget(row)
        b_del = Factory.MDButton(text="删除所选方案")
        box.add_widget(b_del)
        self.preset_spinner = sp
        sheet = self.bottom_sheet("布局方案", box, height=dp(330))
        sheet.bind(on_dismiss=lambda *a: setattr(self, "preset_spinner", None))
        self.refresh_presets()
        b_save.bind(on_press=lambda *a: self.save_preset())
        b_load.bind(on_press=lambda *a: (self.load_preset(), sheet.dismiss()))
        b_del.bind(on_press=lambda *a: self.delete_preset())

    def save_preset(self):
        p = self.project
        if not p:
            return
        items = self._preset_items()
        default = "我的方案"
        try:
            if items and self.preset_spinner is not None and not self.preset_spinner.text.startswith("（"):
                default = self.preset_spinner.text
        except Exception:
            pass
        self.input_dialog("保存布局方案", "输入方案名称（同方向同名将询问覆盖）",
                          default=default, on_ok=lambda name: self._save_preset_named(name))

    def _save_preset_named(self, name):
        p = self.project
        if not p or not name:
            return
        ori = p.resolved_orientation()
        presets = pj.load_layout_presets()
        idx = next((i for i, x in enumerate(presets) if x.get("orientation") == ori and x.get("name") == name), None)
        def write():
            rec = {"name": name, "orientation": ori,
                   "layout": dict(self.layout_canvas.layout or p.layout_for(ori)), "saved_at": time.time()}
            if idx is not None:
                presets[idx] = rec
            else:
                presets.append(rec)
            pj.save_layout_presets(presets)
            self.refresh_presets()
            self.toast(f"已保存方案「{name}」")
        if idx is not None:
            self.confirm_dialog("覆盖方案", f"同名方案「{name}」已存在，是否覆盖？", write)
        else:
            write()

    def load_preset(self):
        p = self.project
        if not p:
            return
        name = self.preset_spinner.text if self.preset_spinner is not None else ""
        ori = p.resolved_orientation()
        rec = next((x for x in pj.load_layout_presets() if x.get("orientation") == ori and x.get("name") == name), None)
        if not rec:
            self.toast("请先保存并选择一个方案")
            return
        lay = C.normalize_layout(rec.get("layout") or {}, ori)
        p.data["layout"][ori] = lay
        p.save()
        self.refresh_layout()
        self.toast(f"已加载方案「{name}」")

    def delete_preset(self):
        p = self.project
        name = self.preset_spinner.text if self.preset_spinner is not None else ""
        if not p or not self._preset_items() or name.startswith("（"):
            self.toast("没有可删除的方案")
            return
        ori = p.resolved_orientation()
        def do_delete():
            presets = [x for x in pj.load_layout_presets() if not (x.get("orientation") == ori and x.get("name") == name)]
            pj.save_layout_presets(presets)
            self.refresh_presets()
            self.toast(f"已删除方案「{name}」")
        self.confirm_dialog("删除方案", f"删除已保存方案「{name}」？", do_delete)

    # ------------------------------------------------------------------ cover screen
    def _cover_defaults_ctx(self):
        p = self.project
        if not p or not p.has_fit:
            return None
        try:
            sec, t0, t1, caps = p.load_fit()
        except Exception:
            return None
        return {"title": p.cover_cfg().get("title") or p.title, "sec_table": sec, "caps": caps}

    def _current_cover_comp_layout(self, aspect):
        p = self.project
        cfg = p.cover_cfg()
        cls = cfg.setdefault("comp_layouts", {})
        raw = cls.get(aspect)
        complete = isinstance(raw, dict) and all(isinstance(raw.get(k), dict) and "x" in raw.get(k, {}) for k in cv.COVER_COMP_KEYS)
        if complete:
            return raw
        lay = cv.normalize_comp_layout(raw, aspect, ctx=self._cover_defaults_ctx())
        cls[aspect] = lay
        return lay

    def _cover_summary_ctx(self):
        p = self.project
        key = (p.path_of(p.data["fit"]), p.weather_city(), len(p.weather_samples()))
        if getattr(self, "_cov_sum_key", None) != key or not getattr(self, "_cov_sum_ctx", None):
            sec, t0, t1, caps = p.load_fit()
            ws = p.weather_samples()
            mid = (float(t0) + float(t1)) / 2.0
            self._cov_sum_ctx = {"summary": sm.compute_summary(sec, caps), "caps": caps,
                                 "weather": wx.nearest_sample(ws, mid, max_gap=36 * 3600) if ws else None,
                                 "city": p.weather_city()}
            self._cov_sum_key = key
        return self._cov_sum_ctx

    def _cover_hud_sprite(self, name, scale, ctx, aspect, lay):
        s = max(0.05, float(scale))
        smy, caps = ctx["summary"], ctx["caps"]
        S = cv.stat_item_sprite
        if name == "minimap":
            return self._cover_minimap_sprite(aspect, lay)
        if name == "totaldist":
            return C.totaldist_sprite(smy["total_km"], smy["total_km"], scale=s, unit="公里")
        if name == "weather":
            w = ctx.get("weather")
            if w:
                desc, _ = wx.describe_code(w.get("code"))
                tv = w.get("temp")
                val = f"{desc} {int(round(tv))}°" if tv is not None else desc
                if ctx.get("city"):
                    val += f" · {ctx['city']}"
            else:
                val = "未获取"
            return S(aspect, "天气 ", val, out_scale=s)
        if name == "power":
            if caps.get("has_power") and smy["avg_power"] is not None:
                return S(aspect, "平均功率 ", f"{smy['avg_power']}W", out_scale=s)
            return S(aspect, "平均步频 ", str(smy["avg_cad"]) if smy["avg_cad"] is not None else "--", out_scale=s)
        table = {
            "distance": ("总距离 ", f"{smy['total_km']:.2f}km"),
            "pace": ("平均配速 ", smy["avg_pace"]),
            "hr": ("平均心率 ", str(smy["avg_hr"]) if smy["avg_hr"] is not None else "--"),
            "cadence": ("平均步频 ", str(smy["avg_cad"]) if smy["avg_cad"] is not None else "--"),
            "fastest_pace": ("最快配速 ", smy["fastest_pace"] if smy["fastest_pace_sec"] else "--'--\""),
            "max_hr": ("最高心率 ", str(smy["max_hr"]) if smy["max_hr"] is not None else "--"),
            "elevation": ("最高海拔 ", f"{smy['max_alt']:.0f}m"),
            "slope": ("平均坡度 ", f"{smy['avg_slope']}%"),
            "temp": ("平均气温 ", f"{smy['avg_temp']}°C" if smy["avg_temp"] is not None else "--°C"),
            "duration": ("运动时长 ", smy["duration"]),
        }
        if name in table:
            return S(aspect, table[name][0], table[name][1], out_scale=s)
        raise KeyError(name)

    def _cover_minimap_sprite(self, aspect, lay):
        p = self.project
        W0, H0 = cv.ASPECTS.get(aspect, cv.ASPECTS["9:16"])
        ori = "portrait" if H0 >= W0 else "landscape"
        fit = p.path_of(p.data["fit"])
        key = (fit, ori)
        if getattr(self, "_cov_map_key", None) != key or not getattr(self, "_cov_map_scene", None):
            mini = {"minimap": {"x": 0.0, "y": 0.0, "scale": 1.0, "visible": True}}
            self._cov_map_scene = overlay.Scene(fit, ori, mini, p.weather_samples(),
                                                float(p.options().get("tz_offset", 8.0)), city=p.weather_city())
            self._cov_map_key = key
        sc = self._cov_map_scene
        sc.layout["minimap"]["scale"] = float(lay["minimap"].get("scale", 1.0))
        st = sc.values_at(float(sc.sec_table[-1]["ts_sec"]))
        return sc.render_comp("minimap", st)

    def _cover_sprite_map(self, lay, aspect, title):
        p = self.project
        ctx = self._cover_summary_ctx()
        fit = p.load_fit()
        out = {}
        for k in cv.COVER_HUD_KEYS:
            out[k] = self._cover_hud_sprite(k, float(lay[k].get("scale", 1.0)), ctx, aspect, lay)
        for k in cv.COVER_ORIG_KEYS + cv.COVER_STAT_KEYS:
            out[k] = cv.render_cover_element(k, aspect, title, fit[0], fit[3],
                                             out_scale=float(lay[k].get("scale", 1.0)))
        return out

    def refresh_cover(self):
        p = self.project
        if not p:
            return
        clips = p.clip_infos()
        sp = self.root.ids.cover_clip_spinner
        sp.values = [c["name"] for c in clips] or ["（无片段）"]
        sp.text = clips[0]["name"] if clips else "（无片段）"
        ids = self.root.ids
        cfg = p.cover_cfg()
        aspect = cfg.get("aspect") or "9:16"
        if ids.cover_aspect_spinner.text != aspect:
            ids.cover_aspect_spinner.text = aspect
        want_title = cfg.get("title") or p.title
        if ids.cover_title_input.text != want_title:
            ids.cover_title_input.text = want_title
        self.on_cover_clip()
        self._refresh_cover_comp_sheet()

    def open_cover_comp_sheet(self):
        if not self.project:
            return
        if not self.project.has_fit:
            self.toast("请先导入 FIT 数据，再调整封面组件")
            return
        box = BoxLayout(orientation="vertical", spacing=dp(10))
        self.cover_comp_box = box
        sheet = self.bottom_sheet("封面组件", box, height=Window.height * 0.72)
        def _closed(*a):
            self.cover_comp_box = None
        sheet.bind(on_dismiss=_closed)
        self._refresh_cover_comp_sheet()

    def _refresh_cover_comp_sheet(self):
        box = getattr(self, "cover_comp_box", None)
        if box is None:
            return
        box.clear_widgets()
        p = self.project
        if not p or not p.has_fit:
            return
        aspect = self.root.ids.cover_aspect_spinner.text
        lay = self._current_cover_comp_layout(aspect)
        groups = [("封面原元素", cv.COVER_ORIG_KEYS),
                  ("原数据栏（逐项开关）", cv.COVER_STAT_KEYS),
                  ("汇总指标（全程口径）", cv.COVER_HUD_KEYS)]
        for title, keys in groups:
            box.add_widget(Factory.Muted(text=title))
            grid = GridLayout(cols=2, size_hint_y=None, spacing=dp(8))
            grid.bind(minimum_height=grid.setter("height"))
            for k in keys:
                chip = Factory.GridChip(text=cv.COVER_COMP_LABELS[k])
                chip.state = "down" if lay[k].get("visible", False) else "normal"
                chip.bind(state=lambda inst, st, key=k: self._toggle_cover_comp(key, st == "down"))
                grid.add_widget(chip)
            box.add_widget(grid)

    def _toggle_cover_comp(self, key, active):
        if not self.project:
            return
        aspect = self.root.ids.cover_aspect_spinner.text
        lay = self._current_cover_comp_layout(aspect)
        lay[key]["visible"] = bool(active)
        self.project.save()
        self._refresh_cover_sprites([key])
        self.cover_canvas.layout = lay
        self.cover_canvas.redraw()

    def _current_cover_clip(self):
        p = self.project
        if not p:
            return None
        name = self.root.ids.cover_clip_spinner.text
        for c in p.clip_infos():
            if c["name"] == name:
                return c
        return p.clip_infos()[0] if p.clip_infos() else None

    def on_cover_clip(self):
        clip = self._current_cover_clip()
        if clip:
            self.root.ids.cover_time_slider.max = max(1.0, float(clip["duration"]) * 100.0)
        self.refresh_cover_frame()

    def step_cover_frame(self, direction):
        clip = self._current_cover_clip()
        if not clip:
            return
        dv = int(round(1000.0 / float(clip.get("fps") or 30.0)))
        s = self.root.ids.cover_time_slider
        s.value = max(0, min(s.max, s.value + direction * dv))

    def on_cover_frame(self, *args):
        self.refresh_cover_frame()

    def _cover_frame_data(self):
        p = self.project
        clip = self._current_cover_clip()
        if not p or not clip or not p.has_fit:
            return None
        cfg = p.cover_cfg()
        aspect = self.root.ids.cover_aspect_spinner.text
        W0, H0 = cv.ASPECTS.get(aspect, cv.ASPECTS["9:16"])
        rs = min(620.0 / W0, 840.0 / H0, 0.45)
        t = self.root.ids.cover_time_slider.value / 100.0
        title = self.root.ids.cover_title_input.text.strip() or p.title
        cfg.update({"clip": clip["name"], "time": round(t, 3), "aspect": aspect, "title": title,
                    "zoom": round(self.root.ids.cover_zoom_slider.value / 100.0, 2),
                    "offx": round(self.root.ids.cover_offx_slider.value / 100.0, 2),
                    "offy": round(self.root.ids.cover_offy_slider.value / 100.0, 2)})
        p.save()
        key = (clip["name"], round(t, 2))
        if self.cover_base_cache[0] == key:
            frame = self.cover_base_cache[1]
        else:
            frame = vid.extract_frame_png(clip["path"], t)
            self.cover_base_cache = (key, frame)
        base = cv.render_cover_base(frame, aspect, cfg["zoom"], cfg["offx"], cfg["offy"], render_scale=rs)
        lay = self._current_cover_comp_layout(aspect)
        sprites = self._cover_sprite_map(lay, aspect, title)
        return W0, H0, base, sprites, lay

    def refresh_cover_frame(self, *args):
        p = self.project
        if p is None:
            return
        guard = (p.root, self.root.ids.cover_aspect_spinner.text)

        def job():
            data = self._cover_frame_data()
            return (guard, data) if data else None

        def done(res, err):
            if not res:
                return
            g0, data = res
            p2 = self.project
            if p2 is None or (p2.root, self.root.ids.cover_aspect_spinner.text) != g0:
                return
            self.cover_canvas.set_scene(*data)

        self.run_bg(job, done)

    def _refresh_cover_sprites(self, names):
        p = self.project
        if not p or not p.has_fit:
            return
        aspect = self.root.ids.cover_aspect_spinner.text
        lay = self._current_cover_comp_layout(aspect)
        title = self.root.ids.cover_title_input.text.strip() or p.title
        ctx = self._cover_summary_ctx()
        fit = p.load_fit()
        for n in names:
            try:
                if n in cv.COVER_HUD_KEYS:
                    im = self._cover_hud_sprite(n, float(lay[n].get("scale", 1.0)), ctx, aspect, lay)
                else:
                    im = cv.render_cover_element(n, aspect, title, fit[0], fit[3], out_scale=float(lay[n].get("scale", 1.0)))
                self.cover_canvas.set_sprite(n, im)
            except Exception:
                pass

    def save_cover(self):
        p = self.project
        if not p or not p.has_fit:
            self.toast("请先导入 FIT 与视频")
            return
        self.set_status("cover_status", "正在生成封面…")
        def job():
            data = self._cover_frame_data()
            if not data:
                return None
            cfg = p.cover_cfg()
            aspect = cfg["aspect"]
            lay = data[4]
            key = (cfg["clip"], round(cfg["time"], 2))
            frame = self.cover_base_cache[1] if self.cover_base_cache[0] == key else vid.extract_frame_png(self._current_cover_clip()["path"], cfg["time"])
            sprites = self._cover_sprite_map(lay, aspect, cfg["title"])
            overlays = [(sprites[k], lay[k]["x"], lay[k]["y"]) for k in cv.COVER_COMP_KEYS if lay[k].get("visible")]
            fname = f"封面_{pj._safe_name(cfg['title'])}_{aspect.replace(':', 'x')}.jpg"
            out = os.path.join(p.root, fname)
            cv.compose_cover(frame, aspect, cfg["zoom"], cfg["offx"], cfg["offy"],
                             render_scale=1.0, overlays=overlays, out_path=out)
            saved, gerr = self._export_to_gallery(out, False)
            return out, saved, gerr
        def done(res, err):
            if res:
                path, saved, gerr = res
                if saved:
                    self.set_status("cover_status", f"已保存到相册：{saved}")
                    self.toast(f"封面已保存到相册：\n{saved}", "完成")
                else:
                    tail = f"（写入相册失败：{gerr}）" if gerr else ""
                    self.set_status("cover_status", f"已保存：{path} {tail}".strip())
                    self.toast(f"封面已保存：\n{path}\n{tail}", "完成")
        self.run_bg(job, done)


if __name__ == "__main__":
    SportsVlogMobileApp().run()
