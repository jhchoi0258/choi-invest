from __future__ import annotations

import json
import os
import base64
import ctypes
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SETTINGS_PATH = DATA_DIR / "app_settings.json"
DPAPI_PREFIX = "dpapi:v1:"
DPAPI_MACHINE_PREFIX = "dpapi-machine:v1:"


def k(value: str) -> str:
    return value.encode("ascii").decode("unicode_escape")


GOLDEN_TIME_SLOTS = ["00:30", "03:30", "07:30", "09:25", "12:15", "16:10"]
LEGACY_FOUR_SLOTS = ["07:30", "12:15", "16:10", "22:00"]


DEFAULT_SETTINGS: dict[str, Any] = {
    "api_keys": {
        "fred": "",
        "opendart": "",
        "ecos": "",
        "naver_client_id": "",
        "naver_client_secret": "",
        "newsapi": "",
        "finnhub": "",
        "gemini": "",
        "openai": "",
        "krx": "",
        "data_go_kr": "",
        "kis_app_key": "",
        "kis_app_secret": "",
        "kis_account_no": "",
        "alpha_vantage": "",
        "telegram_bot_token": "",
        "telegram_chat_id": "",
    },
    "analysis": {
        "ai_provider": "auto",
        "gemini_model": "gemini-3.5-flash-lite",
        "openai_model": "gpt-5.6-terra",
    },
    "alerts": {
        "telegram_briefing": True,
        "crisis_threshold": 48.0,
        "holding_stop_loss_pct": -7.0,
    },
    "scheduler": {
        "time": "07:30",
        "times": list(GOLDEN_TIME_SLOTS),
        "auto_catchup": True,
        "catchup_max_age_hours": 6,
        "quick_quote_interval_minutes": 30,
    },
}


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data: bytes) -> tuple[_DataBlob, Any]:
    buffer = ctypes.create_string_buffer(data)
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer


def protect_secret(value: str) -> str:
    """Encrypt a secret for the current Windows user with DPAPI."""
    if not value:
        return ""
    if os.name != "nt":
        raise RuntimeError("API 키 보호 저장은 Windows에서만 지원합니다.")
    source, source_buffer = _blob(value.encode("utf-8"))
    output = _DataBlob()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptProtectData(
        ctypes.byref(source), "InvestmentDirectionDashboard", None, None, None, 4,
        ctypes.byref(output),
    )
    _ = source_buffer
    if not ok:
        raise ctypes.WinError()
    try:
        encrypted = ctypes.string_at(output.pbData, output.cbData)
        return DPAPI_MACHINE_PREFIX + base64.b64encode(encrypted).decode("ascii")
    finally:
        kernel32.LocalFree(output.pbData)


def unprotect_secret(value: str) -> str:
    if not value:
        return ""
    if not value.startswith((DPAPI_PREFIX, DPAPI_MACHINE_PREFIX)):
        return value
    if os.name != "nt":
        return ""
    try:
        prefix = DPAPI_MACHINE_PREFIX if value.startswith(DPAPI_MACHINE_PREFIX) else DPAPI_PREFIX
        encrypted = base64.b64decode(value[len(prefix):])
        source, source_buffer = _blob(encrypted)
        output = _DataBlob()
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(source), None, None, None, None, 0, ctypes.byref(output)
        )
        _ = source_buffer
        if not ok:
            return ""
        try:
            return ctypes.string_at(output.pbData, output.cbData).decode("utf-8")
        finally:
            kernel32.LocalFree(output.pbData)
    except (ValueError, OSError):
        return ""


def load_settings() -> dict[str, Any]:
    if not SETTINGS_PATH.exists():
        return json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        saved = {}
    merged = json.loads(json.dumps(DEFAULT_SETTINGS))
    for section, values in saved.items():
        if section in {"api_keys", "api_keys_encrypted"}:
            continue
        if isinstance(values, dict) and isinstance(merged.get(section), dict):
            merged[section].update(values)
        else:
            merged[section] = values
    encrypted = saved.get("api_keys_encrypted", {})
    plain = saved.get("api_keys", {})
    for key in merged["api_keys"]:
        protected = encrypted.get(key, "") if isinstance(encrypted, dict) else ""
        legacy = plain.get(key, "") if isinstance(plain, dict) else ""
        merged["api_keys"][key] = unprotect_secret(protected) if protected else str(legacy or "")
    # Auto-upgrade deprecated 2.5 Gemini models to 3.5-flash-lite
    if merged.get("analysis", {}).get("gemini_model") in {"gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro", ""}:
        merged.setdefault("analysis", {})["gemini_model"] = "gemini-3.5-flash-lite"
    # Auto-upgrade legacy 4-slot default schedule to 6-slot KR/US golden-time schedule
    if merged.get("scheduler", {}).get("times") == LEGACY_FOUR_SLOTS:
        merged.setdefault("scheduler", {})["times"] = list(GOLDEN_TIME_SLOTS)
    if any(plain.values()) and os.name == "nt":
        try:
            save_settings(merged)
        except (OSError, RuntimeError):
            pass
    return merged


