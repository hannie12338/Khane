"""Job aggregator scrapers (Alio, JobKorea, Incruit, Saramin, Medijob, Work24, NurseJob) and detail-page enricher."""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import urllib.error
import urllib.parse
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from ..classifier import KST, extract_date_range, is_alba_title, parse_date_str, site_employment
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
    "하남": "경기", "여주": "경기", "양주": "경기", "의왕": "경기", "과천": "경기", "양평": "경기",
    "목포": "전남", "완도": "전남", "순천": "전남", "여수": "전남", "광양": "전남", "나주": "전남",
    "영암": "전남", "함평": "전남", "담양": "전남", "곡성": "전남", "구례": "전남", "보성": "전남", "강진": "전남", "장성": "전남", "진도": "전남",
    "해남": "전남", "영광": "전남", "고흥": "전남", "무안": "전남", "장흥": "전남", "화순": "전남",
    "전주": "전북", "군산": "전북", "익산": "전북", "정읍": "전북", "남원": "전북", "고창": "전북", "부안": "전북",
    "포항": "경북", "구미": "경북", "안동": "경북", "경주": "경북", "경산": "경북", "김천": "경북",
    "영천": "경북", "문경": "경북", "칠곡": "경북", "상주": "경북", "영주": "경북",
    "창원": "경남", "진주": "경남", "김해": "경남", "통영": "경남", "거제": "경남", "양산": "경남",
    "사천": "경남", "합천": "경남", "밀양": "경남", "거창": "경남",
    "천안": "충남", "아산": "충남", "서산": "충남", "당진": "충남", "논산": "충남", "보령": "충남",
    "공주": "충남", "홍성": "충남", "예산": "충남", "부여": "충남",
    "청주": "충북", "충주": "충북", "제천": "충북", "오송": "충북", "진천": "충북", "옥천": "충북", "음성": "충북",
    "춘천": "강원", "원주": "강원", "강릉": "강원", "속초": "강원", "삼척": "강원", "영월": "강원",
    "동해": "강원", "홍천": "강원", "태백": "강원",
    "서귀포": "제주",
}

_COUNTY_STEMS = {
    "영암", "함평", "담양", "곡성", "구례", "보성", "강진", "장성", "진도", "완도", "고창", "부안", "해남", "영광", "고흥", "합천", "홍성", "영월",
    "칠곡", "분당", "일산", "오송", "무안", "장흥", "화순", "예산", "부여",
    "진천", "옥천", "음성", "홍천", "양평", "거창",
}

_RULES_CACHE: Optional[Dict[str, Any]] = None


def _norm_match_key(s: str) -> str:
    return re.sub(r"[\s·\-_/()\[\].,]+", "", str(s or "")).upper()


_CORP_PREFIX_RE = re.compile(
    r"^(?:(?:\([^)]{1,10}\)|의료법인|재단법인|사회복지법인|학교법인|사단법인|특수법인|"
    r"[가-힣]{1,8}(?:의료재단|유지재단|장학재단|사회복지재단|공익재단|재단|학원|성직수도회)|"
    r"대한적십자사|한국원자력의학원|한국보훈복지의료공단|근로복지공단|국민건강보험공단)+)"
)


def _strip_corp_prefix(s: str) -> str:
    compact = _norm_match_key(s)
    return _CORP_PREFIX_RE.sub("", compact)


_PROXY_ORGS = ("인재채움뱅크", "채용대행", "아웃소싱", "헤드헌팅")
_PUBLIC_PARENTS = ("근로복지공단", "한국보훈복지의료공단", "경기도의료원")
_FOUNDATION_TO_HOSPITAL = {
    "영문의료재단": "다보스병원",
    "거명의료재단": "영광기독병원",
    "영성의료재단": "고흥종합병원",
    "풍산의료재단동부제일": "동부제일병원",
    "춘해학원": "춘해병원",
    "대우의료재": "대우병원",
    "대우의료재단": "대우병원",
    "한마음국제의료재단": "창원한마음병원",
    "양진의료재단": "평택성모병원",
    "규웅의료재단": "대청종합병원",
    "칠석의료재단": "안산사랑의병원",
    "숭인의료재단": "김해복음병원",
    "한양의료재단": "남양주한양병원",
    "갈렌의료재단": "평택박병원",
    "덕산의료재단": "김천제일병원",
    "대산의료재단": "익산병원",
    "현경의료재단": "광양서울병원",
    "박애의료재단": "박애병원",
    "동해동인의료재단": "동해동인병원",
    "인화재단한국병원": "청주한국병원",
    "영동의료재단": "의정부백병원",
    "청언의료재단": "순천제일병원",
    "성념의료재단": "맑은샘병원",
    "안동의료재단": "안동병원",
    "선덕의료재단": "횡성대성병원",
}


# 채용 사이트가 다르게 적는 병원 이름 (공백을 뺀 형태 -> 병원 정보의 이름)
_DISPLAY_ALIASES = {
    "연세대학교강남세브란스병원": "강남세브란스병원",
    "동국대학교의료원(일산)": "동국대학교 일산병원",
    "동국대학교일산병원": "동국대학교 일산병원",
}


def alias_display_org(org: str) -> str:
    return _DISPLAY_ALIASES.get(re.sub(r"\s+", "", str(org or "")), org)


_EXTRA_ORG_ALIASES = {
    "강원특별자치도영월의료원": "강원특별자치도 영월의료원",
    "영남대학 영천병원": "영남대학교 영천병원",
    "H+양지병원": "에이치플러스양지병원",
    "천주교부산교구메리놀병원": "메리놀병원",
    "검단 탑 종합병원": "검단탑병원",
    "메디필드 한강병원": "메디필드한강병원",
    "천성원 한일병원": "한일병원",
    "인화재단한국병원": "청주 한국병원",
    "CM병원": "씨엠병원",
    "부민서울병원": "서울 부민병원",
    "윌스기념병원(수원)": "수원 윌스기념병원",
    "동두천 중앙성모병원": "동두천중앙성모병원",
}
_NON_HOSPITAL_HEADHUNTERS = frozenset({"가치컨설팅"})


