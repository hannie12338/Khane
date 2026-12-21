"""Platform-specific job scrapers for Korean university & tertiary hospital portals."""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .classifier import KST, extract_date_range, parse_date_str
from .http_client import fetch


@dataclass
class RawJob:
    title: str
    url: str
    start: Optional[str] = None
    deadline: Optional[str] = None
    note: str = ""
    closed: bool = False
    extra_text: str = ""
    org_override: str = ""
    tier_override: str = ""
    region_override: str = ""
    place_override: str = ""


def _clean_text(s: str) -> str:
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<script[^>]*>.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style[^>]*>.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"</?(?:em|strong|span|b|i|u|mark)\b[^>]*>", "", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _is_closed_text(text: str) -> bool:
    """Detect closed status without false-positives on '마감일', '오늘 마감', '17:00 마감', '채용시 마감'."""
    if re.search(r"접수\s*중|진행\s*중|D-\d+|오늘\s*마감|채용\s*시|상시\s*채용", text):
        return False
    return bool(
        re.search(
            r"접수\s*마감|채용\s*마감|모집\s*마감|지원\s*마감|모집\s*완료|접수\s*종료|(?<![가-힣0-9:])마감(?![일임박시까지])",
            text,
        )
    )


def _epoch_ms_to_kst_date(obj: Any) -> Tuple[Optional[str], Optional[str]]:
    """Convert recruiter.co.kr date dict to (YYYY-MM-DD, HH:MM note)."""
    if not isinstance(obj, dict):
        return None, None
    ts = obj.get("time")
    if isinstance(ts, (int, float)):
        try:
            d = dt.datetime.fromtimestamp(ts / 1000.0, tz=KST)
            if d.year >= 2090:
                return "2099-12-31", None
            hm = f"{d.hour:02d}:{d.minute:02d}" if (d.hour, d.minute) not in ((0, 0), (23, 59)) else None
            return d.strftime("%Y-%m-%d"), hm
        except (OverflowError, OSError, ValueError):
            return "2099-12-31", None
    year = obj.get("year")
    month = obj.get("month")
    day = obj.get("date")
    if year is not None and month is not None and day is not None:
        y = 1900 + int(year) if int(year) < 500 else int(year)
        if y >= 2090:
            return "2099-12-31", None
        m = int(month) + 1
        d_val = int(day)
        try:
            dt.date(y, m, d_val)
            return f"{y:04d}-{m:02d}-{d_val:02d}", None
        except ValueError:
            return None, None
    return None, None


# ---------------------------------------------------------------------------
# 1. recruiter.co.kr (Covers 23+ portals / 35+ university hospitals!)
# ---------------------------------------------------------------------------
def scrape_recruiter(portal: Dict[str, Any]) -> List[RawJob]:
    host = portal["host"]
    url = f"https://{host}/app/jobnotice/list.json"
    jobs: List[RawJob] = []

    for page in (1, 2, 3):
        resp = fetch(
            url,
            method="POST",
            form_data={"systemKindCode": "MRS2", "currentPage": page, "pageSize": 25},
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": f"https://{host}/",
            },
        )
        data = json.loads(resp.text)
        items = data.get("list") or []
        if not items:
            break

        page_open = 0
        for it in items:
            sn = it.get("jobnoticeSn")
            title = (it.get("jobnoticeName") or "").strip()
            if not title:
                continue
            start, _ = _epoch_ms_to_kst_date(it.get("applyStartDate"))
            deadline, end_hm = _epoch_ms_to_kst_date(it.get("applyEndDate"))
            state = (it.get("receiptState") or "").strip()
            closed = state in ("마감", "접수마감", "종료")
            if not closed:
                page_open += 1

            notes = []
            if end_hm:
                notes.append(f"{end_hm} 마감")
            if state and state not in ("접수중",):
                notes.append(state)
            for k in ("recruitTypeName", "careerTypeName", "workPlaceName"):
                val = (it.get(k) or "").strip() if isinstance(it.get(k), str) else ""
                if val and val not in ("일반채용",):
                    notes.append(val)

            job_url = (
                f"https://{host}/app/jobnotice/view?systemKindCode=MRS2&jobnoticeSn={sn}"
                if sn
                else portal["site_url"]
            )
            extra = " ".join(
                str(it.get(k) or "")
                for k in ("recruitTypeName", "careerTypeName", "jobGroupName", "recruitPartName", "workPlaceName", "companyName")
            )
            jobs.append(
                RawJob(
                    title=title,
                    url=job_url,
                    start=start,
                    deadline=deadline,
                    note=" · ".join(notes),
                    closed=closed,
                    extra_text=extra,
                )
            )
        if len(items) < 25 or (page >= 2 and page_open == 0):
            break
    return jobs


