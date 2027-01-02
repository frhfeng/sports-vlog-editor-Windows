"""Project model: folder layout, auto-saved project.json, FIT/clips/weather/layout/cover state."""

import json
import os
import threading
import time
import shutil
import time

from . import components as C
from . import weather as wx
from .fitcore import app_data_dir, load_fit_records
from . import video as vid

PROJECT_FILE = "project.json"


def default_workspace():
    home = os.path.expanduser("~")
    for base in (os.path.join(home, "Videos"), home):
        if os.path.isdir(base):
            d = os.path.join(base, "SportsVlogStudio")
            os.makedirs(d, exist_ok=True)
            return d
    d = os.path.join(home, "SportsVlogStudio")
    os.makedirs(d, exist_ok=True)
    return d


PRESETS_FILE = "layout_presets.json"


def layout_presets_path():
    """Named layout presets are stored per Windows user (shared across projects)."""
    return os.path.join(app_data_dir(), PRESETS_FILE)


def load_layout_presets():
    """Load saved layout presets: [{"name", "orientation", "layout", "saved_at"}]. Corrupt files -> []."""
    path = layout_presets_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    items = data.get("presets") if isinstance(data, dict) else data
    out = []
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            name = str(it.get("name") or "").strip()
            ori = it.get("orientation")
            lay = it.get("layout")
            if not name or ori not in ("portrait", "landscape") or not isinstance(lay, dict):
                continue
            try:
                saved_at = float(it.get("saved_at") or 0)
            except Exception:
                saved_at = 0.0
            out.append({"name": name, "orientation": ori, "layout": lay, "saved_at": saved_at})
    return out


def save_layout_presets(presets):
    path = layout_presets_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.{time.time_ns()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "presets": list(presets or [])}, f, ensure_ascii=False, indent=2)
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except OSError:
            if attempt == 5:
                raise
            time.sleep(0.05 * (attempt + 1))


def _safe_name(name):
    bad = '<>:"/\\|?*'
    s = "".join("_" if ch in bad else ch for ch in (name or "").strip())
    return s or "vlog"