def canonicalize_display_org(org: str, title: str = "") -> str:
    """Resolve proxy/parent/corporate-only org names (e.g. 인재채움뱅크, 근로복지공단, (의)OO의료재단) to clean hospital names."""
    cleaned_in = re.sub(r"[\x00-\x1f\x7f]+", " ", str(org or ""))
    raw_org = _clean_text(cleaned_in).lstrip("/·\-_| ").strip()
    raw_title = _clean_text(re.sub(r"[\x00-\x1f\x7f]+", " ", str(title or "")))
    if not raw_org or raw_org in _NON_HOSPITAL_HEADHUNTERS:
        return ""
    if raw_org in _EXTRA_ORG_ALIASES:
        return _EXTRA_ORG_ALIASES[raw_org]
    if alias_display_org(raw_org) != raw_org:
        return alias_display_org(raw_org)
    m_as = PUBLIC_ASSOC_RE.match(raw_org)
    if m_as:  # '대한결핵협회서울시지부' = '대한결핵협회 서울특별시지부'
        full = {"건강관리협회": "한국건강관리협회", "산업보건협회": "대한산업보건협회", "결핵협회": "대한결핵협회"}
        branch = re.sub(r"\s*[．.ㆍ・]\s*", "·", m_as.group(2).strip()).replace("서울시지부", "서울특별시지부")
        if re.fullmatch(r"[가-힣]{2,6}", branch) and not re.search(r"(?:지부|지회|본부|센터|의원|원|국|소)$", branch):
            branch += "지부"
        return f"{full.get(m_as.group(1), m_as.group(1))} {branch}".strip()
    # Strip welfare/religious foundation prefix like "(복)양친사회복지회 성남중앙병원"
    m_bok = re.match(r"^\(복\)\s*[가-힣A-Za-z0-9]+(?:회|재단)\s+(.+(?:병원|의료원))$", raw_org)
    if m_bok:
        return _clean_text(m_bok.group(1))

    # 1. Proxy posting accounts (e.g. 인재채움뱅크 posting `[근로복지공단 대전병원] ...`)
    if any(px in raw_org for px in _PROXY_ORGS):
        m_br = re.search(r"\[([^\]]+(?:병원|의료원|의원|센터)[^\]]*)\]", raw_title)
        if m_br:
            return _clean_text(m_br.group(1))
        m_h = re.search(r"([가-힣A-Za-z0-9\s]{2,20}(?:종합병원|대학교병원|대학병원|의료원|병원|의원))", raw_title)
        return _clean_text(m_h.group(1)) if m_h else ""

    # 2. Public parent bodies (근로복지공단 + `[대전병원]` -> `근로복지공단 대전병원`)
    for parent in _PUBLIC_PARENTS:
        if raw_org == parent or raw_org == f"{parent}(주사무소)":
            m_br = re.search(r"\[([^\]]*(?:병원|의료원)[^\]]*)\]", raw_title)
            if m_br:
                branch = _clean_text(m_br.group(1))
                return branch if parent in branch else f"{parent} {branch}"
            m_h = re.search(r"([가-힣]{2,6}(?:보훈|산재)?병원)", raw_title)
            if m_h:
                branch = m_h.group(1)
                return branch if parent in branch else f"{parent} {branch}"
            return parent

    # 3. Parenthetical hospital inside foundation org: `의료법인 토마스의료재단(안양윌스기념병원)` -> `안양윌스기념병원`
    m_par = re.search(r"\(([^)]*(?:병원|의료원|의원|클리닉)[^)]*)\)", raw_org)
    if m_par and any(k in raw_org for k in ("의료재단", "의료법인", "재단법인", "학교법인", "사회복지법인")):
        return _clean_text(m_par.group(1))

    # 4. Strip ugly leading corporate tags/foundations when a real facility name follows
    cleaned = re.sub(r"^\s*(?:\((?:의|의료|재|사|학|주)\)|㈜|㈔)\s*", "", raw_org)
    cleaned = re.sub(r"^(한국건강관리협회)(?=[가-힣])", r"\1 ", cleaned)
    cleaned = re.sub(r"\((?:주사무소|분사무소|재)\)", "", cleaned).strip()
    cleaned_no_corp = re.sub(
        r"^(?:의료법인|재단법인|사회복지법인|학교법인|사단법인)\s*"
        r"(?:[가-힣]{1,8}(?:의료재단|유지재단|장학재단|사회복지재단|공익재단|성직수도회|재단|학원)\s*)?",
        "",
        cleaned,
    ).strip()
    cleaned_no_corp = re.sub(
        r"^[가-힣]{1,8}(?:의료재단|유지재단|장학재단|사회복지재단|공익재단|성직수도회|학원)\s*",
        "",
        cleaned_no_corp,
    ).strip()

    if cleaned_no_corp and any(k in cleaned_no_corp for k in ("병원", "의료원", "의원", "클리닉", "센터", "세브란스", "내과", "정형외과", "신경외과", "산부인과", "영상의학과", "한국의학연구소", "메디피움")):
        # Prefer more specific branch name in leading `[제천명지병원]` when org is a shorter suffix like `명지병원`
        m_spec = re.match(r"^\s*\[([^\]]{3,20}(?:병원|의료원))\]", raw_title)
        if m_spec:
            br = _clean_text(m_spec.group(1))
            if br.endswith(cleaned_no_corp) and len(br) > len(cleaned_no_corp):
                return br
        return _city_named(cleaned_no_corp, raw_title)

    # 5. Corporate-only org (e.g. `(의)칠석의료재단`, `(의)구암의료재단`, `(학)춘해학원`): extract hospital name from title
    m_br = re.search(r"\[([^\]]*(?:종합병원|병원|의료원|의원|클리닉|검진센터)[^\]]*)\]", raw_title)
    if m_br:
        cand = _clean_text(m_br.group(1))
        if len(cand) <= 24:
            return cand
    m_t = re.search(r"(?<![가-힣A-Za-z])([가-힣A-Za-z0-9]{2,14}(?:종합병원|병원|의료원|의원))", raw_title)
    if m_t and not re.fullmatch(r"(?:요양|노인|정신|한방|치과|안과|재활|전문)병원", m_t.group(1)):  # '요양병원 방사선사 모집'처럼 이름이 아닌 말
        cand = _clean_text(m_t.group(1))
        if cand not in ("종합병원", "대학병원", "대학교병원", "일반병원", "로컬병원"):
            return cand

    # 6. Known foundation -> hospital lookup
    comp = _norm_match_key(raw_org)
    for fk, hv in _FOUNDATION_TO_HOSPITAL.items():
        if _norm_match_key(fk) in comp:
            return hv

    return re.sub(r"^의료법인\s+(?=\S+의료재단$)", "", cleaned) or raw_org


_REGION_ORGS = {("부민병원", "서울"): "서울 부민병원"}  # 같은 재단의 다른 지역 병원과 이름이 같은 곳


def region_org(org: str, region: str) -> str:
    return _REGION_ORGS.get((org, region), org)


def _city_named(org: str, title: str) -> str:
    """'우리병원'처럼 짧게 적힌 이름은, 제목에 '포천우리병원'이 있으면 그쪽을 쓴다."""
    if len(org) <= 5 and org.endswith("병원"):
        for city in _CITY_TO_REGION:
            if re.search(rf"(?<![가-힣]){city}{re.escape(org)}", title):
                return city + org
    return org


def _get_rules() -> Dict[str, Any]:
    global _RULES_CACHE
    if _RULES_CACHE is None:
        raw = load_json(
            ROOT / "data" / "general_hospitals.json",
            {
                "public_keywords": [],
                "exclude_facility_keywords": [],
                "general_hospital_whitelist": [],
                "region_qualified_general_hospitals": [],
                "non_general_hospital_exclusions": [],
            },
        )
        raw["_wl_norm"] = [_norm_match_key(w) for w in raw.get("general_hospital_whitelist", []) if w]
        raw["_pub_norm"] = [_norm_match_key(w) for w in raw.get("public_keywords", []) if w]
        raw["_non_gen_norm"] = [_norm_match_key(w) for w in raw.get("non_general_hospital_exclusions", []) if w]
        rq = []
        for entry in raw.get("region_qualified_general_hospitals", []) or []:
            alias = _norm_match_key(entry.get("alias", ""))
            regs = entry.get("region") or []
            if isinstance(regs, str):
                regs = [regs]
            if alias and regs:
                rq.append({
                    "alias": alias,
                    "regions": set(regs),
                    "place_contains": str(entry.get("place_contains") or ""),
                })
        raw["_rq_norm"] = rq
        _RULES_CACHE = raw
    return _RULES_CACHE


def _extract_region(text: str, *, prefer_text: str = "") -> Tuple[str, str]:
    """Extract (region_code, place) preferring explicit `<시/도> <시/군/구>` pairs and avoiding org-name traps like `[수원] 서울88의원`."""
    candidates = [t for t in (prefer_text, text) if t]
    for hay in candidates:
        # Handle Medijob arrow format like `경기 > 안양시 동안구` or `서울 > 강서구`
        hay_norm = re.sub(r"\s*>\s*", " ", hay)
        # 채용 사이트는 '전남광주 서구', '전남광주통합특별시 순천시' 로 적는다. 구는 광주, 시·군은 전남이다
        hay_norm = re.sub(r"전남\s*광주(?:통합특별시|특별시)?\s+(?=[동서남북]구|광산구)", "광주 ", hay_norm)
        hay_norm = re.sub(r"전남\s*광주(?:통합특별시|특별시)?\s+(?=[가-힣]{2,4}[시군])", "전남 ", hay_norm)
        hay_norm = re.sub(r"([가-힣]{2})전체", r"\1 ", hay_norm)
        # Pass 1: explicit `<시/도> <시/군/구>`
        for pat, code in _REGION_MAP:
            m = re.search(rf"{pat}(?:특별시|광역시|특별자치시|특별자치도|도)?\s+([중동서남북]구|[가-힣]{{2,5}}[시군구])", hay_norm)
            if m:
                sigungu = m.group(1)
                city_stem = re.sub(r"[시군구]$", "", sigungu)
                true_code = _CITY_TO_REGION.get(city_stem, code)
                return true_code, f"{true_code} {sigungu}"

        # Pass 2: explicit city/county name (`수원`, `목포시`, `완도군`, `분당`, etc.)
        for city, code in _CITY_TO_REGION.items():
            m_c = re.search(rf"(?<![가-힣]){city}([시군구])?(?![가-힣])", hay_norm)
            if m_c:
                suffix = m_c.group(1) or ("" if city in _COUNTY_STEMS else "시")
                return code, f"{code} {city}{suffix}".strip()

        # Pass 3: bare province/metro name (`서울`, `인천`, `부산`...)
        for pat, code in _REGION_MAP:
            if re.search(rf"(?<![가-힣]){pat}(?:특별시|광역시|특별자치시|특별자치도|도)?(?![가-힣])", hay_norm):
                return code, code
    return "전국", "전국"