# ---------------------------------------------------------------------------
# 2. Ninehire (강북삼성병원 등) - reads SSR __NEXT_DATA__ directly
# ---------------------------------------------------------------------------
def scrape_ninehire(portal: Dict[str, Any]) -> List[RawJob]:
    list_url = portal["list_url"].rstrip("/")
    origin = "/".join(list_url.split("/")[:3])
    resp = fetch(list_url)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
    if not m:
        raise ValueError("Ninehire __NEXT_DATA__ not found")
    nd = json.loads(m.group(1))
    page_props = nd.get("props", {}).get("pageProps", {})

    raw_list: List[Dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "title" in node and ("addressKey" in node or "deadlineType" in node or "reception" in node or "jobPostingIsActive" in node):
                raw_list.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for x in node:
                walk(x)

    walk(page_props)

    emp_map = {"contractor": "계약직", "full_time": "정규직", "part_time": "파트타임", "intern": "인턴"}
    jobs: List[RawJob] = []
    seen = set()
    for it in raw_list:
        title = (it.get("externalTitle") or it.get("title") or "").strip()
        key = it.get("addressKey") or it.get("id") or it.get("jobPostingId") or title
        if not title or key in seen:
            continue
        seen.add(key)

        rec = it.get("reception") if isinstance(it.get("reception"), dict) else {}
        start_raw = str(rec.get("startAt") or it.get("startAt") or it.get("startDate") or "")
        end_raw = str(rec.get("endAt") or it.get("endAt") or it.get("deadline") or "")
        start = parse_date_str(start_raw)
        dl_type = str(it.get("deadlineType") or "")
        if dl_type in ("until_filled", "always") or (not end_raw and it.get("status") == "in_progress"):
            deadline = "2099-12-31"
            note_parts = ["채용시 마감"]
        else:
            deadline = parse_date_str(end_raw)
            note_parts = []

        status_str = str(it.get("status") or "").lower()
        closed = (
            bool(it.get("isClosed"))
            or (it.get("jobPostingIsActive") is False)
            or status_str in ("closed", "ended", "expired")
            or (rec.get("canSubmit") is False)
        )

        emp_types = it.get("employmentType") or []
        emp_kr = [emp_map.get(str(e).lower(), str(e)) for e in emp_types] if isinstance(emp_types, list) else []
        if emp_kr:
            note_parts.append("/".join(emp_kr))

        jg = it.get("jobGroup", {}).get("title", "") if isinstance(it.get("jobGroup"), dict) else ""
        jt = it.get("jobTask", {}).get("title", "") if isinstance(it.get("jobTask"), dict) else ""
        tags = " ".join(t.get("content", "") for t in (it.get("tags") or []) if isinstance(t, dict))

        addr_key = it.get("addressKey")
        job_url = f"{origin}/job_posting/{addr_key}" if addr_key else list_url
        extra = f"{jg} {jt} {' '.join(emp_kr)} {tags}"
        jobs.append(
            RawJob(
                title=title,
                url=job_url,
                start=start,
                deadline=deadline,
                note=" · ".join(note_parts),
                closed=closed,
                extra_text=extra,
            )
        )
    return jobs


# ---------------------------------------------------------------------------
# 2b. 영남대학교병원 (정규직 agp=10 + 계약직 agp=20 통합 수집)
# ---------------------------------------------------------------------------
def scrape_yumc(portal: Dict[str, Any]) -> List[RawJob]:
    jobs: List[RawJob] = []
    seen = set()
    for agp, label in (("10", "정규직"), ("20", "계약직")):
        url = f"https://yumc.ac.kr/apply/web/recruit/RecruitList.do?agp={agp}"
        resp = fetch(url)
        for tr in re.findall(r"<tr\b[^>]*>.*?</tr>", resp.text, re.S | re.I):
            row_text = _clean_text(tr)
            if len(row_text) < 10 or "접수기간" in row_text:
                continue
            tds = [_clean_text(td) for td in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S | re.I)]
            if len(tds) < 5:
                continue
            emp_col = tds[1] if len(tds) > 1 else label
            role_col = tds[2] if len(tds) > 2 else ""
            title = tds[3] if len(tds) > 3 else row_text[:100]
            if not title:
                continue
            full_title = f"[{emp_col}] {title}" if emp_col and emp_col not in title else title
            if full_title in seen:
                continue
            seen.add(full_title)

            start, deadline = extract_date_range(row_text)
            note = ""
            if not deadline and "채용시" in row_text:
                deadline = "2099-12-31"
                note = "채용시 마감"
            closed = _is_closed_text(row_text)
            m_href = re.search(r'href=["\']([^"\']+)["\']', tr, re.I)
            href = url
            if m_href and not m_href.group(1).lower().startswith(("javascript", "#")):
                href = urllib.parse.urljoin(resp.url, html.unescape(m_href.group(1)))

            jobs.append(
                RawJob(
                    title=full_title,
                    url=href,
                    start=start,
                    deadline=deadline,
                    note=note,
                    closed=closed,
                    extra_text=f"{emp_col} {role_col} {row_text}",
                )
            )
    return jobs


# ---------------------------------------------------------------------------
# 3. CMC 통합채용 (서울성모, 성빈센트, 은평, 여의도, 의정부, 부천, 대전성모)
# ---------------------------------------------------------------------------
def scrape_cmc(portal: Dict[str, Any]) -> List[RawJob]:
    resp = fetch(portal["list_url"])
    body = resp.text
    jobs: List[RawJob] = []
    seen = set()

    for block in re.findall(r"<li\b[^>]*>.*?</li>", body, re.S | re.I):
        if "reduce" not in block and "info_wrap" not in block:
            continue
        m_title = re.search(r"<strong[^>]*>(.*?)</strong>", block, re.S | re.I)
        if not m_title:
            continue
        title = _clean_text(m_title.group(1))
        if len(title) < 5:
            continue
        text = _clean_text(block)
        m_href = re.search(r'<a\b[^>]*href=["\']([^"\']+)["\']', block, re.I)
        href = portal["site_url"]
        if m_href and not m_href.group(1).lower().startswith(("javascript", "#")):
            href = urllib.parse.urljoin(resp.url, html.unescape(m_href.group(1)))
        key = (href, title)
        if key in seen:
            continue
        seen.add(key)
        start, deadline = extract_date_range(text)
        closed = _is_closed_text(text)
        jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=closed, extra_text=text))
    return jobs


