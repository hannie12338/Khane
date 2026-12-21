#!/usr/bin/env python3
"""Main parallel tracker engine: 15-min fast hospital scans + 24h daily deep clinic/aggregator sweep."""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import fcntl
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.adapters import RawJob, _classify_aggregator_org, enrich_job_deadline, scrape_portal
from src.classifier import (
    KST,
    classify_dept,
    classify_employment,
    days_left,
    extract_job_specs,
    is_radiographer_job,
    kst_now_str,
    kst_today,
    make_job_id,
)
from src.config import job_matches_settings, load_secrets, load_settings
from src.notifier import TelegramNotifier
from src.storage import HISTORY_PATH, load_bookmarks, load_json, save_json

HOSPITALS_PATH = ROOT / "data" / "hospitals.json"
STATE_PATH = ROOT / "data" / "state.json"
CLINIC_CACHE_PATH = ROOT / "data" / "clinic_cache.json"
LOCK_PATH = ROOT / "data" / ".tracker.lock"
DOCS_JOBS_PATH = ROOT / "docs" / "jobs.json"

MAX_WORKERS = int(os.environ.get("TRACKER_WORKERS", "12"))
CLINIC_TTL_SECONDS = 24 * 3600

_PORTAL_SOURCE_LABELS = {
    "jobkorea_general": "잡코리아",
    "saramin_general": "사람인",
    "incruit_general": "인크루트",
    "medijob_daily": "메디잡",
    "work24_daily": "고용24",
    "nursejob_daily": "널스잡",
    "alio_public": "잡알리오",
}


def _norm_org(name: str) -> str:
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]|\s+", "", name)
    s = re.sub(
        r"의료법인|학교법인|사회복지법인|재단법인|사단법인|"
        r"[가-힣]{1,6}(?:의료재단|유지재단|공익재단|사회복지재단|재단|학원)|"
        r"한국원자력의학원|한국보훈복지의료공단|가톨릭대학교|가톨릭대|한림대학교|한림대|"
        r"인제대학교|인제대|가톨릭관동대학교|차의과학대학교|국립|"
        r"서울특별시|부산광역시|인천광역시|경기도|강원특별자치도|충청북도|충청남도|전라북도|전라남도|경상북도|경상남도|제주특별자치도",
        "",
        s,
    )
    s = s.replace("국민건강보험공단", "국민건강보험").replace("이화여자대학교의과대학부속", "이대").replace("이화여자대", "이대")
    s = s.replace("대학교의과대학부속", "대").replace("대학교부속", "대").replace("대학교병원", "대병원").replace("대학교의료원", "대병원").replace("대학의료원", "대병원")
    return s


def _norm_title_key(title: str) -> str:
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", title)
    t = re.sub(r"[^가-힣a-zA-Z0-9]", "", t).lower()
    return t[:24]


def make_job_fingerprint(org: str, title: str) -> str:
    """Stable content fingerprint immune to URL/crawler changes."""
    return f"{_norm_org(org)}|{_norm_title_key(title)}"


def _build_known_tier_map(portals: List[Dict[str, Any]]) -> Dict[str, str]:
    """Exact canonical name & branch-alias -> true tier map for direct hospital portals."""
    kmap: Dict[str, str] = {}
    for p in portals:
        if not p.get("is_aggregator"):
            for h in p["hospitals"]:
                k = _norm_org(h["name"])
                if k:
                    kmap[k] = h["tier"]
                for m in h.get("match") or []:
                    mk = _norm_org(m)
                    if mk and len(mk) >= 4 and ("병원" in mk or "의료원" in mk or "세브란스" in mk):
                        kmap.setdefault(mk, h["tier"])
    return kmap


def attribute_hospital(portal: Dict[str, Any], raw: RawJob) -> Dict[str, Any]:
    """Match a posting on a multi-hospital portal (e.g. YUHS, KUMC, CMC) to its specific hospital."""
    hospitals = portal["hospitals"]
    if len(hospitals) == 1:
        return hospitals[0]

    kw_pairs: List[Tuple[int, Dict[str, Any], str]] = []
    for h in hospitals:
        for kw in h.get("match") or []:
            if kw:
                kw_pairs.append((len(kw), h, kw))
    kw_pairs.sort(key=lambda x: -x[0])

    title_compact = "".join(raw.title.split())
    for _, h, kw in kw_pairs:
        if kw in raw.title or kw in title_compact:
            return h

    extra_hay = f"{raw.extra_text} {raw.note}"
    extra_compact = "".join(extra_hay.split())
    for _, h, kw in kw_pairs:
        if kw in extra_hay or kw in extra_compact:
            return h

    default_name = portal.get("default_hospital")
    for h in hospitals:
        if h["name"] == default_name:
            return h
    return hospitals[0]


def is_hospital_active(hosp: Dict[str, Any], settings: Dict[str, Any], is_aggregator: bool = False) -> bool:
    tiers = settings.get("tiers") or []
    if is_aggregator:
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


def run_portal(portal: Dict[str, Any], *, deep: bool = False) -> Tuple[str, List[RawJob], str, float]:
    t0 = time.monotonic()
    p_call = {**portal, "_deep": deep}
    try:
        items = scrape_portal(p_call)
        return portal["id"], items, "", round(time.monotonic() - t0, 2)
    except Exception as e:
        return portal["id"], [], f"{type(e).__name__}: {e}", round(time.monotonic() - t0, 2)


def _prune_seen_jobs(seen_jobs: Dict[str, Any], current_open_ids: set) -> Dict[str, Any]:
    cutoff = (kst_today() - dt.timedelta(days=60)).isoformat()
    pruned: Dict[str, Any] = {}
    for jid, info in seen_jobs.items():
        if jid in current_open_ids:
            pruned[jid] = info
            continue
        last_seen = str(info.get("last_seen") or info.get("first_seen") or "")[:10]
        if not last_seen or last_seen >= cutoff:
            pruned[jid] = info
    return pruned


def _prune_seen_fingerprints(seen_fps: Dict[str, str], current_open_fps: set) -> Dict[str, str]:
    cutoff = (kst_today() - dt.timedelta(days=60)).isoformat()
    pruned: Dict[str, str] = {}
    for fp, ts in seen_fps.items():
        if fp in current_open_fps or not ts or str(ts)[:10] >= cutoff:
            pruned[fp] = ts
    return pruned


def _should_run_deep_clinics(
    cache: Dict[str, Any],
    *,
    force: bool = False,
    auto_deep: bool = True,
) -> bool:
    if force:
        return True
    if not auto_deep:
        return False
    synced_ts = float(cache.get("synced_ts") or 0)
    if synced_ts <= 0 or not cache.get("clinic_jobs"):
        return True
    if time.time() - synced_ts >= CLINIC_TTL_SECONDS:
        return True
    kst_now = dt.datetime.now(KST)
    synced_day = str(cache.get("synced_at") or "")[:10]
    if kst_now.hour == 9 and synced_day != kst_now.date().isoformat():
        return True
    return False


