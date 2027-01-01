"""Weather widget backend: Open-Meteo (free, no API key required).

- Data granularity: 15 minutes (`minutely_15`), auto-fallback to hourly.
- Queried by absolute UTC timestamp range + route centroid coordinates.
- City name resolved by free reverse geocoding (BigDataCloud, Photon fallback).
- Disk cache under the project's 02_assets/weather; the GUI refreshes at most
  every 10 minutes (WMO weather codes -> Chinese description + vector icon).
"""

import calendar
import datetime
import hashlib
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image, ImageDraw

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL2 = "https://archive-api.open-meteo.com/v1/archive"
MIN_15 = [
    "temperature_2m", "relative_humidity_2m", "apparent_temperature",
    "weather_code", "wind_speed_10m", "wind_direction_10m",
]

# WMO weather interpretation codes -> (中文, icon kind)
WMO = {
    0: ("晴", "sun"), 1: ("晴间多云", "partly"), 2: ("多云", "partly"), 3: ("阴", "overcast"),
    45: ("雾", "fog"), 48: ("冻雾", "fog"),
    51: ("小毛毛雨", "drizzle"), 53: ("毛毛雨", "drizzle"), 55: ("大毛毛雨", "drizzle"),
    56: ("冻毛毛雨", "drizzle"), 57: ("冻毛毛雨", "drizzle"),
    61: ("小雨", "rain"), 63: ("中雨", "rain"), 65: ("大雨", "rain"),
    66: ("冻雨", "rain"), 67: ("强冻雨", "rain"),
    71: ("小雪", "snow"), 73: ("中雪", "snow"), 75: ("大雪", "snow"), 77: ("米雪", "snow"),
    80: ("阵雨", "rain"), 81: ("中阵雨", "rain"), 82: ("强阵雨", "rain"),
    85: ("阵雪", "snow"), 86: ("强阵雪", "snow"),
    95: ("雷阵雨", "thunder"), 96: ("雷阵雨伴冰雹", "thunder"), 99: ("强雷暴伴冰雹", "thunder"),
}


def describe_code(code):
    if code is None:
        return "未知", "unknown"
    return WMO.get(int(code), (f"天气码 {int(code)}", "cloudy"))


def beaufort_level(kmh):
    if kmh is None:
        return 0
    th = [1, 6, 12, 20, 29, 39, 50, 62, 75, 89, 103, 118]
    lv = 0
    for v in th:
        if kmh >= v:
            lv += 1
    return min(lv, 12)


_DIRS = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"]


def wind_dir_cn(deg):
    if deg is None:
        return "--"
    idx = int(((deg % 360) + 22.5) // 45) % 8
    return _DIRS[idx]


def wind_text(kmh, deg):
    return f"{wind_dir_cn(deg)}风 {beaufort_level(kmh)}级"


# ----------------------------------------------------------------------------
# Vector weather icons (Pillow, supersampled 3x)
# ----------------------------------------------------------------------------

CLOUD_BACK = (166, 184, 194, 255)
CLOUD_MID = (206, 220, 226, 255)
CLOUD_FRONT = (238, 245, 248, 255)
SUN = (255, 208, 96, 255)
DROP = (112, 200, 255, 255)
BOLT = (255, 218, 90, 255)


def _cloud(d, cx, cy, w, fill):
    h = w * 0.60
    d.rounded_rectangle((cx - w * 0.50, cy + h * 0.02, cx + w * 0.50, cy + h * 0.52), radius=h * 0.24, fill=fill)
    d.ellipse((cx - w * 0.50, cy - h * 0.20, cx - w * 0.14, cy + h * 0.36), fill=fill)
    d.ellipse((cx - w * 0.30, cy - h * 0.64, cx + w * 0.16, cy + h * 0.24), fill=fill)
    d.ellipse((cx + w * 0.00, cy - h * 0.26, cx + w * 0.42, cy + h * 0.34), fill=fill)


def _sun(d, cx, cy, r, f):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=SUN)
    for k in range(8):
        a = k * math.pi / 4.0
        x0, y0 = cx + math.cos(a) * r * 1.38, cy + math.sin(a) * r * 1.38
        x1, y1 = cx + math.cos(a) * r * 1.82, cy + math.sin(a) * r * 1.82
        d.line((x0, y0, x1, y1), fill=SUN, width=max(2, int(5.5 * f)))
        er = max(1, 2.6 * f)
        d.ellipse((x1 - er, y1 - er, x1 + er, y1 + er), fill=SUN)


