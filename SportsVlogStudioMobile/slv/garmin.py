"""Garmin Connect integration (direct login, activity list, FIT download).

Uses the community `garminconnect` package (supports China region via is_cn=True).
Login tokens are cached under %LOCALAPPDATA%/SportsVlogStudio so the next launch
can reuse the session without re-entering the password.
"""

import io
import os
import zipfile

from .fitcore import app_data_dir


class GarminError(Exception):
    pass


def token_path(is_cn):
    d = app_data_dir()
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return os.path.join(d, "garmin_tokens_cn.json" if is_cn else "garmin_tokens_global.json")


def has_saved_login(is_cn=False):
    try:
        p = token_path(is_cn)
        return os.path.isfile(p) and os.path.getsize(p) > 16
    except Exception:
        return False


def clear_saved_login(is_cn=None):
    targets = [is_cn] if is_cn is not None else [True, False]
    for cn in targets:
        try:
            p = token_path(cn)
            if os.path.exists(p):
                os.remove(p)
        except Exception:
            pass


def _import():
    try:
        import garminconnect  # noqa: F401
        from garminconnect import Garmin
        return Garmin
    except Exception as exc:  # pragma: no cover
        raise GarminError(f"未安装 garminconnect 依赖：{exc}")


def connect(email, password, is_cn=False, prompt_mfa=None):
    """Login (or resume from saved token). Returns a logged-in Garmin client."""
    Garmin = _import()
    if not email:
        raise GarminError("请输入 Garmin 账号邮箱。")
    client = Garmin(email.strip(), password or "", is_cn=bool(is_cn), prompt_mfa=prompt_mfa)
    try:
        status, state = client.login(tokenstore=token_path(is_cn))
    except Exception as exc:
        raise GarminError(f"Garmin 登录失败：{exc}")
    if status == "needs_mfa" and state is not None:
        # prompt_mfa callback was not supplied: surface a clear message
        raise GarminError("该账号需要两步验证码，请重新登录并填写验证码。")
    # Make sure the session tokens really hit disk so the next launch can resume.
    try:
        tp = token_path(is_cn)
        if not has_saved_login(is_cn):
            client.client.dump(tp)
    except Exception:
        pass
    return client


def resume(email="", is_cn=False, prompt_mfa=None):
    """Reuse the cached login session (no password). Raises GarminError if it cannot."""
    Garmin = _import()
    tp = token_path(is_cn)
    if not has_saved_login(is_cn):
        raise GarminError("还没有保存的登录信息")
    client = Garmin((email or "").strip(), "", is_cn=bool(is_cn), prompt_mfa=prompt_mfa)
    try:
        status, state = client.login(tokenstore=tp)
    except Exception as exc:
        raise GarminError(f"已保存的登录已失效，请重新登录：{str(exc)[:160]}")
    if status == "needs_mfa" and state is not None:
        raise GarminError("该账号需要两步验证，请重新登录。")
    return client


def list_activities(client, limit=20):
    try:
        acts = client.get_activities(0, int(limit))
    except Exception as exc:
        raise GarminError(f"读取 Garmin 活动列表失败：{exc}")
    out = []
    for a in acts or []:
        try:
            atype = a.get("activityType") or {}
            out.append({
                "id": str(a.get("activityId")),
                "name": a.get("activityName") or "Garmin 活动",
                "type": atype.get("typeKey", "") if isinstance(atype, dict) else str(atype),
                "start_local": (a.get("startTimeLocal") or "")[:16].replace("T", " "),
                "distance_km": round(float(a.get("distance") or 0.0) / 1000.0, 2),
                "duration_s": float(a.get("duration") or 0.0),
            })
        except Exception:
            continue
    return out


def _extract_fit(data, activity_id):
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            fit_names = [n for n in names if n.lower().endswith(".fit")]
            if not fit_names:
                raise GarminError("Garmin 返回的文件中没有 .fit（该活动可能只提供 GPX/TCX）。")
            fn = fit_names[0]
            return os.path.basename(fn), z.read(fn)
    if len(data) > 12 and data[8:12] == b".FIT":
        return f"garmin_{activity_id}.fit", data
    raise GarminError("Garmin 返回了无法识别的文件格式。")


def download_fit(client, activity_id):
    """Download the original FIT for an activity -> (filename, bytes)."""
    Garmin = _import()
    try:
        fmt = Garmin.ActivityDownloadFormat.ORIGINAL
    except Exception:
        fmt = 1
    try:
        data = client.download_activity(str(activity_id), fmt)
    except Exception as exc:
        raise GarminError(f"下载 FIT 失败：{exc}")
    if not data:
        raise GarminError("下载 FIT 失败：返回内容为空。")
    return _extract_fit(data, activity_id)