def _jobkorea_period_ends(page: str) -> Dict[str, str]:
    """잡코리아 검색 페이지 데이터의 {공고번호: 접수 마감일}. 채용 시 마감(2070년)은 2099-12-31."""
    ends: Dict[str, str] = {}
    for part in re.split(r'"id":"(?=\d+","legacyJobNo")', page.replace('\\"', '"'))[1:]:
        m = re.search(r'"applicationPeriod":\{"start":[^,}]*,"end":"(20\d\d-\d\d-\d\d)', part)
        if m:
            ends[part.split('"', 1)[0]] = "2099-12-31" if m.group(1) >= "2070" else m.group(1)
    return ends


def _jobkorea_employment(page: str) -> Dict[str, str]:
    """잡코리아 검색 페이지 데이터의 {공고번호: 고용형태}. 코드 1=정규직, 2=계약직만 쓴다(나머지는 상세 페이지에서 읽는다)."""
    out: Dict[str, str] = {}
    for part in re.split(r'"id":"(?=\d+","legacyJobNo")', page.replace('\\"', '"'))[1:]:
        m = re.search(r'"employmentTypeCodeList":\[([^\]]*)\]', part)
        kinds = [{"1": "정규직", "2": "계약직"}.get(c, "") for c in re.findall(r'"(\d+)/', m.group(1))] if m else []
        if any(kinds):
            out[part.split('"', 1)[0]] = "·".join(dict.fromkeys(k for k in kinds if k))
    return out


REGION_LOOKUPS = 12  # 한 번에 상세 주소까지 열어 보는 공고 수


def _fill_missing_regions(jobs: List[RawJob]) -> None:
    """목록에 지역이 없는 사람인 공고는 상세 페이지의 근무지에서 읽는다."""
    for j in [x for x in jobs if x.region_override in ("", "전국") and "rec_idx=" in x.url and not x.closed][:REGION_LOOKUPS]:
        try:
            text = _clean_text(fetch(j.url.replace("/jobs/relay/view?", "/jobs/view?"), timeout=8, retries=0).text)
        except Exception:
            continue
        for m in re.finditer(r"근무지(?:위치|역)?\s*[:：]?\s*(?:\(\d{5}\)\s*)?([^•※]{2,40})", text):
            region, place = _extract_region("", prefer_text=m.group(1))
            if region != "전국":
                j.region_override, j.place_override = region, place
                break


def _parse_mmdd_deadline(text: str) -> Optional[str]:
    """Parse ~YYYY.MM.DD or (~)MM.DD / MM-DD into validated YYYY-MM-DD with bidirectional year rollover."""
    m_full = re.search(r"~\s*(20\d{2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})(?!\d)", text) or re.search(
        r"\b(20\d{2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})(?!\d)", text
    )
    if m_full:
        try:
            return dt.date(int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))).isoformat()
        except ValueError:
            pass
    # Prioritize explicit ~MM.DD end date over start date in ranges like "12.20 ~ 12.28"
    # 날짜 뒤에 T·년·천·만·점·%·배 같은 단위가 붙으면 날짜가 아니다 ("1.5T", "2.5년", "3.5 이상")
    not_unit = r"(?!\d)(?!\s*(?:T\b|t\b|년|천|만|점|%|배|이상|이하|개월|명|kg|cm))"
    m = re.search(r"~\s*(\d{1,2})\s*[./-]\s*(\d{1,2})(?:\s*\([월화수목금토일]\))?" + not_unit, text)
    if not m:
        m = re.search(r"(?<![\d.])(\d{1,2})\s*[./-]\s*(\d{1,2})(?:\s*\([월화수목금토일]\))?" + not_unit, text)
    if m:
        mo, day = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12 and 1 <= day <= 31:
            today = dt.datetime.now(KST).date()
            year = today.year + (1 if today.month - mo > 6 else (-1 if mo - today.month > 6 else 0))
            try:
                return dt.date(year, mo, day).isoformat()
            except ValueError:
                return None
    return None


