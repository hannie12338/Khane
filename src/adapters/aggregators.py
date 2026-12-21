"""Job aggregator scrapers (Alio, JobKorea, Incruit, Saramin) and detail-page deadline/salary enricher."""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import urllib.parse
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from ..classifier import KST, extract_date_range, parse_date_str
from ..http_client import HttpResponse, fetch
from ..storage import ROOT, load_json
from .common import RawJob, _clean_text, _is_closed_text

_REGION_MAP = [
    ("서울", "서울"), ("경기", "경기"), ("인천", "인천"), ("부산", "부산"),
    ("대구", "대구"), ("대전", "대전"), ("광주", "광주"), ("울산", "울산"),
    ("세종", "세종"), ("강원", "강원"), ("충북", "충북"), ("충청북", "충북"),
    ("충남", "충남"), ("충청남", "충남"), ("전북", "전북"), ("전라북", "전북"),
    ("전남", "전남"), ("전라남", "전남"), ("경북", "경북"), ("경상북", "경북"),
    ("경남", "경남"), ("경상남", "경남"), ("제주", "제주"),
]

_CITY_TO_REGION = {
    "수원": "경기", "성남": "경기", "분당": "경기", "용인": "경기", "고양": "경기", "일산": "경기",
    "부천": "경기", "안양": "경기", "안산": "경기", "화성": "경기", "평택": "경기", "시흥": "경기",
    "김포": "경기", "파주": "경기", "의정부": "경기", "남양주": "경기", "광명": "경기", "구리": "경기",
    "군포": "경기", "오산": "경기", "이천": "경기", "안성": "경기", "포천": "경기", "동두천": "경기",
    "목포": "전남", "완도": "전남", "순천": "전남", "여수": "전남", "광양": "전남", "나주": "전남", "해남": "전남", "영광": "전남", "고흥": "전남",
    "전주": "전북", "군산": "전북", "익산": "전북", "정읍": "전북", "남원": "전북", "고창": "전북", "부안": "전북",
    "포항": "경북", "구미": "경북", "안동": "경북", "경주": "경북", "경산": "경북", "김천": "경북", "영천": "경북", "문경": "경북", "칠곡": "경북",
    "창원": "경남", "진주": "경남", "김해": "경남", "통영": "경남", "거제": "경남", "양산": "경남", "사천": "경남", "합천": "경남",
    "천안": "충남", "아산": "충남", "서산": "충남", "당진": "충남", "논산": "충남", "보령": "충남", "공주": "충남", "홍성": "충남",
    "청주": "충북", "충주": "충북", "제천": "충북", "오송": "충북",
    "춘천": "강원", "원주": "강원", "강릉": "강원", "속초": "강원", "삼척": "강원", "영월": "강원",
    "서귀포": "제주",
}

_RULES_CACHE: Optional[Dict[str, Any]] = None


def _get_rules() -> Dict[str, Any]:
    global _RULES_CACHE
    if _RULES_CACHE is None:
        _RULES_CACHE = load_json(
            ROOT / "data" / "general_hospitals.json",
            {"public_keywords": [], "exclude_facility_keywords": [], "general_hospital_whitelist": []},
        )
    return _RULES_CACHE


def _extract_region(text: str, *, prefer_text: str = "") -> Tuple[str, str]:
    """Extract (region_code, place) preferring explicit `<시/도> <시/군/구>` pairs and avoiding org-name traps like `[수원] 서울88의원`."""
    candidates = [t for t in (prefer_text, text) if t]
    for hay in candidates:
        # Pass 1: explicit `<시/도> <시/군/구>` (highest accuracy, avoids matching '서울' inside '서울88의원')
        for pat, code in _REGION_MAP:
            m = re.search(rf"{pat}(?:특별시|광역시|특별자치시|특별자치도|도)?\s+([가-힣]{{2,5}}[시군구])", hay)
            if m:
                sigungu = m.group(1)
                # Guard against JobKorea weirdness like '전남광주 남구' or '광주 목포시'
                city_stem = re.sub(r"[시군구]$", "", sigungu)
                true_code = _CITY_TO_REGION.get(city_stem, code)
                return true_code, f"{true_code} {sigungu}"

        # Pass 2: explicit city/county name (`수원`, `목포시`, `완도군`, `분당`, etc.)
        for city, code in _CITY_TO_REGION.items():
            m_c = re.search(rf"(?<![가-힣]){city}([시군구])?(?![가-힣])", hay)
            if m_c:
                suffix = m_c.group(1) or ("시" if city not in ("완도", "고창", "부안", "해남", "영광", "고흥", "합천", "홍성", "영월", "칠곡", "분당", "일산", "오송") else "")
                return code, f"{code} {city}{suffix}".strip()

        # Pass 3: bare province/metro name (`서울`, `인천`, `부산`...)
        for pat, code in _REGION_MAP:
            if re.search(rf"(?<![가-힣]){pat}(?:특별시|광역시|특별자치시|특별자치도|도)?(?![가-힣])", hay):
                return code, code
    return "전국", "전국"