# ---------------------------------------------------------------------------
# 3b. 한림대학교의료원 (평촌·강남·동탄·한강·춘천성심병원 5개소)
# ---------------------------------------------------------------------------
def scrape_hallym(portal: Dict[str, Any]) -> List[RawJob]:
    resp = fetch(portal["list_url"])
    jobs: List[RawJob] = []
    seen = set()
    for m in re.finditer(r'<a\b[^>]*href=["\'](hrt_p20_detail\.jsp[^"\']*)["\'][^>]*>(.*?)</a>', resp.text, re.S | re.I):
        href = urllib.parse.urljoin(resp.url, html.unescape(m.group(1)))
        inner = m.group(2)
        text = _clean_text(inner)
        if not text or href in seen:
            continue
        seen.add(href)
        lis = [_clean_text(x) for x in re.findall(r"<li\b[^>]*>(.*?)</li>", inner, re.S | re.I)]
        hosp_label = lis[0] if len(lis) >= 1 else ""
        title_part = lis[1] if len(lis) >= 2 else text[:100]
        title = f"[{hosp_label}] {title_part}" if hosp_label and hosp_label not in title_part else title_part
        start, deadline = extract_date_range(text)
        if start and not deadline:
            # Hallym cards show "마감일 2026.12.27" (single date = deadline!)
            deadline, start = start, None
        closed = "마감" in text and "D-" not in text and "마감일" not in text
        jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=closed, extra_text=text))
    return jobs


# ---------------------------------------------------------------------------
# 4. 삼성서울병원 (SMC) - multi-page scan (up to 5 pages with early stop)
# ---------------------------------------------------------------------------
def scrape_smc(portal: Dict[str, Any]) -> List[RawJob]:
    jobs: List[RawJob] = []
    seen = set()
    for page in range(1, 6):
        url = portal["list_url"] if page == 1 else f"{portal['list_url']}?cPage={page}"
        resp = fetch(url)
        found_on_page = 0
        open_on_page = 0
        for block in re.findall(r"<tr\b[^>]*>.*?</tr>", resp.text, re.S | re.I):
            m = re.search(r'<a[^>]+href=["\']([^"\']*recruitNoticeView\.do[^"\']*)["\'][^>]*>(.*?)</a>', block, re.S | re.I)
            if not m:
                continue
            href = urllib.parse.urljoin(resp.url, html.unescape(m.group(1)))
            if href in seen:
                continue
            seen.add(href)
            found_on_page += 1
            title = _clean_text(m.group(2))
            row_text = _clean_text(block)
            start, deadline = extract_date_range(row_text)
            closed = _is_closed_text(row_text)
            if not closed:
                open_on_page += 1
            jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=closed, extra_text=row_text))
        if found_on_page == 0 or (page >= 2 and open_on_page == 0):
            break
    return jobs


# ---------------------------------------------------------------------------
# 5. 서울아산병원 (AMC) - multi-page scan with fnDetail deep links
# ---------------------------------------------------------------------------
def scrape_amc(portal: Dict[str, Any]) -> List[RawJob]:
    jobs: List[RawJob] = []
    seen = set()
    for page in (1, 2, 3, 4):
        url = portal["list_url"] if page == 1 else f"{portal['list_url']}?pageIndex={page}"
        resp = fetch(url)
        found_on_page = 0
        for block in re.findall(r"<(?:li|tr)\b[^>]*>.*?</(?:li|tr)>", resp.text, re.S | re.I):
            if "dayListTitle" not in block and "fnDetail" not in block and "view.do" not in block:
                continue
            row_text = _clean_text(block)
            if len(row_text) < 8:
                continue
            m_title = re.search(r'class=["\'][^"\']*dayListTitle[^"\']*["\'][^>]*>(.*?)</div', block, re.S | re.I)
            m_href = re.search(r'href=["\']([^"\']*view\.do[^"\']*)["\']', block, re.I)
            m_fn = re.search(r"(?:fnDetail|fn_view)\(\s*['\"]?(\d+)['\"]?\s*,\s*['\"]?(\d+)['\"]?", block)
            title = _clean_text(m_title.group(1)) if m_title else row_text[:100]
            if m_href:
                href = urllib.parse.urljoin(resp.url, html.unescape(m_href.group(1)))
            elif m_fn:
                href = f"https://recruit.amc.seoul.kr/recruit/career/view.do?seq={m_fn.group(1)}&scheduleno={m_fn.group(2)}"
            else:
                href = portal["site_url"]
            key = (title, href)
            if key in seen:
                continue
            seen.add(key)
            found_on_page += 1
            start, deadline = extract_date_range(row_text)
            closed = _is_closed_text(row_text)
            jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=closed, extra_text=row_text))
        if found_on_page == 0:
            break
    return jobs