_EXCLUDE_SALES_TITLE = ("영업", "솔루션", "세일즈", "국내영업", "해외영업", "마케팅", "RA/QA", "인허가")
_UNIV_KEYWORDS = tuple(
    _norm_match_key(k)
    for k in (
        "대학교의료원", "대학의료원", "대학교병원", "대학병원", "대학교부속", "의과대학부속", "가톨릭학원",
        "서울성모병원", "여의도성모병원", "의정부성모병원", "부천성모병원", "은평성모병원",
        "인천성모병원", "성빈센트병원", "대전성모병원", "국제성모병원",
        "세브란스", "삼성서울병원", "강북삼성병원", "서울아산병원", "강릉아산병원",
        "분당차병원", "강남차병원", "일산차병원", "구미차병원",
        "강남성심병원", "한강성심병원", "동탄성심병원", "춘천성심병원", "한림대학교성심병원", "한림대성심병원", "일송학원",
        "부산백병원", "상계백병원", "일산백병원", "해운대백병원",
        "이대목동병원", "이대서울병원", "가천대길병원", "삼성창원병원", "보라매병원",
        "노원을지병원", "대전을지병원", "의정부을지병원", "을지대학교병원", "강원대학교병원", "강원대병원",
        "원광대산본병원", "원광대학교산본병원", "계명대동산병원", "대구동산병원",
        "동국대일산", "동국대학교일산", "동국대경주", "동국대학교경주",
        "순천향대", "순천향대학교",
        "고려대안암", "고려대구로", "고려대안산", "고려대학교안암", "고려대학교구로", "고려대학교안산",
        "중앙대광명", "중앙대학교광명", "한양대구리", "한양대학교구리",
        "건국대충주", "건국대학교충주", "영남대영천", "영남대학교영천", "고신대복음", "고신대학교복음",
    )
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
    # 1. Explicit annual: 연봉/연/세전 3,600~4,200만원 or 연봉 2,651 만원 ~ 4,052 만원
    m_yr = re.search(
        r"(?:연봉|(?<![가-힣0-9])연|세전)\s*([2-9],?\d{3}|1[0-2],?\d{3})\s*(?:만\s*원?|만)?\s*(?:~\s*([2-9],?\d{3}|1[0-2],?\d{3})\s*(?:만\s*원?|만)?)?\s*(?:만|원)?",
        text,
    )
    if m_yr and ("만" in m_yr.group(0) or "연봉" in m_yr.group(0)):
        lo = int(m_yr.group(1).replace(",", ""))
        hi = int(m_yr.group(2).replace(",", "")) if m_yr.group(2) else lo
        if 2000 <= lo <= 12000 and 2000 <= hi <= 12000:
            if hi < lo:
                hi = lo
            est = (lo + hi) // 2
            lbl = f"연봉 {lo:,}~{hi:,}만" if hi > lo + 50 else f"연봉 {lo:,}만"
            return lbl, est

    # 2. Explicit net/after-tax monthly: 세후/실수령/넷 300~330만
    m_net = re.search(
        r"(?:세후|실수령|넷|네트)\s*(?:월급|월)?\s*([2-8]\d{2})\s*(?:만\s*원?|만)?\s*(?:~\s*([2-8]\d{2}))?\s*(?:만|원)?",
        text,
    )
    if m_net:
        lo = int(m_net.group(1))
        hi = int(m_net.group(2)) if m_net.group(2) else lo
        if 180 <= lo <= 850 and 180 <= hi <= 850:
            if hi < lo:
                hi = lo
            mid = (lo + hi) // 2
            # Convert net monthly to approximate pre-tax annual (~1.12x gross factor) for apples-to-apples comparison
            est = int(round(mid * 12 * 1.12, -1))
            lbl = f"세후 월 {lo}~{hi}만 (연 ~{est:,}만)" if hi > lo else f"세후 월 {lo}만 (연 ~{est:,}만)"
            return lbl, est

    # 3. Explicit monthly: 월급 276 만원 ~ 276 만원 / 월 300~350만원 / 기본급 340
    m_mo = re.search(
        r"(?:월급|월\s*보수|(?<![0-9])월)\s*([1-9]\d{2})\s*(?:만\s*원?|만)?\s*(?:~\s*([1-9]\d{2})\s*(?:만\s*원?|만)?)?\s*만",
        text,
    )
    if m_mo:
        lo = int(m_mo.group(1))
        hi = int(m_mo.group(2)) if m_mo.group(2) else lo
        if 180 <= lo <= 900 and 180 <= hi <= 900:
            if hi < lo:
                hi = lo
            est = ((lo + hi) // 2) * 12
            lbl = f"월 {lo}~{hi}만 (연 ~{est:,}만)" if hi > lo else f"월 {lo}만 (연 ~{est:,}만)"
            return lbl, est

    m_base = re.search(r"기본급\s*([2-8]\d{2})(?!\d)(?:\s*~\s*([2-8]\d{2}))?", text)
    if m_base:
        lo = int(m_base.group(1))
        hi = int(m_base.group(2)) if m_base.group(2) else lo
        if 200 <= lo <= 850 and 200 <= hi <= 850:
            if hi < lo:
                hi = lo
            est = ((lo + hi) // 2) * 12
            lbl = f"월 {lo}~{hi}만 (연 ~{est:,}만)" if hi > lo else f"월 {lo}만 (연 ~{est:,}만)"
            return lbl, est

    # 4. Bare annual range or single value: 3,600~4,200만원 / 3,910만원
    m_sr_rng = re.search(r"(?<![\d,])([2-9],?\d{3})\s*~\s*([2-9],?\d{3}|1[0-2],?\d{3})\s*만\s*원?", text)
    if m_sr_rng:
        lo = int(m_sr_rng.group(1).replace(",", ""))
        hi = int(m_sr_rng.group(2).replace(",", ""))
        if 2000 <= lo <= hi <= 12000:
            est = (lo + hi) // 2
            return f"연봉 {lo:,}~{hi:,}만", est

    m_sr = re.search(r"(?<![\d,])([2-9],?\d{3})\s*만\s*원", text)
    if m_sr:
        val = int(m_sr.group(1).replace(",", ""))
        if 2000 <= val <= 12000:
            return f"연봉 {val:,}만", val

    # 5. Bare monthly range or single value: 300~350만원 / 330 만원
    m_srm_rng = re.search(r"(?<![\d,])([2-8]\d{2})\s*~\s*([2-8]\d{2})\s*만\s*원?", text)
    if m_srm_rng:
        lo = int(m_srm_rng.group(1))
        hi = int(m_srm_rng.group(2))
        if 200 <= lo <= hi <= 850:
            est = ((lo + hi) // 2) * 12
            return f"월 {lo}~{hi}만 (연 ~{est:,}만)", est

    m_srm = re.search(r"(?<![\d,])([2-8]\d{2})\s*만\s*원", text)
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


# 동물병원·수의대 병원은 방사선사를 직접 뽑는 공고만 받는다(수의테크니션 공고 제외)
_UNIV_DENTAL_RE = re.compile(
    r"(?:서울|연세|경희|단국|원광|조선|부산|전남|전북|경북|강원|강릉원주)대(?:학교)?\s*(?:치과대학\s*)?(?:대전|산본|죽전|세종)?\s*치과(?:대학)?(?:치과)?병원"
)
_ORIENTAL_RE = re.compile(r"한방\s*(?:병원|의료원|메디컬)|한방\S{0,8}병원")
# 법정·공익 보건협회, 보건소, 공립(시립·군립 등) 병원은 이름에 '의원'·'요양병원'이 있어도 공공으로 본다
PUBLIC_ASSOC_RE = re.compile(r"^(?:㈔|\(사\)|사단법인)?\s*((?:한국)?건강관리협회|(?:대한)?산업보건협회|(?:대한)?결핵협회|인구보건복지협회)\s*(.*)$")
_PUBLIC_ORG_RE = re.compile(
    r"보건(?:소|지소|진료소|의료원)\s*(?:\(|$)|(?:국|공|시|군|구|도)립\s*[가-힣]{0,8}(?:병원|의료원)|울주군\s*울주병원"
)
# 요양·정신·치과·안과 등도 '방사선사'라고 적힌 공고면 의원·로컬로 모은다. 치과재료·안과장비 회사는 기관 이름 꼴이 아니라 걸리지 않는다
_SPECIALTY_CLINIC_RE = re.compile(
    r"요양\s*병원|노인\s*(?:전문\s*)?병원|정신\s*병원|(?:치과|안과)\s*(?:병원|의원)"
    r"|(?:치과|안과|이비인후과|피부과|성형외과|외과|비뇨의학과|비뇨기과|소아청소년과|소아과|신경과|가정의학과|정신건강의학과)(?:\s*(?:병원|의원|클리닉))?\s*(?:\(|\[|$)"
)
_VET_RE = re.compile(r"동물병원|동물의료센터|동물의료원|동물메디컬|동물암센터|수의과대학")


def _classify_aggregator_org(
    org: str,
    title: str,
    extra: str,
    *,
    region: str = "",
    place: str = "",
) -> Optional[str]:
    """HIRA-aligned tier classifier: '2차대학', '공공·의료원', '일반종합'(종별11), '의원·로컬'(종별21/31), or None."""
    rules = _get_rules()
    org_clean = org.strip()
    combined_raw = f"{org_clean} {title}"
    compact_org = _norm_match_key(org_clean)
    stripped_org = _strip_corp_prefix(org_clean)
    compact_full = _norm_match_key(combined_raw)
    compact_extra = _norm_match_key(extra)

    # 대학 치과병원은 영상치의학과 방사선사를 뽑는다. 일반 치과병원·치과의원 제외 규칙보다 먼저 본다.
    if _UNIV_DENTAL_RE.search(org_clean):
        return None if any(s in title for s in _EXCLUDE_SALES_TITLE) else "2차대학"

    if _VET_RE.search(combined_raw):
        return "동물병원" if "방사선사" in title and not any(s in title for s in _EXCLUDE_SALES_TITLE) else None

    if "방사선사" in title and (PUBLIC_ASSOC_RE.match(org_clean) or _PUBLIC_ORG_RE.search(org_clean)):
        return None if any(s in title for s in _EXCLUDE_SALES_TITLE) else "공공·의료원"

    # 한방병원은 양방 협진으로 방사선사를 뽑는다(사람인·잡코리아 등). 대학 한방병원도 의원·로컬에 모은다.
    if _ORIENTAL_RE.search(org_clean) or ("한방병원" in title and "방사선사" in title):
        return None if any(s in title for s in _EXCLUDE_SALES_TITLE) else "의원·로컬"

    # 요양·정신·치과·안과·이비인후과·외과 등은 방사선사 공고(알바 포함)만 모은다. 종합병원 목록에는 섞이지 않게 의원·로컬로 둔다.
    # 재단 이름으로 올린 요양병원 공고는 제목에만 병원 이름이 있다. 채용대행 회사가 올린 글은 병원 공고와 겹쳐서 받지 않는다.
    care_in_title = re.search(r"요양\s*병원|노인\s*병원|정신\s*병원", title) and not re.search(r"\(주\)|㈜|주식회사|유한회사|파견|헤드헌팅|커리어", org_clean)
    if (_SPECIALTY_CLINIC_RE.search(org_clean) and "방사선사" in title) or (care_in_title and ("방사선사" in title or is_alba_title(title))):
        return None if any(s in title for s in _EXCLUDE_SALES_TITLE) else "의원·로컬"

    # 1. Exclude non-radiographer / sales / agency / nursing / dental / oriental facilities
    ex_list = rules.get("exclude_facility_keywords") or []
    if any(b in org_clean for b in ex_list) or any(s in title for s in _EXCLUDE_SALES_TITLE):
        return None
    if any(b in title for b in ("요양병원", "노인병원", "한방병원", "치과병원", "치과의원", "정신병원", "안과병원")):
        return None

    # 1.5 HARD BARRIER: Explicit clinics (`의원`/`클리닉` or bare specialty clinic without `병원`/`의료원`)
    # MUST NEVER be promoted to 상급종합/2차대학/공공·의료원/일반종합 (prevents `양평세브란스내과의원` -> 2차대학!).
    is_clinic_explicit = (
        any(bad in org_clean for bad in ("의원", "클리닉"))
        or (
            any(bad in org_clean for bad in ("내과", "정형외과", "신경외과", "산부인과", "소아청소년과", "통증의학과", "영상의학과", "가정의학과"))
            and not any(h in org_clean for h in ("병원", "의료원"))
        )
    )
    if is_clinic_explicit:
        return "의원·로컬"

    # 2. University hospitals (direct-portal known_tier_map will further upgrade 상급종합!)
    # Guard: 춘해병원(춘해보건대) is a 부산 일반종합병원, not a medical-school university hospital.
    if "춘해" not in compact_full and any(k in compact_full or k in stripped_org for k in _UNIV_KEYWORDS):
        return "2차대학"

    # 3. Public / Regional Medical Centers / Veterans / Police / Red Cross Hospitals
    if any(pub in compact_full for pub in rules.get("_pub_norm", [])):
        return "공공·의료원"

    # 4. HIRA 종별코드 11 General Hospitals (strict homonym exclusions + global whitelist + region-qualified aliases)
    is_known_non_general = any(ex in compact_full for ex in rules.get("_non_gen_norm", []))

    if not is_known_non_general:
        if "종합병원" in compact_full or "종합병원" in compact_extra:
            return "일반종합"
        if any(wl in compact_full or wl in stripped_org for wl in rules.get("_wl_norm", [])):
            return "일반종합"
        # Region/place-qualified HIRA 종별11 names (e.g. 용인 강남병원, 청주 한국병원, 강서구 우리들병원)
        if region and region != "전국":
            for rq in rules.get("_rq_norm", []):
                if region not in rq["regions"]:
                    continue
                pc = rq["place_contains"]
                if pc and pc not in (place or "") and pc not in combined_raw and pc not in extra:
                    continue
                al = rq["alias"]
                if al in compact_org or al in stripped_org or al in compact_full:
                    return "일반종합"

    # 5. Clinics & Local Specialty Hospitals (HIRA 종별 21/31) -> non-alert salary benchmark tier
    if any(k in org_clean or k in title for k in _CLINIC_ALLOW) \
            or ("방사선사" in title and re.search(r"의료재단", org_clean)):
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
    """잡알리오 (중앙 공공기관 채용정보 — 보훈병원, 산재병원, 일산병원, 국립암센터, 지방의료원, 적십자 등)."""
    deep = bool(portal.get("_deep"))
    qpages = (
        [("방사선", (1, 2)), ("영상의학", (1,)), ("의료원", (1,)), ("보훈", (1,)), ("적십자", (1,)), ("근로복지공단", (1,))]
        if deep
        else [("방사선", (1,)), ("영상의학", (1,)), ("의료원", (1,)), ("보훈", (1,)), ("적십자", (1,)), ("근로복지공단", (1,))]
    )
    responses = _fetch_query_pages(
        qpages,
        lambda kw, pg: f"https://job.alio.go.kr/recruit.do?keyword={urllib.parse.quote(kw)}&pageNo={pg}",
        timeout=15,
        retries=2,
    )
    rules = _get_rules()
    ex_list = rules.get("exclude_facility_keywords") or []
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

            # Filter out dental hospitals (e.g. 서울대학교치과병원) & non-medical agencies
            if any(b in org for b in ex_list) and not _UNIV_DENTAL_RE.search(org):
                continue

            m_br = re.match(r"^\[([^\]]+병원[^\]]*)\]", title)
            if m_br and ("보훈" in org or "근로복지" in org):
                org = f"{org} {m_br.group(1)}"

            region, place = _extract_region(org, prefer_text=region_raw)
            start, deadline = extract_date_range(row_text)
            tier = "2차대학" if "대학교병원" in org or _UNIV_DENTAL_RE.search(org) else "공공·의료원"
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
    """잡코리아 통합 수집기 (고속 모드: 종합병원/의료원 중심, 일일 딥 모드: 의원·로컬 다중 페이지 확장)."""
    deep = bool(portal.get("_deep"))
    qpages = (
        [
            ("종합병원 방사선사", (1, 2, 3)),
            ("동물병원 방사선사", (1, 2)),
            ("한방병원 방사선사", (1, 2, 3)),
            ("의료원 방사선사", (1,)),
            ("병원 방사선사", (1, 2)),
            ("방사선사 의원", (1, 2, 3)),
            ("정형외과 방사선사", (1, 2)),
            ("대구 방사선사", (1, 2)),
            ("부산 방사선사", (1,)),
            ("대전 방사선사", (1,)),
            ("방사선사", (1, 2, 3, 4, 5, 6)),
        ]
        if deep
        else [("종합병원 방사선사", (1, 2)), ("의료원 방사선사", (1,))]
    )
    responses = _fetch_query_pages(
        qpages,
        lambda kw, pg: f"https://www.jobkorea.co.kr/Search/?stext={urllib.parse.quote(kw)}&tabType=recruit&Ord=RegDtDesc&Page_No={pg}",
    )
    jobs: List[RawJob] = []
    seen_ids = set()
    for resp in responses:
        periods = _jobkorea_period_ends(resp.text)
        emps = _jobkorea_employment(resp.text)
        for card in resp.text.split('data-sentry-component="CardJob"')[1:]:
            # 태그 중간에서 잘리면 class="px-2.5" 같은 값이 글로 남아 2월 5일로 읽힌다
            card_chunk = re.sub(r"<[^<>]*$", "", card[:4000])
            m_url = re.search(r"https://www\.jobkorea\.co\.kr/Recruit/GI_Read/(\d+)(/Ext\?siteCode=\w+)?", card_chunk)
            if not m_url or m_url.group(1) in seen_ids:
                continue
            seen_ids.add(m_url.group(1))
            # 외부에서 넘어온 공고는 /Ext 를 빼면 404 가 난다
            job_url = f"https://www.jobkorea.co.kr/Recruit/GI_Read/{m_url.group(1)}{m_url.group(2) or ''}"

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
            # Extract region BEFORE classification so region-qualified HIRA general hospitals match accurately!
            loc_tokens = " ".join(tokens[org_idx + 1 : org_idx + 6]) if org_idx >= 0 else ""
            region, place = _extract_region(card_text, prefer_text=loc_tokens)
            tier = _classify_aggregator_org(org, title, card_text, region=region, place=place)
            if not tier:
                continue

            # 카드 글자에서 날짜를 짐작하지 않고, 페이지 데이터의 접수 마감일을 먼저 쓴다
            deadline = periods.get(m_url.group(1)) or _parse_mmdd_deadline(raw_card_text)
            has_ongoing = has_ongoing or deadline == "2099-12-31"
            if deadline == "2099-12-31":
                deadline = None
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
                    emp=emps.get(m_url.group(1), ""),
                )
            )
    return jobs


def scrape_incruit(portal: Dict[str, Any]) -> List[RawJob]:
    """인크루트 통합 수집기 (고속 모드: 종합병원/의료원, 일일 딥 모드: 의원·로컬 확장)."""
    deep = bool(portal.get("_deep"))
    qpages = (
        [("종합병원 방사선사", (1, 2)), ("의료원 방사선사", (1,)), ("의원 방사선사", (1, 2)), ("한방병원 방사선사", (1, 2)), ("동물병원 방사선사", (1,)), ("방사선사", (1, 2, 3, 4))]
        if deep
        else [("종합병원 방사선사", (1,)), ("의료원 방사선사", (1,))]
    )
    responses = _fetch_query_pages(
        qpages,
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

            loc_hint = row_text.replace(org, " ").replace(title, " ")
            region, place = _extract_region(row_text, prefer_text=loc_hint)
            tier = _classify_aggregator_org(org, title, row_text, region=region, place=place)
            if not tier:
                continue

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
                    emp=loc_hint,
                )
            )
    return jobs


def scrape_saramin(portal: Dict[str, Any]) -> List[RawJob]:
    """사람인 통합 수집기 (SARAMIN_ACCESS_KEY Open API 우선, 미설정 시 job_cd=468 공개 검색 수집)."""
    deep = bool(portal.get("_deep"))
    api_key = (os.environ.get("SARAMIN_ACCESS_KEY") or "").strip()
    jobs: List[RawJob] = []
    seen_ids = set()

    if api_key:
        starts = range(12) if deep else (0,)
        for st_idx in starts:
            url = (
                "https://oapi.saramin.co.kr/job-search?access-key="
                + urllib.parse.quote(api_key)
                + "&keywords=" + urllib.parse.quote("방사선사")
                + f"&job_cd=468&sort=pd&start={st_idx}&count=100"
            )
            resp = fetch(url, headers={"Accept": "application/json"}, timeout=14, retries=1)
            data = json.loads(resp.text)
            page_items = data.get("jobs", {}).get("job") or []
            if not page_items:
                break
            for it in page_items:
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
                region, place = _extract_region(f"{org} {title}", prefer_text=loc_raw)
                tier = _classify_aggregator_org(org, title, f"{loc_raw} {sal_raw}", region=region, place=place)
                if not tier:
                    continue
                exp_ts = it.get("expiration-timestamp")
                deadline = None
                if exp_ts and str(exp_ts).isdigit():
                    d = dt.datetime.fromtimestamp(int(exp_ts), tz=KST).date()
                    deadline = "2099-12-31" if d.year >= 2090 else d.isoformat()
                sal_lbl, sal_est = _extract_salary_from_text(f"{sal_raw} {title}")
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
                        emp=str((pos.get("job-type") or {}).get("name") or ""),
                    )
                )
        return jobs

    # Fallback: zero-key public HTML search (works on KR IPs; geo_restricted_kr protects GHA)
    # In deep mode, job_cd=468 with recruitPageCount=100 pulls up to 100 radiographer jobs per page!
    if deep:
        # 직종코드(468) 검색은 1천 건 가까이라 끝까지 읽는다. 오래전에 올라와 아직 접수 중인 공고가 뒤쪽에 있다
        coded = "https://www.saramin.co.kr/zf_user/search/recruit?searchType=search&searchword=%EB%B0%A9%EC%82%AC%EC%84%A0%EC%82%AC&job_cd=468&recruitSort=reg_dt&recruitPageCount=100&recruitPage="
        urls = [coded + str(n) for n in range(1, 13)] + [
            "https://www.saramin.co.kr/zf_user/search/recruit?searchType=search&searchword=%EC%A2%85%ED%95%A9%EB%B3%91%EC%9B%90+%EB%B0%A9%EC%82%AC%EC%84%A0%EC%82%AC&recruitPage=1&recruitSort=reg_dt&recruitPageCount=60",
            "https://www.saramin.co.kr/zf_user/search/recruit?searchType=search&searchword=%EC%9D%98%EC%9B%90+%EB%B0%A9%EC%82%AC%EC%84%A0%EC%82%AC&recruitPage=1&recruitSort=reg_dt&recruitPageCount=60",
            "https://www.saramin.co.kr/zf_user/search/recruit?searchType=search&searchword=%EB%8F%99%EB%AC%BC+%EB%B0%A9%EC%82%AC%EC%84%A0%EC%82%AC&recruitPage=1&recruitSort=reg_dt&recruitPageCount=60",
            "https://www.saramin.co.kr/zf_user/search/recruit?searchType=search&searchword=%EB%8C%80%EA%B5%AC+%EB%B0%A9%EC%82%AC%EC%84%A0%EC%82%AC&recruitPage=1&recruitSort=reg_dt&recruitPageCount=60",
            "https://www.saramin.co.kr/zf_user/search/recruit?searchType=search&searchword=%EB%B6%80%EC%82%B0+%EB%B0%A9%EC%82%AC%EC%84%A0%EC%82%AC&recruitPage=1&recruitSort=reg_dt&recruitPageCount=60",
        ]
    else:
        urls = [
            "https://www.saramin.co.kr/zf_user/search/recruit?searchType=search&searchword=%EC%A2%85%ED%95%A9%EB%B3%91%EC%9B%90+%EB%B0%A9%EC%82%AC%EC%84%A0%EC%82%AC&recruitPage=1&recruitSort=reg_dt&recruitPageCount=40",
        ]
    responses: List[HttpResponse] = []
    last_err: Optional[Exception] = None
    for u in urls:
        try:
            responses.append(fetch(u, timeout=14, retries=1))
        except Exception as e:
            last_err = e
    if not responses and last_err is not None:
        raise last_err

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

            region, place = _extract_region(f"{org} {title}", prefer_text=cond_txt)
            tier = _classify_aggregator_org(org, title, cond_txt, region=region, place=place)
            if not tier:
                continue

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
                    emp=cond_txt,
                )
            )
    _fill_missing_regions(jobs)
    return jobs


