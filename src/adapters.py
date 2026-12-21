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


def _epoch_ms_to_kst_date(obj: Any) -> Tuple[Optional[str], Optional[str]]:
    """Convert recruiter.co.kr date dict to (YYYY-MM-DD, HH:MM note)."""
    if not isinstance(obj, dict):
        return None, None
    ts = obj.get("time")
    if isinstance(ts, (int, float)):
        d = dt.datetime.fromtimestamp(ts / 1000.0, tz=KST)
        hm = f"{d.hour:02d}:{d.minute:02d}" if (d.hour, d.minute) not in ((0, 0), (23, 59)) else None
        return d.strftime("%Y-%m-%d"), hm
    year = obj.get("year")
    month = obj.get("month")
    day = obj.get("date")
    if year is not None and month is not None and day is not None:
        y = 1900 + int(year) if int(year) < 500 else int(year)
        m = int(month) + 1
        d_val = int(day)
        return f"{y:04d}-{m:02d}-{d_val:02d}", None
    return None, None


# ---------------------------------------------------------------------------
# 1. recruiter.co.kr (Covers 23+ portals / 35+ university hospitals!)
# ---------------------------------------------------------------------------
def scrape_recruiter(portal: Dict[str, Any]) -> List[RawJob]:
    host = portal["host"]
    url = f"https://{host}/app/jobnotice/list.json"
    jobs: List[RawJob] = []

    for page in (1, 2):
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

        for it in items:
            sn = it.get("jobnoticeSn")
            title = (it.get("jobnoticeName") or "").strip()
            if not title:
                continue
            start, _ = _epoch_ms_to_kst_date(it.get("applyStartDate"))
            deadline, end_hm = _epoch_ms_to_kst_date(it.get("applyEndDate"))
            state = (it.get("receiptState") or "").strip()
            closed = state in ("마감", "접수마감", "종료")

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
                for k in ("recruitTypeName", "careerTypeName", "jobGroupName", "recruitPartName")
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
        if len(items) < 25:
            break
    return jobs


# ---------------------------------------------------------------------------
# 2. Ninehire (강북삼성병원 등) - reads SSR __NEXT_DATA__ directly
# ---------------------------------------------------------------------------
def scrape_ninehire(portal: Dict[str, Any]) -> List[RawJob]:
    list_url = portal["list_url"].rstrip("/")
    resp = fetch(list_url)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
    if not m:
        raise ValueError("Ninehire __NEXT_DATA__ not found")
    nd = json.loads(m.group(1))
    page_props = nd.get("props", {}).get("pageProps", {})

    raw_list: List[Dict[str, Any]] = []
    fallback = page_props.get("jobPostingsFallback")
    if isinstance(fallback, dict):
        for v in fallback.values():
            if isinstance(v, list):
                raw_list.extend(x for x in v if isinstance(x, dict))
            elif isinstance(v, dict) and isinstance(v.get("results"), list):
                raw_list.extend(x for x in v["results"] if isinstance(x, dict))
    elif isinstance(fallback, list):
        raw_list.extend(x for x in fallback if isinstance(x, dict))

    # Also recursively scan for dicts that look like job postings if fallback empty
    if not raw_list:
        def walk(node: Any) -> None:
            if isinstance(node, dict):
                if "title" in node and ("id" in node or "jobPostingId" in node) and ("deadline" in node or "endDate" in node or "recruitmentType" in node):
                    raw_list.append(node)
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for x in node:
                    walk(x)
        walk(page_props)

    jobs: List[RawJob] = []
    seen = set()
    for it in raw_list:
        title = (it.get("title") or "").strip()
        jid = it.get("id") or it.get("jobPostingId") or ""
        if not title or jid in seen:
            continue
        seen.add(jid)
        start = parse_date_str(str(it.get("startDate") or it.get("createdAt") or ""))
        deadline = parse_date_str(str(it.get("deadline") or it.get("endDate") or ""))
        closed = bool(it.get("isClosed")) or str(it.get("status", "")).upper() in ("CLOSED", "ENDED")
        job_url = f"{list_url}/job_posting/{jid}" if jid else list_url
        extra = " ".join(str(it.get(k) or "") for k in ("jobGroup", "employmentType", "department", "career"))
        jobs.append(RawJob(title=title, url=job_url, start=start, deadline=deadline, closed=closed, extra_text=extra))
    return jobs