def weather_icon(kind, size):
    """Return RGBA icon of (size x size) for the given weather kind."""
    SS = 3
    S = max(16, int(size)) * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f = S / 100.0

    def P(v):
        return v * f

    if kind in ("sun",):
        _sun(d, P(50), P(50), P(20), f)
    elif kind in ("partly",):
        _sun(d, P(36), P(34), P(15), f)
        _cloud(d, P(56), P(42), P(54), CLOUD_FRONT)
    elif kind in ("cloudy",):
        _cloud(d, P(62), P(34), P(42), CLOUD_BACK)
        _cloud(d, P(42), P(52), P(58), CLOUD_FRONT)
    elif kind in ("overcast",):
        _cloud(d, P(60), P(30), P(46), CLOUD_BACK)
        _cloud(d, P(44), P(50), P(64), (208, 220, 226, 255))
        d.rounded_rectangle((P(18), P(60), P(74), P(74)), radius=P(6), fill=(208, 220, 226, 255))
    elif kind in ("fog",):
        _cloud(d, P(50), P(34), P(58), CLOUD_FRONT)
        for i, (y, x0, x1) in enumerate([(66, 18, 82), (77, 26, 74), (88, 16, 68)]):
            d.line((P(x0), P(y), P(x1), P(y)), fill=(205, 222, 228, 235), width=max(2, int(5 * f)))
    elif kind in ("drizzle",):
        _cloud(d, P(50), P(30), P(60), CLOUD_FRONT)
        for x in (34, 50, 66):
            d.line((P(x), P(72), P(x - 3), P(82)), fill=DROP, width=max(2, int(5 * f)))
    elif kind in ("rain",):
        _cloud(d, P(50), P(28), P(62), CLOUD_FRONT)
        for x, y0, y1 in ((30, 68, 84), (44, 70, 88), (58, 68, 86), (71, 70, 84)):
            d.line((P(x), P(y0), P(x - 4), P(y1)), fill=DROP, width=max(2, int(6 * f)))
    elif kind in ("snow",):
        _cloud(d, P(50), P(28), P(62), CLOUD_FRONT)
        for cx, cy in ((32, 78), (50, 86), (68, 78)):
            for k in range(3):
                a = k * math.pi / 3.0
                dx, dy = math.cos(a) * P(7), math.sin(a) * P(7)
                d.line((P(cx) - dx, P(cy) - dy, P(cx) + dx, P(cy) + dy),
                       fill=(228, 244, 255, 255), width=max(2, int(3.2 * f)))
    elif kind in ("thunder",):
        _cloud(d, P(50), P(28), P(64), (174, 186, 194, 255))
        d.polygon([(P(54), P(56)), (P(38), P(80)), (P(49), P(80)), (P(43), P(98)),
                   (P(64), P(70)), (P(52), P(70)), (P(60), P(56))], fill=BOLT)
    else:
        _cloud(d, P(50), P(42), P(60), CLOUD_BACK)
        d.line((P(38), P(64), P(62), P(64)), fill=(120, 140, 150, 255), width=max(2, int(5 * f)))

    return img.resize((int(size), int(size)), Image.Resampling.LANCZOS)


# ----------------------------------------------------------------------------
# Open-Meteo fetch + cache
# ----------------------------------------------------------------------------

def _urlopen_json(url, timeout=20):
    """GET JSON over HTTPS with a bundled CA store (Android has no system CA path for urllib)."""
    headers = {"User-Agent": "SportsVlogStudio/1.0"}
    try:
        import requests  # bundled in the APK; uses certifi for TLS roots
    except ImportError:
        requests = None
    if requests is not None:
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
        except Exception as exc:
            raise RuntimeError(f"网络请求失败：{str(exc)[:120]}")
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}：{(r.text or '')[:160]}")
        try:
            return r.json()
        except Exception:
            raise RuntimeError("返回内容不是有效 JSON")
    import ssl
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return json.loads(r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "ignore")[:160]
        except Exception:
            body = ""
        raise RuntimeError(f"HTTP {e.code}：{body}")