# ---------------------------------------------------------------------------
# 6. 순천향대의료원 (SCHMC — 부천/서울/천안/구미 4개 병원 통합 JSON API)
# ---------------------------------------------------------------------------
def scrape_schmc(portal: Dict[str, Any]) -> List[RawJob]:
    ep = "https://jobapplication.schmc.ac.kr/recruit/biz/job/getJobAllListFromFrontNew"
    payload = json.dumps(
        {
            "searchword": "",
            "currentpage": 1,
            "recordnumberperpage": 60,
            "totalcount": 0,
            "departmentidx": 0,
            "careeridx": 0,
        }
    ).encode("utf-8")
    r = fetch(
        ep,
        method="POST",
        json_bytes=payload,
        headers={
            "X-Requested-With": "XMLHttpRequest",
            "Referer": portal["list_url"],
        },
        timeout=15,
    )
    items = json.loads(r.text)
    if not isinstance(items, list):
        return []

    out: List[RawJob] = []
    for it in items:
        title = str(it.get("jobtitle") or it.get("jobtitle2") or "").strip()
        if not title:
            continue
        start = parse_date_str(str(it.get("sdate") or ""))
        deadline = parse_date_str(str(it.get("edate") or it.get("realedate") or ""))
        closed = str(it.get("isclosed") or "") == "1" or str(it.get("ddaystr") or "").strip() == "마감"
        dept_nm = str(it.get("departmentname") or it.get("departmentnm") or "").strip()
        proj_id = str(it.get("projectidx") or it.get("jobidx") or "").strip()
        job_url = f"{portal['site_url']}#project={proj_id}" if proj_id else portal["site_url"]
        note = ""
        realedate = str(it.get("realedate") or "")
        m_tm = re.search(r"(\d{2}:\d{2})", realedate)
        if m_tm and m_tm.group(1) not in ("00:00", "23:59", "23:00"):
            note = f"{m_tm.group(1)} 마감"
        out.append(
            RawJob(
                title=title,
                url=job_url,
                start=start,
                deadline=deadline,
                note=note,
                closed=closed,
                extra_text=f"{dept_nm} {it.get('brandname') or ''}".strip(),
            )
        )
    return out


# ---------------------------------------------------------------------------
# 6b. 울산대학교병원 (UUH — Vaadin UIDL 초기 부트스트랩 POST)
# ---------------------------------------------------------------------------
def scrape_uuh(portal: Dict[str, Any]) -> List[RawJob]:
    base = "https://recruit.uuh.ulsan.kr:8443/uuhrecruit/"
    ts_ms = str(int(dt.datetime.now(KST).timestamp() * 1000))
    resp = fetch(
        f"{base}?v-{ts_ms}",
        method="POST",
        form_data={
            "v-browserDetails": "1",
            "theme": "dashboard",
            "v-appId": "uuhrecruit-589680522",
            "v-sh": "1080",
            "v-sw": "1920",
            "v-cw": "1440",
            "v-ch": "900",
            "v-curdate": ts_ms,
            "v-tzo": "-540",
            "v-dstd": "0",
            "v-rtzo": "-540",
            "v-dston": "false",
            "v-vw": "1440",
            "v-vh": "900",
            "v-loc": base,
            "v-wn": "uuhrecruit",
        },
        headers={"Referer": base},
        timeout=15,
    )
    outer = json.loads(resp.text)
    uidl = json.loads(outer.get("uidl") or "{}")
    state = uidl.get("state") or {}
    hierarchy = uidl.get("hierarchy") or {}

    def _collect_text(cid: str) -> List[str]:
        texts: List[str] = []
        node = state.get(cid) or {}
        for k in ("text", "caption"):
            val = node.get(k)
            if isinstance(val, str) and val.strip():
                texts.append(_clean_text(val))
        for child in hierarchy.get(cid) or []:
            texts.extend(_collect_text(str(child)))
        return texts

    # Find Vaadin table rows from changes array
    rows_found: List[Tuple[str, str]] = []

    def _walk_changes(node: Any) -> None:
        if isinstance(node, list) and node:
            if node[0] == "tr" and len(node) >= 4:
                c1_id = str(node[2][1].get("id")) if isinstance(node[2], list) and len(node[2]) > 1 and isinstance(node[2][1], dict) else ""
                c2_id = str(node[3][1].get("id")) if isinstance(node[3], list) and len(node[3]) > 1 and isinstance(node[3][1], dict) else ""
                if c1_id:
                    rows_found.append((c1_id, c2_id))
            for sub in node:
                _walk_changes(sub)

    _walk_changes(uidl.get("changes") or [])

    jobs: List[RawJob] = []
    for c1_id, c2_id in rows_found:
        left_texts = _collect_text(c1_id)
        right_texts = _collect_text(c2_id) if c2_id else []
        date_line = next((t for t in left_texts if "지원기간" in t or "~" in t), "")
        title_candidates = [t for t in left_texts if t != date_line and len(t) >= 4]
        title = title_candidates[-1] if title_candidates else ""
        if not title:
            continue
        # Vaadin pads single-digit month/day with a space like "2027년1 월31일"
        norm_date_line = re.sub(r"(\d)\s+([년월일])", r"\1\2", date_line)
        start, deadline = extract_date_range(norm_date_line)
        status_str = " ".join(right_texts)
        closed = "마감" in status_str and "D-" not in status_str
        jobs.append(
            RawJob(
                title=title,
                url=portal["site_url"],
                start=start,
                deadline=deadline,
                closed=closed,
                extra_text=f"{norm_date_line} {status_str}".strip(),
            )
        )
    return jobs