def _parse_mmdd_deadline(text: str) -> Optional[str]:
    """Parse ~YYYY.MM.DD or ~MM.DD into validated YYYY-MM-DD with bidirectional year rollover."""
    m_full = re.search(r"~\s*(20\d{2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})", text)
    if m_full:
        try:
            return dt.date(int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))).isoformat()
        except ValueError:
            pass
    m = re.search(r"~\s*(\d{1,2})\s*[./]\s*(\d{1,2})(?!\d)", text)
    if m:
        mo, day = int(m.group(1)), int(m.group(2))
        today = dt.datetime.now(KST).date()
        year = today.year + (1 if today.month - mo > 6 else (-1 if mo - today.month > 6 else 0))
        try:
            return dt.date(year, mo, day).isoformat()
        except ValueError:
            return None
    return None


_EXCLUDE_SALES_TITLE = ("영업", "솔루션", "세일즈", "국내영업", "해외영업", "마케팅", "RA/QA", "인허가")
_UNIV_KEYWORDS = (
    "대학교의료원", "대학의료원", "대학교병원", "대학병원", "가톨릭학원",
    "서울성모병원", "여의도성모병원", "의정부성모병원", "부천성모병원", "은평성모병원",
    "인천성모병원", "성빈센트병원", "대전성모병원", "국제성모병원",
    "세브란스", "삼성서울병원", "강북삼성병원", "서울아산병원", "강릉아산병원",
    "분당차병원", "강남차병원", "일산차병원", "구미차병원",
)
_CLINIC_ALLOW = (
    "의원", "클리닉", "정형외과", "신경외과", "통증의학", "마취통증", "내과",
    "영상의학", "검진", "한국의학연구소", "메디피움", "재활", "산부인과",
    "유방", "척추", "관절", "어린이병원", "병원",
)


