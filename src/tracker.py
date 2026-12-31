#!/usr/bin/env python3
"""Main parallel tracker engine: 15-min fast hospital scans + 24h daily deep clinic/aggregator sweep."""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import fcntl
import functools
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.adapters import (
    RawJob,
    _classify_aggregator_org,
    _extract_region,
    canonicalize_display_org,
    enrich_job_deadline,
    scrape_portal,
)
from src.adapters.aggregators import PUBLIC_ASSOC_RE, _CITY_TO_REGION, _extract_salary_from_text, alias_display_org, region_org
from src.adapters.platforms import BODY_HAS_RAD, start_body_window
from src.alt_jobs import scrape_all_alt_jobs
from src.classifier import (
    KST,
    classify_dept,
    employment_with_site,
    ONLY_THAT_DAY_RE,
    oneday_passed,
    days_left,
    extract_job_specs,
    is_ad,
    is_alba_job,
    is_excluded_non_radiographer_title,
    is_radiographer_job,
    is_result_notice,
    kst_now_str,
    kst_today,
    last_year_post,
    make_job_id,
)
from src.config import job_matches_settings, load_secrets, load_settings
from src.eligibility import apply_site_dates
from src.notifier import TelegramNotifier
from src.reminders import (
    bookmarks_from_sync,
    collect_due_bookmark_reminders,
    extract_app_events,
    gist_sync_payload,
    reminder_key,
    remote_bookmark,
)
from src.storage import HISTORY_PATH, load_bookmarks, load_json, lookup_hospital_beds, save_json

HOSPITALS_PATH = ROOT / "data" / "hospitals.json"
STATE_PATH = ROOT / "data" / "state.json"
CLINIC_CACHE_PATH = ROOT / "data" / "clinic_cache.json"
LOCK_PATH = ROOT / "data" / ".tracker.lock"
DOCS_JOBS_PATH = ROOT / "docs" / "jobs.json"

MAX_WORKERS = int(os.environ.get("TRACKER_WORKERS", "12"))
CLINIC_TTL_SECONDS = 12 * 3600  # 채용사이트 전체(일반종합·동물·의원) 수집은 하루 2번
# 대학병원·공공의료원은 15분마다, 아래 종류만 있는 병원 홈페이지는 하루 2번 확인한다
SLOW_TIERS = {"일반종합", "동물병원", "의원·로컬"}
SLOW_EVERY_HOURS = 11.5


def summarize_history(entries: List[Dict[str, Any]], today: Optional[dt.date] = None) -> Dict[str, Any]:
    """최근 12개월 채용 이력 요약 (최신순)."""
    today = today or dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    lo, hi = f"{today.year - 1}-{today.month:02d}", f"{today.year}-{today.month:02d}"
    entries = sorted(
        (e for e in entries if lo <= str(e.get("month") or "")[:7] <= hi
         and not is_excluded_non_radiographer_title(str(e.get("field") or ""))),
        key=lambda e: str(e.get("month") or ""), reverse=True,
    )
    if not entries:
        return {"total": 0, "regular": 0, "last_month": "", "by_month": {}, "recent": []}
    by_month: Dict[str, Dict[str, int]] = {}
    for e in entries:
        mm = str(e.get("month") or "")[5:7]
        if mm.isdigit():
            slot = by_month.setdefault(mm, {"reg": 0, "other": 0})
            slot["reg" if e.get("type") == "정규직" else "other"] += 1
    return {
        "total": len(entries),
        "regular": sum(1 for e in entries if e.get("type") == "정규직"),
        "last_month": str(entries[0].get("month") or ""),
        "by_month": by_month,
        "recent": [
            {"month": e.get("month", ""), "field": str(e.get("field", ""))[:46], "type": e.get("type", ""), "dept": e.get("dept", ""), "src": e.get("src", "")}
            for e in entries[:20]
        ],
    }