# ---------------------------------------------------------------------------
# 6c. 차병원그룹 (CHAMC — 분당차병원/강남차병원 등 JSON API)
# ---------------------------------------------------------------------------
def scrape_chamc(portal: Dict[str, Any]) -> List[RawJob]:
    ep = "https://recruit.chamc.co.kr/recruit/announcement/recruitAnnouncementListRe.ckd"
    resp = fetch(
        ep,
        method="POST",
        json_bytes=json.dumps({"pageIndex": 1, "pageSize": 100, "recordCountPerPage": 100}).encode("utf-8"),
        headers={
            "Referer": "https://recruit.chamc.co.kr/page.ckd",
            "X-Requested-With": "XMLHttpRequest",
        },
        timeout=15,
    )
    data = json.loads(resp.text)
    items = data.get("recruitAnnouncementListRe") or []

    # Include hospital branches only (exclude non-hospital corporate subsidiaries like 차바이오텍)
    hosp_keywords = ("분당차병원", "강남차병원", "일산차병원", "구미차병원", "차병원")
    jobs: List[RawJob] = []
    for it in items:
        psitn = str(it.get("psitnNm") or "").strip()
        title = str(it.get("recrNm") or "").strip()
        if not title:
            continue
        if not any(k in psitn or k in title for k in hosp_keywords):
            continue
        start = parse_date_str(str(it.get("rcritStaDt") or ""))
        end_raw = str(it.get("rcritEndDt") or "")
        deadline = parse_date_str(end_raw)
        if not deadline and str(it.get("recrDtTp") or "") == "all":
            deadline = "2099-12-31"
        closed = str(it.get("closYn") or "").upper() == "Y" or "마감" in str(it.get("recrStatus") or "")
        recr_id = str(it.get("recrId") or "").strip()
        grp_id = str(it.get("recrGrpId") or "").strip()
        if recr_id and grp_id:
            job_url = f"https://recruit.chamc.co.kr/page.ckd#/recruit/announcement/{recr_id}/{grp_id}"
        elif recr_id:
            job_url = f"https://recruit.chamc.co.kr/page.ckd#/recruit/announcement/{recr_id}"
        else:
            job_url = portal["site_url"]
        full_title = f"[{psitn}] {title}" if psitn and psitn not in title else title
        jobs.append(
            RawJob(
                title=full_title,
                url=job_url,
                start=start,
                deadline=deadline,
                closed=closed,
                extra_text=f"{psitn} {it.get('recrTpNm') or ''}".strip(),
            )
        )
    return jobs


# ---------------------------------------------------------------------------
# 7. Generic HTML Table / List Scraper (Covers SNUH, KUH, KHMC, EUMC, Hallym,
#    KNUH, KNUCH, YUMC, DKUH, DSMC, DAMC, KYUH, GNAH, SMC_CW, CHAMC, UEMC, etc.)
# ---------------------------------------------------------------------------
def scrape_generic_html(portal: Dict[str, Any]) -> List[RawJob]:
    resp = fetch(portal["list_url"])
    body = resp.text
    jobs: List[RawJob] = []
    seen_titles = set()

    # Strategy 1: Scan <tr> and <li> blocks containing links/titles
    blocks = re.findall(r"<tr\b[^>]*>.*?</tr>", body, re.S | re.I)
    blocks.extend(re.findall(r"<li\b[^>]*>.*?</li>", body, re.S | re.I))

    for block in blocks:
        # Skip nested giant blocks (navigation menus etc.)
        if len(block) > 4000 or block.lower().count("<li") > 2 or block.lower().count("<tr") > 2:
            continue
        text = _clean_text(block)
        if len(text) < 8:
            continue

        # Must look like a notice row (either has a date OR mentions 채용/모집/방사선)
        start, deadline = extract_date_range(text)
        has_recruit_word = bool(re.search(r"채용|모집|공고|방사선|영상의학|핵의학|초음파", text))
        if not start and not deadline and not has_recruit_word:
            continue

        anchors = re.findall(r'<a\b[^>]*href=["\']([^"\']*)["\'][^>]*>(.*?)</a>', block, re.S | re.I)
        title = ""
        href = portal["site_url"]
        for raw_href, a_inner in anchors:
            cand = _clean_text(a_inner)
            if len(cand) >= 5 and cand not in ("자세히 보기", "자세히보기", "지원하기", "공고보기", "상세보기", "바로가기", "더보기"):
                title = cand
                raw_href_clean = html.unescape(raw_href).strip()
                if raw_href_clean and not raw_href_clean.lower().startswith(("javascript", "#", "mailto:")):
                    href = urllib.parse.urljoin(resp.url, raw_href_clean)
                break

        if not title:
            # Some sites put title in <td> or <strong> without <a> (onclick on <tr>)
            if has_recruit_word and (start or deadline):
                title = text[:120]
            else:
                continue

        # Skip navigation/header rows
        if len(title) > 200 or title in seen_titles:
            continue
        if re.match(r"^(채용공고|인재채용|채용안내|채용정보|입사지원|공지사항|지원서작성)$", title):
            continue

        seen_titles.add(title)
        closed = bool(re.search(r"(?:접수\s*마감|채용\s*마감|\b마감\b|모집\s*완료|종료)", text)) and not bool(
            re.search(r"접수\s*중|진행\s*중|D-\d+|오늘\s*마감|상시", text)
        )
        jobs.append(
            RawJob(
                title=title,
                url=href,
                start=start,
                deadline=deadline,
                closed=closed,
                extra_text=text,
            )
        )
    return jobs