def _extract_salary_from_text(text: str) -> Tuple[str, int]:
    """Parse Korean salary text into (clean_label, estimated_annual_manwon)."""
    if not text:
        return "", 0
    m_yr = re.search(r"연봉\s*([2-9],?\d{3})\s*(?:~\s*([2-9],?\d{3}|1[0-2],?\d{3}))?\s*만", text)
    if m_yr:
        lo = int(m_yr.group(1).replace(",", ""))
        hi = int(m_yr.group(2).replace(",", "")) if m_yr.group(2) else lo
        if 2000 <= lo <= 12000 and 2000 <= hi <= 12000:
            est = (lo + hi) // 2
            lbl = f"연봉 {lo:,}~{hi:,}만" if hi > lo + 50 else f"연봉 {lo:,}만"
            return lbl, est
    # Require non-digit before '월' so dates like "12월 250만원" never false-match
    m_mo = re.search(r"(?:월급|(?<![0-9])월)\s*([2-9]\d{2})\s*(?:~\s*([2-9]\d{2}))?\s*만", text)
    if m_mo:
        lo = int(m_mo.group(1))
        hi = int(m_mo.group(2)) if m_mo.group(2) else lo
        if 180 <= lo <= 900 and 180 <= hi <= 900:
            est = ((lo + hi) // 2) * 12
            lbl = f"월 {lo}~{hi}만 (연 ~{est:,}만)" if hi > lo else f"월 {lo}만 (연 ~{est:,}만)"
            return lbl, est
    # Saramin condition badge like "330 만원" or "4,200 만원"
    m_sr = re.search(r"(?<!\d)([2-9],?\d{3})\s*만원", text)
    if m_sr:
        val = int(m_sr.group(1).replace(",", ""))
        if 2000 <= val <= 12000:
            return f"연봉 {val:,}만", val
    m_srm = re.search(r"(?<!\d)([2-8]\d{2})\s*만원", text)
    if m_srm:
        val = int(m_srm.group(1))
        if 200 <= val <= 850:
            return f"월 {val}만 (연 ~{val * 12:,}만)", val * 12
    return "", 0


def _extract_salary_from_jsonld(raw_html: str) -> Tuple[str, int]:
    """Parse Schema.org JSON-LD baseSalary (JobKorea / Incruit / Saramin detail pages)."""
    m_bs = re.search(r'"baseSalary"\s*:\s*\{.{0,400}?"value"\s*:\s*\{([^}]+)\}', raw_html, re.S)
    if not m_bs:
        return "", 0
    blk = m_bs.group(1)
    m_unit = re.search(r'"unitText"\s*:\s*"([A-Z]+)"', blk)
    unit = m_unit.group(1) if m_unit else "YEAR"
    m_min = re.search(r'"minValue"\s*:\s*(\d+)', blk)
    m_max = re.search(r'"maxValue"\s*:\s*(\d+)', blk)
    m_val = re.search(r'"value"\s*:\s*(\d+)', blk)
    lo = int(m_min.group(1)) if m_min else (int(m_val.group(1)) if m_val else 0)
    hi = int(m_max.group(1)) if m_max else lo
    if lo <= 0:
        return "", 0
    if unit == "YEAR":
        lo_m, hi_m = lo // 10000, hi // 10000
        if 2000 <= lo_m <= 12000:
            hi_m = hi_m if (lo_m <= hi_m <= 12000) else lo_m
            est = (lo_m + hi_m) // 2
            lbl = f"연봉 {lo_m:,}~{hi_m:,}만" if hi_m > lo_m + 50 else f"연봉 {lo_m:,}만"
            return lbl, est
    elif unit == "MONTH":
        lo_m, hi_m = lo // 10000, hi // 10000
        if 180 <= lo_m <= 900:
            hi_m = hi_m if (lo_m <= hi_m <= 900) else lo_m
            est = ((lo_m + hi_m) // 2) * 12
            lbl = f"월 {lo_m}~{hi_m}만 (연 ~{est:,}만)" if hi_m > lo_m + 5 else f"월 {lo_m}만 (연 ~{est:,}만)"
            return lbl, est
    return "", 0


def _classify_aggregator_org(org: str, title: str, extra: str) -> Optional[str]:
    """HIRA-aligned tier classifier: '2차대학', '공공·의료원', '일반종합'(종별11), '의원·로컬'(종별21/31), or None."""
    rules = _get_rules()
    combined = f"{org} {title}"
    org_clean = org.strip()

    # 1. Exclude non-radiographer / sales / agency / nursing / dental / oriental facilities
    ex_list = rules.get("exclude_facility_keywords") or []
    if any(b in org_clean for b in ex_list) or any(s in title for s in _EXCLUDE_SALES_TITLE):
        return None
    if any(b in title for b in ("요양병원", "노인병원", "한방병원", "치과병원", "치과의원", "정신병원")):
        return None

    # 2. University hospitals (direct-portal known_tier_map will further upgrade 상급종합!)
    if any(k in org_clean or k in title for k in _UNIV_KEYWORDS):
        return "2차대학"

    # 3. Public / Regional Medical Centers / Veterans Hospitals
    if any(pub in combined for pub in rules.get("public_keywords", [])):
        return "공공·의료원"

    # 4. HIRA 종별코드 11 General Hospitals (explicit '종합병원' OR HIRA-verified whitelist — NO blanket 의료법인 promotion!)
    is_clinic_explicit = any(bad in org_clean for bad in ("의원", "클리닉"))
    if not is_clinic_explicit:
        if "종합병원" in combined or "종합병원" in extra:
            return "일반종합"
        if any(wl and (wl in org_clean or wl in title) for wl in rules.get("general_hospital_whitelist", [])):
            return "일반종합"

    # 5. Clinics & Local Specialty Hospitals (HIRA 종별 21/31) -> non-alert salary benchmark tier
    if any(k in org_clean or k in title for k in _CLINIC_ALLOW):
        return "의원·로컬"
    return None


def _fetch_query_pages(
    query_pages: Iterable[Tuple[str, Iterable[int]]],
    url_builder: Callable[[str, int], str],
    *,
    timeout: int = 14,
    retries: int = 1,
    headers: Optional[Dict[str, str]] = None,
) -> List[HttpResponse]:
    """Shared multi-query page fetcher that raises if ALL fetches fail."""
    responses: List[HttpResponse] = []
    last_err: Optional[Exception] = None
    for kw, pages in query_pages:
        for page in pages:
            try:
                responses.append(fetch(url_builder(kw, page), timeout=timeout, retries=retries, headers=headers))
            except Exception as e:
                last_err = e
    if not responses and last_err is not None:
        raise last_err
    return responses


def scrape_alio(portal: Dict[str, Any]) -> List[RawJob]:
    """잡알리오 (중앙 공공기관 채용정보 — 보훈병원, 산재병원, 일산병원, 국립암센터 등)."""
    responses = _fetch_query_pages(
        [("방사선", (1, 2)), ("영상의학", (1,))],
        lambda kw, pg: f"https://job.alio.go.kr/recruit.do?keyword={urllib.parse.quote(kw)}&pageNo={pg}",
        timeout=15,
        retries=2,
    )
    jobs: List[RawJob] = []
    seen = set()
    for resp in responses:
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

            org, region_raw, emp_raw = "공공의료기관", "", ""
            for idx, c in enumerate(cells):
                if title and title in c:
                    org = cells[idx + 1] if idx + 1 < len(cells) else org
                    region_raw = cells[idx + 2] if idx + 2 < len(cells) else ""
                    emp_raw = cells[idx + 3] if idx + 3 < len(cells) else ""
                    break

            m_br = re.match(r"^\[([^\]]+병원[^\]]*)\]", title)
            if m_br and ("보훈" in org or "근로복지" in org):
                org = f"{org} {m_br.group(1)}"

            region, place = _extract_region(org, prefer_text=region_raw)
            start, deadline = extract_date_range(row_text)
            tier = "2차대학" if "대학교병원" in org else "공공·의료원"
            jobs.append(
                RawJob(
                    title=title,
                    url=href,
                    start=start,
                    deadline=deadline,
                    note=f"잡알리오 · {emp_raw}".strip(" ·"),
                    closed=_is_closed_text(row_text),
                    extra_text=row_text,
                    org_override=org,
                    tier_override=tier,
                    region_override=region,
                    place_override=place,
                )
            )
    return jobs


def scrape_jobkorea(portal: Dict[str, Any]) -> List[RawJob]:
    """잡코리아 통합 수집기 (전국 일반 종합병원 + 의료원 + 의원·로컬 시세)."""
    responses = _fetch_query_pages(
        [("종합병원 방사선사", (1, 2)), ("의료원 방사선사", (1,)), ("방사선사 의원", (1,)), ("방사선사", (1, 2, 3, 4))],
        lambda kw, pg: f"https://www.jobkorea.co.kr/Search/?stext={urllib.parse.quote(kw)}&Ord=RegDtDesc&Page_No={pg}",
    )
    jobs: List[RawJob] = []
    seen_ids = set()
    for resp in responses:
        for card in resp.text.split('data-sentry-component="CardJob"')[1:]:
            card_chunk = card[:4000]
            m_url = re.search(r"https://www\.jobkorea\.co\.kr/Recruit/GI_Read/(\d+)", card_chunk)
            if not m_url or m_url.group(1) in seen_ids:
                continue
            seen_ids.add(m_url.group(1))
            job_url = f"https://www.jobkorea.co.kr/Recruit/GI_Read/{m_url.group(1)}"

            raw_card_text = _clean_text(card_chunk)
            has_ongoing = bool(re.search(r"상시\s*채용|채용\s*시\s*마감|채용\s*시까지", raw_card_text))
            m_title = re.search(r'data-sentry-component="Title"[^>]*>(.*?)</a>', card_chunk, re.S)
            title = _clean_text(m_title.group(1)) if m_title else ""

            tokens = [
                t.strip()
                for t in re.split(r"\s*\|\s*", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " | ", card_chunk)))
                if t.strip() and t.strip() not in ("스크랩", "즉시 지원", "신입 지원 가능", "경력무관", "상시채용")
            ]
            title = title or (tokens[0] if tokens else "")
            if not title:
                continue

            org = ""
            org_idx = -1
            for idx, tok in enumerate(tokens):
                if tok == title and idx + 1 < len(tokens):
                    org = tokens[idx + 1]
                    org_idx = idx + 1
                    break
            if not org:
                for idx, tok in enumerate(tokens):
                    if any(k in tok for k in ("병원", "의료원", "의료재단", "의원", "클리닉")):
                        org = tok
                        org_idx = idx
                        break
            if not org:
                continue

            card_text = " ".join(tokens[:20])
            tier = _classify_aggregator_org(org, title, card_text)
            if not tier:
                continue

            # Location tokens appear AFTER org name (avoids matching '서울' inside '서울88의원')
            loc_tokens = " ".join(tokens[org_idx + 1 : org_idx + 6]) if org_idx >= 0 else ""
            region, place = _extract_region(card_text, prefer_text=loc_tokens)
            deadline = _parse_mmdd_deadline(raw_card_text)
            salary_lbl, salary_est = _extract_salary_from_text(raw_card_text)
            note = "잡코리아 수집"
            if not deadline and has_ongoing:
                deadline = "2099-12-31"
                note = "잡코리아 수집 · 채용시 마감"
            jobs.append(
                RawJob(
                    title=title,
                    url=job_url,
                    deadline=deadline,
                    note=note,
                    closed=_is_closed_text(raw_card_text),
                    extra_text=f"{org} {card_text}",
                    org_override=org,
                    tier_override=tier,
                    region_override=region,
                    place_override=place,
                    salary=salary_lbl,
                    salary_est=salary_est,
                )
            )
    return jobs