# ---------------------------------------------------------------------------
# 3. CMC 통합채용 (서울성모, 성빈센트, 은평, 여의도, 의정부, 부천, 대전성모)
# ---------------------------------------------------------------------------
def scrape_cmc(portal: Dict[str, Any]) -> List[RawJob]:
    resp = fetch(portal["list_url"])
    body = resp.text
    jobs: List[RawJob] = []
    seen = set()

    # CMC renders job cards as <li> items with <strong class="reduce">...</strong>
    for block in re.findall(r"<li\b[^>]*>.*?</li>", body, re.S | re.I):
        if "reduce" not in block and "info_wrap" not in block:
            continue
        m_title = re.search(r"<strong[^>]*>(.*?)</strong>", block, re.S | re.I)
        if not m_title:
            continue
        title = _clean_text(m_title.group(1))
        if len(title) < 5 or title in seen:
            continue
        seen.add(title)
        text = _clean_text(block)
        m_href = re.search(r'<a\b[^>]*href=["\']([^"\']+)["\']', block, re.I)
        href = portal["site_url"]
        if m_href and not m_href.group(1).lower().startswith(("javascript", "#")):
            href = urllib.parse.urljoin(resp.url, html.unescape(m_href.group(1)))
        start, deadline = extract_date_range(text)
        closed = "마감" in text and "접수중" not in text and "진행" not in text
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
# 4. 삼성서울병원 (SMC) - multi-page scan
# ---------------------------------------------------------------------------
def scrape_smc(portal: Dict[str, Any]) -> List[RawJob]:
    jobs: List[RawJob] = []
    seen = set()
    for page in (1, 2, 3):
        url = portal["list_url"] if page == 1 else f"{portal['list_url']}?cPage={page}"
        resp = fetch(url)
        found_on_page = 0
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
            closed = "마감" in row_text and "접수중" not in row_text and "진행" not in row_text
            jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=closed, extra_text=row_text))
        if found_on_page == 0:
            break
    return jobs


# ---------------------------------------------------------------------------
# 5. 서울아산병원 (AMC) - multi-page scan
# ---------------------------------------------------------------------------
def scrape_amc(portal: Dict[str, Any]) -> List[RawJob]:
    jobs: List[RawJob] = []
    seen = set()
    for page in (1, 2, 3):
        url = portal["list_url"] if page == 1 else f"{portal['list_url']}?pageIndex={page}"
        resp = fetch(url)
        found_on_page = 0
        for block in re.findall(r"<(?:li|tr)\b[^>]*>.*?</(?:li|tr)>", resp.text, re.S | re.I):
            if "dayListTitle" not in block and "view.do" not in block and "fn_view" not in block:
                continue
            row_text = _clean_text(block)
            if len(row_text) < 8:
                continue
            m_title = re.search(r'class=["\'][^"\']*dayListTitle[^"\']*["\'][^>]*>(.*?)</', block, re.S | re.I)
            m_href = re.search(r'href=["\']([^"\']*view\.do[^"\']*)["\']', block, re.I)
            m_fn = re.search(r"fn_view\(\s*['\"]?(\d+)['\"]?\s*,\s*['\"]?(\d+)['\"]?", block)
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
            closed = "마감" in row_text and "접수중" not in row_text and "진행" not in row_text
            jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=closed, extra_text=row_text))
        if found_on_page == 0:
            break
    return jobs