# ---------------------------------------------------------------------------
# 8. Aggregator Helpers & Region Normalization (Alio / JobKorea / Incruit)
# ---------------------------------------------------------------------------
_REGION_MAP = [
    ("서울", "서울"), ("경기", "경기"), ("인천", "인천"), ("부산", "부산"),
    ("대구", "대구"), ("대전", "대전"), ("광주", "광주"), ("울산", "울산"),
    ("세종", "세종"), ("강원", "강원"), ("충북", "충북"), ("충청북", "충북"),
    ("충남", "충남"), ("충청남", "충남"), ("전북", "전북"), ("전라북", "전북"),
    ("전남", "전남"), ("전라남", "전남"), ("경북", "경북"), ("경상북", "경북"),
    ("경남", "경남"), ("경상남", "경남"), ("제주", "제주"),
]


def _extract_region(text: str) -> Tuple[str, str]:
    for pat, code in _REGION_MAP:
        m = re.search(rf"{pat}(?:특별시|광역시|특별자치시|특별자치도|도)?(?:\s+[가-힣]+[시군구])?", text)
        if m:
            place = m.group(0).strip()
            place = re.sub(r"(특별시|광역시|특별자치시|특별자치도|도)\b", "", place).strip()
            return code, place
    return "전국", "전국"


def _parse_mmdd_deadline(text: str) -> Optional[str]:
    """Parse ~YYYY.MM.DD or ~MM.DD into validated YYYY-MM-DD with bidirectional Jan/Dec rollover."""
    # Prefer explicit '~' deadline markers before falling back to arbitrary dates in the card
    m_full = re.search(r"~\s*(20\d{2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})", text)
    if m_full:
        try:
            d = dt.date(int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3)))
            return d.isoformat()
        except ValueError:
            pass
    m = re.search(r"~\s*(\d{1,2})\s*[./]\s*(\d{1,2})(?!\d)", text)
    if m:
        mo, day = int(m.group(1)), int(m.group(2))
        today = dt.datetime.now(KST).date()
        year = today.year
        if today.month - mo > 6:
            year += 1
        elif mo - today.month > 6:
            year -= 1
        try:
            return dt.date(year, mo, day).isoformat()
        except ValueError:
            return None
    return None


def _load_general_rules() -> Dict[str, Any]:
    p = Path(__file__).resolve().parent.parent / "data" / "general_hospitals.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"public_keywords": [], "exclude_facility_keywords": [], "general_hospital_whitelist": []}


def _classify_aggregator_org(org: str, title: str, extra: str) -> Optional[str]:
    """Return '공공·의료원', '2차대학', '일반종합', or None (exclude clinics/요양병원/etc.)."""
    rules = _load_general_rules()
    combined = f"{org} {title}"
    org_clean = org.strip()

    # 1. Exclude non-general facilities (scope 치과 to org name so university dental dept isn't falsely excluded)
    for bad in rules.get("exclude_facility_keywords", []):
        if bad in org_clean:
            return None
        if bad in ("요양병원", "노인병원", "한방병원", "의원", "클리닉") and bad in title:
            return None

    # 2. University medical centers (대학교의료원) -> keep university tier
    if "대학교의료원" in org_clean or "대학의료원" in org_clean or "대학교병원" in org_clean or "대학병원" in org_clean:
        return "2차대학"

    # 3. Public / Regional Medical Centers / Veterans Hospitals
    for pub in rules.get("public_keywords", []):
        if pub in combined:
            return "공공·의료원"

    # 4. General Hospitals (종합병원): explicit mention OR whitelist OR 의료법인/의료재단 hospital
    if "종합병원" in combined or "종합병원" in extra:
        return "일반종합"
    for wl in rules.get("general_hospital_whitelist", []):
        if wl and (wl in org_clean or wl in title):
            return "일반종합"
    if ("의료법인" in org_clean or "의료재단" in org_clean or "학교법인" in org_clean) and "병원" in org_clean:
        return "일반종합"
    return None


