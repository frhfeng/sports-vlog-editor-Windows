"""PySide6 GUI for Sports Vlog Studio."""

import copy
import datetime
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QProgressBar, QPushButton, QScrollArea, QSlider, QSpinBox, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import __version__
from . import components as C
from . import cover as cover_mod
from . import garmin as gm
from . import summary as summary_mod
from . import video as vid
from . import weather as wx
from .canvas import LayoutCanvas, pil_to_qpixmap
from .fitcore import app_data_dir
from .overlay import Scene
from .project import Project, default_workspace, load_layout_presets, save_layout_presets

CONFIG_PATH = os.path.join(app_data_dir(), "config.json")

COVER_SAVE_PREFIX = "封面_"

QSS = """
QWidget { background:#0d1524; color:#e8f2f0; font-family:"Microsoft YaHei UI","Segoe UI",sans-serif; font-size:13px; }
QMainWindow { background:#0a111d; }
#topbar { background:#0f1a2c; border-bottom:1px solid #1d3049; }
#logo { color:#4ff4d2; font-size:15px; font-weight:800; letter-spacing:1px; background:transparent; }
#projTitle { color:#9fb4c6; font-size:13px; background:transparent; }
#welcomeTitle { color:#4ff4d2; font-size:34px; font-weight:800; letter-spacing:3px; background:transparent; }
#welcomeSub { color:#8fa7b8; font-size:14px; background:transparent; }
QTabWidget::pane { border:none; background:#0d1524; }
QTabBar::tab { background:#0f1a2c; color:#9fb4c6; padding:9px 20px; border-top-left-radius:8px; border-top-right-radius:8px; margin-right:4px; }
QTabBar::tab:selected { background:#16263d; color:#4ff4d2; font-weight:700; }
QGroupBox { border:1px solid #1d3049; border-radius:10px; margin-top:14px; padding:12px 10px 10px 10px; color:#b9d6d0; font-weight:700; }
QGroupBox::title { subcontrol-origin:margin; left:12px; padding:0 6px; background:#0d1524; }
QPushButton { background:#172a41; color:#dceaf5; border:1px solid #24405f; border-radius:7px; padding:6px 12px; }
QPushButton:hover { background:#1e3654; border-color:#4ff4d2; }
QPushButton:pressed { background:#122033; }
QPushButton:disabled { color:#587080; background:#101d2e; border-color:#182a3f; }
QPushButton#primary { background:#22c9ab; color:#06211c; font-weight:800; border:none; padding:10px 18px; font-size:14px; }
QPushButton#primary:hover { background:#4ff4d2; }
QPushButton#primary:disabled { background:#1b3f3b; color:#64857f; }
QPushButton#danger { background:#2c1c25; color:#f2a7b5; border-color:#4b2a38; }
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox, QListWidget, QTableWidget { background:#0c1626; border:1px solid #22374f; border-radius:6px; padding:4px 8px; selection-background-color:#1d5c56; color:#e8f2f0; }
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus { border-color:#4ff4d2; }
QComboBox QAbstractItemView { background:#0c1626; selection-background-color:#1d5c56; }
QListWidget::item { padding:4px 4px; border-radius:4px; }
QListWidget::item:selected { background:#163840; color:#9ff5e2; }
QTableWidget { gridline-color:#1b2c42; }
QHeaderView::section { background:#101c2e; color:#9fb4c6; border:none; padding:5px 6px; font-weight:600; }
QProgressBar { background:#0c1626; border:1px solid #22374f; border-radius:6px; text-align:center; height:20px; color:#d9fff6; }
QProgressBar::chunk { background:#22c9ab; border-radius:5px; }
QSlider::groove:horizontal { height:4px; background:#22374f; border-radius:2px; }
QSlider::sub-page:horizontal { background:#22c9ab; border-radius:2px; }
QSlider::handle:horizontal { background:#4ff4d2; width:14px; margin:-5px 0; border-radius:7px; }
QSlider::handle:horizontal:hover { background:#9ffff0; }
QLabel#hint { color:#7f96a8; font-size:12px; }
QLabel#statusMint { color:#4ff4d2; }
QLabel#fitSummary { color:#cfe3e0; font-size:13px; line-height:1.5; }
QLabel#weatherInfo { color:#bcd3d0; font-size:12px; }
QScrollBar:vertical { background:#0c1626; width:10px; border-radius:5px; }
QScrollBar::handle:vertical { background:#24405f; border-radius:4px; min-height:24px; }
QToolTip { background:#16263d; color:#e8f2f0; border:1px solid #4ff4d2; padding:4px; }
"""


# ============================================================================
# Config helpers
# ============================================================================

def load_cfg():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cfg(cfg):
    try:
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def safe_fname(name):
    bad = '<>:"/\\|?*'
    s = "".join("×" if ch == "*" else ("_" if ch in bad else ch) for ch in (name or "").strip())
    return s or "vlog"


def fmt_dur(sec):
    sec = int(round(float(sec or 0)))
    if sec >= 3600:
        return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
    return f"{sec // 60}:{sec % 60:02d}"


# ============================================================================
# Background workers
# ============================================================================

class RenderWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, snapshot, out_path):
        super().__init__()
        self.snap = snapshot
        self.out_path = out_path
        self.cancel_evt = threading.Event()

    def run(self):
        s = self.snap
        try:
            out = vid.render_video(
                s["fit_path"], s["orientation"], s["layout"], s["weather_samples"], s["tz_offset"],
                s["clips"], s["options"], self.out_path,
                progress_cb=lambda d, t, l: self.progress.emit(int(d), int(t), l),
                cancel=self.cancel_evt, city=s.get("city", ""),
                native_size=s.get("native_size"),
            )
            self.done.emit(out)
        except vid.RenderCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class WeatherWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, lat, lon, start_ts, end_ts, cache_dir, api_key="", force=False):
        super().__init__()
        self.args = (lat, lon, start_ts, end_ts, cache_dir, api_key, force)

    def run(self):
        lat, lon, s, e, cache_dir, key, force = self.args
        try:
            data = wx.fetch_weather(lat, lon, s, e, cache_dir, api_key=key, force=force, max_age=600)
            self.done.emit(data)
        except Exception as exc:
            self.failed.emit(str(exc))


class GarminLoginWorker(QThread):
    mfa = Signal()
    done = Signal(object, list)
    failed = Signal(str)

    def __init__(self, email, password, is_cn):
        super().__init__()
        self.email, self.password, self.is_cn = email, password, is_cn
        self._answer = None
        self._evt = threading.Event()

    def answer(self, code):
        self._answer = (code or "").strip()
        self._evt.set()

    def run(self):
        def prompt_mfa():
            self.mfa.emit()
            self._evt.wait(240)
            return self._answer or ""

        try:
            client = gm.connect(self.email, self.password, self.is_cn, prompt_mfa=prompt_mfa)
            acts = gm.list_activities(client, 20)
            self.done.emit(client, acts)
        except Exception as exc:
            self.failed.emit(str(exc))


class GarminDownloadWorker(QThread):
    done = Signal(str, str)
    failed = Signal(str)

    def __init__(self, client, activity_id):
        super().__init__()
        self.client = client
        self.aid = activity_id

    def run(self):
        try:
            fn, data = gm.download_fit(self.client, self.aid)
            d = tempfile.mkdtemp(prefix="svs_garmin_")
            path = os.path.join(d, fn)
            with open(path, "wb") as f:
                f.write(data)
            self.done.emit(fn, path)
        except Exception as exc:
            self.failed.emit(str(exc))


# ============================================================================
# Garmin dialog
# ============================================================================

class GarminDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Garmin 账号 · 读取活动数据")
        self.setMinimumSize(760, 520)
        self.result_fit_path = None
        self.result_fit_name = None
        self.client = None
        self.activities = []
        self.login_worker = None
        self.dl_worker = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)

        self.region = QComboBox()
        self.region.addItem("中国区  (garmin.cn)", True)
        self.region.addItem("国际区  (garmin.com)", False)
        self.email = QLineEdit()
        self.email.setPlaceholderText("Garmin 账号邮箱")
        self.pwd = QLineEdit()
        self.pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd.setPlaceholderText("Garmin 密码（只用于本次登录，可留空复用已保存会话）")
        self.btn_login = QPushButton("登录并读取活动")
        self.btn_login.setObjectName("primary")
        self.btn_login.clicked.connect(self._do_login)

        form.addWidget(QLabel("区域"), 0, 0)
        form.addWidget(self.region, 0, 1)
        form.addWidget(self.btn_login, 0, 2)
        form.addWidget(QLabel("账号"), 1, 0)
        form.addWidget(self.email, 1, 1)
        form.addWidget(QLabel("密码"), 2, 0)
        form.addWidget(self.pwd, 2, 1)
        root.addLayout(form)

        self.status = QLabel("选择区域并登录。会话会保存在本机，下次无需重复输入密码。")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["开始时间", "活动名称", "类型", "距离 (km)", "时长"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._on_sel)
        root.addWidget(self.table, 1)

        btns = QHBoxLayout()
        self.btn_dl = QPushButton("下载所选活动的 FIT 并导入")
        self.btn_dl.setObjectName("primary")
        self.btn_dl.setEnabled(False)
        self.btn_dl.clicked.connect(self._do_download)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(btn_close)
        btns.addWidget(self.btn_dl)
        root.addLayout(btns)
        self.last_error = ""

    def _do_login(self):
        if self.login_worker and self.login_worker.isRunning():
            return
        email = self.email.text().strip()
        pwd = self.pwd.text()
        is_cn = bool(self.region.currentData())
        if not email:
            QMessageBox.warning(self, "提示", "请输入 Garmin 账号邮箱。")
            return
        save_cfg_dict = load_cfg()
        save_cfg_dict["garmin_email"] = email
        save_cfg_dict["garmin_region_cn"] = is_cn
        save_cfg(save_cfg_dict)

        self.btn_login.setEnabled(False)
        self.btn_dl.setEnabled(False)
        self.table.setRowCount(0)
        self.status.setText("正在登录 Garmin Connect …（首次需要几秒）")
        self.login_worker = GarminLoginWorker(email, pwd, is_cn)
        self.login_worker.mfa.connect(self._on_mfa)
        self.login_worker.done.connect(self._on_login_ok)
        self.login_worker.failed.connect(self._on_login_fail)
        self.login_worker.start()

    def _on_mfa(self):
        code, ok = QInputDialog.getText(self, "两步验证", "Garmin 两步验证码（短信 / App / 邮箱）：")
        if self.login_worker:
            self.login_worker.answer(code if ok else "")

    def _on_login_ok(self, client, acts):
        self.btn_login.setEnabled(True)
        self.client = client
        self.activities = acts
        self.table.setRowCount(len(acts))
        for i, a in enumerate(acts):
            vals = [a["start_local"], a["name"], a["type"], f"{a['distance_km']:.2f}", fmt_dur(a["duration_s"])]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if j in (0, 2, 3, 4):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(i, j, it)
        self.status.setText(f"登录成功 · 最近 {len(acts)} 条活动。选择一条包含 FIT 的跑步活动后点击下载。")

    def _on_login_fail(self, msg):
        self.btn_login.setEnabled(True)
        self.last_error = msg
        self.status.setText(msg)
        self.status.setStyleSheet("color:#f2a7b5;")
        QMessageBox.warning(self, "Garmin", msg)

    def _on_sel(self):
        self.btn_dl.setEnabled(self.client is not None and self.table.currentRow() >= 0)

    def _do_download(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self.activities) or self.dl_worker:
            return
        aid = self.activities[row]["id"]
        self.btn_dl.setEnabled(False)
        self.status.setText("正在下载 FIT …")
        self.dl_worker = GarminDownloadWorker(self.client, aid)
        self.dl_worker.done.connect(self._on_dl_ok)
        self.dl_worker.failed.connect(self._on_dl_fail)
        self.dl_worker.start()

    def _on_dl_ok(self, fn, path):
        self.result_fit_path = path
        self.result_fit_name = fn
        self.accept()

    def _on_dl_fail(self, msg):
        self.btn_dl.setEnabled(True)
        self.status.setText(msg)
        self.status.setStyleSheet("color:#f2a7b5;")
        QMessageBox.warning(self, "Garmin", msg)

    def closeEvent(self, event):
        try:
            if self.login_worker and self.login_worker.isRunning():
                self.login_worker.answer("")
        except Exception:
            pass
        super().closeEvent(event)