# ---------------------------------------------------------------------------
# 6. 순천향대의료원 (SCHMC)
# ---------------------------------------------------------------------------
def scrape_schmc(portal: Dict[str, Any]) -> List[RawJob]:
    # Try fetching the page first and also common JSON endpoint
    base = "https://jobapplication.schmc.ac.kr"
    for ep in (
        f"{base}/recruit/biz/job/recruitList",
        f"{base}/recruit/biz/job/selectRecruitList",
    ):
        try:
            r = fetch(ep, method="POST", form_data={"pageIndex": 1, "recordCountPerPage": 30}, headers={"X-Requested-With": "XMLHttpRequest", "Referer": portal["list_url"]})
            if r.text.strip().startswith(("{", "[")):
                d = json.loads(r.text)
                items = d if isinstance(d, list) else (d.get("list") or d.get("resultList") or d.get("data") or [])
                if items:
                    out = []
                    for it in items:
                        title = str(it.get("TITLE") or it.get("title") or it.get("NOTI_NM") or it.get("recruitNm") or "").strip()
                        if not title:
                            continue
                        start = parse_date_str(str(it.get("START_DT") or it.get("startDt") or it.get("RCPT_ST_DT") or ""))
                        deadline = parse_date_str(str(it.get("END_DT") or it.get("endDt") or it.get("RCPT_ED_DT") or ""))
                        out.append(RawJob(title=title, url=portal["site_url"], start=start, deadline=deadline, extra_text=json.dumps(it, ensure_ascii=False)))
                    return out
        except Exception:
            pass
    return scrape_generic_html(portal)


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
    """Parse ~12.31 or ~01/05 into YYYY-MM-DD relative to KST today."""
    full = parse_date_str(text)
    if full:
        return full
    m = re.search(r"~\s*(\d{1,2})\s*[./]\s*(\d{1,2})", text)
    if not m:
        return None
    mo, day = int(m.group(1)), int(m.group(2))
    if not (1 <= mo <= 12 and 1 <= day <= 31):
        return None
    today = dt.datetime.now(KST).date()
    year = today.year
    # If deadline month is way earlier than current month (e.g. today Dec, deadline Jan), it's next year
    if mo < today.month - 2:
        year += 1
    return f"{year:04d}-{mo:02d}-{day:02d}"


def _load_general_rules() -> Dict[str, Any]:
    p = Path(__file__).resolve().parent.parent / "data" / "general_hospitals.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"public_keywords": [], "exclude_facility_keywords": [], "general_hospital_whitelist": []}