# ---------------------------------------------------------------------------
# 9. 잡알리오 (공공기관 채용정보 — 보훈병원, 산재병원, 일산병원, 국립암센터 등)
# ---------------------------------------------------------------------------
def scrape_alio(portal: Dict[str, Any]) -> List[RawJob]:
    jobs: List[RawJob] = []
    seen = set()
    queries = [("방사선", (1, 2)), ("영상의학", (1,))]

    for kw, pages in queries:
        for pg in pages:
            url = f"https://job.alio.go.kr/recruit.do?keyword={urllib.parse.quote(kw)}&pageNo={pg}"
            try:
                resp = fetch(url)
            except Exception:
                if pg == 1 and kw == "방사선":
                    raise
                continue

            for tr in re.findall(r"<tr\b[^>]*>.*?</tr>", resp.text, re.S | re.I):
                m_a = re.search(r'<a\b[^>]*href=["\'](/recruitview\.do\?idx=\d+[^"\']*)["\'][^>]*>(.*?)</a>', tr, re.S | re.I)
                if not m_a:
                    continue
                href = urllib.parse.urljoin(resp.url, html.unescape(m_a.group(1)))
                if href in seen:
                    continue
                seen.add(href)

                title = _clean_text(m_a.group(2))
                cells = [_clean_text(c) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
                row_text = _clean_text(tr)

                org = "공공의료기관"
                region_raw = ""
                emp_raw = ""
                for idx, c in enumerate(cells):
                    if title and title in c:
                        if idx + 1 < len(cells):
                            org = cells[idx + 1]
                        if idx + 2 < len(cells):
                            region_raw = cells[idx + 2]
                        if idx + 3 < len(cells):
                            emp_raw = cells[idx + 3]
                        break

                m_br = re.match(r"^\[([^\]]+병원[^\]]*)\]", title)
                if m_br and ("보훈" in org or "근로복지" in org):
                    org = f"{org} {m_br.group(1)}"

                region, place = _extract_region(region_raw + " " + org)
                start, deadline = extract_date_range(row_text)
                closed = _is_closed_text(row_text)

                tier = "2차대학" if "대학교병원" in org else "공공·의료원"
                jobs.append(
                    RawJob(
                        title=title,
                        url=href,
                        start=start,
                        deadline=deadline,
                        note=f"잡알리오 · {emp_raw}".strip(" ·"),
                        closed=closed,
                        extra_text=row_text,
                        org_override=org,
                        tier_override=tier,
                        region_override=region,
                        place_override=place,
                    )
                )
    return jobs


# ---------------------------------------------------------------------------
# 10. 잡코리아 통합 수집기 (전국 일반 종합병원 + 의료원 방사선사)
# ---------------------------------------------------------------------------
def scrape_jobkorea(portal: Dict[str, Any]) -> List[RawJob]:
    query_pages = [
        ("종합병원 방사선사", (1, 2)),
        ("의료원 방사선사", (1,)),
        ("방사선사", (1, 2, 3, 4)),
    ]
    jobs: List[RawJob] = []
    seen_ids = set()
    success_fetches = 0
    last_err: Optional[Exception] = None

    for kw, pages in query_pages:
        for page in pages:
            url = (
                "https://www.jobkorea.co.kr/Search/?stext="
                + urllib.parse.quote(kw)
                + f"&Ord=RegDtDesc&Page_No={page}"
            )
            try:
                resp = fetch(url, timeout=14, retries=1)
                success_fetches += 1
            except Exception as e:
                last_err = e
                continue

            cards = resp.text.split('data-sentry-component="CardJob"')[1:]
            for card in cards:
                card_chunk = card[:4000]
                m_url = re.search(r"https://www\.jobkorea\.co\.kr/Recruit/GI_Read/(\d+)", card_chunk)
                if not m_url:
                    continue
                gno = m_url.group(1)
                if gno in seen_ids:
                    continue
                seen_ids.add(gno)
                job_url = f"https://www.jobkorea.co.kr/Recruit/GI_Read/{gno}"

                raw_card_text = _clean_text(card_chunk)
                has_ongoing = bool(re.search(r"상시\s*채용|채용\s*시\s*마감|채용\s*시까지", raw_card_text))

                m_title = re.search(r'data-sentry-component="Title"[^>]*>(.*?)</a>', card_chunk, re.S)
                title = _clean_text(m_title.group(1)) if m_title else ""

                tokens = [
                    t.strip()
                    for t in re.split(r"\s*\|\s*", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " | ", card_chunk)))
                    if t.strip() and t.strip() not in ("스크랩", "즉시 지원", "신입 지원 가능", "경력무관", "상시채용")
                ]
                if not title and tokens:
                    title = tokens[0]
                if not title:
                    continue

                org = ""
                for idx, tok in enumerate(tokens):
                    if tok == title and idx + 1 < len(tokens):
                        org = tokens[idx + 1]
                        break
                if not org:
                    for tok in tokens:
                        if "병원" in tok or "의료원" in tok or "의료재단" in tok:
                            org = tok
                            break
                if not org:
                    continue

                card_text = " ".join(tokens[:20])
                tier = _classify_aggregator_org(org, title, card_text)
                if not tier:
                    continue

                region, place = _extract_region(card_text)
                deadline = _parse_mmdd_deadline(raw_card_text)
                note = "잡코리아 수집"
                if not deadline and has_ongoing:
                    deadline = "2099-12-31"
                    note = "잡코리아 수집 · 채용시 마감"
                closed = _is_closed_text(raw_card_text)
                jobs.append(
                    RawJob(
                        title=title,
                        url=job_url,
                        deadline=deadline,
                        note=note,
                        closed=closed,
                        extra_text=f"{org} {card_text}",
                        org_override=org,
                        tier_override=tier,
                        region_override=region,
                        place_override=place,
                    )
                )
    if success_fetches == 0 and last_err is not None:
        raise last_err
    return jobs