def save_settings(settings: dict[str, Any]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    payload = {key: value for key, value in settings.items() if key != "api_keys"}
    payload["api_keys_encrypted"] = {
        key: protect_secret(str(value).strip()) if value else ""
        for key, value in settings.get("api_keys", {}).items()
    }
    temporary = SETTINGS_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(SETTINGS_PATH)


def update_api_keys(
    fred: str | None = None,
    opendart: str | None = None,
    ecos: str | None = None,
    naver_client_id: str | None = None,
    naver_client_secret: str | None = None,
    newsapi: str | None = None,
    finnhub: str | None = None,
    openai: str | None = None,
    krx: str | None = None,
    data_go_kr: str | None = None,
    kis_app_key: str | None = None,
    kis_app_secret: str | None = None,
    alpha_vantage: str | None = None,
    openai_model: str | None = None,
    clear_keys: list[str] | None = None,
    gemini: str | None = None,
    gemini_model: str | None = None,
    ai_provider: str | None = None,
    kis_account_no: str | None = None,
    telegram_bot_token: str | None = None,
    telegram_chat_id: str | None = None,
    telegram_briefing: bool | None = None,
) -> dict[str, Any]:
    settings = load_settings()
    api_keys = settings.setdefault("api_keys", {})
    for key in clear_keys or []:
        if key in api_keys:
            api_keys[key] = ""
    if fred:
        api_keys["fred"] = fred.strip()
    if opendart:
        api_keys["opendart"] = opendart.strip()
    if ecos:
        api_keys["ecos"] = ecos.strip()
    if naver_client_id:
        api_keys["naver_client_id"] = naver_client_id.strip()
    if naver_client_secret:
        api_keys["naver_client_secret"] = naver_client_secret.strip()
    if newsapi:
        api_keys["newsapi"] = newsapi.strip()
    if finnhub:
        api_keys["finnhub"] = finnhub.strip()
    if openai:
        api_keys["openai"] = openai.strip()
    if krx:
        api_keys["krx"] = krx.strip()
    if data_go_kr:
        api_keys["data_go_kr"] = data_go_kr.strip()
    if kis_app_key:
        api_keys["kis_app_key"] = kis_app_key.strip()
    if kis_app_secret:
        api_keys["kis_app_secret"] = kis_app_secret.strip()
    if alpha_vantage:
        api_keys["alpha_vantage"] = alpha_vantage.strip()
    if gemini:
        api_keys["gemini"] = gemini.strip()
    if kis_account_no:
        api_keys["kis_account_no"] = kis_account_no.strip()
    if telegram_bot_token:
        api_keys["telegram_bot_token"] = telegram_bot_token.strip()
    if telegram_chat_id:
        api_keys["telegram_chat_id"] = telegram_chat_id.strip()
    if openai_model:
        settings.setdefault("analysis", {})["openai_model"] = openai_model.strip()
    if gemini_model:
        settings.setdefault("analysis", {})["gemini_model"] = gemini_model.strip()
    if ai_provider in {"auto", "gemini", "openai"}:
        settings.setdefault("analysis", {})["ai_provider"] = ai_provider
    if telegram_briefing is not None:
        settings.setdefault("alerts", {})["telegram_briefing"] = bool(telegram_briefing)
    save_settings(settings)
    return settings


def normalize_schedule_times(raw: str | list[str] | None) -> list[str]:
    import re as _re

    default_slots = list(GOLDEN_TIME_SLOTS)
    if not raw:
        return default_slots
    tokens = raw if isinstance(raw, list) else _re.split(r"[,;\s]+", str(raw).strip())
    valid: list[str] = []
    for tok in tokens:
        m = _re.fullmatch(r"(\d{1,2}):(\d{2})", str(tok).strip())
        if not m:
            continue
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            slot = f"{hh:02d}:{mm:02d}"
            if slot not in valid:
                valid.append(slot)
    return sorted(valid)[:8] if valid else default_slots


def update_schedule_time(
    schedule_time: str,
    *,
    auto_catchup: bool | None = None,
    quick_interval_minutes: int | None = None,
) -> dict[str, Any]:
    settings = load_settings()
    sched = settings.setdefault("scheduler", {})
    slots = normalize_schedule_times(schedule_time)
    sched["times"] = slots
    sched["time"] = slots[0]
    if auto_catchup is not None:
        sched["auto_catchup"] = bool(auto_catchup)
    if quick_interval_minutes is not None:
        sched["quick_quote_interval_minutes"] = max(0, min(240, int(quick_interval_minutes)))
    save_settings(settings)
    return settings


def get_api_key(name: str) -> str:
    settings = load_settings()
    saved = settings.get("api_keys", {}).get(name.lower(), "")
    if saved:
        return saved
    env_names = {
        "fred": "FRED_API_KEY",
        "opendart": "OPENDART_API_KEY",
        "ecos": "ECOS_API_KEY",
        "naver_client_id": "NAVER_CLIENT_ID",
        "naver_client_secret": "NAVER_CLIENT_SECRET",
        "newsapi": "NEWSAPI_KEY",
        "finnhub": "FINNHUB_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "openai": "OPENAI_API_KEY",
        "krx": "KRX_API_KEY",
        "data_go_kr": "DATA_GO_KR_API_KEY",
        "kis_app_key": "KIS_APP_KEY",
        "kis_app_secret": "KIS_APP_SECRET",
        "kis_account_no": "KIS_ACCOUNT_NO",
        "alpha_vantage": "ALPHA_VANTAGE_API_KEY",
        "telegram_bot_token": "TELEGRAM_BOT_TOKEN",
        "telegram_chat_id": "TELEGRAM_CHAT_ID",
    }
    return os.getenv(env_names.get(name.lower(), ""), "")


def api_key_status() -> dict[str, str]:
    keys = load_settings().get("api_keys", {})
    stored = k("\\uc800\\uc7a5\\ub428(\\uc554\\ud638\\ud654)")
    missing = k("\\ubbf8\\uc800\\uc7a5")
    return {
        key: stored if keys.get(key) else missing for key in DEFAULT_SETTINGS["api_keys"]
    }


def public_settings() -> dict[str, Any]:
    settings = load_settings()
    return {
        "analysis": dict(settings.get("analysis", {})),
        "scheduler": dict(settings.get("scheduler", {})),
        "alerts": dict(settings.get("alerts", {})),
        "api_key_status": api_key_status(),
    }