def _classify_aggregator_org(org: str, title: str, extra: str) -> Optional[str]:
    """Return '공공·의료원', '일반종합', or None (exclude clinics/요양병원/etc.)."""
    rules = _load_general_rules()
    combined = f"{org} {title}"
    org_clean = org.strip()

    # 1. Exclude non-general facilities (의원, 치과, 한방, 요양병원, 노인병원, 아웃소싱 등)
    for bad in rules.get("exclude_facility_keywords", []):
        if bad in org_clean or (bad in ("요양병원", "노인병원", "한방병원", "치과", "의원", "클리닉") and bad in title):
            # Allow "의료원" even though "의원" is not a substring of "의료원"
            return None

    # 2. University medical centers (대학교의료원) -> keep university tier (avoid mislabeling as 지방의료원)
    if "대학교의료원" in org_clean or "대학의료원" in org_clean or "대학교병원" in org_clean or "대학병원" in org_clean:
        return "2차대학"

    # 3. Public / Regional Medical Centers / Veterans Hospitals
    for pub in rules.get("public_keywords", []):
        if pub in combined:
            return "공공·의료원"

    # 3. General Hospitals (종합병원): explicit mention OR whitelist OR 의료법인/의료재단 hospital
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
    url = "https://job.alio.go.kr/recruit.do?keyword=" + urllib.parse.quote("방사선")
    resp = fetch(url)
    jobs: List[RawJob] = []
    seen = set()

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

        # Find cell index matching title; org is the next cell, region after that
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

        # Refine org name when title starts with [대전병원], [광주보훈병원], [중앙보훈병원]
        m_br = re.match(r"^\[([^\]]+병원[^\]]*)\]", title)
        if m_br and ("보훈" in org or "근로복지" in org):
            org = f"{org} {m_br.group(1)}"

        region, place = _extract_region(region_raw + " " + org)
        start, deadline = extract_date_range(row_text)
        closed = "마감" in row_text and "진행중" not in row_text and "접수중" not in row_text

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
    queries = ["종합병원 방사선사", "의료원 방사선사", "방사선사"]
    jobs: List[RawJob] = []
    seen_ids = set()

    for kw in queries:
        for page in (1, 2) if kw == "종합병원 방사선사" else (1,):
            url = (
                "https://www.jobkorea.co.kr/Search/?stext="
                + urllib.parse.quote(kw)
                + f"&Ord=RegDtDesc&Page_No={page}"
            )
            try:
                resp = fetch(url, timeout=14, retries=1)
            except Exception:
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

                # Extract title from Title component or first anchor text
                m_title = re.search(r'data-sentry-component="Title"[^>]*>(.*?)</a>', card_chunk, re.S)
                title = _clean_text(m_title.group(1)) if m_title else ""

                # Extract ordered visible tokens between tags to find company name & location
                tokens = [
                    t.strip()
                    for t in re.split(r"\s*\|\s*", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " | ", card_chunk)))
                    if t.strip() and t.strip() not in ("스크랩", "즉시 지원", "신입 지원 가능", "경력무관", "상시채용")
                ]
                if not title and tokens:
                    title = tokens[0]
                if not title:
                    continue

                # Company name usually appears right after Title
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
                deadline = _parse_mmdd_deadline(card_text)
                closed = "접수마감" in card_text or "채용마감" in card_text
                jobs.append(
                    RawJob(
                        title=title,
                        url=job_url,
                        deadline=deadline,
                        note="잡코리아 수집",
                        closed=closed,
                        extra_text=f"{org} {card_text}",
                        org_override=org,
                        tier_override=tier,
                        region_override=region,
                        place_override=place,
                    )
                )
    return jobs


# ---------------------------------------------------------------------------
# 11. 인크루트 통합 수집기 (전국 일반 종합병원 + 의료원 방사선사)
# ---------------------------------------------------------------------------
def scrape_incruit(portal: Dict[str, Any]) -> List[RawJob]:
    queries = ["종합병원 방사선사", "의료원 방사선사"]
    jobs: List[RawJob] = []
    seen_ids = set()

    for kw in queries:
        url = "https://search.incruit.com/list/search.asp?col=job&kw=" + urllib.parse.quote(kw)
        try:
            resp = fetch(url, timeout=14, retries=1)
        except Exception:
            continue

        # Each posting row has <ul class="c_row"> ... </ul>
        rows = re.findall(r'<ul[^>]+class="[^"]*c_row[^"]*"[^>]*>.*?</ul>', resp.text, re.S | re.I)
        if not rows:
            # Fallback: split around jobpost.asp links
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
            m_title = re.search(r'href="' + re.escape(job_url) + r'"[^>]*>(.*?)</a>', row, re.S | re.I)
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
            closed = "마감" in row_text and "채용시" not in row_text and "상시" not in row_text
            jobs.append(
                RawJob(
                    title=title,
                    url=job_url,
                    deadline=deadline,
                    note="인크루트 수집",
                    closed=closed,
                    extra_text=f"{org} {row_text}",
                    org_override=org,
                    tier_override=tier,
                    region_override=region,
                    place_override=place,
                )
            )
    return jobs


ADAPTERS = {
    "recruiter": scrape_recruiter,
    "ninehire": scrape_ninehire,
    "cmc": scrape_cmc,
    "hallym": scrape_hallym,
    "smc": scrape_smc,
    "amc": scrape_amc,
    "schmc": scrape_schmc,
    "generic_html": scrape_generic_html,
    "alio": scrape_alio,
    "jobkorea": scrape_jobkorea,
    "incruit": scrape_incruit,
}


def scrape_portal(portal: Dict[str, Any]) -> List[RawJob]:
    adapter_name = portal.get("adapter", "generic_html")
    fn = ADAPTERS.get(adapter_name, scrape_generic_html)
    return fn(portal)