# ---------------------------------------------------------------------------
# 11. 인크루트 통합 수집기 (전국 일반 종합병원 + 의료원 방사선사)
# ---------------------------------------------------------------------------
def scrape_incruit(portal: Dict[str, Any]) -> List[RawJob]:
    query_pages = [
        ("종합병원 방사선사", (1,)),
        ("의료원 방사선사", (1,)),
        ("방사선사", (1, 2)),
    ]
    jobs: List[RawJob] = []
    seen_ids = set()
    success_fetches = 0
    last_err: Optional[Exception] = None

    for kw, pages in query_pages:
        for page in pages:
            url = (
                "https://search.incruit.com/list/search.asp?col=job&psize=60&sortfield=reg"
                + f"&page={page}&kw=" + urllib.parse.quote(kw)
            )
            try:
                resp = fetch(url, timeout=14, retries=1)
                success_fetches += 1
            except Exception as e:
                last_err = e
                continue

            rows = re.findall(r'<ul[^>]+class="[^"]*c_row[^"]*"[^>]*>.*?</ul>', resp.text, re.S | re.I)
            if not rows:
                for m in re.finditer(r'https?://job\.incruit\.com/jobdb_info/jobpost\.asp\?job=(\d+)', resp.text):
                    s = max(0, m.start() - 500)
                    e = min(len(resp.text), m.end() + 700)
                    rows.append(resp.text[s:e])

            for row in rows:
                m_url = re.search(r'(https?://job\.incruit\.com/jobdb_info/jobpost\.asp\?job=(\d+))', row)
                if not m_url:
                    continue
                jid = m_url.group(2)
                if jid in seen_ids:
                    continue
                seen_ids.add(jid)
                job_url = m_url.group(1)

                m_org = re.search(r'class="[^"]*cpname[^"]*"[^>]*>(.*?)</', row, re.S | re.I)
                # Note: Incruit anchors often append &src=etc*search after job=NNNNN
                m_title = re.search(r'<a[^>]+href="' + re.escape(job_url) + r'[^"]*"[^>]*>(.*?)</a>', row, re.S | re.I)
                row_text = _clean_text(row)
                org = _clean_text(m_org.group(1)) if m_org else ""
                title = _clean_text(m_title.group(1)) if m_title else ""

                if not org:
                    m_hosp = re.search(r"(?:\([^)]+\))?[가-힣A-Za-z0-9\s]{2,20}(?:종합병원|의료원|병원)", row_text)
                    org = m_hosp.group(0).strip() if m_hosp else ""
                if not title or not org:
                    continue

                tier = _classify_aggregator_org(org, title, row_text)
                if not tier:
                    continue

                region, place = _extract_region(row_text)
                deadline = _parse_mmdd_deadline(row_text)
                note = "인크루트 수집"
                if not deadline and ("채용시" in row_text or "상시" in row_text):
                    deadline = "2099-12-31"
                    note = "인크루트 수집 · 채용시 마감"
                closed = _is_closed_text(row_text)
                jobs.append(
                    RawJob(
                        title=title,
                        url=job_url,
                        deadline=deadline,
                        note=note,
                        closed=closed,
                        extra_text=f"{org} {row_text}",
                        org_override=org,
                        tier_override=tier,
                        region_override=region,
                        place_override=place,
                    )
                )
    if success_fetches == 0 and last_err is not None:
        raise last_err
    return jobs


# ---------------------------------------------------------------------------
# 12. Detail Page Deadline Enricher (resolves '공고 확인' -> exact YYYY-MM-DD)
# ---------------------------------------------------------------------------
def enrich_job_deadline(url: str) -> Tuple[Optional[str], Optional[str], bool]:
    """Fetch a single job detail page and return (deadline_ymd, note_hint, is_closed)."""
    if not url or not url.startswith("http"):
        return None, None, False
    try:
        resp = fetch(url, timeout=10, retries=0)
    except Exception:
        return None, None, False

    raw = resp.text
    clean = _clean_text(raw)

    # 1. Check explicit closed markers FIRST (prevents expired old postings slipping through)
    if re.search(r"접수가\s*마감되었|마감된\s*(?:채용)?공고|채용이\s*마감|지원이\s*마감되었|공고가\s*마감", clean):
        return None, None, True

    # 2. Schema.org JSON-LD validThrough (JobKorea & Incruit detail pages)
    m_vt = re.search(r'"validThrough"\s*:\s*"(20\d{2}-\d{2}-\d{2})', raw)
    if m_vt:
        dl = m_vt.group(1)
        try:
            days_ahead = (dt.date.fromisoformat(dl) - dt.datetime.now(KST).date()).days
        except ValueError:
            days_ahead = 0
        # JobKorea sets validThrough to +1 year for '채용시 마감' postings; >180 days -> 상시/채용시
        if dl >= "2090-01-01" or days_ahead > 180:
            return "2099-12-31", "채용시 마감", False
        return dl, None, False

    # 3. Explicit 마감일 / 접수기간 date extraction
    m_dl = re.search(r"(?:마감일|접수마감|지원마감|모집마감)\s*[:：]?\s*(20\d{2}[.\-/년]\s*\d{1,2}[.\-/월]\s*\d{1,2})", clean)
    if m_dl:
        dl = parse_date_str(m_dl.group(1))
        if dl:
            return dl, None, False

    m_range = re.search(r"(?:접수기간|모집기간|지원기간)\s*[:：]?.{0,40}?(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}).{0,25}?~\s*(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})", clean)
    if m_range:
        dl = parse_date_str(m_range.group(2))
        if dl:
            return dl, None, False

    # 4. Ongoing / until-filled markers (narrow window near 접수/마감 keywords to avoid sidebar hits)
    if re.search(r"(?:마감일|접수기간|모집기간).{0,30}(?:채용\s*시\s*마감|채용\s*시\s*까지|상시\s*채용)", clean):
        return "2099-12-31", "채용시 마감", False

    return None, None, False


ADAPTERS = {
    "recruiter": scrape_recruiter,
    "ninehire": scrape_ninehire,
    "yumc": scrape_yumc,
    "cmc": scrape_cmc,
    "hallym": scrape_hallym,
    "smc": scrape_smc,
    "amc": scrape_amc,
    "schmc": scrape_schmc,
    "uuh": scrape_uuh,
    "chamc": scrape_chamc,
    "generic_html": scrape_generic_html,
    "alio": scrape_alio,
    "jobkorea": scrape_jobkorea,
    "incruit": scrape_incruit,
}


def scrape_portal(portal: Dict[str, Any]) -> List[RawJob]:
    adapter_name = portal.get("adapter", "generic_html")
    fn = ADAPTERS.get(adapter_name, scrape_generic_html)
    return fn(portal)
