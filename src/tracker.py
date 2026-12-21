#!/usr/bin/env python3
"""Main parallel tracker engine: scrapes hospitals per user settings, updates dashboard JSON & state, sends Telegram alerts."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.adapters import RawJob, enrich_job_deadline, scrape_portal
from src.classifier import (
    classify_dept,
    classify_employment,
    days_left,
    is_radiographer_job,
    kst_now_str,
    make_job_id,
)
from src.config import job_matches_settings, load_secrets, load_settings
from src.notifier import TelegramNotifier

HOSPITALS_PATH = ROOT / "data" / "hospitals.json"
STATE_PATH = ROOT / "data" / "state.json"
DOCS_JOBS_PATH = ROOT / "docs" / "jobs.json"

MAX_WORKERS = int(os.environ.get("TRACKER_WORKERS", "12"))


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def attribute_hospital(portal: Dict[str, Any], raw: RawJob) -> Dict[str, Any]:
    """Match a posting on a multi-hospital portal (e.g. YUHS, KUMC, CMC) to its specific hospital."""
    hospitals = portal["hospitals"]
    if len(hospitals) == 1:
        return hospitals[0]

    haystack = f"{raw.title} {raw.extra_text}"
    haystack_compact = "".join(haystack.split())
    default_name = portal.get("default_hospital")
    ordered = sorted(hospitals, key=lambda h: 1 if h["name"] == default_name else 0)
    for h in ordered:
        for kw in h.get("match") or []:
            if kw and (kw in haystack or kw in haystack_compact):
                return h
    for h in hospitals:
        if h["name"] == default_name:
            return h
    return hospitals[0]


def is_hospital_active(hosp: Dict[str, Any], settings: Dict[str, Any], is_aggregator: bool = False) -> bool:
    tiers = settings.get("tiers") or []
    if is_aggregator:
        # Aggregator portals cover 공공·의료원 / 일반종합 (and Alio also covers some 2차대학 like 제주대병원)
        if hosp.get("tier") == "일반종합":
            return (not tiers) or ("일반종합" in tiers) or ("공공·의료원" in tiers)
        if hosp.get("tier") == "공공·의료원":
            return (not tiers) or ("공공·의료원" in tiers)
    if tiers and hosp.get("tier") not in tiers:
        return False
    regions = settings.get("regions") or []
    if regions and not is_aggregator and hosp.get("region") not in regions:
        return False
    disabled = set(settings.get("disabled_hospitals") or [])
    if hosp.get("name") in disabled:
        return False
    return True


def run_portal(portal: Dict[str, Any]) -> Tuple[str, List[RawJob], str, float]:
    t0 = time.monotonic()
    try:
        items = scrape_portal(portal)
        return portal["id"], items, "", round(time.monotonic() - t0, 2)
    except Exception as e:
        return portal["id"], [], f"{type(e).__name__}: {e}", round(time.monotonic() - t0, 2)


def run_scan(
    *,
    dry_run: bool = False,
    daily_summary: bool = False,
    write_docs: bool = True,
) -> Dict[str, Any]:
    config = load_json(HOSPITALS_PATH, {})
    portals: List[Dict[str, Any]] = config.get("portals", [])
    settings = load_settings()
    secrets = load_secrets()

    fail_threshold = int(
        os.environ.get("FAIL_ALERT_THRESHOLD") or settings.get("fail_alert_threshold") or 3
    )

    state: Dict[str, Any] = load_json(
        STATE_PATH,
        {"initialized": False, "seen_jobs": {}, "portal_health": {}, "last_run": ""},
    )

    now_str = kst_now_str()

    # Map known hospital base names -> true tier (e.g. 동아대학교의료원 -> 상급종합, 영남대학교의료원 -> 상급종합)
    known_tier_map: Dict[str, str] = {}
    for p in portals:
        if not p.get("is_aggregator"):
            for h in p["hospitals"]:
                n = h["name"].replace(" ", "")
                for variant in (n, n.replace("대학교", "대"), n.replace("병원", "의료원"), n.replace("대학교병원", "대학교의료원"), n.replace("대학교병원", "대의료원")):
                    if len(variant) >= 4:
                        known_tier_map[variant] = h["tier"]

    direct_open_orgs: set = set()

    # Determine which portals have at least one active hospital under current settings
    active_portals = [
        p for p in portals if any(is_hospital_active(h, settings, bool(p.get("is_aggregator"))) for h in p["hospitals"])
    ]
    active_hosp_count = sum(
        1 for p in portals for h in p["hospitals"] if is_hospital_active(h, settings, bool(p.get("is_aggregator")))
    )
    print(f"[{now_str}] Scanning {len(active_portals)} active portals ({active_hosp_count} targets)...")

    results: Dict[str, Tuple[List[RawJob], str, float]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futs = {pool.submit(run_portal, p): p["id"] for p in active_portals}
        for fut in concurrent.futures.as_completed(futs):
            pid, items, err, elapsed = fut.result()
            results[pid] = (items, err, elapsed)

    seen_jobs: Dict[str, Any] = state.get("seen_jobs", {})
    portal_health: Dict[str, Any] = state.get("portal_health", {})

    all_rad_jobs: List[Dict[str, Any]] = []
    new_jobs: List[Dict[str, Any]] = []
    newly_failed_portals: List[Dict[str, Any]] = []
    recovered_portals: List[Dict[str, Any]] = []
    hospital_statuses: List[Dict[str, Any]] = []

    seen_in_run = set()

    for portal in portals:
        pid = portal["id"]
        if pid not in results:
            # Portal skipped because user disabled all its hospitals (e.g. only 3rd-tier selected)
            for h in portal["hospitals"]:
                hospital_statuses.append(
                    {
                        "name": h["name"],
                        "tier": h["tier"],
                        "region": h["region"],
                        "place": h["place"],
                        "portal_id": pid,
                        "adapter": portal.get("adapter", ""),
                        "site": portal["site_url"],
                        "status": "paused",
                        "active": False,
                        "consecutive_failures": 0,
                        "last_error": "",
                        "last_checked": now_str,
                        "last_ok": portal_health.get(pid, {}).get("last_ok", ""),
                        "total_scanned": 0,
                        "open_rad_jobs": 0,
                    }
                )
            continue

        raw_items, err, elapsed = results[pid]
        prev_h = portal_health.get(pid, {"consecutive_failures": 0, "alerted": False, "last_ok": ""})
        portal_rad_by_hosp: Dict[str, int] = {}

        if err:
            fails = int(prev_h.get("consecutive_failures", 0)) + 1
            alerted = bool(prev_h.get("alerted", False))
            if fails >= fail_threshold and not alerted:
                newly_failed_portals.append(
                    {
                        "id": pid,
                        "hospitals": [h["name"] for h in portal["hospitals"] if is_hospital_active(h, settings)],
                        "consecutive_failures": fails,
                        "error": err,
                        "site_url": portal["site_url"],
                    }
                )
                alerted = True
            portal_health[pid] = {
                "status": "error",
                "consecutive_failures": fails,
                "alerted": alerted,
                "last_error": err,
                "last_checked": now_str,
                "last_ok": prev_h.get("last_ok", ""),
                "total_scanned": 0,
                "elapsed_sec": elapsed,
            }
        else:
            if prev_h.get("alerted"):
                recovered_portals.append(
                    {"id": pid, "hospitals": [h["name"] for h in portal["hospitals"] if is_hospital_active(h, settings)]}
                )
            portal_health[pid] = {
                "status": "ok",
                "consecutive_failures": 0,
                "alerted": False,
                "last_error": "",
                "last_checked": now_str,
                "last_ok": now_str,
                "total_scanned": len(raw_items),
                "elapsed_sec": elapsed,
            }

            for raw in raw_items:
                if not is_radiographer_job(raw.title, raw.extra_text):
                    continue
                is_agg = bool(portal.get("is_aggregator"))
                hosp = attribute_hospital(portal, raw)

                org_name = raw.org_override or hosp["name"]
                tier_val = raw.tier_override or hosp["tier"]
                region_val = raw.region_override or hosp["region"]
                place_val = raw.place_override or hosp["place"]

                # When an aggregator finds a hospital, inherit true tier if known and skip only if direct portal already found open jobs for it
                if is_agg:
                    org_compact = org_name.replace(" ", "").replace("대학교", "대")
                    for k_name, k_tier in known_tier_map.items():
                        if k_name in org_compact or org_compact in k_name:
                            tier_val = k_tier
                            break
                    if any(dk in org_compact or org_compact in dk for dk in direct_open_orgs if len(dk) >= 4):
                        continue

                dl_left = days_left(raw.deadline)
                is_closed = raw.closed or (dl_left is not None and dl_left < 0)

                jid = make_job_id(pid, raw.url, raw.title)
                if jid in seen_in_run:
                    continue
                seen_in_run.add(jid)

                emp_type, sub = classify_employment(raw.title, raw.note or raw.extra_text)
                dept = classify_dept(raw.title, raw.note or raw.extra_text)

                job_obj = {
                    "id": jid,
                    "org": org_name,
                    "tier": tier_val,
                    "region": region_val,
                    "place": place_val,
                    "field": raw.title,
                    "dept": dept,
                    "type": emp_type,
                    "sub": sub,
                    "start": raw.start or now_str[:10],
                    "deadline": raw.deadline or "",
                    "closed": is_closed,
                    "note": raw.note,
                    "url": raw.url,
                    "site": portal["site_url"],
                    "first_seen": seen_jobs.get(jid, {}).get("first_seen", now_str),
                }

                if not job_matches_settings(job_obj, settings):
                    continue

                all_rad_jobs.append(job_obj)
                if not is_closed:
                    count_key = hosp["name"] if is_agg else org_name
                    portal_rad_by_hosp[count_key] = portal_rad_by_hosp.get(count_key, 0) + 1
                    if not is_agg:
                        nc = org_name.replace(" ", "").replace("대학교", "대")
                        direct_open_orgs.add(nc)
                        direct_open_orgs.add(nc.replace("병원", "의료원"))
                    if jid not in seen_jobs:
                        new_jobs.append(job_obj)

                seen_jobs[jid] = {
                    "org": org_name,
                    "field": raw.title,
                    "deadline": raw.deadline or "",
                    "first_seen": job_obj["first_seen"],
                    "last_seen": now_str,
                }

        ph = portal_health[pid]
        for h in portal["hospitals"]:
            active = is_hospital_active(h, settings, bool(portal.get("is_aggregator")))
            hospital_statuses.append(
                {
                    "name": h["name"],
                    "tier": h["tier"],
                    "region": h["region"],
                    "place": h["place"],
                    "portal_id": pid,
                    "adapter": portal.get("adapter", ""),
                    "site": portal["site_url"],
                    "status": ph["status"] if active else "paused",
                    "active": active,
                    "consecutive_failures": ph["consecutive_failures"] if active else 0,
                    "last_error": ph["last_error"] if active else "",
                    "last_checked": ph["last_checked"],
                    "last_ok": ph["last_ok"],
                    "total_scanned": ph["total_scanned"] if active else 0,
                    "open_rad_jobs": portal_rad_by_hosp.get(h["name"], 0) if active else 0,
                }
            )

    # Enrich missing deadlines by fetching detail pages in parallel (only open jobs without deadline!)
    need_enrich = [j for j in all_rad_jobs if not j.get("closed") and not j.get("deadline") and j.get("url")]
    if need_enrich:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as epool:
            efuts = {epool.submit(enrich_job_deadline, j["url"]): j for j in need_enrich}
            for efut in concurrent.futures.as_completed(efuts):
                j = efuts[efut]
                try:
                    dl, hint, is_cl = efut.result()
                except Exception:
                    continue
                if is_cl:
                    j["closed"] = True
                elif dl:
                    j["deadline"] = dl
                    dl_left = days_left(dl)
                    if dl_left is not None and dl_left < 0:
                        j["closed"] = True
                    if hint and hint not in (j.get("note") or ""):
                        j["note"] = f"{j['note']} · {hint}".strip(" ·")

    tier_rank = {"상급종합": 0, "2차대학": 1, "공공·의료원": 2, "일반종합": 3}

    def sort_key(j: Dict[str, Any]) -> Tuple[int, int, int, int, str, str]:
        closed_flag = 1 if j.get("closed") else 0
        tr = tier_rank.get(j.get("tier", ""), 9)
        dl = j.get("deadline") or ""
        is_ongoing = dl >= "2090-01-01"
        # 0: concrete tracked deadline, 1: ongoing(2099), 2: missing deadline ('공고 확인')
        dl_bucket = 2 if not dl else (1 if is_ongoing else 0)
        # Prefer direct hospital site tracking (0) over portal aggregator (1)
        note = j.get("note") or ""
        src_rank = 1 if ("잡코리아 수집" in note or "인크루트 수집" in note) else 0
        return (closed_flag, tr, dl_bucket, src_rank, dl or "9999-12-31", j["org"])

    all_rad_jobs.sort(key=sort_key)
    open_jobs = [j for j in all_rad_jobs if not j.get("closed")]

    active_statuses = [h for h in hospital_statuses if h["active"]]
    total_active = len(active_statuses)
    ok_hospitals = sum(1 for h in active_statuses if h["status"] == "ok")
    err_hospitals = sum(1 for h in active_statuses if h["status"] == "error")

    print(
        f"Done! Active Hospitals: {ok_hospitals}/{total_active} OK ({err_hospitals} error) | "
        f"Radiographer jobs: {len(open_jobs)} open, {len(all_rad_jobs)} total, {len(new_jobs)} new"
    )

    docs_payload = {
        "updated": now_str,
        "summary": {
            "total_hospitals": len(hospital_statuses),
            "active_hospitals": total_active,
            "tertiary_hospitals": sum(1 for h in hospital_statuses if h["tier"] == "상급종합"),
            "secondary_hospitals": sum(1 for h in hospital_statuses if h["tier"] == "2차대학"),
            "ok_hospitals": ok_hospitals,
            "error_hospitals": err_hospitals,
            "open_jobs": len(open_jobs),
            "new_jobs": len(new_jobs),
        },
        "settings": {
            "tiers": settings.get("tiers", []),
            "regions": settings.get("regions", []),
            "depts": settings.get("depts", []),
            "employment_groups": settings.get("employment_groups", []),
        },
        "jobs": all_rad_jobs,
        "hospitals": hospital_statuses,
    }

    if not dry_run or write_docs:
        save_json(DOCS_JOBS_PATH, docs_payload)

    notifier = TelegramNotifier(
        token=secrets.get("telegram_bot_token"),
        chat_id=secrets.get("telegram_chat_id"),
        dashboard_url=settings.get("dashboard_url") or os.environ.get("DASHBOARD_URL", ""),
    )
    was_initialized = bool(state.get("initialized"))
    alert_on_first = os.environ.get("ALERT_ON_FIRST_RUN", "").lower() in ("1", "true", "yes")

    alerts_sent = 0
    if not dry_run:
        if settings.get("alert_on_new_job", True):
            if not was_initialized and not alert_on_first:
                if notifier.notify_first_run_summary(open_jobs, total_active, ok_hospitals):
                    alerts_sent += 1
            else:
                for j in new_jobs:
                    if notifier.notify_new_job(j):
                        alerts_sent += 1

        if settings.get("alert_on_failure", True):
            if newly_failed_portals and notifier.notify_failures(newly_failed_portals):
                alerts_sent += 1
            if recovered_portals and notifier.notify_recoveries(recovered_portals):
                alerts_sent += 1

        if daily_summary:
            if notifier.notify_daily_summary(open_jobs, total_active, ok_hospitals, err_hospitals):
                alerts_sent += 1

        state["initialized"] = True
        state["last_run"] = now_str
        state["seen_jobs"] = seen_jobs
        state["portal_health"] = portal_health
        save_json(STATE_PATH, state)

    docs_payload["alerts_sent"] = alerts_sent
    return docs_payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Korean Radiographer Hospital Job Tracker")
    parser.add_argument("--dry-run", action="store_true", help="Do not send Telegram alerts or overwrite state.json")
    parser.add_argument("--daily-summary", action="store_true", help="Send daily Telegram summary")
    parser.add_argument("--write-docs", action="store_true", help="Write docs/jobs.json even in dry-run mode")
    args = parser.parse_args()
    run_scan(dry_run=args.dry_run, daily_summary=args.daily_summary, write_docs=args.write_docs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