def scrape_incruit(portal: Dict[str, Any]) -> List[RawJob]:
    """인크루트 통합 수집기 (전국 일반 종합병원 + 의료원 + 의원·로컬 시세)."""
    responses = _fetch_query_pages(
        [("종합병원 방사선사", (1,)), ("의료원 방사선사", (1,)), ("방사선사", (1, 2))],
        lambda kw, pg: f"https://search.incruit.com/list/search.asp?col=job&psize=60&sortfield=reg&page={pg}&kw={urllib.parse.quote(kw)}",
    )
    jobs: List[RawJob] = []
    seen_ids = set()
    for resp in responses:
        rows = re.findall(r'<ul[^>]+class="[^"]*c_row[^"]*"[^>]*>.*?</ul>', resp.text, re.S | re.I)
        if not rows:
            for m in re.finditer(r"https?://job\.incruit\.com/jobdb_info/jobpost\.asp\?job=(\d+)", resp.text):
                rows.append(resp.text[max(0, m.start() - 500) : min(len(resp.text), m.end() + 700)])

        for row in rows:
            m_url = re.search(r"(https?://job\.incruit\.com/jobdb_info/jobpost\.asp\?job=(\d+))", row)
            if not m_url or m_url.group(2) in seen_ids:
                continue
            seen_ids.add(m_url.group(2))
            job_url = m_url.group(1)

            m_org = re.search(r'class="[^"]*cpname[^"]*"[^>]*>(.*?)</', row, re.S | re.I)
            m_title = re.search(r'<a[^>]+href="' + re.escape(job_url) + r'[^"]*"[^>]*>(.*?)</a>', row, re.S | re.I)
            row_text = _clean_text(row)
            org = _clean_text(m_org.group(1)) if m_org else ""
            title = _clean_text(m_title.group(1)) if m_title else ""

            if not org:
                m_hosp = re.search(r"(?:\([^)]+\))?[가-힣A-Za-z0-9\s]{2,20}(?:종합병원|의료원|병원|의원)", row_text)
                org = m_hosp.group(0).strip() if m_hosp else ""
            if not title or not org:
                continue

            tier = _classify_aggregator_org(org, title, row_text)
            if not tier:
                continue

            loc_hint = row_text.replace(org, " ").replace(title, " ")
            region, place = _extract_region(row_text, prefer_text=loc_hint)
            deadline = _parse_mmdd_deadline(row_text)
            salary_lbl, salary_est = _extract_salary_from_text(row_text)
            note = "인크루트 수집"
            if not deadline and ("채용시" in row_text or "상시" in row_text):
                deadline = "2099-12-31"
                note = "인크루트 수집 · 채용시 마감"
            jobs.append(
                RawJob(
                    title=title,
                    url=job_url,
                    deadline=deadline,
                    note=note,
                    closed=_is_closed_text(row_text),
                    extra_text=f"{org} {row_text}",
                    org_override=org,
                    tier_override=tier,
                    region_override=region,
                    place_override=place,
                    salary=salary_lbl,
                    salary_est=salary_est,
                )
            )
    return jobs