STALE_POST_DAYS = 183
_MEDIJOB_UPDATED = re.compile(r"최근\s*업데이트일(?:\s|<[^>]+>)*(20\d\d)\.(\d\d)\.(\d\d)")


def _older_than_half_year(ymd: str, today: dt.date) -> bool:
    try:
        return (today - dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))).days > STALE_POST_DAYS
    except ValueError:
        return False


def _drop_stale_medijob(jobs: List[RawJob], registered: Dict[str, str], today: dt.date) -> List[RawJob]:
    """등록도 수정도 반년이 넘은 '채용시 마감' 공고를 뺀다. 수정일은 상세 페이지에만 있어 오래된 글만 열어 보고, 못 읽으면 남긴다."""
    import concurrent.futures

    def abandoned(j: RawJob) -> bool:
        try:
            m = _MEDIJOB_UPDATED.search(fetch(j.url, timeout=10, retries=1).text)
        except Exception:
            return False
        return bool(m) and _older_than_half_year("".join(m.groups()), today)

    old = [j for j in jobs if (j.deadline or "2099") >= "2090" and _older_than_half_year(registered.get(j.url, ""), today)]
    if not old:
        return jobs
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        gone = {j.url for j, bad in zip(old, pool.map(abandoned, old)) if bad}
    return [j for j in jobs if j.url not in gone]