class Project:
    def __init__(self, root, data=None):
        self.root = os.path.abspath(root)
        self.data = data or {}
        self._clip_cache = None
        self._fit_cache = None
        self._weather_data = None

    # ------------------------------------------------------------------ create/open
    @classmethod
    def create(cls, parent_dir, title):
        title = (title or "我的运动Vlog").strip()
        root = os.path.join(os.path.abspath(parent_dir), _safe_name(title))
        i = 2
        while os.path.exists(os.path.join(root, PROJECT_FILE)):
            root = os.path.join(os.path.abspath(parent_dir), f"{_safe_name(title)}_{i}")
            i += 1
        os.makedirs(os.path.join(root, "01_raw"), exist_ok=True)
        os.makedirs(os.path.join(root, "02_assets"), exist_ok=True)
        data = {
            "app": "SportsVlogStudio", "version": 1,
            "title": title,
            "orientation": "auto",
            "fit": None,
            "clips": [],
            "layout": {"portrait": C.default_layout("portrait"), "landscape": C.default_layout("landscape")},
            "options": {"intro_card": True, "intro_seconds": 3.5, "gain_db": 6.0, "bitrate": "16M", "desniff": True,
                        "tz_offset": 8.0, "last_output": ""},
            "weather": {"api_key": "", "file": None, "fetched_at": 0, "granularity": None},
            "cover": {"clip": "", "time": 0.5, "zoom": 1.0, "offx": 0.0, "offy": 0.0, "title": title,
                      "aspect": "9:16"},
        }
        p = cls(root, data)
        p.save()
        return p

    @classmethod
    def open(cls, root):
        root = os.path.abspath(root)
        pj = os.path.join(root, PROJECT_FILE)
        if os.path.exists(pj):
            with open(pj, encoding="utf-8") as f:
                data = json.load(f)
            p = cls(root, data)
            p._normalize()
            return p
        # adopt a plain folder (e.g. a folder produced by the CLI skill)
        raw = os.path.join(root, "01_raw")
        if not os.path.isdir(raw):
            raise RuntimeError("该文件夹不是有效项目（缺少 project.json 与 01_raw）。")
        fits = sorted(f for f in os.listdir(raw) if f.lower().endswith(".fit"))
        vids = sorted(f for f in os.listdir(raw) if f.lower().endswith((".mp4", ".mov")))
        title = os.path.basename(root.rstrip("\\/")) or "我的运动Vlog"
        data = {
            "app": "SportsVlogStudio", "version": 1, "title": title, "orientation": "auto",
            "fit": os.path.join("01_raw", fits[0]) if fits else None,
            "clips": vids,
            "layout": {"portrait": C.default_layout("portrait"), "landscape": C.default_layout("landscape")},
            "options": {"intro_card": True, "intro_seconds": 3.5, "gain_db": 6.0, "bitrate": "16M", "desniff": True,
                        "tz_offset": 8.0, "last_output": ""},
            "weather": {"api_key": "", "file": None, "fetched_at": 0, "granularity": None},
            "cover": {"clip": vids[0] if vids else "", "time": 0.5, "zoom": 1.0, "offx": 0.0, "offy": 0.0,
                      "title": title, "aspect": "9:16"},
        }
        p = cls(root, data)
        p.save()
        return p

    def _normalize(self):
        d = self.data
        d.setdefault("title", os.path.basename(self.root))
        d.setdefault("orientation", "auto")
        d.setdefault("fit", None)
        d.setdefault("clips", [])
        lay = d.setdefault("layout", {})
        for ori in ("portrait", "landscape"):
            lay[ori] = C.normalize_layout(lay.get(ori), ori)
        opt = d.setdefault("options", {})
        opt.setdefault("intro_card", True)
        opt.setdefault("intro_seconds", 3.5)
        opt.setdefault("gain_db", 6.0)
        opt.setdefault("bitrate", "16M")
        opt.setdefault("tz_offset", 8.0)
        opt.setdefault("last_output", "")
        if "desniff" not in opt:
            opt["desniff"] = True
        if "intro_card" not in opt:
            opt["intro_card"] = True
        w = d.setdefault("weather", {})
        w.setdefault("api_key", "")
        w.setdefault("file", None)
        w.setdefault("fetched_at", 0)
        w.setdefault("granularity", None)
        c = d.setdefault("cover", {})
        c.setdefault("clip", "")
        c.setdefault("time", 0.5)
        c.setdefault("zoom", 1.0)
        c.setdefault("offx", 0.0)
        c.setdefault("offy", 0.0)
        c.setdefault("title", d.get("title", ""))
        c.setdefault("aspect", "9:16")
        if not isinstance(c.get("comp_layouts"), dict):
            c["comp_layouts"] = {}

    def save(self):
        os.makedirs(self.root, exist_ok=True)
        target = os.path.join(self.root, PROJECT_FILE)
        tmp = os.path.join(self.root, f"{PROJECT_FILE}.{os.getpid()}.{threading.get_ident()}.{time.time_ns()}.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        for attempt in range(6):
            try:
                os.replace(tmp, target)
                return
            except OSError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))

    # ------------------------------------------------------------------ paths
    @property
    def raw_dir(self):
        return os.path.join(self.root, "01_raw")

    @property
    def assets_dir(self):
        return os.path.join(self.root, "02_assets")

    def rel_raw(self, name):
        return os.path.join("01_raw", name)

    def path_of(self, rel):
        if not rel:
            return None
        if os.path.isabs(rel):
            return rel
        a = os.path.join(self.root, rel)
        if os.path.exists(a):
            return a
        b = os.path.join(self.raw_dir, os.path.basename(rel))
        return b if os.path.exists(b) else a

    @property
    def title(self):
        return self.data.get("title") or os.path.basename(self.root)

    def set_title(self, title):
        self.data["title"] = (title or "").strip() or self.title
        self.save()

    # ------------------------------------------------------------------ clips
    def add_clips(self, paths):
        os.makedirs(self.raw_dir, exist_ok=True)
        added = []
        for src in paths:
            name = os.path.basename(src)
            dst = os.path.join(self.raw_dir, name)
            if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(src):
                shutil.copy2(src, dst)
            if name not in self.data["clips"]:
                self.data["clips"].append(name)
            added.append(name)
        self._clip_cache = None
        self.save()
        return added

    def remove_clip(self, name):
        if name in self.data["clips"]:
            self.data["clips"].remove(name)
        self._clip_cache = None
        self.save()

    def move_clip(self, name, delta):
        cl = self.data["clips"]
        if name in cl:
            i = cl.index(name)
            j = max(0, min(len(cl) - 1, i + delta))
            if i != j:
                cl.insert(j, cl.pop(i))
                self._clip_cache = None
                self.save()

    def clip_infos(self):
        """Probe all clips (cached): duration / fps / start_ts / orientation / has_audio."""
        if self._clip_cache is not None:
            return self._clip_cache
        fallback = self.fit_t0 if self.has_fit else None
        tz = float(self.data["options"].get("tz_offset", 8.0))
        out = []
        for name in self.data["clips"]:
            path = os.path.join(self.raw_dir, name)
            if not os.path.exists(path):
                continue
            try:
                meta = vid.probe_clip(path)
            except Exception as exc:
                out.append({"name": name, "path": path, "duration": 0.0, "fps": 30.0,
                            "orientation": "portrait", "width": 0, "height": 0,
                            "has_audio": False, "start_ts": fallback or 0.0, "error": str(exc)})
                continue
            start_ts, src = vid.infer_start_ts(name, meta.get("creation_time"), tz, fallback)
            out.append({
                "name": name, "path": path, "duration": meta["duration"], "fps": meta["fps"],
                "orientation": meta["orientation"], "width": meta["display_width"],
                "height": meta["display_height"], "has_audio": meta["has_audio"],
                "bitrate": int(meta.get("bitrate") or 0),
                "start_ts": start_ts if start_ts is not None else 0.0, "ts_source": src,
            })
        self._clip_cache = out
        return out

    def resolved_orientation(self):
        o = self.data.get("orientation", "auto")
        if o in ("portrait", "landscape"):
            return o
        clips = self.clip_infos()
        if clips:
            pc = sum(1 for c in clips if c.get("orientation") == "portrait")
            return "portrait" if pc * 2 >= len(clips) else "landscape"
        return "portrait"

    def native_output_size(self):
        """(W, H) of the source video when orientation == 'native' (follow original resolution)."""
        if self.data.get("orientation") != "native":
            return None
        clips = self.clip_infos()
        if not clips:
            return None
        ori = self.resolved_orientation()
        cand = [c for c in clips if c.get("orientation") == ori and c.get("width") and c.get("height")] or clips
        if not cand:
            return None
        w, h = int(cand[0]["width"]), int(cand[0]["height"])
        # portrait projects must never end up with a landscape canvas (and vice versa)
        if ori == "portrait" and w > h:
            w, h = h, w
        elif ori == "landscape" and h > w:
            w, h = h, w
        w -= w % 2
        h -= h % 2
        if w < 64 or h < 64:
            return None
        return w, h

    def resolved_fps(self):
        clips = self.clip_infos()
        if not clips:
            return 30.0
        from collections import Counter
        cnt = Counter(round(float(c.get("fps", 30))) for c in clips)
        return float(cnt.most_common(1)[0][0] or 30)

    # ------------------------------------------------------------------ fit
    def set_fit(self, path, copy=True):
        os.makedirs(self.raw_dir, exist_ok=True)
        name = os.path.basename(path)
        dst = os.path.join(self.raw_dir, name)
        if os.path.abspath(path) != os.path.abspath(dst):
            shutil.copy2(path, dst)
        self.data["fit"] = self.rel_raw(name)
        self._fit_cache = None
        self._weather_data = None
        self._clip_cache = None
        self.data["weather"]["file"] = None
        self.data["weather"]["fetched_at"] = 0
        self.save()

    @property
    def has_fit(self):
        return bool(self.data.get("fit")) and os.path.exists(self.path_of(self.data["fit"]) or "")

    def load_fit(self):
        if not self.has_fit:
            raise RuntimeError("尚未导入 FIT 运动数据。")
        if self._fit_cache is None:
            fit_path = self.path_of(self.data["fit"])
            self._fit_cache = load_fit_records(fit_path)
        return self._fit_cache

    @property
    def fit_t0(self):
        try:
            return self.load_fit()[1]
        except Exception:
            return None

    def fit_summary(self):
        sec, t0, t1, caps = self.load_fit()
        moving = [r for r in sec if r["speed"] > 0.6]
        avg_spd = sum(r["speed"] for r in moving) / len(moving) if moving else 0.0
        pace = "--"
        if avg_spd > 0.3:
            p = int(round(1000 / avg_spd))
            pace = f"{p // 60}'{p % 60:02d}\""
        hrs = [r["hr"] for r in sec if r["hr"] > 0]
        pw = [r["power"] for r in sec if r["power"] > 10]
        cad = [r["cad"] for r in sec if r["cad"] > 0]
        temps = [r["temp"] for r in sec if r["temp"] is not None]
        import datetime
        tz = datetime.timezone(datetime.timedelta(hours=float(self.data["options"].get("tz_offset", 8.0))))
        dt = datetime.datetime.fromtimestamp(t0, tz=tz)
        lats = [r["lat"] for r in sec]
        lons = [r["lon"] for r in sec]
        return {
            "distance_km": round(sec[-1]["dist"] / 1000.0, 2),
            "pace": pace,
            "hr": int(round(sum(hrs) / len(hrs))) if hrs else None,
            "power": int(round(sum(pw) / len(pw))) if pw else None,
            "cadence": int(round(sum(cad) / len(cad))) if cad else None,
            "temp": int(round(sum(temps) / len(temps))) if temps else None,
            "duration_s": t1 - t0,
            "date_local": dt.strftime("%Y-%m-%d %H:%M"),
            "start_ts": t0, "end_ts": t1,
            "lat": sum(lats) / len(lats), "lon": sum(lons) / len(lons),
            "has_hr": caps["has_hr"], "has_power": caps["has_power"], "has_cad": caps["has_cad"],
            "has_temp": caps["has_temp"],
        }

    # ------------------------------------------------------------------ weather
    def weather_samples(self):
        """Samples currently cached for this project (no network)."""
        if self._weather_data is None:
            fn = self.data.get("weather", {}).get("file")
            if fn:
                path = os.path.join(self.assets_dir, fn) if not os.path.isabs(fn) else fn
                if os.path.exists(path):
                    try:
                        with open(path, encoding="utf-8") as f:
                            self._weather_data = json.load(f)
                    except Exception:
                        self._weather_data = None
        if self._weather_data is None:
            return []
        return self._weather_data.get("samples") or []

    def weather_city(self):
        if self._weather_data is None:
            self.weather_samples()
        return (self._weather_data or {}).get("city") or ""

    def weather_meta(self):
        if self._weather_data is None:
            self.weather_samples()
        d = self._weather_data or {}
        w = self.data.get("weather", {})
        return {
            "fetched_at": d.get("fetched_at") or w.get("fetched_at") or 0,
            "granularity": d.get("granularity") or w.get("granularity"),
            "source": d.get("source"),
            "lat": d.get("lat"), "lon": d.get("lon"),
            "city": d.get("city") or "",
            "count": len(d.get("samples") or []),
        }

    def fetch_weather_sync(self, force=False, api_key=None, max_age=600):
        """Fetch weather for the FIT time range at route centroid. Raises on failure."""
        if not self.has_fit:
            raise RuntimeError("需要先导入 FIT 才能获取天气。")
        fs = self.fit_summary()
        api_key = self.data["weather"].get("api_key", "") if api_key is None else api_key
        data = wx.fetch_weather(
            fs["lat"], fs["lon"], fs["start_ts"] - 900, fs["end_ts"] + 900,
            os.path.join(self.assets_dir, "weather"), api_key=api_key, force=force, max_age=max_age,
        )
        self.store_weather(data)
        return data

    def store_weather(self, data):
        """Persist fetched weather samples inside the project and update metadata."""
        os.makedirs(self.assets_dir, exist_ok=True)
        fn = os.path.join("weather", "weather_latest.json")
        full = os.path.join(self.assets_dir, fn)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        self._weather_data = data
        self.data["weather"]["file"] = fn
        self.data["weather"]["fetched_at"] = data.get("fetched_at", time.time())
        self.data["weather"]["granularity"] = data.get("granularity")
        self.save()

    # ------------------------------------------------------------------ layout
    def layout_for(self, orientation=None):
        """Return the live layout dict, normalized IN PLACE so object identity is stable."""
        ori = orientation or self.resolved_orientation()
        lay = self.data["layout"].get(ori)
        if isinstance(lay, dict):
            dft = C.default_layout(ori)
            for k in C.COMPONENT_KEYS:
                d = dft[k]
                cur = lay.get(k)
                if not isinstance(cur, dict):
                    lay[k] = {"x": float(d["x"]), "y": float(d["y"]),
                              "scale": float(d["scale"]), "visible": bool(d["visible"])}
                else:
                    cur["x"] = float(cur.get("x", d["x"]))
                    cur["y"] = float(cur.get("y", d["y"]))
                    cur["scale"] = float(cur.get("scale", d["scale"]))
                    cur["visible"] = bool(cur.get("visible", d["visible"]))
            return lay
        lay = C.normalize_layout(lay, ori)
        self.data["layout"][ori] = lay
        return lay

    def set_layout(self, layout, orientation=None):
        ori = orientation or self.resolved_orientation()
        self.data["layout"][ori] = layout
        self.save()

    def reset_layout(self, orientation=None):
        ori = orientation or self.resolved_orientation()
        self.data["layout"][ori] = C.default_layout(ori)
        self.save()
        return self.data["layout"][ori]

    def options(self):
        return self.data["options"]

    def cover_cfg(self):
        return self.data["cover"]

    def output_path_default(self):
        return os.path.join(self.root, f"{_safe_name(self.title)}.mp4")

    def snapshot_for_render(self):
        """Plain-data snapshot passed to the render worker thread."""
        return {
            "fit_path": self.path_of(self.data["fit"]),
            "orientation": self.resolved_orientation(),
            "layout": self.layout_for(),
            "weather_samples": self.weather_samples(),
            "city": self.weather_city(),
            "tz_offset": float(self.data["options"].get("tz_offset", 8.0)),
            "clips": [dict(c) for c in self.clip_infos()],
            "native_size": self.native_output_size(),
            "options": dict(self.data["options"], fps=self.resolved_fps()),
            "title": self.title,
        }