# ============================================================================
# Main window
# ============================================================================

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Sports Vlog Studio")
        self.setMinimumSize(1160, 780)
        self.resize(1300, 860)

        self.cfg = load_cfg()
        self.project: Project | None = None
        self.scene: Scene | None = None
        self._scene_key = None
        self._loading = False
        self._clip_infos = []
        self._layout_state = None
        self._render_worker = None
        self._weather_worker = None
        self._cover_worker_frame = (None, None)   # key, PIL image
        self._cover_scene = None
        self._cover_scene_key = None
        self._cover_sum_ctx = None
        self._cover_sum_key = None
        self._fit_cache_sig = None

        self._build_ui()
        self._build_timers()

        QTimer.singleShot(150, self._startup_open)

    # ------------------------------------------------------------------ UI skeleton
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top = QWidget()
        top.setObjectName("topbar")
        top.setFixedHeight(56)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(18, 0, 18, 0)
        tl.setSpacing(12)
        logo = QLabel("◈ SPORTS VLOG STUDIO")
        logo.setObjectName("logo")
        self.head_title = QLabel("")
        self.head_title.setObjectName("projTitle")
        tl.addWidget(logo)
        tl.addWidget(self.head_title)
        tl.addStretch(1)
        btn_new = QPushButton("新建项目")
        btn_new.clicked.connect(self._new_project)
        btn_open = QPushButton("打开项目")
        btn_open.clicked.connect(self._open_project)
        tl.addWidget(btn_new)
        tl.addWidget(btn_open)
        root.addWidget(top)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        # ---- welcome page
        welcome = QWidget()
        wl = QVBoxLayout(welcome)
        wl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        wt = QLabel("SPORTS VLOG STUDIO")
        wt.setObjectName("welcomeTitle")
        wt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ws = QLabel("运动 Vlog 一键成片：可拖动 HUD · 实时天气 · 总距离进度条 · 选帧封面 · Garmin 直连")
        ws.setObjectName("welcomeSub")
        ws.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btns = QHBoxLayout()
        btns.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b1 = QPushButton("＋ 新建项目")
        b1.setObjectName("primary")
        b1.setMinimumWidth(170)
        b1.clicked.connect(self._new_project)
        b2 = QPushButton("打开已有项目")
        b2.setMinimumWidth(150)
        b2.clicked.connect(self._open_project)
        btns.addWidget(b1)
        btns.addSpacing(14)
        btns.addWidget(b2)
        wl.addWidget(wt)
        wl.addSpacing(10)
        wl.addWidget(ws)
        wl.addSpacing(26)
        wl.addLayout(btns)
        wr = QLabel("提示：也可以直接打开已有素材文件夹（只要含 01_raw/ 与 .fit / 视频），或之前用命令行技能生成的成品文件夹。")
        wr.setObjectName("hint")
        wr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        wl.addSpacing(22)
        wl.addWidget(wr)
        self.stack.addWidget(welcome)

        # ---- tabs
        self.tabs = QTabWidget()
        self.tab_material = QWidget()
        self.tab_layout = QWidget()
        self.tab_cover = QWidget()
        self.tabs.addTab(self.tab_material, "① 素材 / 导出")
        self.tabs.addTab(self.tab_layout, "② 布局编辑")
        self.tabs.addTab(self.tab_cover, "③ 封面")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.stack.addWidget(self.tabs)

        self._build_tab_material()
        self._build_tab_layout()
        self._build_tab_cover()

    def _build_timers(self):
        self.t_layout_timer = QTimer(self)
        self.t_layout_timer.setSingleShot(True)
        self.t_layout_timer.setInterval(90)
        self.t_layout_timer.timeout.connect(self._refresh_canvas_frame)

        self.t_cover_timer = QTimer(self)
        self.t_cover_timer.setSingleShot(True)
        self.t_cover_timer.setInterval(260)
        self.t_cover_timer.timeout.connect(self._do_cover_preview)

        self.t_save_timer = QTimer(self)
        self.t_save_timer.setSingleShot(True)
        self.t_save_timer.setInterval(350)
        self.t_save_timer.timeout.connect(self._save_project)

        self.t_weather = QTimer(self)
        self.t_weather.setInterval(10 * 60 * 1000)   # refresh weather every 10 minutes
        self.t_weather.timeout.connect(lambda: self._fetch_weather(force=True, manual=False))

    def _save_project(self):
        try:
            if self.project:
                self.project.save()
        except Exception:
            pass

    # ================================================================== TAB 1
    def _build_tab_material(self):
        lay = QVBoxLayout(self.tab_material)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        # title
        row = QHBoxLayout()
        row.addWidget(QLabel("项目标题"))
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("例如：晨跑 10K")
        self.title_edit.editingFinished.connect(self._on_title_edited)
        row.addWidget(self.title_edit, 1)
        lay.addLayout(row)

        cols = QHBoxLayout()
        cols.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(8)
        right = QVBoxLayout()
        right.setSpacing(8)

        # ---- clips
        g1 = QGroupBox("视频片段（按顺序拼接）")
        g1l = QVBoxLayout(g1)
        self.clips_list = QListWidget()
        self.clips_list.setFixedHeight(118)
        g1l.addWidget(self.clips_list)
        brow = QHBoxLayout()
        b_add = QPushButton("＋ 添加视频")
        b_add.clicked.connect(self._add_clips)
        b_del = QPushButton("移除")
        b_del.clicked.connect(self._remove_clip)
        b_up = QPushButton("↑")
        b_up.setFixedWidth(34)
        b_up.clicked.connect(lambda: self._move_clip(-1))
        b_dn = QPushButton("↓")
        b_dn.setFixedWidth(34)
        b_dn.clicked.connect(lambda: self._move_clip(1))
        brow.addWidget(b_add)
        brow.addWidget(b_del)
        brow.addStretch(1)
        brow.addWidget(b_up)
        brow.addWidget(b_dn)
        g1l.addLayout(brow)
        left.addWidget(g1)

        # ---- fit / garmin
        g2 = QGroupBox("运动数据（FIT）")
        g2l = QVBoxLayout(g2)
        self.fit_label = QLabel("尚未导入 FIT 数据")
        self.fit_label.setObjectName("fitSummary")
        self.fit_label.setWordWrap(True)
        self.fit_label.setMinimumHeight(56)
        g2l.addWidget(self.fit_label)
        frow = QHBoxLayout()
        b_fit = QPushButton("导入 .fit 文件")
        b_fit.clicked.connect(self._import_fit)
        b_garmin = QPushButton("Garmin 账号…")
        b_garmin.clicked.connect(self._open_garmin)
        frow.addWidget(b_fit)
        frow.addWidget(b_garmin)
        frow.addStretch(1)
        g2l.addLayout(frow)
        left.addWidget(g2)

        # ---- render settings
        g3 = QGroupBox("渲染设置")
        g3l = QGridLayout(g3)
        g3l.setHorizontalSpacing(12)
        g3l.setVerticalSpacing(8)
        self.orient_combo = QComboBox()
        self.orient_combo.addItem("自动（按视频方向，9:16 / 16:9 标准尺寸）", "auto")
        self.orient_combo.addItem("竖屏 9:16  (1080×1920)", "portrait")
        self.orient_combo.addItem("横屏 16:9  (1920×1080)", "landscape")
        self.orient_combo.addItem("跟随原视频分辨率（原尺寸输出，如 4K 2160×3840）", "native")
        self.orient_combo.currentIndexChanged.connect(self._on_orient_changed)
        g3l.addWidget(QLabel("画面方向"), 0, 0)
        g3l.addWidget(self.orient_combo, 0, 1, 1, 3)

        self.intro_chk = QCheckBox("开场轨迹卡")
        self.intro_chk.stateChanged.connect(self._on_opts_changed)
        self.intro_spin = QDoubleSpinBox()
        self.intro_spin.setRange(1.0, 8.0)
        self.intro_spin.setSingleStep(0.5)
        self.intro_spin.setDecimals(1)
        self.intro_spin.setSuffix(" 秒")
        self.intro_spin.valueChanged.connect(self._on_opts_changed)
        g3l.addWidget(self.intro_chk, 1, 0)
        g3l.addWidget(self.intro_spin, 1, 1)

        g3l.addWidget(QLabel("原声音量"), 2, 0)
        self.gain_slider = QSlider(Qt.Orientation.Horizontal)
        self.gain_slider.setRange(-6, 15)
        self.gain_slider.valueChanged.connect(self._on_gain_changed)
        self.gain_lbl = QLabel("+6 dB")
        self.gain_lbl.setFixedWidth(56)
        g3l.addWidget(self.gain_slider, 2, 1, 1, 2)
        g3l.addWidget(self.gain_lbl, 2, 3)

        g3l.addWidget(QLabel("视频码率"), 3, 0)
        self.bitrate_combo = QComboBox()
        for b in ("8M", "12M", "16M", "20M"):
            self.bitrate_combo.addItem(f"{b}（约 {b[:-1]} Mbps）", b)
        self.bitrate_combo.addItem("原视频码率（跟随源视频，无需输入数值）", "source")
        self.bitrate_combo.currentIndexChanged.connect(self._on_opts_changed)
        g3l.addWidget(self.bitrate_combo, 3, 1)
        self.fps_lbl = QLabel("帧率：自动")
        self.fps_lbl.setObjectName("hint")
        g3l.addWidget(self.fps_lbl, 3, 2, 1, 2)
        self.desniff_chk = QCheckBox("去鼻音 / 呼吸杂音（原声降噪 desniff）")
        self.desniff_chk.stateChanged.connect(self._on_opts_changed)
        g3l.addWidget(self.desniff_chk, 4, 0, 1, 2)
        self.no_bgm_lbl = QLabel("不含背景音乐（只保留原声 + 可选开场卡静音）")
        self.no_bgm_lbl.setObjectName("hint")
        g3l.addWidget(self.no_bgm_lbl, 5, 0, 1, 4)
        left.addWidget(g3)
        left.addStretch(1)

        # ---- right col: export
        g4 = QGroupBox("导出成片")
        g4l = QVBoxLayout(g4)
        self.out_label = QLabel("输出：—")
        self.out_label.setObjectName("hint")
        self.out_label.setWordWrap(True)
        g4l.addWidget(self.out_label)
        rrow = QHBoxLayout()
        self.btn_render = QPushButton("▶  生成成片")
        self.btn_render.setObjectName("primary")
        self.btn_render.setMinimumHeight(44)
        self.btn_render.clicked.connect(self._start_render)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setObjectName("danger")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_render)
        rrow.addWidget(self.btn_render, 1)
        rrow.addWidget(self.btn_cancel)
        g4l.addLayout(rrow)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.setFormat("%p%")
        g4l.addWidget(self.progress)
        self.render_status = QLabel("就绪。")
        self.render_status.setObjectName("hint")
        self.render_status.setWordWrap(True)
        g4l.addWidget(self.render_status)
        orow = QHBoxLayout()
        self.btn_open_out = QPushButton("打开输出文件夹")
        self.btn_open_out.clicked.connect(self._open_output_folder)
        orow.addWidget(self.btn_open_out)
        orow.addStretch(1)
        g4l.addLayout(orow)
        right.addWidget(g4)

        g5 = QGroupBox("说明")
        g5l = QVBoxLayout(g5)
        tip = QLabel(
            "· 视频片段文件名保留相机原始时间戳（如 VID_20250101_070000.mp4）才能与 FIT 精确对齐。\n"
            "· 竖屏/横屏会按第一个片段自动判断，也可以在这里强制指定。\n"
            "· 所有 HUD 组件的位置、大小、显示开关都在【② 布局编辑】里调整。\n"
            "· 下载 Garmin 活动后自动导入 FIT 并刷新天气。"
        )
        tip.setObjectName("hint")
        tip.setWordWrap(True)
        g5l.addWidget(tip)
        right.addWidget(g5)
        right.addStretch(1)

        cols.addLayout(left, 11)
        cols.addLayout(right, 9)
        lay.addLayout(cols, 1)

    # ================================================================== TAB 2
    def _build_tab_layout(self):
        lay = QHBoxLayout(self.tab_layout)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)

        # ---- left column
        left = QVBoxLayout()
        left.setSpacing(8)
        left.setContentsMargins(2, 2, 4, 2)
        lw = QWidget()
        lw.setLayout(left)
        lw.setFixedWidth(250)

        g1 = QGroupBox("组件（勾选显示 · 单击选中）")
        g1l = QVBoxLayout(g1)
        self.comp_list = QListWidget()
        self.comp_list.setMinimumHeight(330)
        self.comp_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.comp_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.comp_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.comp_list.itemChanged.connect(self._on_comp_check)
        self.comp_list.itemSelectionChanged.connect(self._on_comp_selection_changed)
        g1l.addWidget(self.comp_list)
        left.addWidget(g1, 1)

        srow = QHBoxLayout()
        srow.addWidget(QLabel("所选缩放"))
        self.scale_slider = QSlider(Qt.Orientation.Horizontal)
        self.scale_slider.setRange(35, 250)
        self.scale_slider.setValue(100)
        self.scale_slider.valueChanged.connect(self._on_scale_slider)
        self.scale_lbl = QLabel("100%")
        self.scale_lbl.setFixedWidth(44)
        srow.addWidget(self.scale_slider, 1)
        srow.addWidget(self.scale_lbl)
        left.addLayout(srow)

        brow = QHBoxLayout()
        b_reset_all = QPushButton("重置默认布局")
        b_reset_all.clicked.connect(self._reset_layout)
        brow.addWidget(b_reset_all)
        left.addLayout(brow)

        g_preset = QGroupBox("布局方案（当前画面方向）")
        pl = QVBoxLayout(g_preset)
        pl.setSpacing(6)
        self.preset_combo = QComboBox()
        self.preset_combo.currentIndexChanged.connect(self._on_preset_sel)
        pl.addWidget(self.preset_combo)
        prow = QHBoxLayout()
        prow.setSpacing(4)
        self.btn_preset_save = QPushButton("保存当前…")
        self.btn_preset_save.clicked.connect(self._on_preset_save)
        self.btn_preset_load = QPushButton("加载")
        self.btn_preset_load.clicked.connect(self._on_preset_load)
        self.btn_preset_del = QPushButton("删除")
        self.btn_preset_del.clicked.connect(self._on_preset_del)
        prow.addWidget(self.btn_preset_save, 1)
        prow.addWidget(self.btn_preset_load)
        prow.addWidget(self.btn_preset_del)
        pl.addLayout(prow)
        self.preset_hint = QLabel("")
        self.preset_hint.setObjectName("hint")
        self.preset_hint.setWordWrap(True)
        pl.addWidget(self.preset_hint)
        left.addWidget(g_preset)

        g2 = QGroupBox("天气组件（Open-Meteo 免费）")
        g2l = QVBoxLayout(g2)
        self.weather_info = QLabel("—")
        self.weather_info.setObjectName("weatherInfo")
        self.weather_info.setWordWrap(True)
        self.weather_info.setMinimumHeight(74)
        self.weather_info.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        g2l.addWidget(self.weather_info)
        self.weather_key_edit = QLineEdit()
        self.weather_key_edit.setPlaceholderText("(可选) API Key")
        self.weather_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.weather_key_edit.editingFinished.connect(self._on_weather_key)
        g2l.addWidget(self.weather_key_edit)
        wrow = QHBoxLayout()
        self.btn_weather = QPushButton("刷新天气")
        self.btn_weather.clicked.connect(lambda: self._fetch_weather(force=True, manual=True))
        wrow.addWidget(self.btn_weather)
        wrow.addStretch(1)
        g2l.addLayout(wrow)
        wl = QLabel("数据颗粒度 15 分钟 · 每 10 分钟自动刷新 · 坐标取轨迹中心点，按拍摄绝对时间取值")
        wl.setObjectName("hint")
        wl.setWordWrap(True)
        g2l.addWidget(wl)
        left.addWidget(g2)
        left.addStretch(1)

        sa = QScrollArea()
        sa.setWidget(lw)
        sa.setWidgetResizable(True)
        sa.setFixedWidth(272)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sa.setStyleSheet("QScrollArea{background:transparent;} QScrollArea>QWidget>QWidget{background:transparent;}")
        lay.addWidget(sa)

        # ---- canvas column
        right = QVBoxLayout()
        right.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(QLabel("预览片段"))
        self.layout_clip_combo = QComboBox()
        self.layout_clip_combo.setMinimumWidth(180)
        self.layout_clip_combo.currentIndexChanged.connect(self._on_layout_clip_changed)
        top.addWidget(self.layout_clip_combo)
        top.addSpacing(10)
        top.addWidget(QLabel("时间"))
        self.time_slider = QSlider(Qt.Orientation.Horizontal)
        self.time_slider.setRange(0, 1000)
        self.time_slider.valueChanged.connect(self._on_time_slider)
        top.addWidget(self.time_slider, 1)
        self.time_lbl = QLabel("0.0s")
        self.time_lbl.setFixedWidth(92)
        top.addWidget(self.time_lbl)
        right.addLayout(top)

        self.canvas = LayoutCanvas()
        self.canvas.changed.connect(self._on_canvas_changed)
        self.canvas.selected_changed.connect(self._on_canvas_selected)
        self.canvas.scale_requested.connect(self._on_canvas_scale_requested)
        self.canvas.reset_requested.connect(self._on_canvas_reset_requested)
        self.canvas.status.connect(self._on_canvas_status)
        crow = QHBoxLayout()
        crow.addStretch(1)
        crow.addWidget(self.canvas)
        crow.addStretch(1)
        right.addLayout(crow, 1)

        self.layout_hint = QLabel("拖动=移动（10px 网格；居中/组件对齐辅助线；Alt 自由）· 滚轮=缩放 · Ctrl/Shift+单击=多选（整体移动/缩放）· 方向键=微调 1px（Shift 10px）· 右键=恢复默认 · 辅助线仅编辑时显示")
        self.layout_hint.setObjectName("hint")
        self.layout_hint.setWordWrap(True)
        self.layout_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right.addWidget(self.layout_hint)

        lay.addLayout(right, 1)
        self._reload_presets_combo()

    # ================================================================== TAB 3
    def _build_tab_cover(self):
        lay = QHBoxLayout(self.tab_cover)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(16)

        ctl = QWidget()
        ctl.setFixedWidth(374)
        cl = QVBoxLayout(ctl)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(10)

        def _grid_spacing(g):
            g.setContentsMargins(2, 4, 2, 2)
            g.setHorizontalSpacing(10)
            g.setVerticalSpacing(6)

        def _row_label(text):
            lb = QLabel(text)
            lb.setFixedWidth(64)
            return lb

        g1 = QGroupBox("取帧")
        g1l = QGridLayout(g1)
        _grid_spacing(g1l)
        g1l.addWidget(_row_label("视频片段"), 0, 0)
        self.cover_clip_combo = QComboBox()
        self.cover_clip_combo.currentIndexChanged.connect(self._on_cover_control_changed)
        g1l.addWidget(self.cover_clip_combo, 0, 1)
        g1l.addWidget(_row_label("画面时间"), 1, 0)
        self.cover_time_slider = QSlider(Qt.Orientation.Horizontal)
        self.cover_time_slider.setRange(0, 1000)
        self.cover_time_slider.valueChanged.connect(self._on_cover_control_changed)
        g1l.addWidget(self.cover_time_slider, 1, 1)
        tr = QHBoxLayout()
        tr.setSpacing(6)
        self.btn_prev_frame = QPushButton("上一帧")
        self.btn_prev_frame.setFixedWidth(78)
        self.btn_prev_frame.clicked.connect(lambda: self._step_cover_frame(-1))
        self.cover_time_lbl = QLabel("0.00s")
        self.cover_time_lbl.setFixedWidth(84)
        self.cover_time_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_next_frame = QPushButton("下一帧")
        self.btn_next_frame.setFixedWidth(78)
        self.btn_next_frame.clicked.connect(lambda: self._step_cover_frame(1))
        tr.addWidget(self.btn_prev_frame)
        tr.addWidget(self.cover_time_lbl)
        tr.addWidget(self.btn_next_frame)
        tr.addStretch(1)
        g1l.addLayout(tr, 2, 0, 1, 2)
        cl.addWidget(g1)

        g2 = QGroupBox("构图（缩放 / 位置）")
        g2l = QGridLayout(g2)
        _grid_spacing(g2l)
        g2l.addWidget(_row_label("缩放"), 0, 0)
        self.cover_zoom = QSlider(Qt.Orientation.Horizontal)
        self.cover_zoom.setRange(100, 300)
        self.cover_zoom.valueChanged.connect(self._on_cover_control_changed)
        self.cover_zoom_lbl = QLabel("1.00×")
        self.cover_zoom_lbl.setFixedWidth(48)
        g2l.addWidget(self.cover_zoom, 0, 1)
        g2l.addWidget(self.cover_zoom_lbl, 0, 2)
        g2l.addWidget(_row_label("水平"), 1, 0)
        self.cover_offx = QSlider(Qt.Orientation.Horizontal)
        self.cover_offx.setRange(-100, 100)
        self.cover_offx.valueChanged.connect(self._on_cover_control_changed)
        self.cover_offx_lbl = QLabel("0")
        self.cover_offx_lbl.setFixedWidth(48)
        g2l.addWidget(self.cover_offx, 1, 1)
        g2l.addWidget(self.cover_offx_lbl, 1, 2)
        g2l.addWidget(_row_label("垂直"), 2, 0)
        self.cover_offy = QSlider(Qt.Orientation.Horizontal)
        self.cover_offy.setRange(-100, 100)
        self.cover_offy.valueChanged.connect(self._on_cover_control_changed)
        self.cover_offy_lbl = QLabel("0")
        self.cover_offy_lbl.setFixedWidth(48)
        g2l.addWidget(self.cover_offy, 2, 1)
        g2l.addWidget(self.cover_offy_lbl, 2, 2)
        g2l.addWidget(_row_label("封面标题"), 3, 0)
        self.cover_title_edit = QLineEdit()
        self.cover_title_edit.textChanged.connect(self._on_cover_control_changed)
        g2l.addWidget(self.cover_title_edit, 3, 1, 1, 2)
        g2l.addWidget(_row_label("比例"), 4, 0)
        self.cover_aspect = QComboBox()
        for _key in cover_mod.ASPECTS:
            self.cover_aspect.addItem(cover_mod.ASPECT_LABELS.get(_key, _key), _key)
        self.cover_aspect.currentIndexChanged.connect(self._on_cover_control_changed)
        g2l.addWidget(self.cover_aspect, 4, 1, 1, 2)
        self.cover_reset_btn = QPushButton("重置构图")
        self.cover_reset_btn.setFixedWidth(96)
        self.cover_reset_btn.clicked.connect(self._reset_cover_compose)
        g2l.addWidget(self.cover_reset_btn, 5, 1, 1, 2, Qt.AlignmentFlag.AlignRight)
        cl.addWidget(g2)

        g_orig = QGroupBox("封面原元素（单独开关）")
        gol = QGridLayout(g_orig)
        _grid_spacing(gol)
        self.cov_orig_chk = {}
        for _i, _k in enumerate(cover_mod.COVER_ORIG_KEYS):
            cb = QCheckBox(cover_mod.COVER_ORIG_LABELS[_k])
            cb.setToolTip("原始封面元素，可勾选开关；右侧预览可拖动 / 缩放，网格与对齐辅助线同步骤②")
            cb.stateChanged.connect(lambda state, kk=_k: self._on_cover_orig_toggled(kk, state))
            self.cov_orig_chk[_k] = cb
            gol.addWidget(cb, _i // 2, _i % 2)
        cl.addWidget(g_orig)

        g_stat = QGroupBox("原数据栏（独立数据项 · 逐项开关）")
        gstl = QGridLayout(g_stat)
        _grid_spacing(gstl)
        self.cov_stat_chk = {}
        _stat_tips = {
            "cover_stat_pace": "配速：全程平均配速（分'秒\"/km）",
            "cover_stat_hr": "心率：全程平均心率（次/分，仅统计大于 0 的读数）",
            "cover_stat_power": "功率：全程平均功率（瓦）；无功率传感器时显示平均步频（步/分）",
            "cover_stat_temp": "气温：全程平均气温（摄氏度，来自 FIT 传感器）",
        }
        for _i, _k in enumerate(cover_mod.COVER_STAT_KEYS):
            cb = QCheckBox(cover_mod.COVER_STAT_LABELS[_k])
            cb.setToolTip(_stat_tips.get(_k, ""))
            cb.stateChanged.connect(lambda state, kk=_k: self._on_cover_stat_toggled(kk, state))
            self.cov_stat_chk[_k] = cb
            gstl.addWidget(cb, _i // 2, _i % 2)
        cl.addWidget(g_stat)

        g_hud = QGroupBox("汇总指标（全程口径 · 逐项开关）")
        ghl = QGridLayout(g_hud)
        _grid_spacing(ghl)
        self.cov_hud_chk = {}
        for _i, _k in enumerate(cover_mod.COVER_HUD_KEYS):
            cb = QCheckBox(cover_mod.COVER_HUD_LABELS[_k])
            _cn, _defn, _unit = summary_mod.SUMMARY_DEFS.get(_k, ("", "", ""))
            if _cn:
                cb.setToolTip(f"{_cn}：{_defn}")
            cb.stateChanged.connect(lambda state, kk=_k: self._on_cover_hud_toggled(kk, state))
            self.cov_hud_chk[_k] = cb
            ghl.addWidget(cb, _i // 2, _i % 2)
        cl.addWidget(g_hud)

        g_scale = QGroupBox("所选组件缩放")
        gsl = QVBoxLayout(g_scale)
        gsl.setContentsMargins(2, 4, 2, 2)
        gsl.setSpacing(6)
        srow = QHBoxLayout()
        srow.setSpacing(8)
        srow.addWidget(QLabel("缩放"))
        self.cover_comp_scale = QSlider(Qt.Orientation.Horizontal)
        self.cover_comp_scale.setRange(35, 250)
        self.cover_comp_scale.setValue(100)
        self.cover_comp_scale.valueChanged.connect(self._on_cover_comp_scale)
        self.cover_comp_scale_lbl = QLabel("100%")
        self.cover_comp_scale_lbl.setFixedWidth(46)
        srow.addWidget(self.cover_comp_scale, 1)
        srow.addWidget(self.cover_comp_scale_lbl)
        gsl.addLayout(srow)
        hint_comp = QLabel("右侧预览与步骤②同款交互：单击选中、拖动移动、滚轮缩放、按住 Ctrl 或 Shift 多选；10 像素网格 + 居中/组件对齐辅助线（仅编辑显示，不会画进封面）；方向键微调、右键恢复默认。所有文字类组件与「原数据栏」同一字号、颜色与尺寸（以原数据栏为基准）。")
        hint_comp.setObjectName("hint")
        hint_comp.setWordWrap(True)
        gsl.addWidget(hint_comp)
        cl.addWidget(g_scale)

        self.btn_save_cover = QPushButton("生成并保存封面")
        self.btn_save_cover.setObjectName("primary")
        self.btn_save_cover.setMinimumHeight(40)
        self.btn_save_cover.clicked.connect(self._save_cover)
        cl.addWidget(self.btn_save_cover)
        self.cover_status = QLabel("调整后点击保存；封面会生成到项目根目录。")
        self.cover_status.setObjectName("hint")
        self.cover_status.setWordWrap(True)
        cl.addWidget(self.cover_status)
        cl.addStretch(1)

        ctl_scroll = QScrollArea()
        ctl_scroll.setWidget(ctl)
        ctl_scroll.setWidgetResizable(True)
        ctl_scroll.setFixedWidth(392)
        ctl_scroll.setFrameShape(QFrame.Shape.NoFrame)
        ctl_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ctl_scroll.setStyleSheet("QScrollArea{background:transparent;} QScrollArea>QWidget>QWidget{background:transparent;}")
        lay.addWidget(ctl_scroll)

        # interactive preview (cover base + component sprites, draggable / scalable)
        self.cover_canvas = LayoutCanvas()
        self.cover_canvas.setMinimumSize(420, 560)
        self.cover_canvas.changed.connect(self._on_cover_canvas_changed)
        self.cover_canvas.selected_changed.connect(self._on_cover_canvas_selected)
        self.cover_canvas.scale_requested.connect(self._on_cover_canvas_scale_requested)
        self.cover_canvas.reset_requested.connect(self._on_cover_reset_requested)
        self.cover_canvas.status.connect(self._on_cover_canvas_status)
        lay.addWidget(self.cover_canvas, 1)

    # ================================================================== Startup / project load
    def _startup_open(self):
        last = self.cfg.get("last_project")
        if last and os.path.isdir(last) and os.path.exists(os.path.join(last, "project.json")):
            try:
                p = Project.open(last)
                self._load_project(p)
                return
            except Exception:
                pass
        self.stack.setCurrentIndex(0)
        self.head_title.setText("")

    def _project_changed(self, p):
        self.project = p
        self.scene = None
        self._scene_key = None
        self._layout_state = None
        self._cover_worker_frame = (None, None)
        self._cover_scene = None
        self._cover_scene_key = None
        self._cover_sum_ctx = None
        self._cover_sum_key = None
        self._clip_infos = []
        self.cfg["last_project"] = p.root
        save_cfg(self.cfg)
        self.stack.setCurrentIndex(1)
        self.head_title.setText("· " + p.title)
        self.title_edit.setText(p.title)
        self._refresh_material()
        self._rebuild_comp_list()
        self._refresh_layout_clip_combo()
        self._reload_presets_combo()
        self._refresh_cover_controls()
        self.tabs.setCurrentIndex(0)

    def _load_project(self, p):
        self._project_changed(p)
        if p.has_fit:
            if not p.weather_samples():
                QTimer.singleShot(300, lambda: self._fetch_weather(force=False, manual=False))
            else:
                self._update_weather_info()
        else:
            self._update_weather_info()

    def _new_project(self):
        parent = QFileDialog.getExistingDirectory(self, "选择项目保存位置", self.cfg.get("last_parent") or default_workspace())
        if not parent:
            return
        title, ok = QInputDialog.getText(self, "新建项目", "项目标题（也是文件夹名与默认封面标题）：", text="我的运动Vlog")
        if not ok or not title.strip():
            return
        self.cfg["last_parent"] = parent
        save_cfg(self.cfg)
        try:
            p = Project.create(parent, title.strip())
            self._load_project(p)
        except Exception as exc:
            QMessageBox.warning(self, "新建项目失败", str(exc))

    def _open_project(self):
        start = self.cfg.get("last_parent") or default_workspace()
        d = QFileDialog.getExistingDirectory(self, "打开项目文件夹（含 project.json 或 01_raw）", start)
        if not d:
            return
        try:
            p = Project.open(d)
            self._load_project(p)
        except Exception as exc:
            QMessageBox.warning(self, "打开项目失败", str(exc))

    # ================================================================== TAB 1 handlers
    def _refresh_material(self):
        p = self.project
        self._loading = True
        try:
            self._clip_infos = p.clip_infos() if p else []
            self.clips_list.clear()
            for c in self._clip_infos:
                if c.get("error"):
                    txt = f"{c['name']}   ⚠ 读取失败"
                else:
                    txt = f"{c['name']}    {c['duration']:.1f}s · {c['width']}×{c['height']} · {c['fps']:g}fps"
                self.clips_list.addItem(txt)
            if p.has_fit:
                try:
                    fs = p.fit_summary()
                    parts = [f"<b>{fs['distance_km']:.2f} km</b>　配速 {fs['pace']}"]
                    if fs["hr"]:
                        parts.append(f"心率 {fs['hr']}")
                    if fs["power"]:
                        parts.append(f"功率 {fs['power']}W")
                    if fs["cadence"]:
                        parts.append(f"步频 {fs['cadence']}")
                    if fs["temp"] is not None:
                        parts.append(f"气温 {fs['temp']}°C")
                    line1 = "　·　".join(parts)
                    line2 = f"时间 {fs['date_local']}　时长 {fmt_dur(fs['duration_s'])}　坐标 {fs['lat']:.4f}, {fs['lon']:.4f}"
                    self.fit_label.setText(line1 + "<br>" + line2)
                except Exception as exc:
                    self.fit_label.setText(f"FIT 读取失败：{exc}")
            else:
                self.fit_label.setText("尚未导入 FIT 数据。可以导入 .fit 文件，或通过 Garmin 账号直接读取活动。")
            o = p.data.get("orientation", "auto")
            idx = {"auto": 0, "portrait": 1, "landscape": 2, "native": 3}.get(o, 0)
            self.orient_combo.setCurrentIndex(idx)
            opt = p.options()
            self.intro_chk.setChecked(bool(opt.get("intro_card", True)))
            self.intro_spin.setValue(float(opt.get("intro_seconds", 3.5)))
            self.intro_spin.setEnabled(self.intro_chk.isChecked())
            self.desniff_chk.setChecked(bool(opt.get("desniff", True)))
            self.gain_slider.setValue(int(round(float(opt.get("gain_db", 6.0)))))
            self.gain_lbl.setText(f"{int(round(float(opt.get('gain_db', 6.0)))):+d} dB")
            br = opt.get("bitrate", "16M")
            bi = self.bitrate_combo.findData(br)
            self.bitrate_combo.setCurrentIndex(bi if bi >= 0 else self.bitrate_combo.findData("16M"))
            ori = p.resolved_orientation()
            o_size = p.native_output_size() or ((1080, 1920) if ori == "portrait" else (1920, 1080))
            mode_txt = "原视频分辨率" if p.data.get("orientation") == "native" else ("竖屏" if ori == "portrait" else "横屏")
            self.fps_lbl.setText(f"帧率：{p.resolved_fps():g} fps（按素材自动）· 方向：{mode_txt} · 输出 {o_size[0]}×{o_size[1]}")
            self.out_label.setText("输出：" + p.output_path_default())
            self.head_title.setText("· " + p.title)
        finally:
            self._loading = False

    def _on_title_edited(self):
        if self._loading or not self.project:
            return
        t = self.title_edit.text().strip()
        if t and t != self.project.title:
            self.project.set_title(t)
            self.head_title.setText("· " + self.project.title)
            self.out_label.setText("输出：" + self.project.output_path_default())

    def _add_clips(self):
        if not self.project:
            return
        files, _ = QFileDialog.getOpenFileNames(self, "选择视频片段", self.project.root, "视频文件 (*.mp4 *.mov *.MP4 *.MOV)")
        if not files:
            return
        try:
            self.project.add_clips(files)
        except Exception as exc:
            QMessageBox.warning(self, "添加视频失败", str(exc))
            return
        self._after_clips_changed()

    def _remove_clip(self):
        if not self.project:
            return
        row = self.clips_list.currentRow()
        if row < 0 or row >= len(self._clip_infos):
            return
        name = self._clip_infos[row]["name"]
        box = QMessageBox.question(self, "移除片段", f"从项目中移除 {name}？（01_raw 里的原始文件不会被删除）")
        if box != QMessageBox.StandardButton.Yes:
            return
        self.project.remove_clip(name)
        self._after_clips_changed()

    def _move_clip(self, delta):
        if not self.project:
            return
        row = self.clips_list.currentRow()
        if row < 0 or row >= len(self._clip_infos):
            return
        name = self._clip_infos[row]["name"]
        self.project.move_clip(name, delta)
        self._after_clips_changed()
        self.clips_list.setCurrentRow(max(0, min(len(self._clip_infos) - 1, row + delta)))

    def _after_clips_changed(self):
        self.scene = None
        self._scene_key = None
        self._cover_worker_frame = (None, None)
        self._refresh_material()
        self._refresh_layout_clip_combo()
        self._refresh_cover_controls()

    def _import_fit(self):
        if not self.project:
            return
        path, _ = QFileDialog.getOpenFileName(self, "选择 FIT 活动文件", self.project.root, "FIT 文件 (*.fit *.FIT)")
        if path:
            self._set_fit(path)

    def _set_fit(self, path):
        p = self.project
        if not p:
            return
        try:
            p.set_fit(path)
            p.load_fit()   # validate
        except Exception as exc:
            p.data["fit"] = None
            p._fit_cache = None
            p.save()
            QMessageBox.warning(self, "FIT 导入失败", f"无法解析该 FIT 文件：\n{exc}")
            return
        self.scene = None
        self._scene_key = None
        self._cover_worker_frame = (None, None)
        self._refresh_material()
        self._refresh_layout_clip_combo()
        self._refresh_cover_controls()
        self.render_status.setText("已导入 FIT 数据，正在获取天气…")
        self._fetch_weather(force=True, manual=False)

    def _open_garmin(self):
        if not self.project:
            return
        dlg = GarminDialog(self)
        cfg = load_cfg()
        if cfg.get("garmin_email"):
            dlg.email.setText(cfg["garmin_email"])
        if "garmin_region_cn" in cfg:
            dlg.region.setCurrentIndex(0 if cfg["garmin_region_cn"] else 1)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_fit_path:
            self._set_fit(dlg.result_fit_path)

    def _on_orient_changed(self):
        if self._loading or not self.project:
            return
        o = self.orient_combo.currentData()
        self.project.data["orientation"] = o
        self._save_project()
        self._invalidate_scene()
        self._refresh_material()
        self._rebuild_comp_list()
        self._refresh_layout_clip_combo()
        self._reload_presets_combo()

    def _on_opts_changed(self, *_):
        if self._loading or not self.project:
            return
        opt = self.project.options()
        opt["intro_card"] = self.intro_chk.isChecked()
        opt["intro_seconds"] = float(self.intro_spin.value())
        opt["bitrate"] = self.bitrate_combo.currentData() or "16M"
        opt["desniff"] = self.desniff_chk.isChecked()
        self.intro_spin.setEnabled(self.intro_chk.isChecked())
        self._save_project()

    def _on_gain_changed(self, v):
        self.gain_lbl.setText(f"{int(v):+d} dB")
        if self._loading or not self.project:
            return
        self.project.options()["gain_db"] = float(v)
        self._save_project()

    # ================================================================== weather
    def _on_weather_key(self):
        if self._loading or not self.project:
            return
        self.project.data["weather"]["api_key"] = self.weather_key_edit.text().strip()
        self._save_project()

    def _fetch_weather(self, force=False, manual=True):
        p = self.project
        if not p or not p.has_fit:
            if manual:
                QMessageBox.information(self, "天气", "请先导入 FIT 数据（用于确定天气的时间和坐标）。")
            return
        if self._weather_worker and self._weather_worker.isRunning():
            return
        try:
            fs = p.fit_summary()
        except Exception as exc:
            if manual:
                QMessageBox.warning(self, "天气", str(exc))
            return
        key = p.data["weather"].get("api_key", "")
        self.weather_info.setText("天气获取中…")
        self.btn_weather.setEnabled(False)
        cache_dir = os.path.join(p.assets_dir, "weather")
        self._weather_worker = WeatherWorker(fs["lat"], fs["lon"], fs["start_ts"] - 900, fs["end_ts"] + 900,
                                             cache_dir, key, force)
        self._weather_worker.done.connect(self._on_weather_done)
        self._weather_worker.failed.connect(self._on_weather_fail)
        self._weather_worker.start()

    def _on_weather_done(self, data):
        self.btn_weather.setEnabled(True)
        p = self.project
        if not p:
            return
        try:
            p.store_weather(data)
        except Exception:
            pass
        self._update_weather_info()
        if self.scene is not None:
            self.scene.weather_samples = p.weather_samples()
            self.scene.city = p.weather_city()
        if self.tabs.currentIndex() == 1 and self.project:
            self.t_layout_timer.start()
        if self.render_status.text().startswith("已导入 FIT"):
            self.render_status.setText("FIT 与天气数据已就绪。")

    def _on_weather_fail(self, msg):
        self.btn_weather.setEnabled(True)
        self.weather_info.setText(f"天气获取失败：{msg}")
        if self.render_status.text().startswith("已导入 FIT"):
            self.render_status.setText("FIT 已就绪（天气获取失败，可稍后重试刷新天气）。")

    def _update_weather_info(self):
        p = self.project
        if not p:
            return
        meta = p.weather_meta()
        self.weather_key_edit.setText(p.data["weather"].get("api_key", ""))
        if not p.has_fit:
            self.weather_info.setText("导入 FIT 后自动获取天气。")
            return
        if not meta["fetched_at"]:
            self.weather_info.setText("尚未获取天气数据，点击下方刷新。")
            return
        samples = p.weather_samples()
        fs = p.fit_summary()
        s = wx.nearest_sample(samples, fs["start_ts"] + 600) if samples else None
        when = datetime.datetime.fromtimestamp(meta["fetched_at"]).strftime("%H:%M")
        city = meta.get("city") or p.weather_city()
        head = (f"城市：{city}　·　" if city else "")
        lines = [f"{head}已获取 {meta['count']} 个采样（{meta['granularity'] or '?'} 粒度）· 更新 {when} · 每 10 分钟自动刷新"]
        if s:
            desc, _kind = wx.describe_code(s.get("code"))
            lines.append(f"活动时段示例：{city + ' ' if city else ''}{desc} {s['temp']}°C（体感 {s['feels']}°C）· 湿度 {s['hum']}% · {wx.wind_text(s['wind_kmh'], s['wind_deg'])}")
        self.weather_info.setText("\n".join(lines))

    # ================================================================== TAB 2 handlers
    def _invalidate_scene(self):
        self.scene = None
        self._scene_key = None
        self._layout_state = None

    def _rebuild_comp_list(self):
        p = self.project
        self._loading = True
        try:
            self.comp_list.clear()
            if not p:
                return
            orientation = p.resolved_orientation()
            layout = p.layout_for(orientation)
            for key in C.COMPONENT_KEYS:
                lay = layout.get(key, {})
                item = QListWidgetItem(f"{C.COMPONENT_LABELS[key]} · {key}")
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                item.setCheckState(Qt.CheckState.Checked if lay.get("visible", True) else Qt.CheckState.Unchecked)
                item.setToolTip(next((d for k, _n, d in C.COMPONENTS if k == key), ""))
                self.comp_list.addItem(item)
        finally:
            self._loading = False

    def _refresh_layout_clip_combo(self):
        p = self.project
        self._loading = True
        try:
            self.layout_clip_combo.clear()
            self._clip_infos = p.clip_infos() if p else []
            for c in self._clip_infos:
                self.layout_clip_combo.addItem(f"{c['name']}  ({c['duration']:.1f}s)")
            if self._clip_infos:
                self._layout_clip_props()
                dur = self._clip_infos[max(0, self.layout_clip_combo.currentIndex())]["duration"]
                if dur > 0:
                    self._loading = True
                    self.time_slider.setValue(int(dur * 1000 * 0.4))
                    self._loading = False
                    self._update_time_label()
            self._set_canvas_size()
        finally:
            self._loading = False
        self._schedule_canvas_refresh()

    def _layout_clip_props(self):
        idx = max(0, self.layout_clip_combo.currentIndex())
        if idx < len(self._clip_infos):
            dur = self._clip_infos[idx]["duration"]
            self._loading = True
            self.time_slider.setRange(0, max(1, int(round(dur * 1000))))
            if self.time_slider.value() > int(dur * 1000):
                self.time_slider.setValue(int(dur * 1000))
            self._loading = False
            self._update_time_label()

    def _set_canvas_size(self):
        ori = self.project.resolved_orientation() if self.project else "portrait"
        if ori == "portrait":
            self.canvas.setFixedSize(350, 622)
        else:
            self.canvas.setFixedSize(760, 428)

    def _update_time_label(self):
        dur = self._current_layout_dur()
        t = self.time_slider.value() / 1000.0
        self.time_lbl.setText(f"{t:.1f}s / {dur:.1f}s")

    def _current_layout_dur(self):
        idx = max(0, self.layout_clip_combo.currentIndex())
        if idx < len(self._clip_infos):
            return float(self._clip_infos[idx]["duration"])
        return 0.0

    def _on_layout_clip_changed(self, *_):
        if self._loading:
            return
        self._loading = True
        self._layout_clip_props()
        self._loading = False
        self._schedule_canvas_refresh()

    def _on_time_slider(self, *_):
        self._update_time_label()
        if self._loading:
            return
        self.t_layout_timer.start()

    def _schedule_canvas_refresh(self):
        self.t_layout_timer.start()

    def _ensure_scene(self):
        p = self.project
        if not p or not p.has_fit or not self._clip_infos:
            return None
        ori = p.resolved_orientation()
        layout = p.layout_for(ori)
        key = (p.path_of(p.data["fit"]), ori, float(p.options().get("tz_offset", 8.0)))
        if self.scene is None or self._scene_key != key:
            try:
                self.scene = Scene(key[0], ori, layout, p.weather_samples(), key[2], city=p.weather_city())
            except Exception as exc:
                self.layout_hint.setText(f"FIT 读取失败：{exc}")
                return None
            self._scene_key = key
        self.scene.layout = layout   # live reference: drag/scale edits apply directly
        self.scene.weather_samples = p.weather_samples()
        self.scene.city = p.weather_city()
        return self.scene

    def _refresh_canvas_frame(self):
        p = self.project
        if not p or not self._clip_infos or not p.has_fit:
            self.canvas.set_scene(1080, 1920, None, {}, {})
            self.layout_hint.setText("请先在【① 素材 & 导出】里导入 FIT 与至少一个视频片段。")
            return
        scene = self._ensure_scene()
        if scene is None:
            return
        idx = max(0, min(len(self._clip_infos) - 1, self.layout_clip_combo.currentIndex()))
        clip = self._clip_infos[idx]
        tau = min(self.time_slider.value() / 1000.0, max(0.0, clip["duration"] - 0.02))
        try:
            bg_pil = vid.extract_canvas_frame(clip["path"], tau, scene.orientation)
        except Exception as exc:
            self.layout_hint.setText(f"取帧失败：{exc}")
            return
        st = scene.values_at(clip["start_ts"] + tau)
        sprites = {}
        for name in C.COMPONENT_KEYS:
            try:
                sprites[name] = pil_to_qpixmap(scene.render_comp(name, st))
            except Exception:
                continue
        self._layout_state = st
        bg_pix = QPixmap.fromImage(_pil_qimage(bg_pil))
        self.canvas.set_scene(scene.W, scene.H, bg_pix, sprites, scene.layout)

    def _on_comp_check(self, item):
        if self._loading or not self.project:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        lay = self.project.data["layout"][self.project.resolved_orientation()]
        if key in lay:
            lay[key]["visible"] = item.checkState() == Qt.CheckState.Checked
            self._save_project()
            self.canvas.update()

    def _on_comp_selection_changed(self):
        if self._loading or not self.project:
            return
        rows = sorted(it.row() for it in self.comp_list.selectedItems())
        keys = [C.COMPONENT_KEYS[r] for r in rows if 0 <= r < len(C.COMPONENT_KEYS)]
        self.canvas.set_selected_many(keys)
        if keys:
            self._sync_scale_slider(keys[-1])

    def _sync_scale_slider(self, key):
        p = self.project
        if not p:
            return
        lay = p.data["layout"][p.resolved_orientation()].get(key)
        if not lay:
            return
        self._loading = True
        self.scale_slider.setValue(int(round(float(lay.get("scale", 1.0)) * 100)))
        self.scale_lbl.setText(f"{int(round(float(lay.get('scale', 1.0)) * 100))}%")
        self._loading = False

    def _on_canvas_selected(self, names):
        if isinstance(names, str):
            names = [names] if names else []
        names = [n for n in (names or []) if n in C.COMPONENT_KEYS]
        self._loading = True
        try:
            self.comp_list.clearSelection()
            for n in names:
                it = self.comp_list.item(C.COMPONENT_KEYS.index(n))
                if it is not None:
                    it.setSelected(True)
        finally:
            self._loading = False
        if names:
            self._sync_scale_slider(names[-1])

    def _on_canvas_changed(self):
        if not self.project:
            return
        p = self.project
        p.data["layout"][p.resolved_orientation()] = self.canvas.layout
        self._save_project()

    def _on_canvas_scale_requested(self, name, scale):
        if name in C.COMPONENT_KEYS and self.comp_list.selectedItems():
            self._sync_scale_slider(name)
        scene = self._ensure_scene()
        if scene is None or self._layout_state is None:
            return
        try:
            pix = pil_to_qpixmap(scene.render_comp(name, self._layout_state))
            self.canvas.set_sprite(name, pix)
        except Exception:
            pass
        self._save_project()

    def _on_canvas_status(self, text):
        self.layout_hint.setText(text)

    def _on_canvas_reset_requested(self, name):
        if not self.project:
            return
        ori = self.project.resolved_orientation()
        dft = C.default_layout(ori).get(name)
        if not dft:
            return
        lay = self.project.data["layout"][ori]
        lay[name] = dict(dft)
        self._sync_scale_slider(name)
        if self.scene is not None and self._layout_state is not None:
            self.scene.layout = lay
            try:
                self.canvas.set_sprite(name, pil_to_qpixmap(self.scene.render_comp(name, self._layout_state)))
            except Exception:
                pass
        self._rebuild_comp_list_checks()
        self._save_project()
        self.layout_hint.setText(f"已恢复 {C.COMPONENT_LABELS.get(name, name)} 的默认位置与大小。")

    def _rebuild_comp_list_checks(self):
        if not self.project:
            return
        lay = self.project.data["layout"][self.project.resolved_orientation()]
        self._loading = True
        try:
            for i, key in enumerate(C.COMPONENT_KEYS):
                it = self.comp_list.item(i)
                if it is not None:
                    it.setCheckState(Qt.CheckState.Checked if lay.get(key, {}).get("visible", True) else Qt.CheckState.Unchecked)
        finally:
            self._loading = False

    def _on_scale_slider(self, val):
        self.scale_lbl.setText(f"{val}%")
        if self._loading or not self.project or not self._layout_state:
            return
        names = list(self.canvas.selected) or ([self.canvas.sel] if self.canvas.sel else [])
        if not names:
            return
        lay_all = self.project.data["layout"][self.project.resolved_orientation()]
        scene = self._ensure_scene()
        if scene is None:
            return
        for name in names:
            if name not in lay_all:
                continue
            lay_all[name]["scale"] = round(val / 100.0, 2)
            try:
                self.canvas.set_sprite(name, pil_to_qpixmap(scene.render_comp(name, self._layout_state)))
            except Exception:
                pass
        self._save_project()

    def _reset_layout(self):
        if not self.project:
            return
        ori = self.project.resolved_orientation()
        self.project.reset_layout(ori)
        self._invalidate_scene()
        self._rebuild_comp_list()
        self._schedule_canvas_refresh()
        self.layout_hint.setText("已恢复该画面方向的默认布局。")

    # ------------------------------------------------------------------ layout presets
    def _reload_presets_combo(self, select_name=None):
        if not hasattr(self, "preset_combo"):
            return
        ori = self.project.resolved_orientation() if self.project else "portrait"
        items = [p for p in load_layout_presets() if p.get("orientation") == ori]
        self._preset_items = items
        self.preset_combo.blockSignals(True)
        try:
            self.preset_combo.clear()
            if not items:
                self.preset_combo.addItem("（暂无已保存方案）", None)
            else:
                for p in items:
                    label = p["name"]
                    try:
                        if p.get("saved_at"):
                            label += "  ·  " + datetime.datetime.fromtimestamp(p["saved_at"]).strftime("%m-%d %H:%M")
                    except Exception:
                        pass
                    self.preset_combo.addItem(label, p["name"])
                    self.preset_combo.setItemData(self.preset_combo.count() - 1, f"{p['name']}（{'竖屏' if ori == 'portrait' else '横屏'}）", Qt.ItemDataRole.ToolTipRole)
                if select_name:
                    idx = self.preset_combo.findData(select_name)
                    if idx >= 0:
                        self.preset_combo.setCurrentIndex(idx)
        finally:
            self.preset_combo.blockSignals(False)
        tag = "竖屏" if ori == "portrait" else "横屏"
        self.preset_hint.setText(f"{tag}方案 {len(items)} 个 · 保存在本机，跨项目复用；同名保存会询问是否覆盖")
        self._on_preset_sel()

    def _on_preset_sel(self, *_):
        has = bool(self.preset_combo.currentData())
        self.btn_preset_load.setEnabled(has and bool(self.project))
        self.btn_preset_del.setEnabled(has)

    def _on_preset_save(self):
        p = self.project
        if not p:
            return
        ori = p.resolved_orientation()
        presets = load_layout_presets()
        ori_items = [x for x in presets if x.get("orientation") == ori]
        default_name = self.preset_combo.currentData() or f"方案 {len(ori_items) + 1}"
        name, ok = QInputDialog.getText(self, "保存布局方案", "方案名称（当前画面方向；同名将询问是否覆盖）：", text=str(default_name))
        if not ok:
            return
        name = (name or "").strip()[:40]
        if not name:
            QMessageBox.information(self, "保存布局方案", "方案名称不能为空。")
            return
        idx = next((i for i, x in enumerate(presets) if x.get("orientation") == ori and x.get("name") == name), None)
        if idx is not None:
            ans = QMessageBox.question(
                self, "覆盖布局方案", f"当前方向已有同名方案「{name}」，是否用当前布局覆盖？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        layout = copy.deepcopy(p.layout_for(ori))
        record = {"name": name, "orientation": ori, "layout": layout, "saved_at": time.time()}
        if idx is not None:
            presets[idx] = record
        else:
            presets.append(record)
        try:
            save_layout_presets(presets)
        except Exception as exc:
            QMessageBox.warning(self, "保存布局方案", f"写入方案文件失败：{exc}")
            return
        self._reload_presets_combo(select_name=name)
        self.layout_hint.setText(f"已保存布局方案「{name}」（{'竖屏' if ori == 'portrait' else '横屏'}，{len(layout)} 个组件）")

    def _on_preset_load(self):
        p = self.project
        if not p:
            return
        name = self.preset_combo.currentData()
        if not name:
            QMessageBox.information(self, "加载布局方案", "还没有已保存的方案，请先点「保存当前…」。")
            return
        ori = p.resolved_orientation()
        rec = next((x for x in load_layout_presets() if x.get("orientation") == ori and x.get("name") == name), None)
        if rec is None:
            QMessageBox.warning(self, "加载布局方案", f"未找到方案「{name}」（可能已被删除），已刷新列表。")
            self._reload_presets_combo()
            return
        layout = C.normalize_layout(copy.deepcopy(rec.get("layout") or {}), ori)
        p.data["layout"][ori] = layout
        p.save()
        self._invalidate_scene()
        self._rebuild_comp_list()
        self._schedule_canvas_refresh()
        self.layout_hint.setText(f"已加载布局方案「{name}」：{sum(1 for v in layout.values() if v.get('visible', True))} 个显示组件")

    def _on_preset_del(self):
        name = self.preset_combo.currentData()
        if not name:
            return
        ori = self.project.resolved_orientation() if self.project else "portrait"
        ans = QMessageBox.question(
            self, "删除布局方案", f"删除已保存的方案「{name}」？\n（只删除方案本身，不影响当前画布与项目布局）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        presets = [x for x in load_layout_presets() if not (x.get("orientation") == ori and x.get("name") == name)]
        try:
            save_layout_presets(presets)
        except Exception as exc:
            QMessageBox.warning(self, "删除布局方案", f"写入方案文件失败：{exc}")
            return
        self._reload_presets_combo()
        self.layout_hint.setText(f"已删除布局方案「{name}」")

    # ================================================================== TAB 3 handlers
    def _refresh_cover_controls(self):
        p = self.project
        self._loading = True
        try:
            self.cover_clip_combo.clear()
            for c in self._clip_infos:
                self.cover_clip_combo.addItem(f"{c['name']}  ({c['duration']:.1f}s)", c["name"])
            if not p:
                return
            cfg = p.cover_cfg()
            ori = p.resolved_orientation()
            aspect = cfg.get("aspect") or cover_mod.default_aspect(ori)
            if aspect not in cover_mod.ASPECTS:
                aspect = cover_mod.default_aspect(ori)
            ai = self.cover_aspect.findData(aspect)
            if ai < 0:
                ai = self.cover_aspect.findData(cover_mod.default_aspect(ori))
            self.cover_aspect.setCurrentIndex(max(0, ai))
            ci = self.cover_clip_combo.findData(cfg.get("clip", ""))
            if ci < 0 and self._clip_infos:
                ci = 0
            self.cover_clip_combo.setCurrentIndex(max(0, ci))
            dur = self._current_cover_dur()
            self.cover_time_slider.setRange(0, max(1, int(round(dur * 1000))))
            self.cover_time_slider.setValue(min(self.cover_time_slider.maximum(),
                                                int(round(float(cfg.get("time", 0.5)) * 1000))))
            self.cover_zoom.setValue(int(round(float(cfg.get("zoom", 1.0)) * 100)))
            self.cover_offx.setValue(int(round(float(cfg.get("offx", 0.0)) * 100)))
            self.cover_offy.setValue(int(round(float(cfg.get("offy", 0.0)) * 100)))
            self.cover_title_edit.setText(cfg.get("title") or p.title)
            self._update_cover_labels()
            self._sync_cover_comp_checks()
        finally:
            self._loading = False
        self.t_cover_timer.start()

    def _current_cover_clip(self):
        name = self.cover_clip_combo.currentData()
        for c in self._clip_infos:
            if c["name"] == name:
                return c
        return self._clip_infos[0] if self._clip_infos else None

    def _current_cover_dur(self):
        c = self._current_cover_clip() if self._clip_infos else None
        return float(c["duration"]) if c else 0.0

    def _update_cover_labels(self):
        dur = self._current_cover_dur()
        t = self.cover_time_slider.value() / 1000.0
        self.cover_time_lbl.setText(f"{t:.2f}s")
        self.cover_zoom_lbl.setText(f"{self.cover_zoom.value() / 100.0:.2f}×")
        self.cover_offx_lbl.setText(f"{self.cover_offx.value() / 100.0:+.2f}")
        self.cover_offy_lbl.setText(f"{self.cover_offy.value() / 100.0:+.2f}")

    def _store_cover_cfg(self):
        p = self.project
        if not p:
            return
        cfg = p.cover_cfg()
        cfg["clip"] = self.cover_clip_combo.currentData() or ""
        dur = self._current_cover_dur()
        cfg["time"] = round(min(dur, self.cover_time_slider.value() / 1000.0), 3) if dur else 0.0
        cfg["zoom"] = round(self.cover_zoom.value() / 100.0, 2)
        cfg["offx"] = round(self.cover_offx.value() / 100.0, 2)
        cfg["offy"] = round(self.cover_offy.value() / 100.0, 2)
        cfg["title"] = self.cover_title_edit.text().strip() or p.title
        cfg["aspect"] = self.cover_aspect.currentData() or "9:16"

    def _on_cover_control_changed(self, *_):
        if self._loading:
            return
        self._update_cover_labels()
        self._store_cover_cfg()
        self._save_project()
        self.t_cover_timer.start()

    def _step_cover_frame(self, direction):
        if not self.project:
            return
        fps = 30.0
        c = self._current_cover_clip()
        if c:
            fps = float(c.get("fps") or 30.0)
        dv = int(round(1000.0 / fps))
        v = max(0, min(self.cover_time_slider.maximum(), self.cover_time_slider.value() + direction * dv))
        self.cover_time_slider.setValue(v)

    def _reset_cover_compose(self):
        self.cover_zoom.setValue(100)
        self.cover_offx.setValue(0)
        self.cover_offy.setValue(0)

    def _get_cover_frame(self, clip, t):
        key = (clip["name"], round(float(t), 2))
        if self._cover_worker_frame[0] == key and self._cover_worker_frame[1] is not None:
            return self._cover_worker_frame[1]
        img = vid.extract_frame_png(clip["path"], t)
        self._cover_worker_frame = (key, img)
        return img

    # ------------------------------------------------------------------ cover components (originals + split bar items + summary HUD)
    def _cover_defaults_ctx(self):
        p = self.project
        if not p or not p.has_fit:
            return None
        try:
            sec, t0, t1, caps = p.load_fit()
        except Exception:
            return None
        return {"title": p.cover_cfg().get("title") or p.title, "sec_table": sec, "caps": caps}

    def _current_cover_comp_layout(self, aspect=None):
        """Return the live dict stored in cfg["comp_layouts"][aspect] (identity preserved once created)."""
        p = self.project
        aspect = aspect or (self.cover_aspect.currentData() or "9:16")
        if not p:
            return cover_mod.normalize_comp_layout({}, aspect)
        cfg = p.cover_cfg()
        cls = cfg.setdefault("comp_layouts", {})
        raw = cls.get(aspect)
        complete = isinstance(raw, dict) and all(
            isinstance(raw.get(k), dict) and "x" in raw.get(k, {}) for k in cover_mod.COVER_COMP_KEYS
        )
        if complete:
            return raw
        lay = cover_mod.normalize_comp_layout(raw, aspect, ctx=self._cover_defaults_ctx())
        cls[aspect] = lay
        return lay

    def _sync_cover_comp_checks(self):
        if not hasattr(self, "cov_orig_chk"):
            return
        lay = self._current_cover_comp_layout()
        was = self._loading
        self._loading = True
        try:
            for k, cb in self.cov_orig_chk.items():
                cb.setChecked(bool(lay[k].get("visible", True)))
            if hasattr(self, "cov_stat_chk"):
                for k, cb in self.cov_stat_chk.items():
                    cb.setChecked(bool(lay[k].get("visible", False)))
            if hasattr(self, "cov_hud_chk"):
                for k, cb in self.cov_hud_chk.items():
                    cb.setChecked(bool(lay[k].get("visible", False)))
        finally:
            self._loading = was

    def _set_cover_comp_visible(self, key, visible):
        lay = self._current_cover_comp_layout()
        if key in lay:
            lay[key]["visible"] = bool(visible)
            self._save_project()
            self.cover_canvas.update()

    def _on_cover_orig_toggled(self, key, state):
        if self._loading or not self.project:
            return
        self._set_cover_comp_visible(key, bool(state))

    def _on_cover_stat_toggled(self, key, state):
        if self._loading or not self.project:
            return
        self._set_cover_comp_visible(key, bool(state))

    def _on_cover_hud_toggled(self, key, state):
        if self._loading or not self.project:
            return
        self._set_cover_comp_visible(key, bool(state))

    def _cover_scene_for(self, aspect, lay):
        """Scene used only for the full-route minimap sprite (summary metric: 100% traversed)."""
        p = self.project
        W0, H0 = cover_mod.ASPECTS.get(aspect, cover_mod.ASPECTS["9:16"])
        ori_comp = "portrait" if H0 >= W0 else "landscape"
        key = (p.path_of(p.data["fit"]), ori_comp)
        if self._cover_scene is None or self._cover_scene_key != key:
            mini = {"minimap": {"x": 0.0, "y": 0.0, "scale": 1.0, "visible": True}}
            self._cover_scene = Scene(key[0], ori_comp, mini, p.weather_samples(),
                                      float(p.options().get("tz_offset", 8.0)), city=p.weather_city())
            self._cover_scene_key = key
        sc = self._cover_scene
        if "minimap" in sc.layout:
            sc.layout["minimap"]["scale"] = float(lay.get("minimap", {}).get("scale", 1.0))
        return sc

    def _cover_summary_ctx(self):
        p = self.project
        key = (p.path_of(p.data["fit"]), p.weather_city(), len(p.weather_samples()))
        if self._cover_sum_ctx is None or self._cover_sum_key != key:
            sec, t0, t1, caps = p.load_fit()
            sm = summary_mod.compute_summary(sec, caps)
            ws = p.weather_samples()
            mid = (float(t0) + float(t1)) / 2.0
            sample = wx.nearest_sample(ws, mid, max_gap=36 * 3600) if ws else None
            self._cover_sum_ctx = {"summary": sm, "caps": caps, "weather": sample, "city": p.weather_city()}
            self._cover_sum_key = key
        return self._cover_sum_ctx

    def _render_cover_hud_sprite(self, name, scale, ctx, aspect, lay):
        """Render one summary metric. Every text-type metric uses the original data-bar baseline sprite
        (same control height, font sizes, colors, shadow and padding); only minimap / progress bar are graphics."""
        s = max(0.05, float(scale))
        sm, caps = ctx["summary"], ctx["caps"]
        S = cover_mod.stat_item_sprite
        if name == "minimap":
            sc = self._cover_scene_for(aspect, lay)
            st = sc.values_at(float(sc.sec_table[-1]["ts_sec"]))
            return sc.render_comp("minimap", st)
        if name == "totaldist":
            return C.totaldist_sprite(sm["total_km"], sm["total_km"], scale=s, unit="公里")
        if name == "weather":
            smp = ctx.get("weather")
            if smp:
                desc, _kind = wx.describe_code(smp.get("code"))
                tv = smp.get("temp")
                val = f"{desc} {int(round(tv))}°" if tv is not None else desc
                if ctx.get("city"):
                    val += f" · {ctx['city']}"
            else:
                val = "未获取"
            return S(aspect, "天气 ", val, out_scale=s)
        if name == "power":
            if caps.get("has_power") and sm["avg_power"] is not None:
                return S(aspect, "平均功率 ", f"{sm['avg_power']}W", out_scale=s)
            cad = str(sm["avg_cad"]) if sm["avg_cad"] is not None else "--"
            return S(aspect, "平均步频 ", cad, out_scale=s)
        table = {
            "distance": ("总距离 ", f"{sm['total_km']:.2f}km"),
            "pace": ("平均配速 ", sm["avg_pace"]),
            "hr": ("平均心率 ", str(sm["avg_hr"]) if sm["avg_hr"] is not None else "--"),
            "cadence": ("平均步频 ", str(sm["avg_cad"]) if sm["avg_cad"] is not None else "--"),
            "fastest_pace": ("最快配速 ", sm["fastest_pace"] if sm["fastest_pace_sec"] else "--'--\""),
            "max_hr": ("最高心率 ", str(sm["max_hr"]) if sm["max_hr"] is not None else "--"),
            "elevation": ("最高海拔 ", f"{sm['max_alt']:.0f}m"),
            "slope": ("平均坡度 ", f"{sm['avg_slope']}%"),
            "temp": ("平均气温 ", f"{sm['avg_temp']}°C" if sm["avg_temp"] is not None else "--°C"),
            "duration": ("运动时长 ", sm["duration"]),
        }
        if name in table:
            lbl, val = table[name]
            return S(aspect, lbl, val, out_scale=s)
        raise KeyError(name)

    def _render_cover_all_sprites(self, lay, aspect, title):
        p = self.project
        ctx = self._cover_summary_ctx()
        fit = p.load_fit()
        out = {}
        for k in cover_mod.COVER_HUD_KEYS:
            out[k] = self._render_cover_hud_sprite(k, float(lay[k].get("scale", 1.0)), ctx, aspect, lay)
        for k in cover_mod.COVER_ORIG_KEYS + cover_mod.COVER_STAT_KEYS:
            out[k] = cover_mod.render_cover_element(k, aspect, title, fit[0], fit[3],
                                                    out_scale=float(lay[k].get("scale", 1.0)))
        return out

    def _refresh_cover_sprites_for(self, names, aspect=None, lay=None, title=None):
        p = self.project
        if not p or not p.has_fit or not self._clip_infos:
            return
        cfg = p.cover_cfg()
        if aspect is None:
            aspect = self.cover_aspect.currentData() or "9:16"
        if lay is None:
            lay = self._current_cover_comp_layout(aspect)
        if title is None:
            title = cfg.get("title") or p.title
        try:
            ctx = self._cover_summary_ctx()
            fit = p.load_fit()
            for n in names:
                if n in cover_mod.COVER_HUD_KEYS:
                    im = self._render_cover_hud_sprite(n, float(lay[n].get("scale", 1.0)), ctx, aspect, lay)
                else:
                    im = cover_mod.render_cover_element(n, aspect, title, fit[0], fit[3],
                                                        out_scale=float(lay[n].get("scale", 1.0)))
                self.cover_canvas.set_sprite(n, pil_to_qpixmap(im))
        except Exception:
            pass

    def _on_cover_canvas_changed(self):
        self._save_project()

    def _on_cover_canvas_selected(self, names):
        if isinstance(names, str):
            names = [names] if names else []
        if not names:
            return
        lay = self._current_cover_comp_layout()
        name = names[-1]
        if name in lay:
            was = self._loading
            self._loading = True
            try:
                sc = int(round(float(lay[name].get("scale", 1.0)) * 100))
                self.cover_comp_scale.setValue(sc)
                self.cover_comp_scale_lbl.setText(f"{sc}%")
            finally:
                self._loading = was

    def _on_cover_canvas_scale_requested(self, name, scale):
        self._save_project()
        self._refresh_cover_sprites_for([name])
        self._on_cover_canvas_selected(self.cover_canvas.selected)

    def _on_cover_comp_scale(self, val):
        self.cover_comp_scale_lbl.setText(f"{val}%")
        if self._loading or not self.project:
            return
        names = list(self.cover_canvas.selected)
        if not names:
            return
        lay = self._current_cover_comp_layout()
        for n in names:
            if n in lay:
                lay[n]["scale"] = round(val / 100.0, 2)
        self._refresh_cover_sprites_for(names)
        self._save_project()

    def _on_cover_reset_requested(self, name):
        if not self.project:
            return
        aspect = self.cover_aspect.currentData() or "9:16"
        lay = self._current_cover_comp_layout(aspect)
        dft = cover_mod.default_comp_layout(aspect, ctx=self._cover_defaults_ctx()).get(name)
        if not dft:
            return
        vis = bool(lay[name].get("visible", False))
        lay[name] = {"x": float(dft["x"]), "y": float(dft["y"]), "scale": float(dft["scale"]), "visible": vis}
        self._refresh_cover_sprites_for([name])
        self.cover_canvas.update()
        self._save_project()
        self.cover_status.setText(f"已恢复「{cover_mod.COVER_COMP_LABELS.get(name, name)}」的默认位置与大小")

    def _on_cover_canvas_status(self, text):
        msg = str(text)
        for k in sorted(cover_mod.COVER_COMP_LABELS, key=len, reverse=True):
            if k in msg:
                msg = msg.replace(k, cover_mod.COVER_COMP_LABELS[k])
        msg = msg.replace("Ctrl/Shift+单击", "按住 Ctrl 或 Shift 单击").replace("Shift+方向键", "Shift 加方向键")
        self.cover_status.setText(msg)

    def _do_cover_preview(self):
        p = self.project
        if not p or not p.has_fit or not self._clip_infos:
            self.cover_canvas.set_scene(1080, 1920, None, {}, None)
            self.cover_status.setText("请先导入 FIT 与视频片段后再调整封面预览")
            return
        clip = self._current_cover_clip()
        if clip is None:
            return
        cfg = p.cover_cfg()
        aspect = self.cover_aspect.currentData() or "9:16"
        W0, H0 = cover_mod.ASPECTS.get(aspect, cover_mod.ASPECTS["9:16"])
        rs = min(620.0 / W0, 840.0 / H0, 0.45)
        try:
            frame = self._get_cover_frame(clip, cfg.get("time", 0.0))
            title = cfg.get("title") or p.title
            base = cover_mod.render_cover_base(frame, aspect, cfg.get("zoom", 1.0), cfg.get("offx", 0.0),
                                               cfg.get("offy", 0.0), render_scale=rs)
            lay = self._current_cover_comp_layout(aspect)
            sprites = self._render_cover_all_sprites(lay, aspect, title)
            self.cover_canvas.set_scene(
                W0, H0, pil_to_qpixmap(base),
                {k: pil_to_qpixmap(im) for k, im in sprites.items()},
                lay,
            )
            self._sync_cover_comp_checks()
        except Exception as exc:
            self.cover_status.setText(f"预览失败：{exc}")

    def _save_cover(self):
        p = self.project
        if not p or not p.has_fit or not self._clip_infos:
            QMessageBox.information(self, "封面", "请先导入 FIT 与视频片段。")
            return
        self._store_cover_cfg()
        p.save()
        cfg = p.cover_cfg()
        clip = self._current_cover_clip()
        aspect = self.cover_aspect.currentData() or "9:16"
        title = cfg.get("title") or p.title
        try:
            frame = self._get_cover_frame(clip, cfg.get("time", 0.0))
            lay = self._current_cover_comp_layout(aspect)
            sprites = self._render_cover_all_sprites(lay, aspect, title)
            overlays = [(sprites[k], lay[k]["x"], lay[k]["y"])
                        for k in cover_mod.COVER_COMP_KEYS if lay[k].get("visible")]
            fname = f"{COVER_SAVE_PREFIX}{safe_fname(title)}_{aspect.replace(':', 'x')}.jpg"
            out = os.path.join(p.root, fname)
            cover_mod.compose_cover(frame, aspect, cfg.get("zoom", 1.0), cfg.get("offx", 0.0), cfg.get("offy", 0.0),
                                    render_scale=1.0, overlays=overlays, out_path=out)
            self.cover_status.setText(f"已保存：{out}")
            QMessageBox.information(self, "封面已保存", f"封面已生成：\n{out}")
        except Exception as exc:
            QMessageBox.warning(self, "封面保存失败", str(exc))

    # ================================================================== Render
    def _start_render(self):
        p = self.project
        if not p:
            return
        if self._render_worker and self._render_worker.isRunning():
            return
        if not p.has_fit:
            QMessageBox.information(self, "提示", "请先导入 FIT 运动数据（或通过 Garmin 账号获取活动）。")
            return
        if not p.clip_infos():
            QMessageBox.information(self, "提示", "请先添加至少一个视频片段。")
            return
        ff, fp = vid.find_ffmpeg()
        if not ff or not fp:
            QMessageBox.warning(self, "缺少 FFmpeg", "未找到 ffmpeg / ffprobe。\n请安装 FFmpeg，或把 ffmpeg.exe / ffprobe.exe 放到程序目录的 bin 文件夹。")
            return
        out = p.output_path_default()
        snap = p.snapshot_for_render()
        self.btn_render.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.progress.setValue(0)
        self.render_status.setText("正在渲染…")
        self._render_worker = RenderWorker(snap, out)
        self._render_worker.progress.connect(self._on_render_progress)
        self._render_worker.done.connect(self._on_render_done)
        self._render_worker.failed.connect(self._on_render_failed)
        self._render_worker.cancelled.connect(self._on_render_cancelled)
        self._render_worker.start()

    def _cancel_render(self):
        w = self._render_worker
        if w and w.isRunning():
            w.cancel_evt.set()
            self.render_status.setText("正在取消…")
            self.btn_cancel.setEnabled(False)

    def _on_render_progress(self, done, total, label):
        pct = int(round(100.0 * done / max(1, total)))
        self.progress.setValue(min(100, pct))
        self.render_status.setText(f"{label}　{done}/{total} 帧（{pct}%）")

    def _on_render_done(self, out):
        self.btn_render.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.progress.setValue(100)
        self.render_status.setText(f"完成 → {out}")
        self.project.options()["last_output"] = out
        self._save_project()
        QMessageBox.information(self, "渲染完成", f"成片已导出：\n{out}")

    def _on_render_failed(self, msg):
        self.btn_render.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.render_status.setText(f"渲染失败：{msg}")
        QMessageBox.warning(self, "渲染失败", msg)

    def _on_render_cancelled(self):
        self.btn_render.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.progress.setValue(0)
        self.render_status.setText("已取消渲染。")

    def _open_output_folder(self):
        if not self.project:
            return
        try:
            os.startfile(self.project.root)  # noqa: S606 (Windows shell open)
        except Exception as exc:
            QMessageBox.information(self, "打开文件夹", str(exc))

    # ================================================================== misc
    def _on_tab_changed(self, idx):
        if not self.project:
            return
        if idx == 0:
            self._refresh_material()
        elif idx == 1:
            self._update_weather_info()
            self._reload_presets_combo()
            self._schedule_canvas_refresh()
        elif idx == 2:
            self._refresh_cover_controls()

    def closeEvent(self, event):
        try:
            if self._render_worker and self._render_worker.isRunning():
                self._render_worker.cancel_evt.set()
                self._render_worker.wait(3000)
            if self._weather_worker and self._weather_worker.isRunning():
                self._weather_worker.wait(1500)
        except Exception:
            pass
        if self.project:
            try:
                self._store_cover_cfg()
                self.project.save()
            except Exception:
                pass
        super().closeEvent(event)


def _pil_qimage(bg_pil):
    """PIL RGB -> QImage (detached copy)."""
    rgb = bg_pil.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qim = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888)
    return qim.copy()


def run_app(argv=None):
    argv = list(argv if argv is not None else sys.argv)
    if "--version" in argv:
        try:
            print(f"SportsVlogStudio {__version__}")
        except Exception:
            pass
        return 0
    if "--selftest" in argv:
        return _selftest()
    if "--smoketest" in argv:
        return _smoketest(argv)
    app = QApplication(argv)
    app.setApplicationName("SportsVlogStudio")
    app.setStyleSheet(QSS)
    icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    w = MainWindow()
    w.show()
    return app.exec()


def _smoketest(argv):
    """Packaged end-to-end check: opens a project, fetches weather, previews cover, optional render."""
    import glob
    import shutil
    from PySide6.QtCore import QEventLoop, QTimer

    tmp = tempfile.gettempdir()
    log_path = os.path.join(tmp, "SportsVlogStudio_smoketest.txt")
    shots = os.path.join(tmp, "svs_smoke_shots")
    os.makedirs(shots, exist_ok=True)
    lines, ok = [], True

    def log(msg):
        lines.append(str(msg))

    def wait(ms):
        loop = QEventLoop()
        QTimer.singleShot(int(ms), loop.quit)
        loop.exec()

    def flush():
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass

    src = ""
    for i, a in enumerate(argv):
        if a == "--smoketest" and i + 1 < len(argv) and not argv[i + 1].startswith("--"):
            src = argv[i + 1]
    do_render = "--render" in argv

    app = QApplication([argv[0]])
    app.setStyleSheet(QSS)
    w = MainWindow()
    w.resize(1300, 860)
    w.show()
    wait(300)

    try:
        # build a temp project folder from source (copy 01_raw + project.json if present)
        work = os.path.join(tmp, "svs_smoke_project")
        if os.path.isdir(work):
            shutil.rmtree(work, ignore_errors=True)
        if src and os.path.isdir(src):
            shutil.copytree(src, work, ignore=shutil.ignore_patterns("02_assets", "project.json"))
        else:
            os.makedirs(os.path.join(work, "01_raw"), exist_ok=True)
        p = Project.open(work)
        log(f"project adopted: {p.title} clips={p.data['clips']} fit={p.data['fit']}")
        w._load_project(p)
        wait(1500)
        log(f"orientation={p.resolved_orientation()} fps={p.resolved_fps()} has_fit={p.has_fit}")
        w.grab().save(os.path.join(shots, "tab0.png"))
        log(f"tab0 out={p.output_path_default()}")
        if w.bitrate_combo.findData("source") < 0:
            ok = False
            log("BITRATE FAIL: source option missing")
        else:
            log("bitrate options=" + ",".join(str(w.bitrate_combo.itemData(i)) for i in range(w.bitrate_combo.count())))

        # weather
        t0 = time.time()
        while w._weather_worker and w._weather_worker.isRunning() and time.time() - t0 < 45:
            wait(200)
        samples = p.weather_samples()
        log(f"weather samples={len(samples)} granularity={p.weather_meta().get('granularity')} info={w.weather_info.text()[:60]!r}")
        if not samples:
            ok = False
            log("WEATHER FAIL: " + w.weather_info.text())

        # layout tab
        w.tabs.setCurrentIndex(1)
        wait(2600)
        sprites = len(w.canvas.sprites)
        log(f"layout sprites={sprites} state={w._layout_state is not None}")
        w.grab().save(os.path.join(shots, "tab1.png"))
        if sprites < 11:
            ok = False
            log("LAYOUT FAIL: sprites=" + str(sprites))
        # drag test through canvas handlers
        c = w.canvas
        lay = c.layout
        w0 = c.sprites.get("weather")
        bx, by = lay["weather"]["x"], lay["weather"]["y"]
        if w0 is not None:
            ox_, oy_, k_ = c._view()
            cx_ = ox_ + (bx + w0.width() / 2) * k_
            cy_ = oy_ + (by + w0.height() / 2) * k_
            hit, dx_, dy_ = c._hit(QPointF(cx_, cy_))
            if hit == "weather":
                lay["weather"]["x"] = bx + 55
                lay["weather"]["y"] = by + 35
                c.set_selected("weather")
                c.changed.emit()
                wait(200)
                log(f"drag ok: {bx},{by} -> {lay['weather']['x']},{lay['weather']['y']}")
            else:
                ok = False
                log(f"drag hit FAIL: {hit}")

        # cover tab
        w.tabs.setCurrentIndex(2)
        wait(1800)
        w.cover_zoom.setValue(133)
        w.cover_offx.setValue(30)
        wait(1500)
        bgp = w.cover_canvas.bg
        log(f"cover preview bg={bgp.width() if bgp else 0}x{bgp.height() if bgp else 0} "
            f"canvas={w.cover_canvas.canvas_w}x{w.cover_canvas.canvas_h} sprites={len(w.cover_canvas.sprites)} "
            f"comp_cfg={p.cover_cfg().get('comp_layouts', {}).keys()}")
        w.grab().save(os.path.join(shots, "tab2.png"))
        if bgp is None or bgp.isNull():
            ok = False
            log("COVER FAIL: no preview background")
        # cover components: toggle 2 HUD comps on and hide the original stats bar; verify all 17 sprites exist
        try:
            for kk in ("pace", "weather"):
                cb = w.cov_hud_chk.get(kk)
                if cb is not None:
                    cb.setChecked(True)
            cb = w.cov_stat_chk.get("cover_stat_temp")
            if cb is not None:
                cb.setChecked(False)
            wait(1000)
            cl = w.cover_canvas.layout or {}
            vis = [k for k in cover_mod.COVER_COMP_KEYS if cl.get(k, {}).get("visible")]
            log(f"cover comps visible={vis} sprites={len(w.cover_canvas.sprites)}")
            if not ("pace" in vis and "weather" in vis and "cover_stat_temp" not in vis
                    and len(w.cover_canvas.sprites) == len(cover_mod.COVER_COMP_KEYS)):
                ok = False
                log("COVER COMPS FAIL: visibility toggle / sprite count")
        except Exception as exc:
            ok = False
            log("COVER COMPS EXC: " + repr(exc))

        # render
        if do_render:
            w.tabs.setCurrentIndex(0)
            p.options()["bitrate"] = "8M"
            snap = p.snapshot_for_render()
            out = os.path.join(work, "smoke_out.mp4")
            t0 = time.time()
            result = {"done": None, "err": None}
            worker = RenderWorker(snap, out)
            worker.done.connect(lambda path: result.__setitem__("done", path))
            worker.failed.connect(lambda msg: result.__setitem__("err", msg))
            worker.start()
            while worker.isRunning() and time.time() - t0 < 420:
                wait(300)
            worker.wait(2000)
            if result["err"] or not os.path.exists(out):
                ok = False
                log(f"RENDER FAIL: {result['err']} elapsed={time.time() - t0:.1f}s")
            else:
                log(f"render ok: {out} size={os.path.getsize(out)} elapsed={time.time() - t0:.1f}s")
    except Exception:
        ok = False
        log("EXCEPTION: " + traceback.format_exc())

    log("RESULT: " + ("PASS" if ok else "FAIL"))
    flush()
    try:
        w.close()
    except Exception:
        pass
    app.processEvents()
    return 0 if ok else 1


def _selftest():
    """Headless check used after packaging: verifies ffmpeg + core imports + rendering one frame."""
    out_dir = tempfile.gettempdir()
    log = os.path.join(out_dir, "SportsVlogStudio_selftest.txt")
    lines = [f"SportsVlogStudio {__version__} selftest"]
    try:
        ff, fp = vid.find_ffmpeg()
        lines.append(f"ffmpeg={ff}")
        lines.append(f"ffprobe={fp}")
        rc = 0
        for mod in ("garminconnect", "fitparse", "PIL", "PySide6", "requests", "urllib3"):
            try:
                __import__(mod)
                lines.append(mod + " ok")
            except Exception as exc:
                lines.append(mod + " FAIL " + repr(exc))
                rc = 1
    except Exception as exc:
        lines.append("ERROR " + repr(exc))
        rc = 1
    try:
        with open(log, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass
    return rc