def scrape_medijob(portal: Dict[str, Any]) -> List[RawJob]:
    """메디잡 방사선사 직종관 (medijob.cc/rec/cag/rec_cag_101 — MJ001AC02 전수 수집, 목록에서 연봉·월급 직접 파싱)."""
    import concurrent.futures

    def _fetch_page(pg: int) -> HttpResponse:
        q = urllib.parse.urlencode({
            "paging": "Y",
            "page": str(pg),
            "rows": "50",
            "sidx": "recruitJumpDate",
            "sord": "DESC",
            "loginId": "pass",
            "recruitRegistYn": "Y",
            "jobDetailCodeArr": "MJ001AC02",
        })
        return fetch(
            f"https://www.medijob.cc/rec/com/rec_rem_list_01?{q}",
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": "https://www.medijob.cc/rec/cag/rec_cag_101",
            },
            timeout=14,
            retries=1,
        )

    first_resp = _fetch_page(1)
    responses: List[HttpResponse] = [first_resp]
    m_tot = re.search(r'data-tot-pages="(\d+)"', first_resp.text)
    tot_pages = min(int(m_tot.group(1)), 40) if m_tot else 10
    if tot_pages > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futs = [pool.submit(_fetch_page, pg) for pg in range(2, tot_pages + 1)]
            for fut in futs:
                try:
                    responses.append(fut.result())
                except Exception:
                    continue

    jobs: List[RawJob] = []
    seen_ids = set()
    registered: Dict[str, str] = {}
    for resp in responses:
        for li in re.findall(r'<li\s+id="(\d+)"[^>]*>(.*?)</li>', resp.text, re.S):
            seq, blk = li[0], li[1]
            if seq in seen_ids:
                continue
            seen_ids.add(seq)
            job_url = f"https://www.medijob.cc/com/cpn/com_cpn_100_view_02?recruitSeqno={seq}"
            m_reg = re.search(r'data-prevword="(20\d{6})', blk)
            registered[job_url] = m_reg.group(1) if m_reg else ""

            m_org = re.search(r'class="[^"]*text-caption-bold[^"]*"[^>]*>(.*?)</a>', blk, re.S)
            m_tit = re.search(r'class="[^"]*text-card-title[^"]*"[^>]*>(.*?)</span>', blk, re.S)
            org = _clean_text(m_org.group(1)) if m_org else ""
            title = _clean_text(m_tit.group(1)) if m_tit else ""
            if not org or not title:
                continue

            row_clean = _clean_text(blk)
            # Extract region token like `경기 > 하남시` or `대구 > 수성구`
            m_loc = re.search(
                r"(?:서울|경기|인천|부산|대구|대전|광주|울산|세종|강원|충북|충남|전북|전남|경북|경남|제주)\s*>\s*[가-힣\s]{2,14}",
                row_clean,
            )
            loc_raw = m_loc.group(0).strip() if m_loc else row_clean
            region, place = _extract_region(f"{org} {title}", prefer_text=loc_raw)
            tier = _classify_aggregator_org(org, title, row_clean, region=region, place=place)
            if not tier:
                continue

            deadline = _parse_mmdd_deadline(row_clean)
            note = "메디잡 수집"
            if not deadline and ("채용시" in row_clean or "상시" in row_clean):
                deadline = "2099-12-31"
                note = "메디잡 수집 · 채용시 마감"

            # Extract salary directly from list card (`방사선사 연봉 4,200 ~ 4,500만원`, `방사선사 월급 360 ~ 360만원`)
            sal_lbl, sal_est = _extract_salary_from_text(row_clean)
            # 고용형태 칸은 제목 뒤에만 있다(제목 속 '정규직 전환' 같은 말과 섞이지 않게)
            emp = row_clean.split(title, 1)[-1]
            if site_employment(emp) in ("파트타임", "임시직"):
                note += " · 파트타임"
            jobs.append(
                RawJob(
                    title=title,
                    url=job_url,
                    deadline=deadline,
                    note=note,
                    closed=_is_closed_text(row_clean),
                    extra_text=f"{org} {row_clean[:240]}",
                    org_override=org,
                    tier_override=tier,
                    region_override=region,
                    place_override=place,
                    salary=sal_lbl,
                    salary_est=sal_est,
                    emp=emp,
                )
            )
    return _drop_stale_medijob(jobs, registered, dt.datetime.now(KST).date())