def _compute_clinic_stats(clinic_open_jobs: List[Dict[str, Any]], cache: Dict[str, Any]) -> Dict[str, Any]:
    sal_vals = sorted(int(j["salary_est"]) for j in clinic_open_jobs if int(j.get("salary_est") or 0) >= 2000)
    by_region_raw: Dict[str, List[int]] = {}
    src_counts: Dict[str, int] = {}
    for j in clinic_open_jobs:
        est = int(j.get("salary_est") or 0)
        if est >= 2000:
            reg = j.get("region") or "전국"
            if reg != "전국":
                by_region_raw.setdefault(reg, []).append(est)
        note = str(j.get("note") or "")
        for lbl in ("메디잡", "고용24", "널스잡", "사람인", "잡코리아", "인크루트"):
            if lbl in note:
                src_counts[lbl] = src_counts.get(lbl, 0) + 1
                break
    by_region_stats = {
        reg: {"count": len(vals), "avg": int(round(sum(vals) / len(vals), -1))}
        for reg, vals in sorted(by_region_raw.items(), key=lambda kv: -len(kv[1]))
    }
    n_sal = len(sal_vals)
    med_annual = (
        int((sal_vals[n_sal // 2 - 1] + sal_vals[n_sal // 2]) // 2)
        if (n_sal and n_sal % 2 == 0)
        else (int(sal_vals[n_sal // 2]) if n_sal else 0)
    )
    return {
        "total_open": len(clinic_open_jobs),
        "with_salary": n_sal,
        "avg_annual": int(round(sum(sal_vals) / n_sal, -1)) if n_sal else 0,
        "median_annual": med_annual,
        "min_annual": int(sal_vals[0]) if n_sal else 0,
        "max_annual": int(sal_vals[-1]) if n_sal else 0,
        "by_region": by_region_stats,
        "synced_at": str(cache.get("synced_at") or ""),
        "sources": dict(sorted(src_counts.items(), key=lambda kv: -kv[1])),
    }


def _job_sort_key(j: Dict[str, Any]) -> Tuple[int, int, int, int, str, str]:
    tier_rank = {"상급종합": 0, "2차대학": 1, "공공·의료원": 2, "일반종합": 3, "의원·로컬": 4}
    closed_flag = 1 if j.get("closed") else 0
    tr = tier_rank.get(j.get("tier", ""), 9)
    dl = j.get("deadline") or ""
    dl_bucket = 2 if not dl else (1 if dl >= "2090-01-01" else 0)
    note = j.get("note") or ""
    src_rank = 1 if any(k in note for k in ("잡코리아 수집", "인크루트 수집", "사람인 수집", "메디잡 수집", "고용24 수집", "널스잡 수집")) else 0
    return (closed_flag, tr, dl_bucket, src_rank, dl or "9999-12-31", j["org"])


def _dedup_prefer_salary(jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deduplicate clinic/local jobs by (norm_org, norm_title_key), preferring the copy with salary_est > 0."""
    by_sig: Dict[Tuple[str, str], Dict[str, Any]] = {}
    order: List[Tuple[str, str]] = []
    for j in jobs:
        sig = (_norm_org(j.get("org", "")), _norm_title_key(j.get("field", "")))
        prev = by_sig.get(sig)
        if prev is None:
            by_sig[sig] = j
            order.append(sig)
        else:
            prev_score = (1 if int(prev.get("salary_est") or 0) > 0 else 0, 1 if prev.get("deadline") else 0)
            cur_score = (1 if int(j.get("salary_est") or 0) > 0 else 0, 1 if j.get("deadline") else 0)
            if cur_score > prev_score:
                by_sig[sig] = j
    return [by_sig[s] for s in order]


def _sanitize_cached_job(
    j: Dict[str, Any],
    known_tier_map: Dict[str, str],
    carry_cutoff: str,
) -> Optional[Dict[str, Any]]:
    """Re-validate cached clinic/deep jobs against expiry and updated HIRA general-hospital rules."""
    dl = str(j.get("deadline") or "")
    lf = days_left(dl)
    if j.get("closed") or (lf is not None and lf < 0):
        return None
    if (not dl or dl >= "2090-01-01") and str(j.get("first_seen") or "")[:10] < carry_cutoff:
        return None
    out = dict(j)
    norm_org = _norm_org(out.get("org", ""))
    if norm_org in known_tier_map:
        out["tier"] = known_tier_map[norm_org]
    else:
        re_tier = _classify_aggregator_org(
            out.get("org", ""),
            out.get("field", ""),
            out.get("note", ""),
            region=out.get("region", ""),
            place=out.get("place", ""),
        )
        if re_tier is None:
            return None
        out["tier"] = re_tier
    return out


def run_scan(
    *,
    dry_run: bool = False,
    daily_summary: bool = False,
    write_docs: bool = True,
    deep_clinics: bool = False,
    auto_deep: bool = True,
) -> Dict[str, Any]:
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_PATH.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            return _run_scan_locked(
                dry_run=dry_run,
                daily_summary=daily_summary,
                write_docs=write_docs,
                deep_clinics=deep_clinics,
                auto_deep=auto_deep,
            )
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def run_clinic_sweep(*, write_docs: bool = True) -> Dict[str, Any]:
    """Refresh ONLY daily clinic/deep-aggregator cache & merge cleanly into docs/jobs.json (ZERO Telegram alerts)."""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_PATH.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            return _run_clinic_sweep_locked(write_docs=write_docs)
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _run_clinic_sweep_locked(*, write_docs: bool = True) -> Dict[str, Any]:
    config = load_json(HOSPITALS_PATH, {})
    portals: List[Dict[str, Any]] = config.get("portals", [])
    settings = load_settings()
    known_tier_map = _build_known_tier_map(portals)
    now_str = kst_now_str()
    carry_cutoff = (kst_today() - dt.timedelta(days=14)).isoformat()
    is_github_actions = bool(os.environ.get("GITHUB_ACTIONS"))

    prev_cache = load_json(CLINIC_CACHE_PATH, {})
    prev_clinic_by_id: Dict[str, Dict[str, Any]] = {
        str(j.get("id")): j
        for j in (prev_cache.get("clinic_jobs") or []) + (prev_cache.get("deep_hospital_jobs") or [])
        if isinstance(j, dict) and j.get("id")
    }

    agg_portals = [p for p in portals if p.get("is_aggregator") and p["id"] != "alio_public"]
    print(f"[{now_str}] Deep clinic/aggregator sweep across {len(agg_portals)} portals...")

    results: Dict[str, Tuple[List[RawJob], str, float]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, MAX_WORKERS)) as pool:
        futs = {pool.submit(run_portal, p, deep=True): p["id"] for p in agg_portals}
        for fut in concurrent.futures.as_completed(futs):
            pid, items, err, elapsed = fut.result()
            results[pid] = (items, err, elapsed)

    cache_health: Dict[str, Any] = dict(prev_cache.get("portal_health") or {})
    candidates: List[Dict[str, Any]] = []
    seen_in_run = set()
    kr_failed_pids = set()

    for portal in agg_portals:
        pid = portal["id"]
        raw_items, err, elapsed = results.get(pid, ([], "Not executed", 0.0))
        if err:
            if is_github_actions and portal.get("geo_restricted_kr"):
                kr_failed_pids.add(pid)
                cache_health[pid] = {"status": "kr_only", "count": 0, "elapsed_sec": elapsed, "last_checked": now_str}
            else:
                cache_health[pid] = {"status": "error", "error": err[:160], "count": 0, "elapsed_sec": elapsed, "last_checked": now_str}
            continue
        cache_health[pid] = {"status": "ok" if raw_items else "warning", "count": len(raw_items), "elapsed_sec": elapsed, "last_checked": now_str, "last_ok": now_str}
        for raw in raw_items:
            if not is_radiographer_job(raw.title, raw.extra_text):
                continue
            hosp = attribute_hospital(portal, raw)
            org_name = raw.org_override or hosp["name"]
            tier_val = raw.tier_override or hosp["tier"]
            norm_org = _norm_org(org_name)
            if norm_org in known_tier_map:
                tier_val = known_tier_map[norm_org]
            jid = make_job_id(pid, raw.url, raw.title)
            if jid in seen_in_run:
                continue
            seen_in_run.add(jid)

            emp_type, sub = classify_employment(raw.title, raw.note or raw.extra_text)
            dept = classify_dept(raw.title, raw.note or raw.extra_text)
            specs = extract_job_specs(raw.title, raw.note, raw.extra_text)
            cached = prev_clinic_by_id.get(jid, {})
            deadline_val = raw.deadline or cached.get("deadline") or ""
            salary_val = raw.salary or cached.get("salary") or ""
            salary_est_val = raw.salary_est or int(cached.get("salary_est") or 0)
            note_val = raw.note
            if not raw.deadline and cached.get("deadline") == "2099-12-31" and "채용시" not in note_val:
                note_val = f"{note_val} · 채용시 마감".strip(" ·")

            candidates.append({
                "id": jid,
                "org": org_name,
                "tier": tier_val,
                "region": raw.region_override or hosp["region"],
                "place": raw.place_override or hosp["place"],
                "field": raw.title,
                "dept": dept,
                "type": emp_type,
                "sub": sub,
                "specs": specs,
                "salary": salary_val,
                "salary_est": salary_est_val,
                "start": raw.start or now_str[:10],
                "deadline": deadline_val,
                "closed": raw.closed,
                "note": note_val,
                "url": raw.url,
                "site": portal["site_url"],
                "first_seen": cached.get("first_seen", now_str),
                "_source_portal": pid,
                "_salary_checked": bool(cached.get("_salary_checked") or salary_val),
            })

    # Enrich missing salaries/deadlines for new/unchecked items (cap 60 clinics + 20 general hospitals)
    need_clinic_enrich = [
        j for j in candidates
        if not j["closed"] and j["tier"] == "의원·로컬" and not j.get("salary")
        and not j.get("_salary_checked") and j.get("url")
    ][:60]
    need_gen_enrich = [
        j for j in candidates
        if not j["closed"] and j["tier"] == "일반종합" and (not j.get("deadline") or (not j.get("salary") and not j.get("_salary_checked")))
        and j.get("url")
    ][:20]
    to_enrich = need_clinic_enrich + need_gen_enrich
    if to_enrich:
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as epool:
            efuts = {epool.submit(enrich_job_deadline, j["url"]): j for j in to_enrich}
            for efut in concurrent.futures.as_completed(efuts):
                j = efuts[efut]
                j["_salary_checked"] = True
                try:
                    dl, hint, is_cl, sal_lbl, sal_est = efut.result()
                except Exception:
                    continue
                if sal_lbl and not j.get("salary"):
                    j["salary"] = sal_lbl
                    j["salary_est"] = sal_est
                if is_cl:
                    j["closed"] = True
                elif dl and not j.get("deadline"):
                    j["deadline"] = dl
                    if hint and hint not in (j.get("note") or ""):
                        j["note"] = f"{j['note']} · {hint}".strip(" ·")

    fresh_clinics: List[Dict[str, Any]] = []
    fresh_deep_hosps: List[Dict[str, Any]] = []
    for j in candidates:
        lf = days_left(j["deadline"])
        if j["closed"] or (lf is not None and lf < 0):
            continue
        if j["tier"] == "의원·로컬":
            fresh_clinics.append(j)
        elif j["tier"] in ("일반종합", "공공·의료원", "2차대학", "상급종합"):
            fresh_deep_hosps.append(j)

    # Preserve unexpired jobs from geo_restricted_kr portals that failed on GitHub Actions
    if kr_failed_pids:
        for old in prev_cache.get("clinic_jobs") or []:
            if old.get("_source_portal") in kr_failed_pids:
                san = _sanitize_cached_job(old, known_tier_map, carry_cutoff)
                if san and san.get("tier") == "의원·로컬":
                    fresh_clinics.append(san)
        for old in prev_cache.get("deep_hospital_jobs") or []:
            if old.get("_source_portal") in kr_failed_pids:
                san = _sanitize_cached_job(old, known_tier_map, carry_cutoff)
                if san and san.get("tier") != "의원·로컬":
                    fresh_deep_hosps.append(san)

    fresh_clinics = _dedup_prefer_salary(fresh_clinics)
    fresh_deep_hosps = _dedup_prefer_salary(fresh_deep_hosps)

    cache_payload = {
        "synced_at": now_str,
        "synced_ts": int(time.time()),
        "runner": "gha" if is_github_actions else "local",
        "portal_health": cache_health,
        "clinic_jobs": fresh_clinics,
        "deep_hospital_jobs": fresh_deep_hosps,
    }
    save_json(CLINIC_CACHE_PATH, cache_payload)

    # Merge updated clinics & extra deep general hospitals into existing docs/jobs.json cleanly
    docs = load_json(DOCS_JOBS_PATH, {"updated": now_str, "summary": {}, "jobs": [], "hospitals": []})
    existing_hosp_jobs = [j for j in (docs.get("jobs") or []) if j.get("tier") != "의원·로컬"]
    existing_sigs = {(_norm_org(j.get("org", "")), _norm_title_key(j.get("field", ""))) for j in existing_hosp_jobs}
    existing_dept_sigs = {(_norm_org(j.get("org", "")), j.get("dept", "기타"), "*") for j in existing_hosp_jobs if not j.get("closed")}

    merged_jobs = list(existing_hosp_jobs)
    added_deep_hosps = 0
    for dh in fresh_deep_hosps:
        clean_dh = {k: v for k, v in dh.items() if not k.startswith("_")}
        if not job_matches_settings(clean_dh, settings):
            continue
        sig = (_norm_org(clean_dh["org"]), _norm_title_key(clean_dh["field"]))
        dsig = (_norm_org(clean_dh["org"]), clean_dh.get("dept", "기타"), "*")
        if sig in existing_sigs or dsig in existing_dept_sigs:
            continue
        existing_sigs.add(sig)
        merged_jobs.append(clean_dh)
        added_deep_hosps += 1

    clean_clinics = [{k: v for k, v in cj.items() if not k.startswith("_")} for cj in fresh_clinics]
    merged_jobs.extend(clean_clinics)
    merged_jobs.sort(key=_job_sort_key)

    open_hosps = [j for j in merged_jobs if not j.get("closed") and j.get("tier") != "의원·로컬"]
    clinic_stats = _compute_clinic_stats(clean_clinics, cache_payload)
    docs["jobs"] = merged_jobs
    docs["clinic_stats"] = clinic_stats
    docs.setdefault("summary", {})["open_jobs"] = len(open_hosps)
    docs["summary"]["clinic_open_jobs"] = len(clean_clinics)
    if write_docs:
        save_json(DOCS_JOBS_PATH, docs)

    print(
        f"Clinic sweep done! Clinics: {len(clean_clinics)} open ({clinic_stats['with_salary']} with salary, "
        f"avg {clinic_stats['avg_annual']}만) | Extra general/hospital jobs merged: +{added_deep_hosps}"
    )
    return {"summary": docs["summary"], "clinic_stats": clinic_stats}


def _run_scan_locked(
    *,
    dry_run: bool = False,
    daily_summary: bool = False,
    write_docs: bool = True,
    deep_clinics: bool = False,
    auto_deep: bool = True,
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
    prev_cache: Dict[str, Any] = load_json(CLINIC_CACHE_PATH, {})
    do_deep = _should_run_deep_clinics(prev_cache, force=deep_clinics, auto_deep=auto_deep)

    now_str = kst_now_str()
    known_tier_map = _build_known_tier_map(portals)

    # Always process direct hospital portals strictly before aggregators
    ordered_portals = sorted(portals, key=lambda p: 1 if p.get("is_aggregator") else 0)

    active_portals = []
    for p in ordered_portals:
        if p.get("cadence") == "daily" and not do_deep:
            continue
        if any(is_hospital_active(h, settings, bool(p.get("is_aggregator"))) for h in p["hospitals"]):
            active_portals.append(p)

    active_hosp_count = sum(
        1 for p in active_portals for h in p["hospitals"] if is_hospital_active(h, settings, bool(p.get("is_aggregator")))
    )
    mode_tag = "DEEP+DAILY" if do_deep else "FAST-15M"
    print(f"[{now_str}] [{mode_tag}] Scanning {len(active_portals)} active portals ({active_hosp_count} targets)...")

    results: Dict[str, Tuple[List[RawJob], str, float]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futs = {pool.submit(run_portal, p, deep=do_deep): p["id"] for p in active_portals}
        for fut in concurrent.futures.as_completed(futs):
            pid, items, err, elapsed = fut.result()
            results[pid] = (items, err, elapsed)

    seen_jobs: Dict[str, Any] = dict(state.get("seen_jobs", {}))
    prev_seen_snapshot: Dict[str, Any] = {k: dict(v) for k, v in seen_jobs.items() if isinstance(v, dict)}
    seen_fps: Dict[str, str] = dict(state.get("seen_fingerprints", {}))
    bookmarks = load_bookmarks()
    history: Dict[str, List[Dict[str, Any]]] = load_json(HISTORY_PATH, {})
    if not isinstance(history, dict):
        history = {}
    for info in seen_jobs.values():
        if isinstance(info, dict) and info.get("org") and info.get("field"):
            old_fp = make_job_fingerprint(str(info["org"]), str(info["field"]))
            seen_fps.setdefault(old_fp, str(info.get("last_seen") or info.get("first_seen") or now_str))
    portal_health: Dict[str, Any] = dict(state.get("portal_health", {}))

    prev_clinic_by_id: Dict[str, Dict[str, Any]] = {
        str(j.get("id")): j
        for j in (prev_cache.get("clinic_jobs") or []) + (prev_cache.get("deep_hospital_jobs") or [])
        if isinstance(j, dict) and j.get("id")
    }

    candidates: List[Dict[str, Any]] = []
    newly_failed_portals: List[Dict[str, Any]] = []
    recovered_portals: List[Dict[str, Any]] = []
    seen_in_run = set()
    direct_job_sigs: set = set()
    kr_failed_deep_pids = set()

    prev_docs = load_json(DOCS_JOBS_PATH, {})
    prev_jobs_by_org: Dict[str, List[Dict[str, Any]]] = {}
    for pj in prev_docs.get("jobs") or []:
        if isinstance(pj, dict) and not pj.get("closed"):
            prev_jobs_by_org.setdefault(pj.get("org") or "", []).append(pj)
    is_github_actions = bool(os.environ.get("GITHUB_ACTIONS"))
    geo_carried_jobs: List[Dict[str, Any]] = []
    carry_cutoff = (kst_today() - dt.timedelta(days=14)).isoformat()

    # Phase 1: Collect portal health & candidate radiographer jobs
    for portal in ordered_portals:
        pid = portal["id"]
        is_agg = bool(portal.get("is_aggregator"))
        if pid not in results:
            continue

        raw_items, err, elapsed = results[pid]
        prev_h = portal_health.get(pid, {"consecutive_failures": 0, "alerted": False, "last_ok": ""})

        if err:
            if is_github_actions and portal.get("geo_restricted_kr"):
                if is_agg:
                    kr_failed_deep_pids.add(pid)
                portal_health[pid] = {
                    "status": "kr_only",
                    "consecutive_failures": 0,
                    "alerted": False,
                    "last_error": "해외 IP 차단 (로컬 Mac 앱에서 정상 수집)",
                    "last_checked": now_str,
                    "last_ok": prev_h.get("last_ok", ""),
                    "total_scanned": 0,
                    "elapsed_sec": elapsed,
                }
                if not is_agg:
                    for h in portal["hospitals"]:
                        if not is_hospital_active(h, settings, False):
                            continue
                        for pj in prev_jobs_by_org.get(h["name"], []):
                            if pj.get("site") != portal["site_url"] or not job_matches_settings(pj, settings):
                                continue
                            dl = str(pj.get("deadline") or "")
                            lf = days_left(dl)
                            if (not dl or dl >= "2090-01-01") and str(pj.get("first_seen") or "")[:10] < carry_cutoff:
                                continue
                            if lf is None or lf >= 0:
                                cj = dict(pj)
                                geo_carried_jobs.append(cj)
                                c_org = _norm_org(cj["org"])
                                direct_job_sigs.add((c_org, _norm_title_key(cj["field"])))
                                direct_job_sigs.add((c_org, cj.get("dept", "기타"), "*"))
                continue

            fails = int(prev_h.get("consecutive_failures", 0)) + 1
            alerted = bool(prev_h.get("alerted", False))
            if fails >= fail_threshold and not alerted and portal.get("cadence") != "daily":
                newly_failed_portals.append(
                    {
                        "id": pid,
                        "hospitals": [h["name"] for h in portal["hospitals"] if is_hospital_active(h, settings, is_agg)],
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
            continue

        if prev_h.get("alerted"):
            recovered_portals.append(
                {"id": pid, "hospitals": [h["name"] for h in portal["hospitals"] if is_hospital_active(h, settings, is_agg)]}
            )
        status_val = "ok" if len(raw_items) > 0 else "warning"
        portal_health[pid] = {
            "status": status_val,
            "consecutive_failures": 0,
            "alerted": False,
            "last_error": "" if len(raw_items) > 0 else "목록 0건 (동적 페이지 또는 공고 없음)",
            "last_checked": now_str,
            "last_ok": now_str if len(raw_items) > 0 else prev_h.get("last_ok", ""),
            "total_scanned": len(raw_items),
            "elapsed_sec": elapsed,
        }

        for raw in raw_items:
            if not is_radiographer_job(raw.title, raw.extra_text):
                continue
            hosp = attribute_hospital(portal, raw)
            org_name = raw.org_override or hosp["name"]
            if is_agg and org_name in ("근로복지공단", "한국보훈복지의료공단"):
                m_br = re.search(r"([가-힣]{2,6}(?:보훈)?병원)", raw.title)
                if m_br and m_br.group(1) not in org_name:
                    org_name = f"{org_name} {m_br.group(1)}"
            tier_val = raw.tier_override or hosp["tier"]
            region_val = raw.region_override or hosp["region"]
            place_val = raw.place_override or hosp["place"]

            norm_org = _norm_org(org_name)
            if is_agg and norm_org in known_tier_map:
                tier_val = known_tier_map[norm_org]

            # In fast 15-min runs, skip clinic rows (served cleanly from 24h clinic_cache.json)
            if not do_deep and tier_val == "의원·로컬":
                continue

            jid = make_job_id(pid, raw.url, raw.title)
            if jid in seen_in_run:
                continue
            seen_in_run.add(jid)

            emp_type, sub = classify_employment(raw.title, raw.note or raw.extra_text)
            dept = classify_dept(raw.title, raw.note or raw.extra_text)
            specs = extract_job_specs(raw.title, raw.note, raw.extra_text)

            cached = prev_clinic_by_id.get(jid) if tier_val == "의원·로컬" else seen_jobs.get(jid, {})
            if not isinstance(cached, dict):
                cached = {}
            deadline_val = raw.deadline or cached.get("deadline") or ""
            salary_val = raw.salary or cached.get("salary") or ""
            salary_est_val = raw.salary_est or int(cached.get("salary_est") or 0)
            note_val = raw.note
            if not raw.deadline and cached.get("deadline") == "2099-12-31" and "채용시" not in note_val:
                note_val = f"{note_val} · 채용시 마감".strip(" ·")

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
                "specs": specs,
                "salary": salary_val,
                "salary_est": salary_est_val,
                "start": raw.start or now_str[:10],
                "deadline": deadline_val,
                "closed": raw.closed,
                "note": note_val,
                "url": raw.url,
                "site": portal["site_url"],
                "first_seen": cached.get("first_seen", now_str),
                "_portal_id": pid,
                "_source_portal": pid,
                "_hosp_count_key": hosp["name"] if is_agg else org_name,
                "_is_agg": is_agg,
                "_norm_org": norm_org,
                "_salary_checked": bool(cached.get("_salary_checked") or salary_val),
            }
            if tier_val != "의원·로컬" and not job_matches_settings(job_obj, settings):
                continue
            candidates.append(job_obj)

    # Phase 2: Enrich missing deadlines (always for hospitals) & clinic/general salaries (only on deep daily runs)
    need_dl = [j for j in candidates if not j["closed"] and j["tier"] != "의원·로컬" and not j["deadline"] and j.get("url")]
    need_sal: List[Dict[str, Any]] = []
    if do_deep:
        need_sal = [
            j for j in candidates
            if not j["closed"] and j["tier"] == "의원·로컬" and not j.get("salary")
            and not j.get("_salary_checked") and j.get("url")
        ][:60]
        need_gen_sal = [
            j for j in candidates
            if not j["closed"] and j["tier"] == "일반종합" and not j.get("salary")
            and not j.get("_salary_checked") and j.get("url") and j not in need_dl
        ][:20]
        need_sal.extend(need_gen_sal)

    need_enrich = need_dl + need_sal
    if need_enrich:
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as epool:
            efuts = {epool.submit(enrich_job_deadline, j["url"]): j for j in need_enrich}
            for efut in concurrent.futures.as_completed(efuts):
                j = efuts[efut]
                j["_salary_checked"] = True
                try:
                    dl, hint, is_cl, sal_lbl, sal_est = efut.result()
                except Exception:
                    continue
                if sal_lbl and not j.get("salary"):
                    j["salary"] = sal_lbl
                    j["salary_est"] = sal_est
                if is_cl:
                    j["closed"] = True
                elif dl and not j.get("deadline"):
                    j["deadline"] = dl
                    if hint and hint not in (j.get("note") or ""):
                        j["note"] = f"{j['note']} · {hint}".strip(" ·")

    # Phase 3: Finalize closed status, cross-source deduplication, per-hospital counts, new_jobs & seen_jobs
    all_rad_jobs: List[Dict[str, Any]] = []
    fresh_clinic_cache_items: List[Dict[str, Any]] = []
    fresh_deep_hosp_cache_items: List[Dict[str, Any]] = []
    new_jobs: List[Dict[str, Any]] = []
    deadline_changes: List[Dict[str, Any]] = []
    portal_rad_by_hosp: Dict[str, int] = {}
    agg_seen_sigs: set = set()
    today_iso = kst_today().isoformat()
    sound_tiers_cfg = set(settings.get("alert_sound_tiers") or ["상급종합", "2차대학"])

    for j in candidates:
        dl_left = days_left(j["deadline"])
        is_closed = bool(j["closed"]) or (dl_left is not None and dl_left < 0)
        j["closed"] = is_closed

        norm_org = j["_norm_org"]
        title_key = _norm_title_key(j["field"])
        sig_exact = (norm_org, title_key)
        sig_dept_dl = (norm_org, j["dept"], j["deadline"] or "")
        is_clinic = j["tier"] == "의원·로컬"

        if is_clinic:
            if not is_closed:
                # Keep clinic items with metadata for clinic_cache.json (deduped below preferring salary!)
                fresh_clinic_cache_items.append({
                    **{k: v for k, v in j.items() if not k.startswith("_")},
                    "_source_portal": j["_source_portal"],
                    "_salary_checked": j["_salary_checked"],
                })
            continue

        if not j["_is_agg"]:
            if not is_closed:
                direct_job_sigs.add(sig_exact)
                if j["deadline"]:
                    direct_job_sigs.add(sig_dept_dl)
                direct_job_sigs.add((norm_org, j["dept"], "*"))
        else:
            if (
                sig_exact in direct_job_sigs
                or (j["deadline"] and sig_dept_dl in direct_job_sigs)
                or (norm_org, j["dept"], "*") in direct_job_sigs
                or sig_exact in agg_seen_sigs
            ):
                continue
            if not is_closed:
                agg_seen_sigs.add(sig_exact)

        count_key = j["_hosp_count_key"]
        clean_job = {k: v for k, v in j.items() if not k.startswith("_")}
        all_rad_jobs.append(clean_job)

        if do_deep and j["_is_agg"] and not is_closed and j["_portal_id"] != "alio_public":
            fresh_deep_hosp_cache_items.append({
                **clean_job,
                "_source_portal": j["_source_portal"],
                "_salary_checked": j["_salary_checked"],
            })

        if not is_closed:
            portal_rad_by_hosp[count_key] = portal_rad_by_hosp.get(count_key, 0) + 1
            fp = make_job_fingerprint(clean_job["org"], clean_job["field"])
            if clean_job["id"] not in seen_jobs and fp not in seen_fps:
                new_jobs.append(clean_job)

        # Detect deadline extension / shortening / early close on previously-seen open postings
        prev_info = prev_seen_snapshot.get(clean_job["id"])
        if prev_info and not prev_info.get("closed"):
            old_dl = str(prev_info.get("deadline") or "")
            new_dl = str(clean_job.get("deadline") or "")
            is_watched = clean_job.get("tier") in sound_tiers_cfg or clean_job["id"] in bookmarks
            if is_watched and "2000-01-01" <= old_dl < "2090-01-01":
                if is_closed and old_dl > today_iso:
                    deadline_changes.append({"job": clean_job, "kind": "조기마감", "old_deadline": old_dl, "new_deadline": "조기마감"})
                elif not is_closed and "2000-01-01" <= new_dl < "2090-01-01" and new_dl != old_dl:
                    kind = "마감연장" if new_dl > old_dl else "마감변경"
                    deadline_changes.append({"job": clean_job, "kind": kind, "old_deadline": old_dl, "new_deadline": new_dl})

        # Update lightweight per-hospital hiring history archive
        h_org = clean_job["org"]
        h_list = history.setdefault(h_org, [])
        h_month = (clean_job.get("start") or clean_job.get("first_seen") or now_str)[:7]
        existing_h = next(
            (x for x in h_list if x.get("id") == clean_job["id"] or (x.get("month") == h_month and x.get("field") == clean_job["field"])),
            None,
        )
        if existing_h:
            existing_h["deadline"] = clean_job.get("deadline") or existing_h.get("deadline") or ""
        else:
            h_list.insert(
                0,
                {
                    "id": clean_job["id"],
                    "month": h_month,
                    "field": clean_job["field"],
                    "type": clean_job["type"],
                    "dept": clean_job["dept"],
                    "deadline": clean_job.get("deadline") or "",
                },
            )
            if len(h_list) > 40:
                history[h_org] = h_list[:40]

        fp_all = make_job_fingerprint(clean_job["org"], clean_job["field"])
        seen_fps[fp_all] = now_str
        seen_jobs[clean_job["id"]] = {
            "org": clean_job["org"],
            "field": clean_job["field"],
            "deadline": clean_job["deadline"],
            "salary": clean_job.get("salary") or "",
            "salary_est": int(clean_job.get("salary_est") or 0),
            "closed": is_closed,
            "first_seen": clean_job["first_seen"],
            "last_seen": now_str,
        }

    # Merge carried-over open jobs from KR-only direct portals during GitHub Actions runs
    if geo_carried_jobs:
        existing_ids = {j["id"] for j in all_rad_jobs}
        for cj in geo_carried_jobs:
            if cj.get("id") not in existing_ids:
                all_rad_jobs.append(cj)
                existing_ids.add(cj["id"])
                portal_rad_by_hosp[cj["org"]] = portal_rad_by_hosp.get(cj["org"], 0) + 1

    # Phase 3.5: Daily Clinic Cache Update (if do_deep) OR Cache Merge (if fast 15-min run)
    active_cache: Dict[str, Any] = dict(prev_cache)
    if do_deep:
        if kr_failed_deep_pids:
            for old in prev_cache.get("clinic_jobs") or []:
                if old.get("_source_portal") in kr_failed_deep_pids:
                    san = _sanitize_cached_job(old, known_tier_map, carry_cutoff)
                    if san and san.get("tier") == "의원·로컬":
                        fresh_clinic_cache_items.append(san)
            for old in prev_cache.get("deep_hospital_jobs") or []:
                if old.get("_source_portal") in kr_failed_deep_pids:
                    san = _sanitize_cached_job(old, known_tier_map, carry_cutoff)
                    if san and san.get("tier") != "의원·로컬":
                        fresh_deep_hosp_cache_items.append(san)

        dedup_clinics = _dedup_prefer_salary(fresh_clinic_cache_items)
        dedup_deep_hosps = _dedup_prefer_salary(fresh_deep_hosp_cache_items)
        daily_health = {
            pid: portal_health[pid]
            for pid in portal_health
            if pid in _PORTAL_SOURCE_LABELS and pid != "alio_public"
        }
        active_cache = {
            "synced_at": now_str,
            "synced_ts": int(time.time()),
            "runner": "gha" if is_github_actions else "local",
            "portal_health": daily_health,
            "clinic_jobs": dedup_clinics,
            "deep_hospital_jobs": dedup_deep_hosps,
        }
        if not dry_run or write_docs:
            save_json(CLINIC_CACHE_PATH, active_cache)

        for cj in dedup_clinics:
            all_rad_jobs.append({k: v for k, v in cj.items() if not k.startswith("_")})
    else:
        # Fast 15-min run: merge surviving cached clinics + deep general hospitals cleanly without re-scraping
        for cached_c in prev_cache.get("clinic_jobs") or []:
            san = _sanitize_cached_job(cached_c, known_tier_map, carry_cutoff)
            if not san:
                continue
            clean_c = {k: v for k, v in san.items() if not k.startswith("_")}
            if clean_c["tier"] == "의원·로컬":
                all_rad_jobs.append(clean_c)
            elif job_matches_settings(clean_c, settings):
                # Promoted by updated HIRA whitelist!
                sig = (_norm_org(clean_c["org"]), _norm_title_key(clean_c["field"]))
                dsig = (_norm_org(clean_c["org"]), clean_c.get("dept", "기타"), "*")
                if sig not in direct_job_sigs and dsig not in direct_job_sigs and sig not in agg_seen_sigs:
                    agg_seen_sigs.add(sig)
                    all_rad_jobs.append(clean_c)

        for cached_dh in prev_cache.get("deep_hospital_jobs") or []:
            san = _sanitize_cached_job(cached_dh, known_tier_map, carry_cutoff)
            if not san or san.get("tier") == "의원·로컬":
                continue
            clean_dh = {k: v for k, v in san.items() if not k.startswith("_")}
            if not job_matches_settings(clean_dh, settings):
                continue
            sig = (_norm_org(clean_dh["org"]), _norm_title_key(clean_dh["field"]))
            dsig = (_norm_org(clean_dh["org"]), clean_dh.get("dept", "기타"), "*")
            if sig in direct_job_sigs or dsig in direct_job_sigs or sig in agg_seen_sigs:
                continue
            agg_seen_sigs.add(sig)
            all_rad_jobs.append(clean_dh)

    def _history_summary(h_name: str) -> Dict[str, Any]:
        entries = history.get(h_name) or []
        if not entries:
            return {"total": 0, "regular": 0, "last_month": "", "recent": []}
        reg_cnt = sum(1 for e in entries if e.get("type") == "정규직")
        months = sorted({str(e.get("month") or "") for e in entries if e.get("month")}, reverse=True)
        return {
            "total": len(entries),
            "regular": reg_cnt,
            "last_month": months[0] if months else "",
            "recent": [
                {"month": e.get("month", ""), "field": str(e.get("field", ""))[:46], "type": e.get("type", ""), "dept": e.get("dept", "")}
                for e in entries[:4]
            ],
        }

    # Build per-hospital status list in original hospitals.json order
    hospital_statuses: List[Dict[str, Any]] = []
    cache_ph = active_cache.get("portal_health") or {}
    for portal in portals:
        pid = portal["id"]
        is_agg = bool(portal.get("is_aggregator"))
        is_daily_only = portal.get("cadence") == "daily"
        ph = portal_health.get(pid) or (cache_ph.get(pid) if is_daily_only else None)
        for h in portal["hospitals"]:
            active = is_hospital_active(h, settings, is_agg)
            if is_daily_only and active and pid not in results and ph:
                # Daily-cadence portal served from 24h cache during fast 15-min run
                hospital_statuses.append(
                    {
                        "name": h["name"],
                        "tier": h["tier"],
                        "region": h["region"],
                        "place": h["place"],
                        "portal_id": pid,
                        "adapter": portal.get("adapter", ""),
                        "site": portal["site_url"],
                        "status": ph.get("status", "ok"),
                        "active": True,
                        "consecutive_failures": 0,
                        "last_error": ph.get("last_error", ""),
                        "last_checked": ph.get("last_checked") or active_cache.get("synced_at", now_str),
                        "last_ok": ph.get("last_ok") or active_cache.get("synced_at", ""),
                        "total_scanned": int(ph.get("total_scanned") or ph.get("count") or 0),
                        "open_rad_jobs": portal_rad_by_hosp.get(h["name"], 0),
                        "history": _history_summary(h["name"]),
                    }
                )
            elif not active or pid not in results or not ph:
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
                        "last_ok": (ph or {}).get("last_ok", ""),
                        "total_scanned": 0,
                        "open_rad_jobs": 0,
                        "history": _history_summary(h["name"]),
                    }
                )
            else:
                hospital_statuses.append(
                    {
                        "name": h["name"],
                        "tier": h["tier"],
                        "region": h["region"],
                        "place": h["place"],
                        "portal_id": pid,
                        "adapter": portal.get("adapter", ""),
                        "site": portal["site_url"],
                        "status": ph["status"],
                        "active": True,
                        "consecutive_failures": ph["consecutive_failures"],
                        "last_error": ph["last_error"],
                        "last_checked": ph["last_checked"],
                        "last_ok": ph["last_ok"],
                        "total_scanned": ph["total_scanned"],
                        "open_rad_jobs": portal_rad_by_hosp.get(h["name"], 0),
                        "history": _history_summary(h["name"]),
                    }
                )

    all_rad_jobs.sort(key=_job_sort_key)
    open_jobs = [j for j in all_rad_jobs if not j.get("closed") and j.get("tier") != "의원·로컬"]
    clinic_open_jobs = [j for j in all_rad_jobs if not j.get("closed") and j.get("tier") == "의원·로컬"]
    clinic_stats = _compute_clinic_stats(clinic_open_jobs, active_cache)

    active_statuses = [h for h in hospital_statuses if h["active"]]
    total_active = len(active_statuses)
    ok_hospitals = sum(1 for h in active_statuses if h["status"] in ("ok", "kr_only"))
    warn_hospitals = sum(1 for h in active_statuses if h["status"] == "warning")
    err_hospitals = sum(1 for h in active_statuses if h["status"] == "error")

    print(
        f"Done! [{mode_tag}] Active: {ok_hospitals}/{total_active} OK ({warn_hospitals} empty/SPA, {err_hospitals} error) | "
        f"Hospital jobs: {len(open_jobs)} open ({len(new_jobs)} new) | "
        f"Clinic jobs: {len(clinic_open_jobs)} open ({clinic_stats['with_salary']} with salary, avg {clinic_stats['avg_annual']}만)"
    )

    docs_payload = {
        "updated": now_str,
        "summary": {
            "total_hospitals": len(hospital_statuses),
            "active_hospitals": total_active,
            "tertiary_hospitals": sum(1 for h in hospital_statuses if h["tier"] == "상급종합"),
            "secondary_hospitals": sum(1 for h in hospital_statuses if h["tier"] == "2차대학"),
            "ok_hospitals": ok_hospitals,
            "warning_hospitals": warn_hospitals,
            "error_hospitals": err_hospitals,
            "open_jobs": len(open_jobs),
            "clinic_open_jobs": len(clinic_open_jobs),
            "new_jobs": len(new_jobs),
        },
        "clinic_stats": clinic_stats,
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
        save_json(HISTORY_PATH, history)

    notifier = TelegramNotifier(
        token=secrets.get("telegram_bot_token"),
        chat_id=secrets.get("telegram_chat_id"),
        dashboard_url=settings.get("dashboard_url") or os.environ.get("DASHBOARD_URL", ""),
    )
    was_initialized = bool(state.get("initialized"))
    alert_on_first = os.environ.get("ALERT_ON_FIRST_RUN", "").lower() in ("1", "true", "yes")

    alerts_sent = 0
    if not dry_run:
        try:
            if settings.get("alert_on_new_job", True):
                if not was_initialized and not alert_on_first:
                    try:
                        if notifier.notify_first_run_summary(open_jobs, total_active, ok_hospitals):
                            alerts_sent += 1
                    except Exception as e:
                        print(f"[Telegram first-run error] {e}")
                else:
                    new_jobs.sort(key=_job_sort_key)
                    sound_tiers = set(settings.get("alert_sound_tiers") or ["상급종합", "2차대학"])
                    digest_threshold = max(2, int(settings.get("digest_threshold") or 4))

                    priority_new = [j for j in new_jobs if j.get("tier") in sound_tiers]
                    secondary_new = [j for j in new_jobs if j.get("tier") not in sound_tiers]

                    if priority_new:
                        if len(priority_new) >= digest_threshold:
                            try:
                                if notifier.notify_new_jobs_digest(priority_new, silent=False):
                                    alerts_sent += 1
                            except Exception as e:
                                print(f"[Telegram priority digest error] {e}")
                        else:
                            for j in priority_new:
                                try:
                                    if notifier.notify_new_job(j, silent=False):
                                        alerts_sent += 1
                                except Exception as e:
                                    print(f"[Telegram job alert error] {j['org']}: {e}")

                    if secondary_new:
                        if len(secondary_new) >= 3:
                            try:
                                if notifier.notify_new_jobs_digest(
                                    secondary_new,
                                    silent=True,
                                    heading=f"신규 공공·종합병원 공고 {len(secondary_new)}건",
                                ):
                                    alerts_sent += 1
                            except Exception as e:
                                print(f"[Telegram secondary digest error] {e}")
                        else:
                            for j in secondary_new:
                                try:
                                    if notifier.notify_new_job(j, silent=True):
                                        alerts_sent += 1
                                except Exception as e:
                                    print(f"[Telegram job alert error] {j['org']}: {e}")

            if deadline_changes and was_initialized and settings.get("alert_on_new_job", True):
                try:
                    if notifier.notify_deadline_changes(deadline_changes):
                        alerts_sent += 1
                except Exception as e:
                    print(f"[Telegram deadline change error] {e}")

            if settings.get("alert_on_failure", True):
                if newly_failed_portals:
                    try:
                        if notifier.notify_failures(newly_failed_portals):
                            alerts_sent += 1
                    except Exception as e:
                        print(f"[Telegram failure alert error] {e}")
                if recovered_portals:
                    try:
                        if notifier.notify_recoveries(recovered_portals):
                            alerts_sent += 1
                    except Exception as e:
                        print(f"[Telegram recovery alert error] {e}")

            kst_hour = dt.datetime.now(KST).hour
            reminded_map: Dict[str, str] = dict(state.get("reminded_bookmarks") or {})
            if settings.get("alert_on_new_job", True) and bookmarks and (daily_summary or kst_hour >= 8):
                due_reminders: List[Dict[str, Any]] = []
                for j in open_jobs + clinic_open_jobs:
                    bm = bookmarks.get(j["id"])
                    if not isinstance(bm, dict):
                        continue
                    stage = bm.get("stage") or ""
                    if not bm.get("starred") and stage not in ("관심", "지원예정"):
                        continue
                    if stage in ("지원완료", "서류합격", "면접", "불합격"):
                        continue
                    dl = j.get("deadline") or ""
                    if not dl or dl >= "2090-01-01":
                        continue
                    lf = days_left(dl)
                    rkey = f"{j['id']}:{today_iso}"
                    if lf is not None and 0 <= lf <= 1 and rkey not in reminded_map:
                        due_reminders.append({"job": j, "days_left": lf, "stage": stage or "관심", "memo": bm.get("memo") or ""})
                if due_reminders:
                    try:
                        if notifier.notify_bookmark_reminders(due_reminders):
                            alerts_sent += 1
                            for r in due_reminders:
                                reminded_map[f"{r['job']['id']}:{today_iso}"] = now_str
                    except Exception as e:
                        print(f"[Telegram bookmark reminder error] {e}")
            rem_cutoff = (kst_today() - dt.timedelta(days=7)).isoformat()
            state["reminded_bookmarks"] = {k: v for k, v in reminded_map.items() if str(v)[:10] >= rem_cutoff}

            should_daily = daily_summary or (
                bool(os.environ.get("GITHUB_ACTIONS"))
                and kst_hour >= 9
                and state.get("last_daily_summary_date") != today_iso
            )
            if should_daily:
                try:
                    if notifier.notify_daily_summary(open_jobs, total_active, ok_hospitals, err_hospitals):
                        alerts_sent += 1
                        state["last_daily_summary_date"] = today_iso
                except Exception as e:
                    print(f"[Telegram daily summary error] {e}")
        finally:
            open_ids = {j["id"] for j in open_jobs}
            open_fps = {make_job_fingerprint(j["org"], j["field"]) for j in open_jobs}
            state["initialized"] = True
            state["last_run"] = now_str
            state["seen_jobs"] = _prune_seen_jobs(seen_jobs, open_ids)
            state["seen_fingerprints"] = _prune_seen_fingerprints(seen_fps, open_fps)
            state["portal_health"] = portal_health
            save_json(STATE_PATH, state)

    docs_payload["alerts_sent"] = alerts_sent
    return docs_payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Korean Radiographer Hospital Job Tracker")
    parser.add_argument("--dry-run", action="store_true", help="Do not send Telegram alerts or overwrite state.json")
    parser.add_argument("--daily-summary", action="store_true", help="Send daily Telegram summary")
    parser.add_argument("--write-docs", action="store_true", help="Write docs/jobs.json even in dry-run mode")
    parser.add_argument("--deep-clinics", action="store_true", help="Force deep multi-page clinic & general hospital sweep")
    parser.add_argument("--clinics-only", action="store_true", help="Refresh only daily clinic/deep cache (no alerts)")
    parser.add_argument("--no-auto-deep", action="store_true", help="Skip automatic 24h deep clinic sweep")
    args = parser.parse_args()
    if args.clinics_only:
        run_clinic_sweep(write_docs=True)
        return 0
    run_scan(
        dry_run=args.dry_run,
        daily_summary=args.daily_summary,
        write_docs=args.write_docs,
        deep_clinics=args.deep_clinics,
        auto_deep=not args.no_auto_deep,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