def scrape_saramin(portal: Dict[str, Any]) -> List[RawJob]:
    """사람인 통합 수집기 (SARAMIN_ACCESS_KEY Open API 우선, 미설정 시 공개 검색 HTML 수집)."""
    api_key = (os.environ.get("SARAMIN_ACCESS_KEY") or "").strip()
    jobs: List[RawJob] = []
    seen_ids = set()

    if api_key:
        url = (
            "https://oapi.saramin.co.kr/job-search?access-key="
            + urllib.parse.quote(api_key)
            + "&keywords=" + urllib.parse.quote("방사선사")
            + "&sort=pd&count=100"
        )
        resp = fetch(url, headers={"Accept": "application/json"}, timeout=14, retries=1)
        data = json.loads(resp.text)
        for it in (data.get("jobs", {}).get("job") or []):
            jid = str(it.get("id") or "")
            if not jid or jid in seen_ids:
                continue
            seen_ids.add(jid)
            org = _clean_text(str(it.get("company", {}).get("detail", {}).get("name") or ""))
            pos = it.get("position") or {}
            title = _clean_text(str(pos.get("title") or ""))
            loc_raw = _clean_text(str(pos.get("location", {}).get("name") or ""))
            sal_raw = _clean_text(str(it.get("salary", {}).get("name") or ""))
            if not org or not title:
                continue
            tier = _classify_aggregator_org(org, title, f"{loc_raw} {sal_raw}")
            if not tier:
                continue
            region, place = _extract_region(f"{org} {title}", prefer_text=loc_raw)
            exp_ts = it.get("expiration-timestamp")
            deadline = None
            if exp_ts and str(exp_ts).isdigit():
                d = dt.datetime.fromtimestamp(int(exp_ts), tz=KST).date()
                deadline = "2099-12-31" if d.year >= 2090 else d.isoformat()
            sal_lbl, sal_est = _extract_salary_from_text(sal_raw)
            jobs.append(
                RawJob(
                    title=title,
                    url=str(it.get("url") or portal["site_url"]),
                    deadline=deadline,
                    note="사람인 수집",
                    closed=str(it.get("active") or "1") == "0",
                    extra_text=f"{org} {loc_raw} {sal_raw}",
                    org_override=org,
                    tier_override=tier,
                    region_override=region,
                    place_override=place,
                    salary=sal_lbl,
                    salary_est=sal_est,
                )
            )
        return jobs

    # Fallback: zero-key public HTML search (works on KR IPs; geo_restricted_kr protects GHA)
    responses = _fetch_query_pages(
        [("종합병원 방사선사", (1,)), ("방사선사", (1, 2))],
        lambda kw, pg: (
            "https://www.saramin.co.kr/zf_user/search/recruit?searchType=search"
            f"&searchword={urllib.parse.quote(kw)}&recruitPage={pg}&recruitSort=reg_dt&recruitPageCount=40"
        ),
        timeout=14,
        retries=1,
    )
    for resp in responses:
        for card in resp.text.split('class="item_recruit"')[1:]:
            chunk = card[:6000]
            m_id = re.search(r"rec_idx=(\d+)", chunk)
            if not m_id or m_id.group(1) in seen_ids:
                continue
            seen_ids.add(m_id.group(1))
            job_url = f"https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={m_id.group(1)}"

            m_tit = re.search(r'class="job_tit"[^>]*>.*?title="([^"]+)"', chunk, re.S)
            m_org = re.search(r'class="corp_name"[^>]*>(.*?)</(?:strong|div)>', chunk, re.S)
            m_date = re.search(r'class="date"[^>]*>(.*?)</span>', chunk, re.S)
            m_cond = re.search(r'class="job_condition"[^>]*>(.*?)</div>', chunk, re.S)

            title = _clean_text(m_tit.group(1)) if m_tit else ""
            org = _clean_text(m_org.group(1)) if m_org else ""
            date_txt = _clean_text(m_date.group(1)) if m_date else ""
            cond_txt = _clean_text(m_cond.group(1)) if m_cond else ""
            if not title or not org:
                continue

            tier = _classify_aggregator_org(org, title, cond_txt)
            if not tier:
                continue

            region, place = _extract_region(f"{org} {title}", prefer_text=cond_txt)
            deadline = _parse_mmdd_deadline(date_txt)
            note = "사람인 수집"
            if not deadline and ("채용시" in date_txt or "상시" in date_txt):
                deadline = "2099-12-31"
                note = "사람인 수집 · 채용시 마감"
            sal_lbl, sal_est = _extract_salary_from_text(f"{cond_txt} {title}")
            jobs.append(
                RawJob(
                    title=title,
                    url=job_url,
                    deadline=deadline,
                    note=note,
                    closed=_is_closed_text(date_txt),
                    extra_text=f"{org} {cond_txt}",
                    org_override=org,
                    tier_override=tier,
                    region_override=region,
                    place_override=place,
                    salary=sal_lbl,
                    salary_est=sal_est,
                )
            )
    return jobs