def _checked_recently(health: Dict[str, Any], now_str: str) -> bool:
    # 해외 IP 차단(kr_only) 병원은 서버가 매번 '확인 시각'만 갱신하고 실제로는 못 들어간다.
    # 그 시각을 믿으면 맥도 건너뛰어 아무도 안 긁게 되므로, 실제로 성공한 시각(last_ok)으로 판단한다
    ref = health.get("last_ok") if health.get("status") == "kr_only" else health.get("last_checked")
    try:
        last = dt.datetime.strptime(str(ref)[:16], "%Y-%m-%d %H:%M")
        now = dt.datetime.strptime(now_str[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    return health.get("status") in ("ok", "kr_only") and 0 <= (now - last).total_seconds() < SLOW_EVERY_HOURS * 3600

# 단계별 시간 상한(초). 합쳐서 워크플로 제한(15분)보다 짧아야 결과가 항상 저장된다
PORTAL_BUDGET_SEC = 420
ENRICH_BUDGET_SEC = 150
ALT_BUDGET_SEC = 90
ALT_REFRESH_SEC = 3 * 3600  # 타직종 공고는 하루 한 번이 아니라 3시간마다 새로 받는다
ELIGIBILITY_BUDGET_SEC = 150
ELIGIBILITY_NEW_SEC = 60  # 알림 보내기 전에 새 공고만 읽는 시간

_PORTAL_SOURCE_LABELS = {
    "jobkorea_general": "잡코리아",
    "saramin_general": "사람인",
    "incruit_general": "인크루트",
    "medijob_daily": "메디잡",
    "work24_daily": "고용24",
    "nursejob_daily": "널스잡",
    "alio_public": "잡알리오",
}


def _run_bounded(calls: Dict[Any, Any], workers: int, budget_sec: float) -> Dict[Any, Any]:
    """병렬로 실행하고 시간 안에 성공한 것만 돌려준다. 늦는 작업은 기다리지 않는다."""
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
    futs = {pool.submit(fn): key for key, fn in calls.items()}
    done, _ = concurrent.futures.wait(futs, timeout=budget_sec)
    pool.shutdown(wait=False, cancel_futures=True)
    out: Dict[Any, Any] = {}
    for f in done:
        try:
            out[futs[f]] = f.result()
        except Exception as e:
            print(f"[bounded] {futs[f]}: {e}")
    return out


def _run_eligibility(jobs: List[Dict[str, Any]], today_iso: str, only_new: bool = False) -> str:
    """응시 조건 읽기(그림 판독 포함)는 따로 띄운 프로세스에서 한다.

    같은 프로세스의 스레드로 돌리면 정규식이 큰 페이지에서 멈췄을 때 시간 상한도 못 지키고
    수집 전체가 15분 제한에 걸려 실패했다. 따로 띄우면 시간이 되면 강제로 끝낼 수 있다.
    """
    fd, name = tempfile.mkstemp(prefix="eligibility-jobs-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(jobs, f, ensure_ascii=False, default=str)
        res = subprocess.run(
            [sys.executable, "-m", "src.eligibility", name, today_iso] + (["--new"] if only_new else []),
            cwd=str(ROOT),
            timeout=ELIGIBILITY_NEW_SEC if only_new else ELIGIBILITY_BUDGET_SEC,
            check=False,
        )
        return "ok" if res.returncode == 0 else f"exit {res.returncode}"
    except subprocess.TimeoutExpired:
        if only_new:  # 짧게 끊은 것이라 '읽다 멈춘 공고'로 세지 않는다
            from src import eligibility
            data = load_json(eligibility.PATH, {})
            if data.pop("inflight", None):
                save_json(eligibility.PATH, data)
        return "timeout (강제 종료)"
    finally:
        try:
            os.unlink(name)
        except OSError:
            pass


def fill_deadline_from_gojobs(jobs: List[Dict[str, Any]], alt_jobs: List[Dict[str, Any]], today_iso: str) -> None:
    """국립재활원처럼 마감일이 첨부에만 있는 공고는 나라일터에 올라온 같은 공고의 마감일로 채운다."""
    squash = lambda s: re.sub(r"\s+", "", str(s or ""))
    gov = [a for a in alt_jobs if a.get("source") == "나라일터" and str(a.get("deadline") or "") >= today_iso]
    for j in jobs:
        if j.get("closed") or j.get("deadline") or j.get("tier") == "의원·로컬":
            continue
        org, field = squash(j.get("org")), squash(j.get("field"))
        hits = {a["deadline"] for a in gov if org and org in squash(a.get("org")) and len(field) >= 10 and field in squash(a.get("title"))}
        if len(hits) == 1:  # 같은 제목이 여럿이면 어느 공고인지 모른다
            j["deadline"] = hits.pop()


def tag_grad_ok(new_jobs: List[Dict[str, Any]], today_iso: str) -> List[Dict[str, Any]]:
    """새 공고 알림에 '졸예 가능'을 붙이려고 새 공고만 먼저 읽는다. 못 읽으면 표시 없이 그대로 보낸다.

    표시는 알림용 사본에만 넣는다(공개 jobs.json 에는 남기지 않는다)."""
    from src import eligibility

    def entries() -> Dict[str, Any]:
        return load_json(eligibility.PATH, {}).get("jobs") or {}

    try:
        known = entries()
        unread = [j for j in new_jobs if not known.get(j["id"], {}).get("gm")
                  and known.get(j["id"], {}).get("gv", 0) < eligibility.GRAD_VER]
        if unread:
            print(f"[eligibility] 알림 전 {len(unread)}건: {_run_eligibility(unread, today_iso, only_new=True)}")
            known = entries()
        return [{**j, "grad_ok": True} if known.get(j["id"], {}).get("grad") is True or eligibility.grad_ok(j.get("field") or "") else j
                for j in new_jobs]
    except Exception as e:
        print(f"[eligibility] 알림 전 졸예 확인 실패: {e}")
        return new_jobs


def _mark(label: str, started: float) -> None:
    """단계별 걸린 시간. GitHub 에서는 로그인 없이 볼 수 있는 알림 줄로 남긴다."""
    head = "::notice title=scan-time::" if os.environ.get("GITHUB_ACTIONS") else "[time] "
    print(f"{head}{label} at {time.monotonic() - started:.0f}s", flush=True)


def _norm_org(name: str) -> str:
    raw = str(name or "")
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]|\s+", "", raw)
    s = re.sub(
        r"의료법인|학교법인|사회복지법인|재단법인|사단법인|"
        r"[가-힣]{1,6}(?:의료재단|유지재단|공익재단|사회복지재단|재단|학원)|"
        r"한국원자력의학원|한국보훈복지의료공단|가톨릭대학교|가톨릭대|한림대학교|한림대|"
        r"인제대학교|인제대|가톨릭관동대학교|차의과학대학교부속|차의과학대학교|국립|"
        r"서울특별시|부산광역시|인천광역시|경기도|강원특별자치도|충청북도|충청남도|전라북도|전라남도|경상북도|경상남도|제주특별자치도",
        "",
        s,
    )
    s = s.replace("국민건강보험공단", "국민건강보험").replace("이화여자대학교의과대학부속", "이대").replace("이화여자대", "이대")
    s = s.replace("순천향대학교부속", "순천향대").replace("순천향대학교", "순천향대")  # "구미병원"·"부속 구미병원" 은 같은 곳
    s = s.replace("대학교의과대학부속", "대").replace("대학교부속", "대").replace("대학교병원", "대병원").replace("대학교의료원", "대병원").replace("대학의료원", "대병원")
    if not s:
        s = re.sub(r"[^가-힣a-zA-Z0-9]", "", raw)
    return s


_TITLE_FILLER_RE = re.compile(
    r"채용공고|모집공고|공개채용|정기채용|수시채용|추가채용|증원모집|채용안내|채용합니다|모집합니다|구인합니다|구합니다|모십니다|모셔요|초빙합니다|"
    r"채용|모집|구인|선생님들?|직원들?|사원급?|방사선사|방사선|에서|함께할|함께|근무하실|경력자우대|경력우대|경력무관|신입우대|주5일근무|주5일|정규직원|정규직|계약직"
)


def _norm_title_key(title: str, org: str = "") -> str:
    from src.classifier import strip_view_count, strip_volatile_title
    t = strip_view_count(strip_volatile_title(str(title or "")))
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", t)
    t = re.sub(r"[^가-힣a-zA-Z0-9]", "", t).lower()
    if org:
        no = _norm_org(org).lower()
        if no and len(no) >= 2:
            t = t.replace(no, "")
            # Also strip trailing `의원`/`병원` stem when title omits it (e.g. `등정형외과의원` vs `등정형외과`)
            stem = re.sub(r"(?:의원|클리닉|종합병원|병원)$", "", no)
            if len(stem) >= 3:
                t = t.replace(stem, "")
    return t[:24]


def _core_title_key(title: str, org: str = "") -> str:
    t = _norm_title_key(title, org)
    return _TITLE_FILLER_RE.sub("", t)


_SOURCE_ORDER = ("잡알리오", "잡코리아", "사람인", "인크루트", "메디잡", "고용24", "널스잡")


def _extract_source_tags(note: str) -> List[str]:
    found = [s for s in _SOURCE_ORDER if s in str(note or "")]
    return found


def _format_merged_note(sources: List[str], *, is_ongoing: bool = False, fallback_note: str = "") -> str:
    uniq = [s for s in _SOURCE_ORDER if s in sources]
    if not uniq:
        return fallback_note
    base = f"{', '.join(uniq)} 수집"
    if is_ongoing:
        return f"{base} · 채용시 마감"
    return base


def _is_parttime_job(j: Dict[str, Any]) -> bool:
    return is_alba_job(j) or any(k in f"{j.get('field', '')} {j.get('sub', '')}" for k in ("오전근무", "오후근무", "토요일", "주말"))


def _text_bigram_overlap(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)):
        return 1.0
    if len(a) < 2 or len(b) < 2:
        return 0.0
    sa = {a[i : i + 2] for i in range(len(a) - 1)}
    sb = {b[i : i + 2] for i in range(len(b) - 1)}
    return len(sa & sb) / min(len(sa), len(sb))


_COVER_RE = re.compile(r"대체|휴직|출산|육아")


def _stable_org(org: str, title: str) -> str:
    """병원 이름을 더 바뀌지 않을 때까지 정리한다. 새로 받은 공고와 캐시에서 꺼낸 공고의 이름이 다르면 합치기 결과가 달라진다."""
    for _ in range(3):
        nxt = canonicalize_display_org(org, title) or alias_display_org(org)
        if nxt == org:
            break
        org = nxt
    return org


def _are_duplicate_agg_jobs(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Decide whether two aggregator postings from the SAME normalized org represent the same opening."""
    na, nb = _norm_org(a.get("org", "")), _norm_org(b.get("org", ""))
    if not na or na != nb:
        return False
    ra, rb = str(a.get("region") or ""), str(b.get("region") or "")
    if ra and rb and ra != rb and "전국" not in (ra, rb):  # 이름만 같은 다른 지역 병원
        return False
    if a.get("deadline") != b.get("deadline") and set(_extract_source_tags(a.get("note", ""))) & set(_extract_source_tags(b.get("note", ""))):
        pa, pb = (re.findall(r"\(([^)]*)\)", str(x.get("field") or "")) for x in (a, b))
        if pa != pb:  # 같은 게시판에 부서·마감일이 다르게 올라온 별개 공고
            return False
    # 휴직 대체 자리와 일반 채용은 마감일도 다르면 서로 다른 공고다
    da, db = days_left(str(a.get("deadline") or "")), days_left(str(b.get("deadline") or ""))
    if da is not None and db is not None and abs(da - db) > 3 \
            and bool(_COVER_RE.search(str(a.get("field") or ""))) != bool(_COVER_RE.search(str(b.get("field") or ""))):
        return False
    # Never merge part-time/alba with full-time postings
    if _is_parttime_job(a) != _is_parttime_job(b):
        return False
    # 알바는 같은 병원이라도 날짜·요일이 다르면 다른 자리다. 같은 게시판에서는 제목이 같을 때만 합친다
    if _is_parttime_job(a):
        fa, fb = str(a.get("field") or ""), str(b.get("field") or "")
        if re.findall(r"\d+|[월화수목금토일]요일", fa) != re.findall(r"\d+|[월화수목금토일]요일", fb):
            return False
        if set(_extract_source_tags(a.get("note", ""))) & set(_extract_source_tags(b.get("note", ""))):
            return _norm_title_key(fa, a.get("org", "")) == _norm_title_key(fb, b.get("org", ""))

    ka = _norm_title_key(a.get("field", ""), a.get("org", ""))
    kb = _norm_title_key(b.get("field", ""), b.get("org", ""))
    if ka and ka == kb:
        return True

    ca = _core_title_key(a.get("field", ""), a.get("org", ""))
    cb = _core_title_key(b.get("field", ""), b.get("org", ""))
    if ca and cb and (ca == cb or _text_bigram_overlap(ca, cb) >= 0.65):
        return True

    # Same hospital + same dept + same concrete deadline -> same posting
    dla, dlb = str(a.get("deadline") or ""), str(b.get("deadline") or "")
    real_a = "2000-01-01" <= dla < "2090-01-01"
    real_b = "2000-01-01" <= dlb < "2090-01-01"
    if real_a and real_b and dla == dlb and a.get("dept") == b.get("dept"):
        return True

    # Different portals posting for the exact same clinic/hospital with generic or overlapping titles
    src_a = set(_extract_source_tags(a.get("note", "")))
    src_b = set(_extract_source_tags(b.get("note", "")))
    if src_a and src_b and src_a.isdisjoint(src_b):
        if (not ca and not cb) or _text_bigram_overlap(ca, cb) >= 0.45:
            return True
        if a.get("tier") == "의원·로컬" and a.get("dept") == b.get("dept") and (len(ca) <= 8 or len(cb) <= 8):
            return True
    return False


def _merge_two_agg_jobs(base: Dict[str, Any], other: Dict[str, Any]) -> Dict[str, Any]:
    """Merge two duplicate aggregator postings into one richer record with combined source note."""
    out = dict(base)
    today_iso = kst_today().isoformat()

    # Prefer valid OPEN future deadline over past/ongoing/empty; among two open deadlines prefer earlier authoritative one
    dla, dlb = str(out.get("deadline") or ""), str(other.get("deadline") or "")
    open_a = "2000-01-01" <= dla < "2090-01-01" and dla >= today_iso
    open_b = "2000-01-01" <= dlb < "2090-01-01" and dlb >= today_iso
    if not open_a and open_b:
        out["deadline"] = dlb
    elif open_a and open_b and dlb < dla:
        out["deadline"] = dlb
    elif not dla and dlb:
        out["deadline"] = dlb

    # Prefer higher/present salary
    if int(other.get("salary_est") or 0) > int(out.get("salary_est") or 0):
        out["salary"] = other.get("salary") or ""
        out["salary_est"] = int(other.get("salary_est") or 0)
        # Prefer the URL that actually displays the salary if base had none
        if not int(base.get("salary_est") or 0) and other.get("url"):
            out["url"] = other["url"]
            out["site"] = other.get("site") or out.get("site", "")

    # Prefer concrete region/place over '전국'
    if (out.get("region") in ("", "전국") or out.get("place") in ("", "전국")) and other.get("region") not in ("", "전국"):
        out["region"] = other["region"]
        out["place"] = other["place"]

    # Prefer cleaner/shorter canonical org name (without parentheses)
    if "(" in str(out.get("org") or "") and "(" not in str(other.get("org") or ""):
        out["org"] = other["org"]

    if out.get("type") in ("", "채용공고") and other.get("type"):
        out["type"] = other["type"]

    # Union specs
    merged_specs = list(dict.fromkeys((out.get("specs") or []) + (other.get("specs") or [])))
    out["specs"] = merged_specs

    # Combine source labels cleanly: e.g. "잡코리아, 사람인 수집"
    srcs = _extract_source_tags(out.get("note", "")) + _extract_source_tags(other.get("note", ""))
    is_ong = str(out.get("deadline") or "") >= "2090-01-01"
    out["note"] = _format_merged_note(srcs, is_ongoing=is_ong, fallback_note=out.get("note", ""))
    return out


def _merge_duplicate_jobs(jobs: List[Dict[str, Any]], originals: Optional[Dict[str, Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Merge cross-aggregator duplicate postings while keeping direct hospital portal jobs intact.

    originals: 합치기 전 대표 공고(id 기준). 합치며 바뀐 마감일·출처로 비교하면 합치는 순서에 따라 결과가 달라진다."""
    originals = originals or {}
    jobs = [x for x in jobs if not is_ad(str(x.get("field") or ""), str(x.get("org") or ""))]
    # Final safety: never merge closed jobs into open jobs
    open_only = [j for j in jobs if not j.get("closed")]
    closed_only = [j for j in jobs if j.get("closed")]
    merged: List[Dict[str, Any]] = []
    for j in open_only:
        srcs = _extract_source_tags(j.get("note", ""))
        if not srcs:
            merged.append(j)
            continue
        hit_idx = -1
        for idx, existing in enumerate(merged):
            if not _extract_source_tags(existing.get("note", "")):
                continue
            if existing.get("tier") != j.get("tier"):
                continue
            if _are_duplicate_agg_jobs(originals.get(existing.get("id"), existing), originals.get(j.get("id"), j)):
                hit_idx = idx
                break
        if hit_idx >= 0:
            merged[hit_idx] = _merge_two_agg_jobs(merged[hit_idx], j)
        else:
            merged.append(j)
    return merged + closed_only


_FP_MARK_RE = re.compile(
    r"\d{2,4}\s*-\s*\d{1,4}|MRI?|CT|PET|수술실|일반\s*촬영|초음파|핵의학|방사선\s*종양|혈관|인터벤션|건강\s*검진|검진|심장|유방|투시|응급", re.I)


def make_job_fingerprint(org: str, title: str) -> str:
    """Stable content fingerprint immune to URL/crawler changes."""
    # 괄호 속 부서·공고 번호가 다르면 다른 공고다: 영상의학팀(MR) / 영상의학팀(일반촬영) / [26-251]
    marks = sorted({re.sub(r"\s+", "", m).upper() for b in re.findall(r"\[([^\]]*)\]|\(([^)]*)\)", str(title or ""))
                    for m in _FP_MARK_RE.findall(" ".join(b))})
    return f"{_norm_org(org)}|{_norm_title_key(title)}" + (f"|{','.join(marks)}" if marks else "")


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


_GEO_BLOCK_ERR_MARKERS = (
    "timed out", "timeout", "No route to host", "Connection refused",
    "Connection reset", "HTTP Error 403", "RemoteDisconnected", "EOF occurred",
)


def _is_geo_block_error(err: str) -> bool:
    low = str(err or "").lower()
    return any(m.lower() in low for m in _GEO_BLOCK_ERR_MARKERS)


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
    by_region_sal: Dict[str, List[int]] = {}
    by_region_tot: Dict[str, int] = {}
    src_counts: Dict[str, int] = {}
    for j in clinic_open_jobs:
        reg = j.get("region") or "전국"
        if reg != "전국":
            by_region_tot[reg] = by_region_tot.get(reg, 0) + 1
        est = int(j.get("salary_est") or 0)
        if est >= 2000 and reg != "전국":
            by_region_sal.setdefault(reg, []).append(est)
        note = str(j.get("note") or "")
        for lbl in ("메디잡", "고용24", "널스잡", "사람인", "잡코리아", "인크루트"):
            if lbl in note:
                src_counts[lbl] = src_counts.get(lbl, 0) + 1
    by_region_stats = {
        reg: {
            "total": tot,
            "count": len(by_region_sal.get(reg, [])),
            "avg": int(round(sum(by_region_sal[reg]) / len(by_region_sal[reg]), -1)) if by_region_sal.get(reg) else 0,
        }
        for reg, tot in sorted(by_region_tot.items(), key=lambda kv: (-kv[1], -len(by_region_sal.get(kv[0], []))))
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
    tier_rank = {"상급종합": 0, "2차대학": 1, "공공·의료원": 2, "일반종합": 3, "동물병원": 4, "의원·로컬": 5}
    closed_flag = 1 if j.get("closed") else 0
    tr = tier_rank.get(j.get("tier", ""), 9)
    dl = j.get("deadline") or ""
    dl_bucket = 2 if not dl else (1 if dl >= "2090-01-01" else 0)
    note = j.get("note") or ""
    src_rank = 1 if any(k in note for k in ("잡코리아 수집", "인크루트 수집", "사람인 수집", "메디잡 수집", "고용24 수집", "널스잡 수집")) else 0
    return (closed_flag, tr, dl_bucket, src_rank, dl or "9999-12-31", j["org"])


def _dedup_prefer_salary(jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deduplicate & merge cross-portal jobs, preserving salary, best deadline, and combined source notes."""
    return _merge_duplicate_jobs(jobs)


def _official_closed_key(j: dict, norm_org: str) -> tuple:
    return (norm_org, j.get("dept", ""), j.get("type", ""))


def _assoc_key(j: Dict[str, Any]) -> Optional[Tuple[str, str, str]]:
    """건강관리협회·결핵협회 등은 공식 게시판엔 협회 이름으로, 채용사이트엔 지부 이름으로 올라온다. 협회+지역+마감일로 같은 공고인지 본다."""
    m = PUBLIC_ASSOC_RE.match(str(j.get("org") or ""))
    dl = str(j.get("deadline") or "")
    if not m or not "2000-01-01" <= dl < "2090-01-01" or j.get("region") in (None, "", "전국"):
        return None
    return m.group(1), str(j["region"]), dl


def _lend_type(copy: Dict[str, Any], norm_org: str, jobs: List[Dict[str, Any]]) -> None:
    """버리는 채용사이트 사본에 고용형태가 적혀 있고 병원 공식 공고에는 없으면, 그 값만 공식 공고에 옮긴다."""
    if copy.get("type") in ("", "채용공고", None):
        return
    core = _core_title_key(copy.get("field", ""), copy.get("org", ""))
    for x in jobs:
        if x.get("type") != "채용공고" or x.get("closed") or _extract_source_tags(x.get("note", "")) or _norm_org(x.get("org", "")) != norm_org:
            continue
        other = _core_title_key(x.get("field", ""), x.get("org", ""))
        same_due = bool(x.get("deadline")) and x.get("deadline") == copy.get("deadline")
        if core == other or (same_due and x.get("dept") == copy.get("dept")) or (core and other and _text_bigram_overlap(core, other) >= 0.65):
            x["type"] = copy["type"]


def _copy_of_closed_official(j: dict, norm_org: str, closed: dict) -> bool:
    """병원 공식 공고가 최근 마감됐는데 채용사이트에 더 늦은 마감일로 남아 있는 사본인지."""
    official_dl = closed.get(_official_closed_key(j, norm_org))
    if not official_dl:
        return False
    try:
        age = (kst_today() - dt.date.fromisoformat(official_dl)).days
    except ValueError:
        return False
    return 0 <= age <= 45 and str(j.get("deadline") or "") >= official_dl


def _full_title_key(title: str) -> str:
    return re.sub(r"[^가-힣a-zA-Z0-9]", "", str(title or "")).lower()


def _same_as_official_title(j: dict, norm_org: str, titles: dict) -> bool:
    """병원 표기가 달라도(지역명·괄호 차이) 공식 공고와 제목이 똑같은 채용사이트 사본인지."""
    key = _full_title_key(j.get("field"))
    if len(key) < 15 or key not in titles:
        return False
    return any(
        o and (o in norm_org or norm_org in o or norm_org == "종합병원" or o.lower() in key)
        for o in titles[key]
    )


def _drop_portal_copies(jobs: list) -> list:
    """사람인·잡코리아에만 있는 공고가 병원·다른 게시판 공고와 제목이 같으면 뺀다.
    이전 수집에서 이어받은 항목은 순서가 달라서, 모은 뒤에 한 번 더 거른다."""
    def portal_only(j):
        tags = set(_extract_source_tags(j.get("note", "")))
        return bool(tags) and tags <= {"사람인", "잡코리아"}

    titles: dict = {}
    for j in jobs:
        if not j.get("closed") and not portal_only(j):
            titles.setdefault(_full_title_key(j.get("field")), set()).add(_norm_org(j.get("org", "")))
    return [
        j for j in jobs
        if not (portal_only(j) and not j.get("closed")
                and _same_as_official_title(j, _norm_org(j.get("org", "")), titles))
    ]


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
    if (not dl or dl >= "2090-01-01") and str(j.get("_verified") or j.get("first_seen") or "")[:10] < carry_cutoff:
        return None  # 마지막으로 목록에서 확인한 날 기준
    if (j.get("type") == "파트타임" or ONLY_THAT_DAY_RE.search(str(j.get("field") or ""))) and oneday_passed(str(j.get("field") or ""), kst_today()):
        return None
    if last_year_post(str(j.get("field") or ""), dl, kst_today()):
        return None
    out = dict(j)
    out["org"] = canonicalize_display_org(out.get("org", ""), out.get("field", "")) or alias_display_org(out.get("org", ""))
    if isinstance(out.get("field"), str):
        out["field"] = re.sub(r"[\x00-\x1f\x7f]+", " ", out["field"]).strip()
    if out.get("region") in ("", "전국"):
        reg2, place2 = _extract_region(f"{out.get('org','')} {out.get('place','')} {out.get('field','')}")
        if reg2 and reg2 != "전국":
            out["region"], out["place"] = reg2, place2 or out.get("place", "")
    out["org"] = region_org(out["org"], out.get("region", ""))
    norm_org = _norm_org(out["org"])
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


STALE_DAYS = 3


KR_FRESH_HOURS = 24  # 국내 전용 병원은 맥이 이 시간 안에 성공했을 때만 '정상'으로 센다


def _hours_since(ts: str, now: dt.datetime) -> float:
    try:
        t = dt.datetime.strptime(str(ts)[:16], "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
    except ValueError:
        return 1e9
    return (now - t).total_seconds() / 3600


def kr_only_stale(h: Dict[str, Any], now: dt.datetime) -> bool:
    return h.get("status") == "kr_only" and _hours_since(h.get("last_ok") or "", now) > KR_FRESH_HOURS


def mac_silent_hours(ping_at: str, now: dt.datetime) -> float:
    """맥미니(국내 IP 수집기)가 마지막으로 신호를 보낸 뒤 지난 시간. 밤에는 원래 조용하니 낮 기준을 따로 둔다."""
    return _hours_since(ping_at, now)


def mac_down(ping_at: str, now: dt.datetime) -> bool:
    hrs = mac_silent_hours(ping_at, now)
    # 밤(23~7시)에는 맥이 신호를 안 보낸다. 22:43 이 마지막이어도 06:44 에 멈춘 것으로 보지 않게 여유를 둔다
    return hrs >= 9 or (8 <= now.hour < 23 and hrs >= 3)


def update_scan_baseline(prev_h: Dict[str, Any], scanned: int, today_str: str) -> Tuple[Dict[str, int], Optional[float], bool]:
    """포털별 최근 7일 목록 수 중앙값 기준선을 갱신하고, 오늘 목록 수가 20% 미만으로 급감했는지 판정한다."""
    hist = {k: int(v) for k, v in (prev_h.get("scan_hist") or {}).items() if isinstance(v, (int, float)) and len(str(k)) == 10}
    prev_vals = [v for k, v in sorted(hist.items()) if k < today_str and v > 0][-7:]
    median: Optional[float] = None
    dropped = False
    if len(prev_vals) >= 3:
        s = sorted(prev_vals)
        n = len(s)
        median = float(s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0)
        if median >= 5 and scanned < median * 0.2:
            dropped = True
    hist[today_str] = max(int(hist.get(today_str, 0)), int(scanned))
    # 최근 10일치만 유지
    trimmed = dict(sorted(hist.items())[-10:])
    return trimmed, median, dropped


def long_failed(statuses: List[Dict[str, Any]], today: dt.date) -> List[Dict[str, Any]]:
    """마지막 성공이 STALE_DAYS일 넘게 지난 병원. 국내 전용은 맥에서 못 받아도 오류가 안 나서 여기서만 드러난다."""
    out = []
    for h in statuses:
        if h.get("status") not in ("kr_only", "error", "warning"):
            continue
        try:
            last = dt.date.fromisoformat(str(h.get("last_ok") or "")[:10])
        except ValueError:
            # 한 번도 성공한 적 없는 국내 전용 사이트(메디잡 등)도 '오래됨'으로 본다
            if h.get("status") == "kr_only":
                out.append({"name": h["name"], "last_ok": "기록 없음"})
            continue
        if (today - last).days >= STALE_DAYS:
            out.append({"name": h["name"], "last_ok": str(h["last_ok"])[:10]})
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
    today = kst_today()
    carry_cutoff = (today - dt.timedelta(days=5)).isoformat()
    is_github_actions = bool(os.environ.get("GITHUB_ACTIONS"))
    state_for_dismiss = load_json(STATE_PATH, {})
    dismissed_ids = set((state_for_dismiss.get("dismissed_jobs") or {}).keys())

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
            kr_failed_pids.add(pid)  # 어떤 오류든 지난 공고를 이어받는다
            if is_github_actions and (portal.get("geo_restricted_kr") or _is_geo_block_error(err)):
                cache_health[pid] = {"status": "kr_only", "count": 0, "elapsed_sec": elapsed, "last_checked": now_str}
            else:
                cache_health[pid] = {"status": "error", "error": err[:160], "count": 0, "elapsed_sec": elapsed, "last_checked": now_str}
            continue
        cache_health[pid] = {"status": "ok" if raw_items else "warning", "count": len(raw_items), "elapsed_sec": elapsed, "last_checked": now_str, "last_ok": now_str}
        for raw in raw_items:
            if not is_radiographer_job(raw.title, raw.extra_text):
                continue
            cache_health[pid]["last_rad_seen"] = today.isoformat()
            hosp = attribute_hospital(portal, raw)
            raw_org = raw.org_override or hosp["name"]
            org_name = canonicalize_display_org(raw_org, raw.title)
            if not org_name:
                continue
            org_name = _stable_org(org_name, raw.title)
            region_val = raw.region_override or hosp["region"]
            place_val = raw.place_override or hosp["place"]
            if region_val in ("", "전국"):
                region_val, place_val = _extract_region(f"{org_name} {raw.title}")
            tier_val = raw.tier_override or hosp["tier"]
            org_name = region_org(org_name, region_val)
            norm_org = _norm_org(org_name)
            if norm_org in known_tier_map and not any(bad in org_name for bad in ("의원", "클리닉")):
                tier_val = known_tier_map[norm_org]
            jid = make_job_id(pid, raw.url, raw.title)
            if jid in seen_in_run or jid in dismissed_ids:
                continue
            seen_in_run.add(jid)

            emp_type, sub = employment_with_site(raw.title, raw.note or raw.extra_text, raw.emp)
            if (emp_type == "파트타임" or ONLY_THAT_DAY_RE.search(raw.title)) and oneday_passed(raw.title, today):
                continue  # 날짜가 지난 하루 알바
            dept = classify_dept(raw.title, raw.note or raw.extra_text)
            specs = extract_job_specs(raw.title, raw.note, raw.extra_text)
            cached = prev_clinic_by_id.get(jid, {})
            deadline_val = raw.deadline or cached.get("deadline") or ""
            salary_val = raw.salary or cached.get("salary") or ""
            salary_est_val = raw.salary_est or int(cached.get("salary_est") or 0)
            if not salary_val:
                salary_val, salary_est_val = _extract_salary_from_text(f"{raw.title} {raw.note} {raw.extra_text}")
            note_val = raw.note
            if not raw.deadline and cached.get("deadline") == "2099-12-31" and "채용시" not in note_val:
                note_val = f"{note_val} · 채용시 마감".strip(" ·")

            candidates.append({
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
                "_source_portal": pid,
                "_verified": now_str,
                "_salary_checked": bool(cached.get("_salary_checked") or salary_val),
            })

    # Enrich missing salaries/deadlines — prioritize under-represented regional metros (대구·부산·대전·울산·광주) first!
    _PRIORITY_ENRICH_REGIONS = {"대구", "부산", "대전", "울산", "광주", "충북", "전북", "강원"}
    need_clinic_enrich = sorted(
        [
            j for j in candidates
            if not j["closed"] and j["tier"] == "의원·로컬" and not j.get("salary")
            and not j.get("_salary_checked") and j.get("url")
        ],
        key=lambda x: (0 if x.get("region") in _PRIORITY_ENRICH_REGIONS else 1),
    )[:80]
    need_gen_enrich = [
        j for j in candidates
        if not j["closed"] and j["tier"] != "의원·로컬" and (not j.get("deadline") or (not j.get("salary") and not j.get("_salary_checked")))
        and j.get("url")
    ][:60]
    # Also run liveness verification on previously-cached ongoing postings (catches deleted/closed clinic links!)
    need_liveness = [
        j for j in candidates
        if not j["closed"] and j.get("url") and j not in need_clinic_enrich and j not in need_gen_enrich
        and (not j.get("deadline") or str(j.get("deadline")) >= "2090-01-01")
        and str(j.get("first_seen") or "")[:10] < now_str[:10]
    ][:40]
    to_enrich = need_clinic_enrich + need_gen_enrich + need_liveness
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
        elif j["tier"] in ("일반종합", "공공·의료원", "2차대학", "상급종합", "동물병원"):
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
    # 병원 공고는 합치지 않고 그대로 캐시에 둔다. 다음 실행에서 새로 받은 공고와 한꺼번에 합쳐야 결과가 매번 같다

    # Also refresh non-hospital / alternative career postings (fail-safe: carry over previous if empty)
    try:
        fresh_alt_jobs = scrape_all_alt_jobs(prev_cache.get("alt_jobs") or [])
    except Exception:
        fresh_alt_jobs = []
    if not fresh_alt_jobs:
        fresh_alt_jobs = prev_cache.get("alt_jobs") or []

    cache_payload = {
        "synced_at": now_str,
        "synced_ts": int(time.time()),
        "kr_synced_ts": int(prev_cache.get("kr_synced_ts") or 0) if is_github_actions else int(time.time()),
        "runner": "gha" if is_github_actions else "local",
        "portal_health": cache_health,
        "clinic_jobs": fresh_clinics,
        "deep_hospital_jobs": fresh_deep_hosps,
        "alt_jobs": fresh_alt_jobs,
    }
    save_json(CLINIC_CACHE_PATH, cache_payload)

    # Sync daily clinic/aggregator last_ok into state.json so GHA never reports "마지막 성공 기록 없음"
    try:
        st_now = load_json(STATE_PATH, {})
        st_ph = st_now.setdefault("portal_health", {})
        st_changed = False
        for pid_c, ch in cache_health.items():
            if ch.get("last_ok"):
                cur_ph = dict(st_ph.get(pid_c) or {})
                if ch["last_ok"] > str(cur_ph.get("last_ok") or ""):
                    cur_ph["last_ok"] = ch["last_ok"]
                    cur_ph["last_checked"] = ch.get("last_checked") or ch["last_ok"]
                    cur_ph["status"] = ch.get("status") or "ok"
                    cur_ph["consecutive_failures"] = 0
                    st_ph[pid_c] = cur_ph
                    st_changed = True
        if st_changed:
            save_json(STATE_PATH, st_now)
    except Exception:
        pass

    # Merge updated clinics & extra deep general hospitals into existing docs/jobs.json cleanly
    docs = load_json(DOCS_JOBS_PATH, {"updated": now_str, "summary": {}, "jobs": [], "hospitals": []})
    existing_hosp_jobs = [
        j for j in (docs.get("jobs") or [])
        if j.get("tier") != "의원·로컬" and not is_excluded_non_radiographer_title(j.get("field", ""))
    ]
    merged_hosps = list(existing_hosp_jobs)
    for dh in fresh_deep_hosps:
        clean_dh = {k: v for k, v in dh.items() if not k.startswith("_")}
        if not is_excluded_non_radiographer_title(clean_dh.get("field", "")) and job_matches_settings(clean_dh, settings):
            merged_hosps.append(clean_dh)
    merged_hosps = _merge_duplicate_jobs(merged_hosps)
    added_deep_hosps = max(0, len(merged_hosps) - len(existing_hosp_jobs))

    clean_clinics = [
        {k: v for k, v in cj.items() if not k.startswith("_")}
        for cj in fresh_clinics
        if not is_excluded_non_radiographer_title(cj.get("field", ""))
    ]
    for h_doc in docs.get("hospitals") or []:
        ch = cache_health.get(h_doc.get("portal_id") or "")
        if ch and ch.get("last_ok") and ch["last_ok"] > str(h_doc.get("last_ok") or ""):
            h_doc["last_ok"] = ch["last_ok"]
            h_doc["last_checked"] = ch.get("last_checked") or ch["last_ok"]
    merged_jobs = merged_hosps + clean_clinics
    merged_jobs.sort(key=_job_sort_key)

    open_hosps = [j for j in merged_jobs if not j.get("closed") and j.get("tier") != "의원·로컬"]
    clinic_stats = _compute_clinic_stats(clean_clinics, cache_payload)
    docs["jobs"] = merged_jobs
    docs["alt_jobs"] = fresh_alt_jobs
    docs["clinic_stats"] = clinic_stats
    docs.setdefault("summary", {})["open_jobs"] = len(open_hosps)
    docs["summary"]["clinic_open_jobs"] = len(clean_clinics)
    docs["summary"]["alt_open_jobs"] = len(fresh_alt_jobs)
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
    slow_skip = {
        p["id"] for p in ordered_portals
        if not p.get("is_aggregator") and p.get("cadence") != "daily"
        and all(h.get("tier") in SLOW_TIERS for h in p["hospitals"])
        and _checked_recently((state.get("portal_health") or {}).get(p["id"]) or {}, now_str)
    }
    for p in ordered_portals:
        if (p.get("cadence") == "daily" and not do_deep) or p["id"] in slow_skip:
            continue
        if any(is_hospital_active(h, settings, bool(p.get("is_aggregator"))) for h in p["hospitals"]):
            active_portals.append(p)

    active_hosp_count = sum(
        1 for p in active_portals for h in p["hospitals"] if is_hospital_active(h, settings, bool(p.get("is_aggregator")))
    )
    mode_tag = "DEEP+DAILY" if do_deep else "FAST-15M"
    print(f"[{now_str}] [{mode_tag}] Scanning {len(active_portals)} active portals ({active_hosp_count} targets)...")

    # 예전 캐시의 False 는 그림 공고를 못 읽은 것일 수 있어 버리고 다시 확인한다
    BODY_HAS_RAD.update({k: v for k, v in (state.get("recruiter_body") or {}).items() if v})
    BODY_HAS_RAD.update(state.get("recruiter_body2") or {})
    results: Dict[str, Tuple[List[RawJob], str, float]] = {}
    started = time.monotonic()
    start_body_window()
    # 해외 서버(GitHub)에서 막혀 맥이 대신 수집하는 병원은 빠른 점검 때 접속을 건너뛴다.
    # 한 곳마다 시간 초과까지 47초씩 걸려 전체 실행 시간의 대부분을 차지했다. 하루 한 번 깊은 점검 때는 다시 시도한다.
    prev_health_all: Dict[str, Any] = state.get("portal_health", {}) or {}
    kr_skip_ids = set()
    if os.environ.get("GITHUB_ACTIONS") and not do_deep:
        for p in active_portals:
            ph = prev_health_all.get(p["id"]) or {}
            if (not p.get("is_aggregator") and ph.get("status") == "kr_only"
                    and (p.get("geo_restricted_kr") or p.get("cadence") == "daily" or ph.get("last_ok"))):
                kr_skip_ids.add(p["id"])
    finished = _run_bounded(
        {p["id"]: functools.partial(run_portal, p, deep=do_deep) for p in active_portals if p["id"] not in kr_skip_ids},
        MAX_WORKERS,
        PORTAL_BUDGET_SEC,
    )
    for pid in kr_skip_ids:
        finished[pid] = (pid, [], "timeout: 해외 IP 차단 병원이라 이번 빠른 점검은 건너뜀", 0.0)
    if kr_skip_ids:
        print(f"  국내 전용 병원 {len(kr_skip_ids)}곳은 맥 수집분 유지 (접속 건너뜀)")
    for p in active_portals:
        if p["id"] in finished:
            _, items, err, elapsed = finished[p["id"]]
        else:  # 오류와 같게 처리해 이전 공고를 유지한다
            items, err, elapsed = [], "timeout: 시간 초과로 이번 실행은 건너뜀", PORTAL_BUDGET_SEC
        results[p["id"]] = (items, err, elapsed)
    _mark(f"portals {len(finished)}/{len(active_portals)}", started)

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
            # Backfill fingerprints from already-published docs/jobs.json so local --dry-run / renamed orgs never re-alert on GHA!
            if state.get("initialized") and pj.get("tier") != "의원·로컬" and pj.get("org") and pj.get("field"):
                seen_fps.setdefault(make_job_fingerprint(str(pj["org"]), str(pj["field"])), str(pj.get("first_seen") or now_str))
    # 이미 화면에 있던 공고는 등급만 바뀌어도(의원·로컬 -> 공공 등) 새 공고로 알리지 않는다
    published_ids = {j.get("id") for j in prev_docs.get("jobs") or [] if isinstance(j, dict) and not j.get("unalerted")}
    prev_first = {j.get("id"): str(j["first_seen"]) for j in prev_docs.get("jobs") or [] if isinstance(j, dict) and j.get("first_seen")}
    agg_carried_jobs: List[Dict[str, Any]] = []
    is_github_actions = bool(os.environ.get("GITHUB_ACTIONS"))
    geo_carried_jobs: List[Dict[str, Any]] = []
    kr_ok = load_json(STATE_PATH.parent / "kr_ping.json", {}).get("ok") or {}
    today = kst_today()
    carry_cutoff = (today - dt.timedelta(days=5)).isoformat()
    dismissed_map: Dict[str, str] = dict(state.get("dismissed_jobs") or {})
    dismiss_cutoff = (today - dt.timedelta(days=30)).isoformat()
    dismissed_map = {k: v for k, v in dismissed_map.items() if str(v)[:10] >= dismiss_cutoff}
    dismissed_ids = set(dismissed_map.keys())

    def recently_ok(pid: str) -> bool:
        """닷새 안에 목록을 정상으로 본 곳이면, 오래된 상시 채용 공고도 그때까지는 살아 있던 것이다."""
        return str((portal_health.get(pid) or {}).get("last_ok") or "")[:10] >= carry_cutoff

    def carry_previous(portal: Dict[str, Any]) -> None:
        """이번에 접속하지 않은(못 한) 병원은 지난 공고를 그대로 둔다."""
        pid = portal["id"]
        for h in portal["hospitals"]:
            if not is_hospital_active(h, settings, False):
                continue
            for pj in prev_jobs_by_org.get(h["name"], []):
                if pj.get("site") != portal["site_url"] or not job_matches_settings(pj, settings):
                    continue
                dl = str(pj.get("deadline") or "")
                lf = days_left(dl)
                mac_checked = str(kr_ok.get(pid, ""))[:10] >= (kst_today() - dt.timedelta(days=2)).isoformat()
                if (not dl or dl >= "2090-01-01") and str(pj.get("first_seen") or "")[:10] < carry_cutoff and not mac_checked and pid not in slow_skip and not recently_ok(pid):
                    continue
                if lf is None or lf >= 0:
                    cj = dict(pj)
                    geo_carried_jobs.append(cj)
                    c_org = _norm_org(cj["org"])
                    direct_job_sigs.add((c_org, _norm_title_key(cj["field"])))
                    direct_job_sigs.add((c_org, cj.get("dept", "기타"), "*"))

    def carry_agg(portal: Dict[str, Any]) -> None:
        """이번에 접속하지 못한 채용사이트의 병원 공고도 지난 것을 그대로 둔다(알림 대기 표시 포함)."""
        for pj in prev_docs.get("jobs") or []:
            if not isinstance(pj, dict) or pj.get("closed") or pj.get("tier") == "의원·로컬" \
                    or pj.get("site") != portal["site_url"] or pj.get("id") in dismissed_ids:
                continue
            dl = str(pj.get("deadline") or "")
            lf = days_left(dl)
            if (lf is not None and lf < 0) or ((not dl or dl >= "2090-01-01") and str(pj.get("first_seen") or "")[:10] < carry_cutoff and not recently_ok(portal["id"])):
                continue
            agg_carried_jobs.append(dict(pj))

    # Phase 1: Collect portal health & candidate radiographer jobs
    for portal in ordered_portals:
        pid = portal["id"]
        is_agg = bool(portal.get("is_aggregator"))
        if pid in slow_skip:
            carry_previous(portal)
        if pid not in results:
            continue

        raw_items, err, elapsed = results[pid]
        prev_h = portal_health.get(pid, {"consecutive_failures": 0, "alerted": False, "last_ok": ""})
        # 국내 전용 병원은 해외 서버에 오류 대신 빈 목록을 주기도 한다. 그대로 믿으면 맥에서 올린 공고가 지워진다
        if not err and not raw_items and is_github_actions and portal.get("geo_restricted_kr"):
            err = "시간 초과: 해외 IP에서 빈 목록"

        if err:
            # Self-healing overseas firewall handler on GitHub Actions (US runner IP):
            # Any portal marked geo_restricted_kr, daily-cadence, or previously healthy that hits timeout/403/reset on GHA
            # is treated as kr_only with automatic cache carry-over instead of noisy false alerts or wiping clinic samples.
            auto_kr_block = (
                is_github_actions
                and _is_geo_block_error(err)
                and (portal.get("geo_restricted_kr") or portal.get("cadence") == "daily" or bool(prev_h.get("last_ok")))
            )
            if (is_github_actions and portal.get("geo_restricted_kr")) or auto_kr_block:
                if is_agg:
                    kr_failed_deep_pids.add(pid)
                cache_last_ok = str(((prev_cache.get("portal_health") or {}).get(pid) or {}).get("last_ok") or "")
                portal_health[pid] = {
                    **{k: prev_h[k] for k in ("scan_hist", "baseline_median", "last_rad_seen", "consecutive_empty") if k in prev_h},
                    "status": "kr_only",
                    "consecutive_failures": 0,
                    "alerted": False,
                    "last_error": err if "시간 초과" in err else "해외 IP 차단 (로컬 Mac 앱에서 정상 수집)",
                    "last_checked": now_str,
                    "last_ok": max(prev_h.get("last_ok", ""), kr_ok.get(pid, ""), cache_last_ok),
                    "total_scanned": 0,
                    "elapsed_sec": elapsed,
                }
                (carry_agg if is_agg else carry_previous)(portal)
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
                **{k: prev_h[k] for k in ("scan_hist", "baseline_median", "last_rad_seen", "consecutive_empty") if k in prev_h},
                "status": "error",
                "consecutive_failures": fails,
                "alerted": alerted,
                "last_error": err,
                "last_checked": now_str,
                "last_ok": prev_h.get("last_ok", ""),
                "total_scanned": 0,
                "elapsed_sec": elapsed,
            }
            if is_agg:
                kr_failed_deep_pids.add(pid)
            (carry_agg if is_agg else carry_previous)(portal)  # 접속 실패는 공고가 내려간 것이 아니다
            continue

        if prev_h.get("alerted"):
            recovered_portals.append(
                {"id": pid, "hospitals": [h["name"] for h in portal["hospitals"] if is_hospital_active(h, settings, is_agg)]}
            )
        # Track consecutive empty results and 7-day median baseline drops so silent site redesigns surface a warning
        prev_empty = int(prev_h.get("consecutive_empty", 0))
        consec_empty = (prev_empty + 1) if len(raw_items) == 0 else 0
        is_generic = portal.get("adapter") == "generic_html"
        scan_hist, base_med, base_drop = update_scan_baseline(prev_h, len(raw_items), today.isoformat())
        is_legit_empty = len(raw_items) == 0 and not base_drop and (
            portal.get("adapter") in ("recruiter", "ninehire", "greeting")
            or (bool(prev_h.get("last_ok")) and (not is_generic or consec_empty < 30))
        )
        status_val = "warning" if base_drop else ("ok" if (len(raw_items) > 0 or is_legit_empty) else "warning")
        warn_msg = ""
        if base_drop and base_med is not None:
            warn_msg = f"목록 급감 (평소 {int(base_med)}건 → {len(raw_items)}건, 개편 점검 필요)"
        elif status_val != "ok":
            warn_msg = "목록 장기간 0건 (게시판 개편 점검 필요)" if consec_empty >= 30 else "목록 0건 (동적 페이지 점검 필요)"
        portal_health[pid] = {
            "status": status_val,
            "consecutive_failures": 0,
            "consecutive_empty": consec_empty,
            "alerted": False,
            "last_error": warn_msg,
            "last_checked": now_str,
            "last_ok": now_str if (len(raw_items) > 0 and not base_drop) else prev_h.get("last_ok", ""),
            "total_scanned": len(raw_items),
            "elapsed_sec": elapsed,
            "scan_hist": scan_hist,
            "baseline_median": int(base_med) if base_med is not None else int(prev_h.get("baseline_median") or 0),
            "last_rad_seen": prev_h.get("last_rad_seen", ""),
        }

        if not raw_items and (base_drop or consec_empty <= 2):
            if is_agg:
                kr_failed_deep_pids.add(pid)  # 캐시에 있던 공고도 지우지 않는다
            (carry_agg if is_agg else carry_previous)(portal)  # 목록이 갑자기 0건이면 두 번까지는 지난 공고를 둔다

        for raw in raw_items:
            if not is_radiographer_job(raw.title, raw.extra_text):
                continue
            portal_health[pid]["last_rad_seen"] = today.isoformat()
            hosp = attribute_hospital(portal, raw)
            org_name = raw.org_override or hosp["name"]
            if is_agg:
                org_name = canonicalize_display_org(org_name, raw.title)
                if not org_name:
                    continue
                org_name = _stable_org(org_name, raw.title)
            tier_val = raw.tier_override or hosp["tier"]
            region_val = raw.region_override or hosp["region"]
            place_val = raw.place_override or hosp["place"]
            if is_agg and region_val in ("", "전국"):
                region_val, place_val = _extract_region(f"{org_name} {raw.title}")
            if is_agg and place_val == region_val:  # '대구'로만 적힌 경산중앙병원처럼, 이름 앞의 도시가 더 정확하다
                city = next((c for c in _CITY_TO_REGION if org_name.startswith(c)), "")
                if city:
                    region_val, place_val = _extract_region(city)

            org_name = region_org(org_name, region_val)
            norm_org = _norm_org(org_name)
            if is_agg and norm_org in known_tier_map and not any(bad in org_name for bad in ("의원", "클리닉")):
                tier_val = known_tier_map[norm_org]

            # In fast 15-min runs, skip clinic rows (served cleanly from 24h clinic_cache.json)
            if not do_deep and tier_val == "의원·로컬":
                continue

            jid = make_job_id(pid, raw.url, raw.title)
            if jid in seen_in_run or jid in dismissed_ids:
                continue
            seen_in_run.add(jid)

            emp_type, sub = employment_with_site(raw.title, raw.note or raw.extra_text, raw.emp)
            if (emp_type == "파트타임" or ONLY_THAT_DAY_RE.search(raw.title)) and oneday_passed(raw.title, today):
                continue  # 날짜가 지난 하루 알바
            dept = classify_dept(raw.title, raw.note or raw.extra_text)
            specs = extract_job_specs(raw.title, raw.note, raw.extra_text)

            cached = prev_clinic_by_id.get(jid) if tier_val == "의원·로컬" else seen_jobs.get(jid, {})
            if not isinstance(cached, dict):
                cached = {}
            cached_dl = cached.get("deadline") or ""
            if not raw.deadline and cached_dl and cached_dl == raw.start:
                cached_dl = ""  # 예전에 등록일을 마감일로 잘못 저장한 값. 상세 페이지에서 다시 읽는다
            deadline_val = raw.deadline or cached_dl
            salary_val = raw.salary or cached.get("salary") or ""
            salary_est_val = raw.salary_est or int(cached.get("salary_est") or 0)
            if not salary_val:
                salary_val, salary_est_val = _extract_salary_from_text(f"{raw.title} {raw.note} {raw.extra_text}")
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
                "first_seen": min(x for x in (cached.get("first_seen"), prev_first.get(jid), now_str) if x),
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
    need_dl = [
        j for j in candidates
        if not j["closed"] and j["tier"] != "의원·로컬" and not j["deadline"]
        and j.get("url") and j["url"] != j.get("site")  # 목록 주소는 상세가 아니라서 남의 '마감'을 읽는다
    ]
    need_sal: List[Dict[str, Any]] = []
    if do_deep:
        _PRIORITY_ENRICH_REGIONS = {"대구", "부산", "대전", "울산", "광주", "충북", "전북", "강원"}
        need_sal = sorted(
            [
                j for j in candidates
                if not j["closed"] and j["tier"] == "의원·로컬" and not j.get("salary")
                and not j.get("_salary_checked") and j.get("url")
            ],
            key=lambda x: (0 if x.get("region") in _PRIORITY_ENRICH_REGIONS else 1),
        )[:80]
        need_gen_sal = [
            j for j in candidates
            if not j["closed"] and j["tier"] != "의원·로컬" and not j.get("salary")
            and not j.get("_salary_checked") and j.get("url") and j not in need_dl
        ][:60]
        need_sal.extend(need_gen_sal)

        need_liveness = [
            j for j in candidates
            if not j["closed"] and j.get("url") and j not in need_dl and j not in need_sal
            and (not j.get("deadline") or str(j.get("deadline")) >= "2090-01-01")
            and str(j.get("first_seen") or "")[:10] < now_str[:10]
        ][:40]
        need_sal.extend(need_liveness)

    need_enrich = need_dl + need_sal
    if need_enrich:
        enriched = _run_bounded(
            {i: functools.partial(enrich_job_deadline, j["url"]) for i, j in enumerate(need_enrich)},
            10,
            ENRICH_BUDGET_SEC,
        )
        for i, (dl, hint, is_cl, sal_lbl, sal_est) in enriched.items():
            j = need_enrich[i]
            j["_salary_checked"] = True
            if sal_lbl and not j.get("salary"):
                j["salary"] = sal_lbl
                j["salary_est"] = sal_est
            if is_cl:
                j["closed"] = True
            elif dl and not j.get("deadline"):
                j["deadline"] = dl
                if hint and hint not in (j.get("note") or ""):
                    j["note"] = f"{j['note']} · {hint}".strip(" ·")
        _mark(f"enrich {len(enriched)}/{len(need_enrich)}", started)

    # 이번에 목록에서 못 본 채용사이트 공고(깊은 수집에서만 보이거나 접속이 막힌 곳)를 캐시에서 꺼내
    # 새로 받은 공고와 똑같은 절차로 거르고 합친다. 따로 합치면 맥과 서버의 결과가 달라 공고가 들락거린다
    have_cand = {j["id"] for j in candidates}
    cache_members: Dict[str, Dict[str, Any]] = {}
    still_open: Dict[str, str] = {}
    if do_deep:
        # 채용사이트 검색은 아직 접수 중인 공고도 가끔 빠뜨린다. 목록에서 사라진 것은 상세 페이지에 남은 마감일이 있으면 둔다
        cand_urls = {j.get("url") for j in candidates}
        gone = [o for o in prev_cache.get("deep_hospital_jobs") or []
                if o.get("id") not in have_cand and o.get("url") not in cand_urls
                and o.get("_source_portal") not in kr_failed_deep_pids and (days_left(o.get("deadline")) or 0) >= 0][:80]
        checked = _run_bounded({o["id"]: functools.partial(enrich_job_deadline, o["url"]) for o in gone if o.get("url")}, 10, 60)
        for oid, (dl, _hint, is_cl, _lbl, _est) in checked.items():
            if not is_cl and dl and dl < "2090" and (days_left(dl) or 0) >= 0:
                still_open[oid] = dl
        _mark(f"recheck {len(still_open)}/{len(gone)}", started)
    for old in prev_cache.get("deep_hospital_jobs") or []:
        oid = old.get("id")
        if not oid or oid in dismissed_ids or (do_deep and oid not in still_open and old.get("_source_portal") not in kr_failed_deep_pids):
            continue
        if oid in still_open:
            old = {**old, "deadline": still_open[oid], "_verified": now_str}
        cache_members[oid] = old
        if oid in have_cand:
            continue
        san = _sanitize_cached_job(old, known_tier_map, carry_cutoff)
        if not san:
            continue
        san["org"] = region_org(_stable_org(san["org"], san.get("field", "")), san.get("region", ""))
        # 등급은 수집할 때 원래 이름과 주소까지 보고 정한 값을 쓴다(정리된 이름만으로 다시 정하면 의원으로 바뀌기도 한다)
        san["tier"] = known_tier_map.get(_norm_org(san["org"])) or old.get("tier") or san["tier"]
        if san["tier"] == "의원·로컬" or not job_matches_settings(san, settings):
            continue
        have_cand.add(oid)
        candidates.append({
            **san,
            "closed": False,
            "_portal_id": old.get("_source_portal") or "",
            "_source_portal": old.get("_source_portal") or "",
            "_hosp_count_key": san["org"],
            "_is_agg": True,
            "_norm_org": _norm_org(san["org"]),
            "_salary_checked": bool(old.get("_salary_checked")),
            "_cached": old,
        })

    # Phase 3: Finalize closed status, cross-source deduplication, per-hospital counts, new_jobs & seen_jobs
    all_rad_jobs: List[Dict[str, Any]] = []
    fresh_clinic_cache_items: List[Dict[str, Any]] = []
    new_jobs: List[Dict[str, Any]] = []
    deadline_changes: List[Dict[str, Any]] = []

    def track_carried(job: Dict[str, Any]) -> None:
        """직접 읽지 않고 이어받은 공고(맥이 읽은 국내 전용 병원, 캐시)의 마감 변경도 알린다. 처음 볼 때는 기준만 잡는다."""
        info = seen_jobs.get(job["id"])
        info = info if isinstance(info, dict) else {}
        closed, new_dl, old_dl = bool(job.get("closed")), str(job.get("deadline") or ""), str(info.get("deadline") or "")
        if info.get("cv") and not info.get("closed") and "2000" < old_dl < "2090":
            if closed and old_dl > today_iso:
                deadline_changes.append({"job": job, "kind": "조기마감", "old_deadline": old_dl, "new_deadline": "조기마감"})
            elif not closed and "2000" < new_dl < "2090" and new_dl != old_dl:
                deadline_changes.append({"job": job, "kind": "마감연장" if new_dl > old_dl else "마감변경", "old_deadline": old_dl, "new_deadline": new_dl})
        elif closed and not info:
            return
        base = info or {"org": job.get("org", ""), "field": job.get("field", ""), "first_seen": job.get("first_seen") or now_str}
        seen_jobs[job["id"]] = {**base, "deadline": new_dl or old_dl, "closed": closed, "last_seen": now_str, "cv": 1}

    portal_rad_by_hosp: Dict[str, int] = {}
    agg_seen_sigs: set = set()
    rep_originals: Dict[str, Dict[str, Any]] = {}
    direct_cores: set = set()  # (병원, 괄호 뺀 제목 핵심, 마감일)
    closed_official: dict = {}
    direct_titles: dict = {}
    closed_titles: Dict[str, set] = {}  # 공식 공고 제목 → 병원 표기
    today_iso = kst_today().isoformat()
    sound_tiers_cfg = set(settings.get("alert_sound_tiers") or ["상급종합", "2차대학"])

    candidates = [
        j for j in candidates
        if not is_result_notice(j["field"]) and not is_excluded_non_radiographer_title(j["field"])
        and not (j["_is_agg"] and last_year_post(j["field"], j["deadline"], today))
    ]  # 이어받은 예전 항목 포함

    # 그림 공고처럼 자동으로 못 읽는 마감일은 eligibility.json 의 손 입력 항목(auto=false)을 쓴다
    manual = load_json(DOCS_JOBS_PATH.parent / "eligibility.json", {}).get("jobs") or {}
    apply_site_dates(candidates, manual)  # 사람인·잡코리아 목록 날짜보다 상세 페이지에서 확인한 날짜가 우선
    for j in candidates:
        m = manual.get(j.get("id")) or {}
        if (not j["deadline"] or j["deadline"] >= "2090") and m.get("deadline"):  # 화면(jobs.js)과 같은 기준
            j["deadline"] = m["deadline"]
            if m.get("dl_ocr") and "그림 판독" not in (j.get("note") or ""):
                j["note"] = f"{j.get('note') or ''} · 마감일 그림 판독(원문 확인)".strip(" ·")

    # 병원 공식 공고를 먼저 등록한다. 채용사이트끼리는 지금 화면에 있는 공고가 먼저(대표가 실행마다 바뀌지 않게)
    shown_ids = {j.get("id") for j in prev_docs.get("jobs") or [] if isinstance(j, dict) and not j.get("closed")}
    portal_rank = {p["id"]: i for i, p in enumerate(ordered_portals)}
    candidates.sort(key=lambda j: (
        (1, j["id"] not in shown_ids, portal_rank.get(j["_portal_id"], 999), j["id"]) if j["_is_agg"] else (0, False, 0, "")))
    official_assoc = {_assoc_key(j) for j in [c for c in candidates if not c["_is_agg"]] + geo_carried_jobs if not j.get("closed")} - {None}

    for j in candidates:
        dl_left = days_left(j["deadline"])
        is_closed = bool(j["closed"]) or (dl_left is not None and dl_left < 0)
        j["closed"] = is_closed

        norm_org = j["_norm_org"]
        title_key = _norm_title_key(j["field"], j["org"])
        sig_exact = (norm_org, title_key)
        sig_dept_dl = (norm_org, j["dept"], j["deadline"] or "")
        is_clinic = j["tier"] == "의원·로컬"

        if is_clinic:
            if not is_closed:
                fresh_clinic_cache_items.append({
                    **{k: v for k, v in j.items() if not k.startswith("_")},
                    "_source_portal": j["_source_portal"],
                    "_verified": now_str,
                    "_salary_checked": j["_salary_checked"],
                })
            continue

        if j["_is_agg"] and j["_portal_id"] != "alio_public":  # 합치기 전 원본을 다음 실행용으로 남긴다
            if is_closed:
                cache_members.pop(j["id"], None)
            else:
                old = j.get("_cached") or cache_members.get(j["id"])
                if old and (j.get("_cached") or (not do_deep and old.get("deadline") == j["deadline"])):
                    cache_members[j["id"]] = old
                else:
                    cache_members[j["id"]] = {
                        **{k: v for k, v in j.items() if not k.startswith("_")},
                        "_source_portal": j["_source_portal"],
                        "_verified": now_str,
                        "_salary_checked": j["_salary_checked"],
                    }

        if not j["_is_agg"]:
            if not is_closed:
                direct_job_sigs.add(sig_exact)
                if j["deadline"]:
                    direct_job_sigs.add(sig_dept_dl)
                direct_job_sigs.add((norm_org, j["dept"], "*"))
                direct_titles.setdefault(_full_title_key(j["field"]), set()).add(norm_org)
                core = _core_title_key(j["field"], j["org"])
                if len(core) >= 4 and j["deadline"]:
                    direct_cores.add((norm_org, core, j["deadline"]))
            elif j["deadline"]:
                key = _official_closed_key(j, norm_org)
                closed_official[key] = max(j["deadline"], closed_official.get(key, ""))
                closed_titles.setdefault(_full_title_key(j["field"]), set()).add(norm_org)
        else:
            if _assoc_key(j) in official_assoc:
                continue
            # 공식 게시판에서 마감된 공고가 채용사이트(잡알리오 등)에 열린 것처럼 남는 경우도 버린다
            if _copy_of_closed_official(j, norm_org, closed_official) or _same_as_official_title(j, norm_org, direct_titles) \
                    or _same_as_official_title(j, norm_org, closed_titles):
                _lend_type(j, norm_org, all_rad_jobs)
                continue
            if (norm_org, _core_title_key(j["field"], j["org"]), j["deadline"]) in direct_cores:
                _lend_type(j, norm_org, all_rad_jobs)
                continue
            if (
                sig_exact in direct_job_sigs
                or (j["deadline"] and sig_dept_dl in direct_job_sigs)
                or (norm_org, j["dept"], "*") in direct_job_sigs
            ):
                _lend_type(j, norm_org, all_rad_jobs)
                continue
            # Merge into existing open aggregator posting if duplicate across portals (`잡코리아, 사람인 수집`)
            if not is_closed:
                clean_tmp = {k: v for k, v in j.items() if not k.startswith("_")}
                dup_idx = -1
                for idx_e, ex in enumerate(all_rad_jobs):
                    if not ex.get("closed") and ex.get("tier") == clean_tmp["tier"] and _extract_source_tags(ex.get("note", "")):
                        if _are_duplicate_agg_jobs(rep_originals.get(ex["id"], ex), clean_tmp):
                            dup_idx = idx_e
                            break
                if dup_idx >= 0:
                    all_rad_jobs[dup_idx] = _merge_two_agg_jobs(all_rad_jobs[dup_idx], clean_tmp)
                    agg_seen_sigs.add(sig_exact)
                    continue
                agg_seen_sigs.add(sig_exact)
                rep_originals[j["id"]] = dict(clean_tmp)

        count_key = j["_hosp_count_key"]
        clean_job = {k: v for k, v in j.items() if not k.startswith("_")}
        all_rad_jobs.append(clean_job)

        if j.get("_cached"):
            track_carried(clean_job)
            continue  # 새로 본 것이 아니라서 새 공고 알림·이력에는 세지 않는다

        if not is_closed:
            portal_rad_by_hosp[count_key] = portal_rad_by_hosp.get(count_key, 0) + 1
            fp = make_job_fingerprint(clean_job["org"], clean_job["field"])
            if clean_job["id"] not in seen_jobs and fp not in seen_fps and clean_job["id"] not in published_ids:
                new_jobs.append(clean_job)

        # Detect deadline extension / shortening / early close on previously-seen open postings
        prev_info = prev_seen_snapshot.get(clean_job["id"])
        if prev_info and not prev_info.get("closed"):
            old_dl = str(prev_info.get("deadline") or "")
            new_dl = str(clean_job.get("deadline") or "")
            if "2000-01-01" <= old_dl < "2090-01-01":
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
            (x for x in h_list if clean_job["id"] in (x.get("id"), x.get("jid")) or (x.get("month") == h_month and x.get("field") == clean_job["field"])),
            None,
        )
        if existing_h:
            existing_h["deadline"] = clean_job.get("deadline") or existing_h.get("deadline") or ""
        elif official_h := next((x for x in h_list if str(x.get("id", "")).startswith("of-") and not x.get("jid")
                                 and x.get("month") == h_month and x.get("dept") == clean_job["dept"]), None):
            official_h["jid"] = clean_job["id"]  # 공식 게시판에서 이미 센 공고와 짝지어 두 번 세지 않는다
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
            if len(h_list) > 100:
                history[h_org] = sorted(h_list, key=lambda e: str(e.get("month") or ""), reverse=True)[:100]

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
            "cv": 1,
        }

    # Merge carried-over open jobs from KR-only direct portals during GitHub Actions runs
    if geo_carried_jobs:
        existing_ids = {j["id"] for j in all_rad_jobs}
        for cj in geo_carried_jobs:
            if cj.get("id") not in existing_ids:
                all_rad_jobs.append(cj)
                existing_ids.add(cj["id"])
                track_carried(cj)
                portal_rad_by_hosp[cj["org"]] = portal_rad_by_hosp.get(cj["org"], 0) + 1

    if is_github_actions:  # 맥이 '마감'으로 올린 국내 전용 병원 공고
        geo_sites = {p.get("site_url") for p in ordered_portals if p.get("geo_restricted_kr") and not p.get("is_aggregator")}
        now_ids = {j["id"] for j in all_rad_jobs} | dismissed_ids
        for pj in prev_docs.get("jobs") or []:
            if isinstance(pj, dict) and pj.get("closed") and pj.get("site") in geo_sites and pj.get("id") not in now_ids:
                track_carried(pj)

    # Phase 3.5: Daily Clinic Cache Update (if do_deep) OR Cache Merge (if fast 15-min run)
    active_cache: Dict[str, Any] = dict(prev_cache)
    if do_deep:
        if kr_failed_deep_pids:
            for old in prev_cache.get("clinic_jobs") or []:
                if old.get("_source_portal") in kr_failed_deep_pids:
                    san = _sanitize_cached_job(old, known_tier_map, carry_cutoff)
                    if san and san.get("tier") == "의원·로컬":
                        fresh_clinic_cache_items.append(san)

        dedup_clinics = _dedup_prefer_salary(fresh_clinic_cache_items)
        daily_health = {
            pid: portal_health[pid]
            for pid in portal_health
            if pid in _PORTAL_SOURCE_LABELS and pid != "alio_public"
        }
        active_cache = {
            "synced_at": now_str,
            "synced_ts": int(time.time()),
            "kr_synced_ts": int(prev_cache.get("kr_synced_ts") or 0) if is_github_actions else int(time.time()),
            "runner": "gha" if is_github_actions else "local",
            "portal_health": daily_health,
            "clinic_jobs": dedup_clinics,
            "deep_hospital_jobs": sorted(cache_members.values(), key=lambda x: str(x.get("id"))),
        }
        # 타직종 공고도 같이 갱신 (빠뜨리면 캐시에서 지워져 '타직종 공고 0건'이 된다)
        alt = _run_bounded({"alt": functools.partial(scrape_all_alt_jobs, prev_cache.get("alt_jobs") or [])}, 1, ALT_BUDGET_SEC).get("alt") or []
        _mark(f"alt {len(alt)}", started)
        active_cache["alt_jobs"] = alt or prev_cache.get("alt_jobs") or []
        active_cache["alt_synced_ts"] = int(time.time()) - (0 if alt else ALT_REFRESH_SEC - 3600)
        if not dry_run or write_docs:
            save_json(CLINIC_CACHE_PATH, active_cache)

        for cj in dedup_clinics:
            all_rad_jobs.append({k: v for k, v in cj.items() if not k.startswith("_")})
    else:
        # 타직종(대한항공 RI 등)은 의원 캐시와 달리 3시간마다 새로 받는다
        if time.time() - float(prev_cache.get("alt_synced_ts") or 0) > ALT_REFRESH_SEC:
            alt = _run_bounded({"alt": functools.partial(scrape_all_alt_jobs, prev_cache.get("alt_jobs") or [])}, 1, ALT_BUDGET_SEC).get("alt") or []
            _mark(f"alt {len(alt)}", started)
            if alt or prev_cache.get("alt_jobs"):
                active_cache["alt_jobs"] = alt or prev_cache["alt_jobs"]
                # 전부 실패했으면 매번이 아니라 1시간 뒤에 다시 받는다
                active_cache["alt_synced_ts"] = int(time.time()) - (0 if alt else ALT_REFRESH_SEC - 3600)
                if not dry_run or write_docs:
                    save_json(CLINIC_CACHE_PATH, active_cache)
        members = sorted(cache_members.values(), key=lambda x: str(x.get("id")))
        if members != sorted(prev_cache.get("deep_hospital_jobs") or [], key=lambda x: str(x.get("id"))):
            active_cache["deep_hospital_jobs"] = members
            if not dry_run or write_docs:
                save_json(CLINIC_CACHE_PATH, active_cache)
        # Fast 15-min run: merge surviving cached clinics + deep general hospitals cleanly without re-scraping
        for cached_c in prev_cache.get("clinic_jobs") or []:
            if cached_c.get("id") in dismissed_ids:
                continue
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
                if sig not in direct_job_sigs and dsig not in direct_job_sigs and sig not in agg_seen_sigs and _assoc_key(clean_c) not in official_assoc:
                    agg_seen_sigs.add(sig)
                    twin = next((i for i, ex in enumerate(all_rad_jobs) if not ex.get("closed") and ex.get("tier") == clean_c["tier"]
                                 and _extract_source_tags(ex.get("note", "")) and _are_duplicate_agg_jobs(ex, clean_c)), -1)
                    if twin >= 0:
                        all_rad_jobs[twin] = _merge_two_agg_jobs(all_rad_jobs[twin], clean_c)
                    else:
                        all_rad_jobs.append(clean_c)

    # 접속이 막힌 채용사이트에서 이어받은 공고 중 캐시에 없던 것을 더한다. 위에서 이미 거르거나 합친 것은 되살리지 않는다
    have_ids = have_cand | {j.get("id") for j in all_rad_jobs}
    for cached_dh in agg_carried_jobs:
        if cached_dh.get("id") in dismissed_ids or cached_dh.get("id") in have_ids:
            continue
        clean_dh = {k: v for k, v in cached_dh.items() if not k.startswith("_")}
        if not job_matches_settings(clean_dh, settings):
            continue
        sig = (_norm_org(clean_dh["org"]), _norm_title_key(clean_dh["field"]))
        dsig = (_norm_org(clean_dh["org"]), clean_dh.get("dept", "기타"), "*")
        if sig in direct_job_sigs or dsig in direct_job_sigs or sig in agg_seen_sigs:
            continue
        if (_norm_org(clean_dh["org"]), _core_title_key(clean_dh["field"], clean_dh["org"]), clean_dh.get("deadline")) in direct_cores:
            continue
        if _copy_of_closed_official(clean_dh, _norm_org(clean_dh["org"]), closed_official) or _same_as_official_title(clean_dh, _norm_org(clean_dh["org"]), direct_titles):
            continue
        agg_seen_sigs.add(sig)
        have_ids.add(clean_dh.get("id"))
        all_rad_jobs.append(clean_dh)

    def _history_summary(h_name: str) -> Dict[str, Any]:
        return summarize_history(history.get(h_name) or [])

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
            if (is_daily_only or pid in slow_skip) and active and pid not in results and ph:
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

    all_rad_jobs = _drop_portal_copies(_merge_duplicate_jobs(all_rad_jobs, rep_originals))
    kept_ids = {j["id"] for j in all_rad_jobs}
    new_jobs = [j for j in new_jobs if j["id"] in kept_ids]
    for j in all_rad_jobs:
        if j.get("tier") != "의원·로컬" and not j.get("beds"):
            b = lookup_hospital_beds(j.get("org", ""))
            if b > 0:
                j["beds"] = b
    for h in hospital_statuses:
        if not h.get("beds"):
            b = lookup_hospital_beds(h.get("name", ""))
            if b > 0:
                h["beds"] = b
        if h.get("active") and h.get("tier") in ("상급종합", "2차대학") and h.get("open_rad_jobs", 0) == 0:
            ph_h = portal_health.get(h.get("portal_id") or "") or {}
            last_rad = str(ph_h.get("last_rad_seen") or "")
            if not last_rad and (h.get("history") or {}).get("last_month"):
                last_rad = f"{h['history']['last_month']}-28"
            if last_rad:
                try:
                    if (today - dt.date.fromisoformat(last_rad[:10])).days >= 60:
                        h["zero_rad_60d"] = True
                except ValueError:
                    pass
    # 알림 없는 수집(kr_sync 의 --dry-run)에서 처음 본 공고는 표시를 남겨,
    # 다음 정식 실행에서 텔레그램을 보낸다.
    pending_ids = {p.get("id") for p in (prev_docs.get("jobs") or []) if p.get("unalerted")}
    # unalerted 값이 숫자면 전송 실패로 다시 보내는 횟수다
    alert_tries = {p.get("id"): p.get("unalerted") for p in (prev_docs.get("jobs") or [])
                   if isinstance(p.get("unalerted"), int) and not isinstance(p.get("unalerted"), bool)}
    new_ids = {j["id"] for j in new_jobs}
    for j in all_rad_jobs:
        flagged = bool(j.pop("unalerted", False)) or j["id"] in pending_ids
        if j.get("closed") or j.get("tier") == "의원·로컬":
            continue
        if dry_run:
            if flagged or j["id"] in new_ids:
                j["unalerted"] = alert_tries.get(j["id"], True)
        elif flagged and j["id"] not in new_ids:
            new_jobs.append(j)
            new_ids.add(j["id"])

    # 공고 주소는 http(s)만 남긴다 (병원 게시판에 javascript: 같은 주소가 섞여도 공개 화면에 그대로 싣지 않는다)
    for j in all_rad_jobs:
        for k in ("url", "site"):
            v = str(j.get(k) or "").strip()
            if v and not re.match(r"https?://", v, re.I):
                j[k] = j.get("site") if k == "url" and re.match(r"https?://", str(j.get("site") or ""), re.I) else ""
    # 최종 방어선: 과거 캐시·병합 경로로 들어온 비방사선사 공고가 절대 공개 JSON에 남지 않게 필터링
    all_rad_jobs = [j for j in all_rad_jobs if not is_excluded_non_radiographer_title(j.get("field", ""))]
    fill_deadline_from_gojobs(all_rad_jobs, active_cache.get("alt_jobs") or [], today_iso)
    # 오늘 마감 공고 중 마감 시각(예: 09:00 마감)이 이미 지난 공고는 즉시 마감(closed=True) 처리
    now_hm_kst = dt.datetime.now(KST).strftime("%H:%M")
    for j in all_rad_jobs:
        if j.get("closed") or str(j.get("deadline") or "")[:10] != today_iso:
            continue
        m_hm = re.search(r"(\d{1,2}):(\d{2})\s*마감", str(j.get("note") or ""))
        hm_val = f"{int(m_hm.group(1)):02d}:{m_hm.group(2)}" if m_hm else str((manual.get(j.get("id")) or {}).get("time") or "")
        if hm_val and re.fullmatch(r"\d{2}:\d{2}", hm_val) and hm_val < now_hm_kst:
            j["closed"] = True
    all_rad_jobs.sort(key=_job_sort_key)
    open_jobs = [j for j in all_rad_jobs if not j.get("closed") and j.get("tier") != "의원·로컬"]
    clinic_open_jobs = [j for j in all_rad_jobs if not j.get("closed") and j.get("tier") == "의원·로컬"]
    clinic_stats = _compute_clinic_stats(clinic_open_jobs, active_cache)

    active_statuses = [h for h in hospital_statuses if h["active"]]
    total_active = len(active_statuses)
    now_kst = dt.datetime.now(KST)
    stale_kr = [h for h in active_statuses if kr_only_stale(h, now_kst)]
    for h in stale_kr:
        h["stale"] = True
    ok_hospitals = sum(1 for h in active_statuses if h["status"] in ("ok", "kr_only") and not h.get("stale"))
    warn_hospitals = sum(1 for h in active_statuses if h["status"] == "warning")
    err_hospitals = sum(1 for h in active_statuses if h["status"] == "error")

    print(
        f"Done! [{mode_tag}] Active: {ok_hospitals}/{total_active} OK ({warn_hospitals} empty/SPA, {err_hospitals} error) | "
        f"Hospital jobs: {len(open_jobs)} open ({len(new_jobs)} new) | "
        f"Clinic jobs: {len(clinic_open_jobs)} open ({clinic_stats['with_salary']} with salary, avg {clinic_stats['avg_annual']}만)"
    )

    alt_open_jobs = active_cache.get("alt_jobs") or []
    sync_code_env = os.environ.get("RAD_SYNC_CODE", "")
    sync_payload, remote_alert_status = gist_sync_payload(sync_code_env) if sync_code_env else ({}, "unconfigured")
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
            "stale_hospitals": len(stale_kr),
            "kr_ping_at": str(load_json(STATE_PATH.parent / "kr_ping.json", {}).get("at") or ""),
            "remote_alert_status": remote_alert_status,
            "open_jobs": len(open_jobs),
            "clinic_open_jobs": len(clinic_open_jobs),
            "alt_open_jobs": len(alt_open_jobs),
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
        "alt_jobs": alt_open_jobs,
        "hospitals": hospital_statuses,
    }

    if not dry_run or write_docs:
        save_json(DOCS_JOBS_PATH, docs_payload)
        save_json(HISTORY_PATH, history)
        _mark(f"saved jobs open={len(open_jobs)} new={len(new_jobs)}", started)

    notifier = TelegramNotifier(
        token=secrets.get("telegram_bot_token"),
        chat_id=secrets.get("telegram_chat_id"),
        dashboard_url=settings.get("dashboard_url") or os.environ.get("DASHBOARD_URL", ""),
    )
    was_initialized = bool(state.get("initialized"))
    alert_on_first = os.environ.get("ALERT_ON_FIRST_RUN", "").lower() in ("1", "true", "yes")

    alerts_sent = 0
    failed_alert_ids: set = set()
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
                    if new_jobs and notifier.enabled:
                        new_jobs = tag_grad_ok(new_jobs, today_iso)
                    sound_tiers = set(settings.get("alert_sound_tiers") or ["상급종합", "2차대학"])
                    digest_threshold = max(2, int(settings.get("digest_threshold") or 4))

                    fav_norms = {_norm_org(x) for x in (sync_payload.get("fav_hospitals") or []) if isinstance(x, str) and x.strip()}
                    priority_new = []
                    secondary_new = []
                    for j in new_jobs:
                        is_fav = _norm_org(j.get("org", "")) in fav_norms
                        if is_fav or j.get("tier") in sound_tiers:
                            priority_new.append({**j, "note": f"⭐ 찜한 병원 · {j.get('note', '')}".strip(" ·")} if is_fav else j)
                        else:
                            secondary_new.append(j)

                    if priority_new:
                        if len(priority_new) >= digest_threshold:
                            try:
                                if notifier.notify_new_jobs_digest(priority_new, silent=False):
                                    alerts_sent += 1
                                elif notifier.enabled:
                                    failed_alert_ids.update(j["id"] for j in priority_new)
                            except Exception as e:
                                failed_alert_ids.update(j["id"] for j in priority_new)
                                print(f"[Telegram priority digest error] {e}")
                        else:
                            for j in priority_new:
                                try:
                                    if notifier.notify_new_job(j, silent=False):
                                        alerts_sent += 1
                                    elif notifier.enabled:
                                        failed_alert_ids.add(j["id"])
                                except Exception as e:
                                    failed_alert_ids.add(j["id"])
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
                                elif notifier.enabled:
                                    failed_alert_ids.update(j["id"] for j in secondary_new)
                            except Exception as e:
                                failed_alert_ids.update(j["id"] for j in secondary_new)
                                print(f"[Telegram secondary digest error] {e}")
                        else:
                            for j in secondary_new:
                                try:
                                    if notifier.notify_new_job(j, silent=True):
                                        alerts_sent += 1
                                    elif notifier.enabled:
                                        failed_alert_ids.add(j["id"])
                                except Exception as e:
                                    failed_alert_ids.add(j["id"])
                                    print(f"[Telegram job alert error] {j['org']}: {e}")

            # 상급종합·2차대학과, 맥이나 폰에서 별표한 공고만 알린다
            tok = secrets.get("telegram_bot_token") or ""
            star_keys = set(load_json(ROOT / "data" / "reminders.json", {}).get("keys") or [])
            starred = {**bookmarks, **bookmarks_from_sync(sync_payload)}
            deadline_changes = [c for c in deadline_changes if c["job"].get("tier") in sound_tiers_cfg
                                or c["job"]["id"] in starred or remote_bookmark(c["job"]["id"], star_keys, tok)]
            if deadline_changes and was_initialized and settings.get("alert_on_new_job", True):
                try:
                    if notifier.notify_deadline_changes(deadline_changes):
                        alerts_sent += 1
                    elif notifier.enabled:
                        raise RuntimeError("전송 실패")
                except Exception as e:
                    for c in deadline_changes:  # 예전 마감일로 되돌려 두면 다음 실행에서 다시 알린다
                        if c["job"]["id"] in seen_jobs:
                            seen_jobs[c["job"]["id"]].update({"deadline": c["old_deadline"], "closed": False})
                    print(f"[Telegram deadline change error] {e}")

            if settings.get("alert_on_failure", True):
                if newly_failed_portals:
                    try:
                        if notifier.notify_failures(newly_failed_portals):
                            alerts_sent += 1
                    except Exception as e:
                        print(f"[Telegram failure alert error] {e}")
                stale_seen = set(state.get("stale_alerted") or [])
                stale = long_failed(active_statuses, dt.datetime.now(KST).date())
                fresh = [h for h in stale if h["name"] not in stale_seen]
                stale_seen &= {h["name"] for h in stale}  # 다시 성공한 병원은 다음에 또 알린다
                if fresh:
                    try:
                        if notifier.notify_stale(fresh):
                            alerts_sent += 1
                            stale_seen |= {h["name"] for h in fresh}
                    except Exception as e:
                        print(f"[Telegram stale alert error] {e}")
                state["stale_alerted"] = sorted(stale_seen)
                # 맥미니가 멈추면 국내 전용 병원(서울대 등)이 조용히 안 긁힌다. 서버에서만 지켜본다
                if os.environ.get("GITHUB_ACTIONS"):
                    ping_at = str(load_json(STATE_PATH.parent / "kr_ping.json", {}).get("at") or "")
                    down = bool(ping_at) and mac_down(ping_at, now_kst)
                    try:
                        if down and not state.get("mac_down_alerted"):
                            hrs = int(mac_silent_hours(ping_at, now_kst))
                            if notifier.send_message(
                                f"⚠️ 맥미니 국내 수집이 {hrs}시간째 멈춰 있어요 (마지막 신호 {ping_at[5:]}).\n"
                                "서울대병원 등 국내 IP 전용 병원 공고가 늦게 뜰 수 있어요. 맥미니가 켜져 있는지, 잠자기 상태인지 확인해 주세요."
                            ):
                                alerts_sent += 1
                                state["mac_down_alerted"] = now_str
                        elif not down and state.get("mac_down_alerted"):
                            if notifier.send_message("✅ 맥미니 국내 수집이 다시 돌아요.", silent=True):
                                alerts_sent += 1
                            state.pop("mac_down_alerted", None)
                    except Exception as e:
                        print(f"[Telegram mac heartbeat error] {e}")
                if recovered_portals:
                    try:
                        if notifier.notify_recoveries(recovered_portals):
                            alerts_sent += 1
                    except Exception as e:
                        print(f"[Telegram recovery alert error] {e}")

            kst_hour = dt.datetime.now(KST).hour
            reminded_map: Dict[str, str] = dict(state.get("reminded_bookmarks") or {})
            token = load_secrets().get("telegram_bot_token", "")
            remote_keys = set(load_json(ROOT / "data" / "reminders.json", {}).get("keys") or [])
            # 올라온 표식이 실제 공고와 맞는지 개수만 남긴다(토큰이 맞는지 확인용)
            state["reminder_match"] = [sum(bool(remote_bookmark(j["id"], remote_keys, token)) for j in open_jobs + clinic_open_jobs), len(remote_keys)]
            # 폰 별표·지원일정(비공개 Gist)은 맥이 꺼져 있어도 Actions 가 직접 읽는다
            phone_bms = bookmarks_from_sync(sync_payload)
            if phone_bms:
                print(f"[reminders] 폰 별표 {len(phone_bms)}건 읽음")
            if remote_alert_status == "error" and os.environ.get("GITHUB_ACTIONS") and state.get("remote_alert_err_date") != today_iso:
                try:
                    if notifier.send_message(
                        "⚠️ 원격 동기화(폰 별표·일정)를 읽지 못했어요.\n"
                        "GitHub Actions 의 RAD_SYNC_CODE 비밀값을 확인해 주세요."
                    ):
                        alerts_sent += 1
                        state["remote_alert_err_date"] = today_iso
                except Exception as e:
                    print(f"[Telegram remote alert err warning] {e}")

            # 지원 기록 일정(events[]) D-1 저녁 / 당일 아침 텔레그램 리마인드 (2-1)
            reminded_evs: Dict[str, str] = dict(state.get("reminded_app_events") or {})
            due_evs = [ev for ev in extract_app_events(sync_payload.get("apps") or {}, now_kst)]
            # state.json 은 공개 저장소에 올라간다. 병원·직무·면접일이 보이지 않게 표식으로만 적는다
            for ev in due_evs:
                ev["key"] = reminder_key(ev["key"], "event", token)
            due_evs = [ev for ev in due_evs if ev["key"] not in reminded_evs]
            if due_evs and settings.get("alert_on_new_job", True):
                try:
                    due_evs = due_evs[:10]
                    if notifier.notify_app_events(due_evs):
                        alerts_sent += 1
                        for ev in due_evs:
                            reminded_evs[ev["key"]] = now_str
                except Exception as e:
                    print(f"[Telegram app event reminder error] {e}")
            ev_cutoff = (kst_today() - dt.timedelta(days=14)).isoformat()
            state["reminded_app_events"] = {k: v for k, v in reminded_evs.items() if ":" not in k and str(v)[:10] >= ev_cutoff}
            if settings.get("alert_on_new_job", True) and (bookmarks or remote_keys or phone_bms):
                due_reminders = collect_due_bookmark_reminders(
                    open_jobs + clinic_open_jobs,
                    bookmarks,
                    phone_bms,
                    remote_keys,
                    token,
                    manual,
                    reminded_map,
                    now_kst,
                    daily_summary=daily_summary,
                )
                if due_reminders:
                    try:
                        due_reminders = due_reminders[:10]  # 한 통에 10건. 나머지는 다음 실행에서 보낸다
                        if notifier.notify_bookmark_reminders(due_reminders):
                            alerts_sent += 1
                            for r in due_reminders:
                                reminded_map[r["rkey"]] = now_str
                    except Exception as e:
                        print(f"[Telegram bookmark reminder error] {e}")
            rem_cutoff = (kst_today() - dt.timedelta(days=7)).isoformat()
            state["reminded_bookmarks"] = {k: v for k, v in reminded_map.items() if str(v)[:10] >= rem_cutoff}

            # 공공·타직종 주요 공채 실시간 알림 (설정 ON 시 신규 매칭 건만 1회 발송)
            seen_alt = dict(state.get("seen_alt_jobs") or {})
            if settings.get("alert_on_alt_job", False) and alt_open_jobs:
                alt_kws = [k.strip().lower() for k in (settings.get("alert_alt_keywords") or []) if k and k.strip()]
                new_alt_alerts = []
                for aj in alt_open_jobs:
                    aid = str(aj.get("id") or aj.get("url") or f"{aj.get('org','')}|{aj.get('title','')}")
                    if not aid or aid in seen_alt:
                        continue
                    hay = f"{aj.get('org','')} {aj.get('title','')} {aj.get('category','')}".lower()
                    if not alt_kws or any(kw in hay for kw in alt_kws):
                        new_alt_alerts.append((aid, aj))
                if new_alt_alerts and was_initialized:
                    try:
                        if notifier.notify_alt_jobs([aj for _, aj in new_alt_alerts]):
                            alerts_sent += 1
                            for aid, _ in new_alt_alerts:
                                seen_alt[aid] = now_str
                    except Exception as e:
                        print(f"[Telegram alt jobs alert error] {e}")
                elif not was_initialized:
                    for aid, _ in new_alt_alerts:
                        seen_alt[aid] = now_str
            alt_cutoff = (kst_today() - dt.timedelta(days=60)).isoformat()
            state["seen_alt_jobs"] = {k: v for k, v in seen_alt.items() if str(v)[:10] >= alt_cutoff}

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

            # 일요일 저녁 주간 요약 브리핑 (2-10)
            week_key = f"{now_kst.isocalendar()[0]}-W{now_kst.isocalendar()[1]:02d}"
            if (
                bool(os.environ.get("GITHUB_ACTIONS"))
                and now_kst.weekday() == 6
                and kst_hour >= 18
                and state.get("last_weekly_summary") != week_key
            ):
                week_ago = (kst_today() - dt.timedelta(days=7)).isoformat()
                new_week_cnt = sum(1 for j in open_jobs if str(j.get("first_seen") or "")[:10] >= week_ago)
                try:
                    if notifier.notify_weekly_summary(open_jobs, new_week_cnt):
                        alerts_sent += 1
                        state["last_weekly_summary"] = week_key
                except Exception as e:
                    print(f"[Telegram weekly summary error] {e}")
        finally:
            # 텔레그램 전송에 실패한 새 공고는 '알림 대기'로 남겨 다음 실행에서 다시 보낸다 (최대 5번)
            if failed_alert_ids:
                for j in all_rad_jobs:
                    if j["id"] in failed_alert_ids:
                        tries = int(alert_tries.get(j["id"], 0)) + 1
                        if tries <= 5:
                            j["unalerted"] = tries
                save_json(DOCS_JOBS_PATH, docs_payload)
                print(f"[Telegram] 전송 실패 {len(failed_alert_ids)}건을 다음 실행에 다시 보냄")
            open_ids = {j["id"] for j in open_jobs}
            open_fps = {make_job_fingerprint(j["org"], j["field"]) for j in open_jobs}
            state["initialized"] = True
            state["last_run"] = now_str
            state["seen_jobs"] = _prune_seen_jobs(seen_jobs, open_ids)
            state["seen_fingerprints"] = _prune_seen_fingerprints(seen_fps, open_fps)
            state["portal_health"] = portal_health
            state["dismissed_jobs"] = dismissed_map
            state.pop("recruiter_body", None)
            state["recruiter_body2"] = dict(list(BODY_HAS_RAD.items())[-2000:])
            save_json(STATE_PATH, state)
            _mark(f"alerts {alerts_sent}, state saved", started)

    # 느린 작업(그림 판독)은 알림과 저장이 끝난 다음에 한다
    if not dry_run or write_docs:
        _mark(f"eligibility {_run_eligibility(all_rad_jobs, today_iso)}", started)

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
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)  # 버려둔 느린 작업을 기다리다 시간 초과되지 않게 바로 끝낸다