def scrape_work24(portal: Dict[str, Any]) -> List[RawJob]:
    """고용24 / 구 워크넷 (work24.go.kr — 임금 의무 공개, 의원·로컬 및 종합병원 급여 표본 핵심 소스)."""
    jobs: List[RawJob] = []
    seen_ids = set()
    last_err: Optional[Exception] = None
    ok_pages = 0

    for pg in (1, 2, 3):
        form = {
            "srcKeyword": "방사선사",
            "keyword": "방사선사",
            "keywordWantedTitle": "Y",
            "keywordBusiNm": "Y",
            "keywordJobCont": "Y",
            "keywordStaAreaNm": "Y",
            "currentPageNo": str(pg),
            "pageIndex": str(pg),
            "resultCnt": "50",
            "sortField": "DATE",
            "sortOrderBy": "DESC",
            "codeDepth1Info": "11000",
            "keywordFlag": "Y",
        }
        try:
            resp = fetch(
                "https://www.work24.go.kr/wk/a/b/1200/retriveDtlEmpSrchList.do",
                method="POST",
                form_data=form,
                headers={
                    "Referer": "https://www.work24.go.kr/wk/a/b/1200/retriveDtlEmpSrchList.do",
                },
                timeout=15,
                retries=1,
            )
            ok_pages += 1
        except Exception as e:
            last_err = e
            continue

        trs = re.findall(r'<tr\s+id="list\d+"[^>]*>.*?</tr>', resp.text, re.S)
        if not trs:
            break
        for tr in trs:
            m_auth = re.search(r"wantedAuthNo=([A-Z0-9]+)", tr)
            if not m_auth or m_auth.group(1) in seen_ids:
                continue
            seen_ids.add(m_auth.group(1))
            auth_no = m_auth.group(1)
            m_href = re.search(r'href="([^"]*empDetailAuthView\.do[^"]*)"', tr)
            if m_href:
                rel = m_href.group(1).replace("&amp;", "&").strip()
                job_url = rel if rel.startswith("http") else f"https://www.work24.go.kr{rel}"
            else:
                icd = "VALIDATION" if auth_no[:1].isalpha() else "CSI"
                grp = "tb_workinfoworknet" if auth_no[:1].isalpha() else "tb_workinfogubun"
                job_url = f"https://www.work24.go.kr/wk/a/b/1500/empDetailAuthView.do?wantedAuthNo={auth_no}&infoTypeCd={icd}&infoTypeGroup={grp}"

            m_org = re.search(r'class="cp_name[^"]*"[^>]*>(.*?)</a>', tr, re.S)
            m_tit = re.search(r'data-emp-detail[^>]*>(.*?)</a>', tr, re.S)
            org = _clean_text(m_org.group(1)) if m_org else ""
            title = _clean_text(m_tit.group(1)) if m_tit else ""
            if not org or not title:
                continue

            tds = [_clean_text(td) for td in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S)]
            info_td = tds[1] if len(tds) > 1 else _clean_text(tr)

            region, place = _extract_region(f"{org} {title}", prefer_text=info_td)
            tier = _classify_aggregator_org(org, title, info_td, region=region, place=place)
            if not tier:
                continue

            m_dt = re.search(r"var\s+date\s*=\s*'(20\d{2}-\d{2}-\d{2})'", tr)
            deadline = m_dt.group(1) if m_dt else _parse_mmdd_deadline(tr)
            if deadline and deadline >= "2090-01-01":
                deadline = "2099-12-31"
            note = "고용24 수집"
            if (not deadline and ("채용시" in tr or "상시" in tr)) or deadline == "2099-12-31":
                deadline = "2099-12-31"
                note = "고용24 수집 · 채용시 마감"
            sal_lbl, sal_est = _extract_salary_from_text(f"{info_td} {title}")
            jobs.append(
                RawJob(
                    title=title,
                    url=job_url,
                    deadline=deadline,
                    note=note,
                    closed=_is_closed_text(tds[2] if len(tds) > 2 else ""),
                    extra_text=f"{org} {info_td}",
                    org_override=org,
                    tier_override=tier,
                    region_override=region,
                    place_override=place,
                    salary=sal_lbl,
                    salary_est=sal_est,
                )
            )
    if ok_pages == 0 and last_err is not None:
        raise last_err
    return jobs


_STALE_POST = re.compile(r"(?:(?:[7-9]|1\d)\s*달|\d+\s*년)\s*전\s*등록")