def _http_json(url, params, timeout=25, api_key=""):
    params = dict(params)
    if api_key:
        params["apikey"] = api_key
    full = url + "?" + urllib.parse.urlencode(params)
    return _urlopen_json(full, timeout=timeout)


def _parse_time_utc(s):
    # "2025-01-01T11:30" (naive, timezone=GMT) -> epoch seconds UTC
    return calendar.timegm(time.strptime(s[:16], "%Y-%m-%dT%H:%M"))


def _samples_from_block(block, keys):
    times = block.get("time") or []
    out = []
    for i, ts_str in enumerate(times):
        try:
            ts = _parse_time_utc(ts_str)
        except Exception:
            continue

        def g(k):
            arr = block.get(k)
            if not arr or i >= len(arr):
                return None
            return arr[i]

        if g("temperature_2m") is None:
            continue
        out.append({
            "ts": ts,
            "temp": g("temperature_2m"),
            "hum": g("relative_humidity_2m"),
            "feels": g("apparent_temperature"),
            "code": g("weather_code"),
            "wind_kmh": g("wind_speed_10m"),
            "wind_deg": g("wind_direction_10m"),
        })
    return out


def _cache_path(cache_dir, lat, lon, start_ts, end_ts):
    key = f"{lat:.3f},{lon:.3f},{int(start_ts)},{int(end_ts)}"
    h = hashlib.sha1(key.encode()).hexdigest()[:16]
    return os.path.join(cache_dir, f"weather_{h}.json")


def _normalize_city(raw):
    c = (raw or "").strip()
    if not c:
        return ""
    if c.endswith("市") and len(c) >= 3:
        c = c[:-1]
    return c


def reverse_geocode(lat, lon, cache_dir, timeout=8):
    """Resolve city name for (lat, lon): BigDataCloud (free, no key) -> Photon fallback.

    Result cached per 0.01 degree cell in cache_dir/geo_<lat>_<lon>.json.
    Returns "" when all providers fail (weather still works without a city name).
    """
    try:
        os.makedirs(cache_dir, exist_ok=True)
    except Exception:
        pass
    path = os.path.join(cache_dir, f"geo_{lat:.2f}_{lon:.2f}.json")
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return _normalize_city(json.load(f).get("city", ""))
        except Exception:
            pass

    city = ""
    try:
        u = ("https://api.bigdatacloud.net/data/reverse-geocode-client?"
             + urllib.parse.urlencode({"latitude": f"{lat:.5f}", "longitude": f"{lon:.5f}", "localityLanguage": "zh"}))
        d = _urlopen_json(u, timeout=timeout)
        city = (d.get("city") or d.get("locality") or d.get("principalSubdivision") or "").strip()
    except Exception:
        city = ""
    if not city:
        try:
            u = ("https://photon.komoot.io/reverse?"
                 + urllib.parse.urlencode({"lon": f"{lon:.5f}", "lat": f"{lat:.5f}"}))
            d = _urlopen_json(u, timeout=timeout)
            feats = d.get("features") or []
            if feats:
                pr = feats[0].get("properties") or {}
                city = (pr.get("city") or pr.get("name") or pr.get("state") or "").strip()
        except Exception:
            city = ""
    city = _normalize_city(city)
    if city:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"city": city, "lat": lat, "lon": lon}, f, ensure_ascii=False)
        except Exception:
            pass
    return city


def nearest_sample(samples, ts, max_gap=22 * 60):
    """Nearest weather sample to absolute UTC timestamp ts (epoch seconds)."""
    best, bd = None, None
    for s in samples or []:
        d = abs(s["ts"] - ts)
        if bd is None or d < bd:
            best, bd = s, d
    if best is None or bd > max_gap:
        if samples and bd is not None and 0 <= (ts - samples[-1]["ts"]) <= max_gap:
            return samples[-1]
        return None
    return best


def _slice_samples(samples, start_ts, end_ts, pad=3600):
    lo, hi = int(start_ts) - pad, int(end_ts) + pad
    return [x for x in samples if lo <= x["ts"] <= hi]