def enrich_job_deadline(url: str) -> Tuple[Optional[str], Optional[str], bool, str, int]:
    """Fetch a single job detail page and return (deadline_ymd, note_hint, is_closed, salary_label, salary_est)."""
    if not url or not url.startswith("http"):
        return None, None, False, "", 0
    try:
        resp = fetch(url, timeout=10, retries=0)
    except Exception:
        return None, None, False, "", 0

    raw = resp.text
    clean = _clean_text(raw)

    sal_lbl, sal_est = _extract_salary_from_jsonld(raw)
    if not sal_lbl:
        sal_lbl, sal_est = _extract_salary_from_text(clean)

    if re.search(r"접수가\s*마감되었|마감된\s*(?:채용)?공고|채용이\s*마감|지원이\s*마감되었|공고가\s*마감", clean):
        return None, None, True, sal_lbl, sal_est

    m_vt = re.search(r'"validThrough"\s*:\s*"(20\d{2}-\d{2}-\d{2})', raw)
    if m_vt:
        dl = m_vt.group(1)
        try:
            days_ahead = (dt.date.fromisoformat(dl) - dt.datetime.now(KST).date()).days
        except ValueError:
            days_ahead = 0
        if dl >= "2090-01-01" or days_ahead > 180:
            return "2099-12-31", "채용시 마감", False, sal_lbl, sal_est
        return dl, None, False, sal_lbl, sal_est

    m_dl = re.search(r"(?:마감일|접수마감|지원마감|모집마감)\s*[:：]?\s*(20\d{2}[.\-/년]\s*\d{1,2}[.\-/월]\s*\d{1,2})", clean)
    if m_dl:
        dl = parse_date_str(m_dl.group(1))
        if dl:
            return dl, None, False, sal_lbl, sal_est

    m_range = re.search(
        r"(?:접수기간|모집기간|지원기간)\s*[:：]?.{0,40}?(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}).{0,25}?~\s*(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})",
        clean,
    )
    if m_range:
        dl = parse_date_str(m_range.group(2))
        if dl:
            return dl, None, False, sal_lbl, sal_est

    if re.search(r"(?:마감일|접수기간|모집기간).{0,30}(?:채용\s*시\s*마감|채용\s*시\s*까지|상시\s*채용)", clean):
        return "2099-12-31", "채용시 마감", False, sal_lbl, sal_est

    return None, None, False, sal_lbl, sal_est