def scrape_nursejob(portal: Dict[str, Any]) -> List[RawJob]:
    """널스잡 방사선사 직종관 (nursejob.co.kr w_jik[]=5012 — 병·의원 급여 표본 다수)."""
    jobs: List[RawJob] = []
    seen_ids = set()
    last_err: Optional[Exception] = None
    ok_pages = 0

    for pg in range(1, 13):  # 빈 쪽이나 오래된 글만 있는 쪽이 나오면 멈춘다
        url = f"https://www.nursejob.co.kr/recruit/list.php?m=jikjong&smode=search&num=5&w_jik%5B%5D=5012&page={pg}"
        try:
            resp = fetch(url, timeout=14, retries=1)
            ok_pages += 1
        except Exception as e:
            last_err = e
            continue

        trs = [tr for tr in re.findall(r"<tr\b[^>]*>.*?</tr>", resp.text, re.S | re.I) if "recruit_view.php?r_idx=" in tr]
        trs = [tr for tr in trs if not _STALE_POST.search(_clean_text(tr))]  # 반년 넘게 갱신이 없는 상시 공고는 뺀다
        if not trs:
            break
        for tr in trs:
            m_id = re.search(r"recruit_view\.php\?r_idx=(\d+)", tr)
            if not m_id or m_id.group(1) in seen_ids:
                continue
            seen_ids.add(m_id.group(1))
            job_url = f"https://www.nursejob.co.kr/recruit/recruit_view.php?r_idx={m_id.group(1)}"

            m_org = re.search(r'<p\s+class="name"[^>]*>.*?<a[^>]*>(.*?)</a>', tr, re.S | re.I)
            org = _clean_text(m_org.group(1)) if m_org else ""
            tds = [_clean_text(td) for td in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S | re.I)]
            main_td = tds[2] if len(tds) > 2 else ""
            date_td = tds[4] if len(tds) > 4 else ""
            if not org or not main_td:
                continue

            # Extract clean title from td[2] (NurseJob wraps title in <a ...> inside <p class="title"> or first <a>)
            m_td2 = re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S | re.I)
            title = ""
            if len(m_td2) > 2:
                td2_html = m_td2[2]
                m_ta = re.search(r'<p\s+class="[^"]*tit[^"]*"[^>]*>(.*?)</p>', td2_html, re.S | re.I)
                if m_ta:
                    title = _clean_text(m_ta.group(1))
                if not title:
                    m_a = re.search(r"<a\b[^>]*>(.*?)</a>", td2_html, re.S | re.I)
                    if m_a:
                        title = _clean_text(m_a.group(1))
            if not title:
                title = main_td
            # Strip trailing location/subway/occupation metadata if still present
            title = re.split(r"\s+(?:서울|경기|인천|부산|대구|대전|광주|울산|세종|강원|충북|충남|전북|전남|전남광주|경북|경남|제주)\s+[가-힣]+[시군구]|\s+방사선사\s*>", title)[0].strip()
            if not title:
                continue
            # Filter out nursing/PT-only titles that tagged multiple occupations on NurseJob
            if any(k in title for k in ("간호사", "간호조무사", "물리치료사", "임상병리사", "치과위생사")) and not any(
                k in title for k in ("방사선", "영상", "초음파", "검진", "촬영", "C-arm", "MRI", "CT")
            ):
                continue

            # Extract region from metadata tail (after title) so subway/org noise doesn't confuse region
            meta_tail = main_td.replace(title, " ", 1)
            meta_tail_clean = re.sub(r"\|\s*수도권\s*\d+호선[^방]*", " ", meta_tail)
            region, place = _extract_region(f"{org} {title}", prefer_text=meta_tail_clean)
            tier = _classify_aggregator_org(org, title, main_td, region=region, place=place)
            if not tier:
                continue

            deadline = _parse_mmdd_deadline(date_td)
            note = "널스잡 수집"
            if not deadline and ("채용시" in date_td or "상시" in date_td):
                deadline = "2099-12-31"
                note = "널스잡 수집 · 채용시 마감"
            sal_lbl, sal_est = _extract_salary_from_text(main_td)
            jobs.append(
                RawJob(
                    title=title,
                    url=job_url,
                    deadline=deadline,
                    note=note,
                    closed=_is_closed_text(date_td),
                    extra_text=f"{org} {main_td}",
                    org_override=org,
                    tier_override=tier,
                    region_override=region,
                    place_override=place,
                    salary=sal_lbl,
                    salary_est=sal_est,
                )
            )
    if ok_pages == 0 and last_err is not None:
        raise last_err
    return jobs


_DETAIL_PATH_MARKERS = ("gi_read", "rec_idx=", "jobpost.asp", "recruitseqno=", "recruit_view", "empdetailauthview")
# 메디잡·인크루트는 모든 페이지의 메뉴·안내에 '마감된 채용공고', '마감된 채용정보'가 있다. 문장으로 끝날 때만 마감으로 본다
_CLOSED_DETAIL_RE = re.compile(
    r"접수가\s*마감되었|접수기간\s*[∙·]\s*방법\s*(?:마감일은[^.]{0,60}있습니다\.?\s*)?마감되었|마감된\s*(?:채용\s*)?(?:공고|정보)\s*(?:입니다|이에요|예요)|채용이\s*(?:마감|종료)|지원이\s*마감되었|공고가\s*(?:마감|종료|삭제)|"
    r"삭제된\s*(?:채용)?(?:공고|정보)|존재하지\s*않는\s*(?:채용)?(?:공고|정보|게시물)|진행\s*중인\s*채용정보가\s*아닙니다|"
    r"종료된\s*(?:채용\s*)?(?:공고|정보)\s*(?:입니다|이에요|예요)|마감\s*처리된\s*공고"
)
# '즐겨찾기를 삭제했습니다' 같은 버튼 안내는 고용24·메디잡의 모든 페이지에 있어 공고 이야기일 때만 센다
_JS_CLOSED_RE = re.compile(r"alert\s*\(\s*['\"](?=[^'\"]*(?:공고|채용|지원|접수|정보|페이지|게시))(?![^'\"]*즐겨찾기)[^'\"]{0,60}(?:마감|삭제|종료|존재하지|유효하지)[^'\"]*['\"]")


def enrich_job_deadline(url: str) -> Tuple[Optional[str], Optional[str], bool, str, int]:
    """Fetch a single job detail page and return (deadline_ymd, note_hint, is_closed, salary_label, salary_est)."""
    if not url or not url.startswith("http"):
        return None, None, False, "", 0
    try:
        resp = fetch(url, timeout=10, retries=0)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return None, None, True, "", 0
        return None, None, False, "", 0
    except Exception:
        return None, None, False, "", 0

    raw = resp.text
    clean = _clean_text(raw)

    # Detect redirect from a job detail URL back to homepage / list / error page (deleted posting)
    req_low = url.lower()
    final_low = (resp.url or "").lower()
    if any(m in req_low for m in _DETAIL_PATH_MARKERS) and not any(m in final_low for m in _DETAIL_PATH_MARKERS):
        if len(clean) < 1500 or "error" in final_low or final_low.rstrip("/").count("/") <= 3:
            return None, None, True, "", 0

    sal_lbl, sal_est = _extract_salary_from_jsonld(raw)
    if not sal_lbl:
        # 인크루트 회사 소개의 '평균 6,785만원'은 이 공고의 급여가 아니다
        sal_lbl, sal_est = _extract_salary_from_text(re.sub(r"평균\s*(?:연봉|급여)?\s*[\d,]+\s*만\s*원?", " ", clean))

    if _CLOSED_DETAIL_RE.search(clean) or _JS_CLOSED_RE.search(raw):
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
        r"(?:접수기간|모집기간|지원기간|공고기간)\s*[:：]?.{0,40}?(20\d{2}[.\-/]\s*\d{1,2}[.\-/]\s*\d{1,2}).{0,25}?~\s*(20\d{2}[.\-/]\s*\d{1,2}[.\-/]\s*\d{1,2})",
        clean,
    )
    if m_range:
        dl = parse_date_str(m_range.group(2))
        if dl:
            return dl, None, False, sal_lbl, sal_est

    if re.search(r"(?:마감일|접수기간|모집기간).{0,30}(?:채용\s*시\s*마감|채용\s*시\s*까지|상시\s*채용)", clean):
        return "2099-12-31", "채용시 마감", False, sal_lbl, sal_est

    return None, None, False, sal_lbl, sal_est