def fetch_weather(lat, lon, start_ts, end_ts, cache_dir, api_key="", force=False, max_age=600, timeout=20):
    """Fetch weather samples for [start_ts, end_ts] (UTC epoch) at (lat, lon).

    Tries forecast start_date/end_date (15-min then hourly), then forecast
    ``past_days`` window (works for recent activities), then the ERA5 archive.
    Returns dict: {samples, granularity, source, fetched_at, lat, lon, cached}.
    """
    os.makedirs(cache_dir, exist_ok=True)
    path = _cache_path(cache_dir, lat, lon, start_ts, end_ts)
    now = time.time()
    if not force and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if now - float(data.get("fetched_at", 0)) < max_age and data.get("samples"):
                if not data.get("city"):
                    data["city"] = reverse_geocode(lat, lon, cache_dir)
                data["cached"] = True
                return data
        except Exception:
            pass

    d0 = datetime.datetime.fromtimestamp(int(start_ts), tz=datetime.timezone.utc).strftime("%Y-%m-%d")
    d1 = datetime.datetime.fromtimestamp(int(end_ts), tz=datetime.timezone.utc).strftime("%Y-%m-%d")
    base = {"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "timezone": "GMT"}
    date_range = dict(base, start_date=d0, end_date=d1)
    mins = ",".join(MIN_15)

    samples, granularity, source = [], None, None
    errors = []

    def try_fetch(url, params, key, gran, label):
        nonlocal samples, granularity, source
        if samples:
            return
        try:
            js = _http_json(url, params, timeout=timeout, api_key=api_key)
            got = _samples_from_block(js.get(key) or {}, MIN_15)
            if got:
                samples, granularity, source = got, gran, label
        except Exception as exc:
            errors.append(f"{label}：{str(exc)[:100]}")

    # 1) forecast endpoint with 15-minute data using explicit dates
    try_fetch(FORECAST_URL, dict(date_range, minutely_15=mins), "minutely_15", "15min",
              "open-meteo forecast (minutely_15)")
    # 2) forecast hourly with explicit dates
    try_fetch(FORECAST_URL, dict(date_range, hourly=mins), "hourly", "1h",
              "open-meteo forecast (hourly)")
    # 3) forecast with a past_days window (forecast API rejects/empties old start_date)
    if not samples and start_ts < now:
        try:
            days_ago = int((now - start_ts) // 86400) + 1
            past = max(1, min(92, days_ago))
            fd = int((now - end_ts) // 86400) + 2 if end_ts > now else 2
            fd = max(1, min(16, fd))
            p = dict(base, past_days=str(past), forecast_days=str(fd), minutely_15=mins, hourly=mins)
            try:
                js = _http_json(FORECAST_URL, p, timeout=timeout, api_key=api_key)
                m15 = _slice_samples(_samples_from_block(js.get("minutely_15") or {}, MIN_15), start_ts, end_ts)
                hr = _slice_samples(_samples_from_block(js.get("hourly") or {}, MIN_15), start_ts, end_ts)
                if m15:
                    samples, granularity, source = m15, "15min", "open-meteo forecast (minutely_15, past_days)"
                elif hr:
                    samples, granularity, source = hr, "1h", "open-meteo forecast (hourly, past_days)"
            except Exception as exc:
                errors.append(f"forecast past_days：{str(exc)[:100]}")
        except Exception as exc:
            errors.append(f"forecast past_days：{str(exc)[:100]}")
    # 4) historical archive (hourly) for older activities
    if not samples:
        try_fetch(ARCHIVE_URL2, dict(date_range, hourly=mins), "hourly", "1h",
                  "open-meteo archive (hourly)")

    if not samples:
        detail = ("；最后一次错误：" + errors[-1]) if errors else ""
        raise RuntimeError("天气数据获取失败：Open-Meteo 未返回该时间段的数据" + detail)

    city = reverse_geocode(lat, lon, cache_dir)
    data = {
        "lat": lat, "lon": lon, "start_ts": int(start_ts), "end_ts": int(end_ts),
        "samples": samples, "granularity": granularity, "source": source,
        "city": city, "fetched_at": now, "cached": False,
    }
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass
    return data
