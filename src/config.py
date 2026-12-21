"""User settings & local secrets management for the Radiographer Job Tracker app."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = ROOT / "data" / "settings.json"
SECRETS_PATH = ROOT / "data" / "secrets.json"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "tiers": ["상급종합", "2차대학", "공공·의료원", "일반종합"],
    "regions": [],  # Empty means all regions
    "depts": [],  # Empty means all departments
    "employment_groups": ["정규직", "계약직", "대체"],  # Empty means all
    "disabled_hospitals": [],
    "exclude_keywords": [],
    "interval_minutes": 15,
    "fail_alert_threshold": 3,
    "alert_on_failure": True,
    "alert_on_new_job": True,
    "alert_sound_tiers": ["상급종합", "2차대학"],
    "digest_threshold": 4,
    "local_scan_send_alerts": False,
    "dashboard_url": "",
    "theme": "system",
}

DEFAULT_SECRETS: Dict[str, str] = {
    "telegram_bot_token": "",
    "telegram_chat_id": "",
}


def load_settings() -> Dict[str, Any]:
    data = dict(DEFAULT_SETTINGS)
    if SETTINGS_PATH.exists():
        try:
            loaded = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except Exception:
            pass
    return data


def save_settings(new_settings: Dict[str, Any]) -> Dict[str, Any]:
    merged = load_settings()
    for k in DEFAULT_SETTINGS:
        if k in new_settings:
            merged[k] = new_settings[k]
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_name(f".{SETTINGS_PATH.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, SETTINGS_PATH)
    return merged


def load_secrets() -> Dict[str, str]:
    data = dict(DEFAULT_SECRETS)
    if SECRETS_PATH.exists():
        try:
            loaded = json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                for k in DEFAULT_SECRETS:
                    if isinstance(loaded.get(k), str):
                        data[k] = loaded[k].strip()
        except Exception:
            pass
    # Environment variables override local secrets (for GitHub Actions)
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        data["telegram_bot_token"] = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    if os.environ.get("TELEGRAM_CHAT_ID"):
        data["telegram_chat_id"] = os.environ["TELEGRAM_CHAT_ID"].strip()
    return data


def save_secrets(token: str, chat_id: str) -> Dict[str, str]:
    data = {
        "telegram_bot_token": (token or "").strip(),
        "telegram_chat_id": (chat_id or "").strip(),
    }
    SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SECRETS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(SECRETS_PATH, 0o600)
    except OSError:
        pass
    return data


def employment_group_of(emp_type: str, sub: str = "") -> str:
    if "대체" in (sub or ""):
        return "대체"
    if emp_type == "정규직":
        return "정규직"
    return "계약직"


def job_matches_settings(job: Dict[str, Any], settings: Dict[str, Any]) -> bool:
    """Return True if a job matches the user's configured tracking/alert scope."""
    tiers = settings.get("tiers") or []
    if tiers and job.get("tier") not in tiers:
        return False

    regions = settings.get("regions") or []
    if regions and job.get("region") not in regions:
        return False

    depts = settings.get("depts") or []
    if depts and job.get("dept") not in depts:
        return False

    emp_groups = settings.get("employment_groups") or []
    if emp_groups:
        grp = employment_group_of(job.get("type", ""), job.get("sub", ""))
        if grp not in emp_groups:
            return False

    disabled = set(settings.get("disabled_hospitals") or [])
    if job.get("org") in disabled:
        return False

    ex_kws = [kw.strip().lower() for kw in (settings.get("exclude_keywords") or []) if kw and kw.strip()]
    if ex_kws:
        hay = f"{job.get('org', '')} {job.get('field', '')} {job.get('note', '')}".lower()
        if any(kw in hay for kw in ex_kws):
            return False

    return True
