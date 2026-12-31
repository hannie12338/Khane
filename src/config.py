"""User settings & local secrets management for the Radiographer Job Tracker app."""
from __future__ import annotations

import os
from typing import Any, Dict

from .storage import ROOT, load_json, save_json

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
    "alert_on_alt_job": False,
    "alert_alt_keywords": ["국민건강보험", "건강보험심사평가원", "관세청", "군무원", "한국수력원자력", "한수원", "원자력", "근로복지공단", "건강관리협회", "사내의원"],
    "alert_sound_tiers": ["상급종합", "2차대학"],
    "digest_threshold": 4,
    "local_scan_send_alerts": False,
    "dashboard_url": "",
    "theme": "system",
    "job_tier_multi": True,
}

DEFAULT_SECRETS: Dict[str, str] = {
    "telegram_bot_token": "",
    "telegram_chat_id": "",
}


def load_settings() -> Dict[str, Any]:
    data = dict(DEFAULT_SETTINGS)
    loaded = load_json(SETTINGS_PATH, {})
    if isinstance(loaded, dict):
        data.update(loaded)
    return data


def save_settings(new_settings: Dict[str, Any]) -> Dict[str, Any]:
    merged = load_settings()
    for k in DEFAULT_SETTINGS:
        if k in new_settings:
            merged[k] = new_settings[k]
    save_json(SETTINGS_PATH, merged)
    return merged


def load_secrets() -> Dict[str, str]:
    data = dict(DEFAULT_SECRETS)
    loaded = load_json(SECRETS_PATH, {})
    if isinstance(loaded, dict):
        for k in DEFAULT_SECRETS:
            if isinstance(loaded.get(k), str):
                data[k] = loaded[k].strip()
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
    save_json(SECRETS_PATH, data, chmod_mode=0o600)
    return data


def employment_group_of(emp_type: str, sub: str = "") -> str:
    if "대체" in (sub or ""):
        return "대체"
    if (emp_type or "").startswith("정규직"):  # '정규직·계약직' 포함
        return "정규직"
    return "계약직"


def job_matches_settings(job: Dict[str, Any], settings: Dict[str, Any]) -> bool:
    """Return True if a job matches the user's configured tracking/alert scope."""
    ex_kws = [kw.strip().lower() for kw in (settings.get("exclude_keywords") or []) if kw and kw.strip()]
    if ex_kws:
        hay = f"{job.get('org', '')} {job.get('field', '')} {job.get('note', '')}".lower()
        if any(kw in hay for kw in ex_kws):
            return False

    # '의원·로컬' is always kept for silent salary benchmarking & browsing (never alerts)
    if job.get("tier") == "의원·로컬":
        return True
    tiers = settings.get("tiers") or []
    if tiers and job.get("tier") != "동물병원" and job.get("tier") not in tiers:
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

    return True
