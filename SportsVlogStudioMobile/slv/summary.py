"""Activity summary metrics (unified definitions used by cover HUD components & split stat items).

All cover metrics describe the WHOLE activity (not a single video frame):
  distance       总距离         累计距离（km）
  pace           平均配速       移动时段平均配速（分'秒"/km）
  hr             平均心率       全程平均心率（仅取 >0 的读数）
  cadence        平均步频       全程平均步频（spm）
  fastest_pace   最快配速       全程最快的整公里分段配速（用时最短的 1 km；不使用瞬时最高配速的说法）
  max_hr         最高心率       全程记录到的最大心率读数
  power          平均功率       全程平均功率；无功率传感器时回落显示平均步频
  elevation      最高海拔       全程最高海拔
  slope          平均坡度       平滑后的平均坡度
  temp           平均气温       全程平均气温（FIT 传感器）
  duration       运动时长       全程总用时（总计）
  totaldist      总距离进度条   已跑 = 总距离（满进度条）
  minimap        完整轨迹       完整 GPS 轨迹 + 终点标记
  weather        活动时段天气   活动时间中点最近的天气采样 + 城市
"""

import math


def fmt_pace(sec):
    if not sec or sec <= 0:
        return "--'--\""
    s = int(round(float(sec)))
    return f"{s // 60}'{s % 60:02d}\""


def fmt_duration(sec):
    s = max(0, int(round(float(sec or 0))))
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def fastest_km_split(sec_table):
    """Fastest whole-kilometer split pace in seconds (time per 1 km). None when < 1 km recorded.

    Splits are derived from cumulative distance boundaries 0, 1, 2 … km with linear time
    interpolation inside the crossing record; implausible values (<2'00" or >20'00"/km) are ignored.
    """
    n = len(sec_table)
    if n < 2:
        return None
    dists = [r["dist"] for r in sec_table]
    total = dists[-1]
    if total < 1000.0:
        return None

    def time_at(target):
        lo, hi = 0, n - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if dists[mid] < target:
                lo = mid + 1
            else:
                hi = mid
        i = lo
        if i == 0:
            return float(sec_table[0]["ts_sec"])
        d0, d1 = dists[i - 1], dists[i]
        if d1 <= d0:
            return float(sec_table[i]["ts_sec"])
        f = (target - d0) / (d1 - d0)
        return float(sec_table[i - 1]["ts_sec"]) + f * float(sec_table[i]["ts_sec"] - sec_table[i - 1]["ts_sec"])

    km = int(total // 1000.0)
    prev = time_at(0.0)
    best = None
    for k in range(1, km + 1):
        t = time_at(k * 1000.0)
        dur = t - prev
        prev = t
        if 120.0 <= dur <= 1200.0:
            if best is None or dur < best:
                best = dur
    return best


def compute_summary(sec_table, caps):
    """Whole-activity summary metrics with the unified definitions (see module docstring)."""
    n = len(sec_table)
    total_km = sec_table[-1]["dist"] / 1000.0
    moving = [r for r in sec_table if r["speed"] > 0.6]
    avg_spd = (sum(r["speed"] for r in moving) / len(moving)) if moving else 0.0
    avg_pace_sec = (1000.0 / avg_spd) if avg_spd > 0.3 else 0.0

    hrs = [r["hr"] for r in sec_table if r["hr"] > 0]
    avg_hr = int(round(sum(hrs) / len(hrs))) if hrs else None
    max_hr = max(hrs) if hrs else None

    cads = [r["cad"] for r in sec_table if r["cad"] > 0]
    avg_cad = int(round(sum(cads) / len(cads))) if cads else None

    pwrs = [r["power"] for r in sec_table if r["power"] > 10]
    avg_power = int(round(sum(pwrs) / len(pwrs))) if pwrs else None

    max_alt = max((r["alt"] for r in sec_table), default=0.0)
    slopes = [r["slope"] for r in sec_table]
    avg_slope = int(round(sum(slopes) / len(slopes))) if slopes else 0

    temps = [r["temp"] for r in sec_table if r["temp"] is not None]
    avg_temp = int(round(sum(temps) / len(temps))) if temps else None

    duration_s = max(0, int(sec_table[-1]["ts_sec"]) - int(sec_table[0]["ts_sec"]))
    fastest_sec = fastest_km_split(sec_table)

    return {
        "total_km": total_km,
        "avg_pace_sec": avg_pace_sec,
        "avg_pace": fmt_pace(avg_pace_sec),
        "avg_hr": avg_hr,
        "max_hr": max_hr,
        "avg_cad": avg_cad,
        "avg_power": avg_power,
        "max_alt": max_alt,
        "avg_slope": avg_slope,
        "avg_temp": avg_temp,
        "duration_s": duration_s,
        "duration": fmt_duration(duration_s),
        "fastest_pace_sec": fastest_sec,
        "fastest_pace": fmt_pace(fastest_sec),
        "has_power": bool(caps.get("has_power")),
        "has_cad": bool(caps.get("has_cad")),
        "has_hr": bool(caps.get("has_hr")),
        "has_temp": bool(caps.get("has_temp")),
    }


# 中文口径表（用于界面提示 / 配置说明 / README）
SUMMARY_DEFS = {
    "distance": ("总距离", "全程累计距离（公里）", "公里"),
    "pace": ("平均配速", "移动时段平均配速（分'秒\"/公里）", "分'秒\"/公里"),
    "hr": ("平均心率", "全程平均心率（仅统计大于 0 的读数）", "次/分"),
    "cadence": ("平均步频", "全程平均步频", "步/分"),
    "fastest_pace": ("最快配速", "全程最快的整公里分段配速（用时最短的 1 公里；统一称“最快配速”）", "分'秒\"/公里"),
    "max_hr": ("最高心率", "全程记录到的最大心率读数", "次/分"),
    "power": ("平均功率", "全程平均功率；无功率传感器时回落显示平均步频", "瓦"),
    "elevation": ("最高海拔", "全程最高海拔（极值）", "米"),
    "slope": ("平均坡度", "全程平滑后的平均坡度（平均）", "%"),
    "temp": ("平均气温", "全程平均气温（FIT 传感器，平均）", "°C"),
    "weather": ("活动时段天气", "活动时间中点最近的天气采样（15 分钟粒度）+ 城市名", ""),
    "minimap": ("完整轨迹", "完整 GPS 轨迹与终点位置（全部已跑）", ""),
    "totaldist": ("总距离进度条", "起点 0.00 公里、终点总距离，已跑 = 总距离（满条）", "公里"),
    "duration": ("运动时长", "全程总用时（时:分:秒，总计）", ""),
}
