"""Daily live scraper for non-hospital / alternative radiographer career postings.

Sources (all verified HTTP 200, zero login/CAPTCHA):
  1. 나라일터 (gojobs.go.kr)       - 공무원·관세청·식약처·질병청·국립병원·교정청·병무청
  2. 잡알리오 (job.alio.go.kr)     - 비병원 공공기관 (의료기기안전정보원·심평원·원자력·연구원)
  3. 잡코리아 (jobkorea.co.kr)     - 의료기기 어플리케이터(CAS)·FSE·의료AI·비파괴·검사원
  4. 사람인   (saramin.co.kr)      - 의료기기 어플리케이터·의료AI·비파괴·검사원
"""
from __future__ import annotations

import concurrent.futures
import html
import json
import re
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .adapters.aggregators import _extract_region, _extract_salary_from_text, enrich_job_deadline
from .adapters.common import _clean_text, _epoch_ms_to_kst_date, _is_closed_text
from .classifier import days_left, extract_date_range, kst_today, make_job_id, parse_date_str
from .http_client import fetch

# Exclude result/announcement notices on 나라일터
_GOJOBS_EXCLUDE_RE = re.compile(
    r"최종합격|합격자\s*발표|서류전형\s*합격|필기시험\s*(?:일시|장소|합격|공고)|"
    r"면접시험\s*(?:일시|장소|일정|안내|계획)|임용후보자|시험장소|가산점\s*등록|이의제기|"
    r"성적\s*열람|변경\s*공고.*합격|취소\s*공고"
)

# Exclude regular hospitals/clinics when scraping private/public alt-career boards
_HOSPITAL_ORG_RE = re.compile(
    r"병원|의료원|의원|클리닉|의료재단|의료법인|요양원|보건소|치과|한의원|산부인과|정형외과|내과|안과|피부과"
)

# Corporate in-house clinic / occupational health radiographer matcher (overrides 의원 exclusion)
_CORP_INHOUSE_RE = re.compile(
    r"부속의원|사내\s*의원|사내\s*부속|건강관리실|사내\s*건강|산업보건|사업장.*(?:의원|검진|건강)|"
    r"삼성전자|삼성디스플레이|삼성SDI|삼성바이오|현대자동차|기아\(주\)|현대모비스|현대중공업|HD현대|"
    r"SK하이닉스|SK이노베이션|LG전자|LG디스플레이|LG에너지솔루션|LG화학|포스코|POSCO|대한항공|한화에어로",
    re.I,
)
_CORP_RAD_ROLE_RE = re.compile(r"방사선사|방사선|영상의학|X-?ray|초음파|검진", re.I)

# Private alt-career positive relevance filter
_PRIVATE_ALT_RE = re.compile(
    r"어플리케이터|application|app\.?\s*specialist|\bcas\b|\bfse\b|field\s*service|"
    r"의료기기|의료\s*ai|의료영상|영상\s*ai|방사선\s*치료\s*솔루션|방사선\s*안전|방사선\s*검사|"
    r"비파괴|임상\s*지원|임상\s*전문가|임상\s*응용|(?:의료|임상|방사선|인허가).{0,20}(?:\bra\b|\bqa\b)|인허가|초음파.*(?:임상|application|어플|교육)|"
    r"ct.*(?:어플|application|엔지니어|fse)|mr[i]?.*(?:어플|application|엔지니어|fse)|x-?ray",
    re.I,
)

# Exclude irrelevant industrial/construction/retail/firmware/pure-sales noise
_PRIVATE_NOISE_RE = re.compile(
    r"카스|전자저울|토목|건축안전|건설안전|산업안전기사|소방안전|전기안전|보일러|지게차|용접사|도장|배관|청소|미화|조리|경비원|\bfw\s*qa\b|펌웨어\s*qa|전력전자|국내\s*영업|해외\s*영업|기술\s*영업",
    re.I,
)


def _is_corp_inhouse_rad(org: str, title: str) -> bool:
    joined = f"{org} {title}"
    if not (_CORP_INHOUSE_RE.search(joined) and _CORP_RAD_ROLE_RE.search(joined)):
        return False
    # Exclude normal standalone hospitals/clinics that merely mention 산업보건/검진
    if re.search(r"병원|의료원|요양원|치과|한의원|정형외과|내과|안과|피부과|산부인과", org):
        return False
    if "의원" in org and not re.search(r"부속의원|사내", org):
        return False
    return True


def _classify_alt_cat(org: str, title: str, source: str) -> str:
    txt = f"{org} {title}"
    if _is_corp_inhouse_rad(org, title):
        return "기업 사내·부속의원"
    if source == "나라일터" or any(k in txt for k in ("관세청", "식약처", "식품의약품", "질병관리청", "보건복지부", "국립", "교정청", "병무청", "공무원", "전문경력관", "임기제")):
        return "공무원·국가기관"
    if source == "잡알리오" or any(k in txt for k in ("건강보험", "심사평가원", "원자력", "안전정보원", "기초과학연구원", "보건환경연구원", "한전", "공단", "공사")):
        return "공기업·공공기관"
    if any(k in txt.lower() for k in ("의료ai", "의료 ai", "인공지능", "영상ai", "영상 ai", "루닛", "뷰노", "제이엘케이", "코어라인", "팬토믹스", "딥노이드", "휴런", "메디컬아이피", "임상시험", "cro", "cra")):
        return "의료AI·CRO"
    if any(k in txt for k in ("비파괴", "검사원", "안전관리", "RI", "SRI", "계측")):
        return "검사·비파괴·안전"
    return "의료기기·CAS/FSE"


def _ri_hint(text: str) -> str:
    """RI·감독자 면허가 걸린 공고. 'MRI' 속의 RI 는 빼고 'SRI' 는 넣는다."""
    return "RI 필요/우대" if re.search(r"(?<![A-Za-z])S?RI(?![A-Za-z])|방사성\s*동위원소|안전\s*관리자|취급\s*감독|원자력", text or "", re.I) else ""


def _scrape_gojobs() -> List[Dict[str, Any]]:
    """Scrape 나라일터 (gojobs.go.kr) for radiographer/medical-tech/X-ray/med-device civil & public postings."""
    out: List[Dict[str, Any]] = []
    seen_sn = set()
    keywords = ("방사선", "의료기술", "X-ray", "의료기기")
    today_iso = kst_today().isoformat()

    def page(kw: str):
        try:
            return fetch(
                "https://www.gojobs.go.kr/apmList.do"
                f"?menuNo=401&mngrMenuYn=N&selMenuNo=400&pageIndex=1&searchKeyword={urllib.parse.quote(kw)}",
                timeout=20, retries=1,
            )
        except Exception:
            return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:  # 느린 곳이라 차례로 받으면 100초가 넘기도 한다
        pages = list(ex.map(page, keywords))
    for kw, resp in zip(keywords, pages):
        if resp is None:
            continue

        # Parse table rows
        for m_tr in re.finditer(r"<tr[^>]*>(.*?)</tr>", resp.text, re.S | re.I):
            row = m_tr.group(1)
            m_fn = re.search(r"fn_apmView\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]", row)
            if not m_fn:
                continue
            wdcode, empmnsn = m_fn.group(1), m_fn.group(2)
            if empmnsn in seen_sn:
                continue

            tds = [
                _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(td)))
                for td in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)
            ]
            if len(tds) < 4:
                continue

            # Extract title from anchor inside row
            m_a = re.search(r"<a[^>]*fn_apmView[^>]*>(.*?)</a>", row, re.S | re.I)
            title = _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(m_a.group(1)))) if m_a else tds[1]
            if not title or _GOJOBS_EXCLUDE_RE.search(title) or _is_closed_text(title):
                continue

            # Find org & date range from cells
            org = ""
            deadline = ""
            row_text = " ".join(tds)
            for td in tds:
                if "~" in td and re.search(r"20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}", td):
                    _, dl = extract_date_range(td)
                    if dl:
                        deadline = dl
            if not deadline:
                dates = re.findall(r"20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}", row_text)
                if dates:
                    deadline = parse_date_str(dates[-1]) or ""

            # Skip expired postings
            if deadline and deadline < today_iso:
                continue

            # Org is typically in td[2] or td[1] (whichever is not the title/number/date)
            for td in tds:
                if not td or td == title or td.isdigit() or re.search(r"20\d{2}[.\-/]", td) or td in ("마감", "진행중", "접수중", "채용중"):
                    continue
                if any(k in td for k in ("부", "청", "처", "원", "위원회", "공단", "병원", "시", "도", "센터", "공사")):
                    org = td
                    break
            if not org:
                org = tds[2] if len(tds) > 2 and tds[2] != title else "국가기관·공공"

            # Relevance guard for broad keyword `의료기기` or `의료기술`
            joined = f"{org} {title}"
            if kw == "의료기기" and not any(k in joined for k in ("의료기기", "방사선", "영상", "심사", "식약", "안전정보원", "연구")):
                continue
            if kw == "의료기술" and any(k in title for k in ("치과위생사", "물리치료사", "임상병리사", "작업치료사", "치기공사")) and "방사선" not in title:
                continue
            if any(k in title for k in ("운전", "청소", "조리", "간호조무사", "영양사", "약사")) and "방사선" not in title and "의료기기" not in title:
                continue

            seen_sn.add(empmnsn)
            detail_url = (
                f"https://www.gojobs.go.kr/apmView.do"
                f"?empmnsn={empmnsn}&wdcode={wdcode}&menuNo=401&mngrMenuYn=N&selMenuNo=400"
            )
            sal_lbl, sal_est = _extract_salary_from_text(f"{title} {row_text}")
            out.append({
                "id": make_job_id("alt_gojobs", detail_url, title),
                "org": org,
                "title": title,
                "url": detail_url,
                "deadline": deadline,
                "days_left": days_left(deadline) if deadline else None,
                "region": _extract_region(f"{org} {title}"),
                "category": _classify_alt_cat(org, title, "나라일터"),
                "source": "나라일터",
                "salary": sal_lbl,
                "salary_est": sal_est,
                "ri_hint": _ri_hint(title),
            })
    return out


def _scrape_alio_alt() -> List[Dict[str, Any]]:
    """Scrape 잡알리오 (job.alio.go.kr) for non-hospital public-sector alt-career postings."""
    out: List[Dict[str, Any]] = []
    seen_idx = set()
    keywords = ("의료기기", "방사선안전", "원자력", "비파괴", "방사선")
    today_iso = kst_today().isoformat()

    for kw in keywords:
        url = f"https://job.alio.go.kr/recruit.do?keyword={urllib.parse.quote(kw)}&pageNo=1"
        try:
            resp = fetch(url, timeout=14)
        except Exception:
            continue

        for m_tr in re.finditer(r"<tr[^>]*>(.*?)</tr>", resp.text, re.S | re.I):
            row = m_tr.group(1)
            m_idx = re.search(r"recruitview\.do\?idx=(\d+)", row)
            if not m_idx:
                continue
            idx = m_idx.group(1)
            if idx in seen_idx:
                continue

            tds = [
                _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(td)))
                for td in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)
            ]
            if len(tds) < 5:
                continue

            m_a = re.search(r"<a[^>]*recruitview\.do\?idx=\d+[^>]*>(.*?)</a>", row, re.S | re.I)
            title = _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(m_a.group(1)))) if m_a else tds[2]
            org = tds[3] if len(tds) > 3 else ""
            if not title or not org:
                continue
            # Exclude hospitals & hospital-branch postings (already tracked in main hospital tab)
            if _HOSPITAL_ORG_RE.search(org) or re.search(r"\[[^\]]*(?:병원|의료원)[^\]]*\]", title):
                continue
            # Exclude irrelevant blue-collar/facility maintenance roles
            if re.search(r"단기노무원|용접공|시설관리원|운전원|미화|경비|청소|조리|시설장비팀\(전기\)", title):
                continue

            # Extract deadline
            deadline = ""
            for td in tds:
                if "~" in td and re.search(r"\d{2,4}[.\-/]\d{1,2}[.\-/]\d{1,2}", td):
                    _, dl = extract_date_range(td)
                    if dl:
                        deadline = dl
                        break
            if not deadline:
                # 마감 칸은 "27.01.15 D-14", 등록일 칸은 "2026.12.30" 이다. 등록일을 마감으로 읽지 않는다
                m_end = next((m for m in (re.match(r"(\d{2})\.(\d{1,2})\.(\d{1,2})(?!\d)", td) for td in tds) if m), None)
                if m_end:
                    deadline = f"20{m_end.group(1)}-{int(m_end.group(2)):02d}-{int(m_end.group(3)):02d}"
            if tds[-1] == "마감" or deadline and deadline < today_iso:
                continue
            if _is_closed_text(title):
                continue

            # Relevance check for broad `원자력` keyword
            if kw == "원자력" and not any(k in f"{org} {title}" for k in ("방사선", "원자력", "안전", "보건", "기술", "연구", "인턴", "기간제", "신입")):
                continue

            seen_idx.add(idx)
            detail_url = f"https://job.alio.go.kr/recruitview.do?idx={idx}"
            sal_lbl, sal_est = _extract_salary_from_text(f"{title} {' '.join(tds)}")
            out.append({
                "id": make_job_id("alt_alio", detail_url, title),
                "org": org,
                "title": title,
                "url": detail_url,
                "deadline": deadline,
                "days_left": days_left(deadline) if deadline else None,
                "region": _extract_region(f"{org} {title}"),
                "category": _classify_alt_cat(org, title, "잡알리오"),
                "source": "잡알리오",
                "salary": sal_lbl,
                "salary_est": sal_est,
                "ri_hint": _ri_hint(f"{org} {title}"),
            })
    return out


def _scrape_jobkorea_alt() -> List[Dict[str, Any]]:
    """Scrape JobKorea for non-hospital MedTech CAS/FSE, Medical AI, and NDT postings."""
    out: List[Dict[str, Any]] = []
    seen_gi = set()
    keywords = (
        "방사선사 어플리케이터",
        "의료기기 어플리케이터",
        "의료기기 FSE",
        "의료AI 방사선사",
        "방사선 검사원",
        "의료기기 CAS",
        "부속의원 방사선사",
        "건강관리실 방사선사",
        "사내 방사선사",
    )
    today_iso = kst_today().isoformat()

    for kw in keywords:
        url = (
            "https://www.jobkorea.co.kr/Search/"
            f"?stext={urllib.parse.quote(kw)}&tabType=recruit&Ord=RegDtDesc&Page_No=1"
        )
        try:
            resp = fetch(url, timeout=14)
        except Exception:
            continue

        # Parse modern JobKorea CardJob blocks
        for m in re.finditer(
            r'href="(https?://www\.jobkorea\.co\.kr/Recruit/GI_Read/(\d+)[^"]*)"[^>]*>(.*?)</a>',
            resp.text,
            re.S | re.I,
        ):
            href, gi_id, a_inner = m.group(1), m.group(2), m.group(3)
            if gi_id in seen_gi:
                continue
            title = _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(a_inner)))
            if len(title) < 4 or title in ("스크랩", "즉시지원", "홈페이지 지원"):
                continue

            # Grab surrounding card context
            ctx_start = max(0, m.start() - 500)
            ctx_end = min(len(resp.text), m.end() + 1400)
            ctx = resp.text[ctx_start:ctx_end]

            m_corp = re.search(
                r'(?:Co_Read|company)[^"]*"[^>]*>(.*?)</a>',
                ctx,
                re.S | re.I,
            )
            org = _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(m_corp.group(1)))) if m_corp else ""
            if not org:  # 새 화면은 같은 공고 링크가 로고 → 제목 → 회사명 순서로 나온다
                same = re.findall(rf'GI_Read/{gi_id}[^"]*"[^>]*>(.*?)</a>', resp.text[m.end():m.end() + 6000], re.S | re.I)
                names = [_clean_text(re.sub(r"<[^>]+>", " ", html.unescape(x))) for x in same]
                org = next((x for x in names if x and x != title), "")
            is_inhouse = bool(org) and _is_corp_inhouse_rad(org, title)
            if not org or (not is_inhouse and _HOSPITAL_ORG_RE.search(org)):
                continue

            joined = f"{org} {title}"
            if _PRIVATE_NOISE_RE.search(joined) or (not is_inhouse and not _PRIVATE_ALT_RE.search(joined)):
                continue
            if _is_closed_text(title):
                continue

            # Deadline from context
            deadline = ""
            ctx_clean = _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(ctx)))
            m_dl = re.search(r"~\s*(\d{2}/\d{2}|\d{4}\.\d{2}\.\d{2})", ctx_clean)
            if m_dl:
                from .adapters.aggregators import _parse_mmdd_deadline
                deadline = parse_date_str(m_dl.group(1)) or _parse_mmdd_deadline("~" + m_dl.group(1)) or ""
            if deadline and deadline < today_iso:
                continue

            seen_gi.add(gi_id)
            clean_url = f"https://www.jobkorea.co.kr/Recruit/GI_Read/{gi_id}"
            sal_lbl, sal_est = _extract_salary_from_text(f"{title} {ctx_clean[:500]}")
            out.append({
                "id": make_job_id("alt_jk", clean_url, title),
                "org": org,
                "title": title,
                "url": clean_url,
                "deadline": deadline,
                "days_left": days_left(deadline) if deadline else None,
                "region": _extract_region(ctx_clean[:400]),
                "category": _classify_alt_cat(org, title, "잡코리아"),
                "source": "잡코리아",
                "salary": sal_lbl,
                "salary_est": sal_est,
                "ri_hint": _ri_hint(title),
            })
    return out


def _scrape_saramin_alt() -> List[Dict[str, Any]]:
    """Scrape Saramin for non-hospital MedTech CAS, Medical AI, and NDT postings."""
    out: List[Dict[str, Any]] = []
    seen_rec = set()
    keywords = (
        "방사선사 어플리케이터",
        "의료기기 어플리케이터",
        "의료AI 방사선사",
        "방사선 검사원",
        "부속의원 방사선사",
        "건강관리실 방사선사",
        "사내 방사선사",
    )
    today_iso = kst_today().isoformat()

    for kw in keywords:
        url = (
            "https://www.saramin.co.kr/zf_user/search/recruit"
            f"?searchType=search&searchword={urllib.parse.quote(kw)}&recruitPage=1&recruitSort=reg_dt&recruitPageCount=30"
        )
        try:
            resp = fetch(url, timeout=14)
        except Exception:
            continue

        for block in re.split(r'<div[^>]+class="[^"]*item_recruit[^"]*"', resp.text)[1:]:
            m_rec = re.search(r'rec_idx=(\d+)', block)
            if not m_rec:
                continue
            rec_idx = m_rec.group(1)
            if rec_idx in seen_rec:
                continue

            m_title = re.search(r'class="job_tit"[^>]*>.*?<a[^>]*title="([^"]+)"', block, re.S | re.I)
            if not m_title:
                m_title = re.search(r'class="job_tit"[^>]*>.*?<a[^>]*>(.*?)</a>', block, re.S | re.I)
            m_corp = re.search(r'class="corp_name"[^>]*>.*?<a[^>]*>(.*?)</a>', block, re.S | re.I)
            if not m_title or not m_corp:
                continue

            title = _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(m_title.group(1))))
            org = _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(m_corp.group(1))))
            is_inhouse = bool(org and title) and _is_corp_inhouse_rad(org, title)
            if not org or not title or (not is_inhouse and _HOSPITAL_ORG_RE.search(org)):
                continue

            joined = f"{org} {title}"
            if _PRIVATE_NOISE_RE.search(joined) or (not is_inhouse and not _PRIVATE_ALT_RE.search(joined)):
                continue
            if _is_closed_text(title):
                continue

            deadline = ""
            m_dl = re.search(r'class="date"[^>]*>(.*?)</span>', block, re.S | re.I)
            if m_dl:
                from .adapters.aggregators import _parse_mmdd_deadline
                dl_txt = _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(m_dl.group(1))))
                deadline = today_iso if re.search(r"오늘\s*마감", dl_txt) else parse_date_str(dl_txt) or _parse_mmdd_deadline(dl_txt) or ""
            if deadline and deadline < today_iso:
                continue

            m_loc = re.search(r'class="job_condition"[^>]*>(.*?)</div>', block, re.S | re.I)
            loc_txt = _clean_text(re.sub(r"<[^>]+>", " ", html.unescape(m_loc.group(1)))) if m_loc else ""

            seen_rec.add(rec_idx)
            clean_url = f"https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={rec_idx}"
            sal_lbl, sal_est = _extract_salary_from_text(f"{title} {loc_txt}")
            out.append({
                "id": make_job_id("alt_sr", clean_url, title),
                "org": org,
                "title": title,
                "url": clean_url,
                "deadline": deadline,
                "days_left": days_left(deadline) if deadline else None,
                "region": _extract_region(loc_txt or joined),
                "category": _classify_alt_cat(org, title, "사람인"),
                "source": "사람인",
                "salary": sal_lbl,
                "salary_est": sal_est,
                "ri_hint": _ri_hint(title),
            })
    return out


# 대기업 채용 사이트를 직접 본다. 제목에 '방사선'이 없어도(예: 대한항공 '항공우주인턴') 본문에
# RI 면허·방사성동위원소·방사선·비파괴가 있으면 잡는다. 본문이 그림이면 글자를 판독한다.
CORP_RECRUITER_SITES = (("대한항공", "koreanair.recruiter.co.kr"),)
_CORP_SKIP_TITLE = re.compile(r"조종사|승무원|의사|간호|운항|합격자|발표")
# 비파괴만 있는 정비 공고(엔진기술훈련생 등)는 방사선사와 무관해서 뺀다
_RI_BODY_RE = re.compile(r"방\s*사\s*성\s*동\s*위\s*원\s*소|방\s*사\s*선|R\s*I\s*면\s*허", re.I)
_WORKPLACE_RE = re.compile(r"근\s*무\s*지\S{0,3}\s*[:：]?\s*(서울|부산|인천|대구|대전|광주|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)")
_BODY_CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "alt_body_cache.json"


def _scrape_corp_sites() -> List[Dict[str, Any]]:
    from .adapters.platforms import recruiter_page
    from .eligibility import image_urls, ocr_images, page_text

    try:
        cache: Dict[str, Any] = json.loads(_BODY_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    out: List[Dict[str, Any]] = []
    today_iso = kst_today().isoformat()
    ocr_left = 1  # 그림 판독은 한 번 실행에 1건만 (타직종 전체가 시간 제한에 걸리지 않게)
    for org, host in CORP_RECRUITER_SITES:
        try:
            resp = fetch(
                f"https://{host}/app/jobnotice/list.json",
                method="POST",
                form_data={"systemKindCode": "MRS2", "currentPage": 1, "pageSize": 25},
                headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"https://{host}/"},
                timeout=14,
            )
            items = json.loads(resp.text).get("list") or []
        except Exception as e:
            print(f"[alt corp] {host}: {e}")
            continue
        for it in items:
            sn, title = it.get("jobnoticeSn"), (it.get("jobnoticeName") or "").strip()
            state = (it.get("receiptState") or "").strip()
            deadline, _ = _epoch_ms_to_kst_date(it.get("applyEndDate"))
            if not sn or not title or state in ("마감", "접수마감", "종료") or _CORP_SKIP_TITLE.search(title):
                continue
            if deadline and deadline < today_iso:
                continue
            url = f"https://{host}/app/jobnotice/view?systemKindCode=MRS2&jobnoticeSn={sn}"
            key = f"v2:{host}:{sn}"
            hit = cache.get(key)
            if hit is None:
                try:
                    raw = recruiter_page(url)
                    text = page_text(raw)
                    found = bool(_RI_BODY_RE.search(text))
                    region_text = text
                    if not found and len(text) < 400:
                        if ocr_left <= 0:
                            continue  # 다음 실행에서 읽는다
                        ocr_left -= 1
                        seen = ocr_images(image_urls(raw, url), max_images=3)
                        if not seen:
                            continue  # 지금 판독 못 함 → 다음 실행에서 다시
                        found = bool(_RI_BODY_RE.search(seen))
                        region_text = seen
                    wp = _WORKPLACE_RE.search(region_text) if found else None
                    hit = {"ri": found, "region": [wp.group(1), wp.group(1)] if wp else []}
                    cache[key] = hit
                except Exception as e:
                    print(f"[alt corp] {host} {sn}: {e}")
                    continue
            if not hit.get("ri"):
                continue
            out.append({
                "id": make_job_id("alt_corp", url, title),
                "org": org,
                "title": title,
                "url": url,
                "deadline": deadline or "",
                "days_left": days_left(deadline) if deadline else None,
                "region": hit.get("region") or ["전국", "전국"],
                "category": "검사·비파괴·안전",
                "source": f"{org} 채용 사이트",
                "salary": "",
                "salary_est": 0,
                "ri_hint": "RI 면허 응시 가능",
            })
    try:
        from .storage import save_json
        keep = dict(list(cache.items())[-300:])
        save_json(_BODY_CACHE_PATH, keep)
    except Exception:
        pass
    return out


# 네이버·SK(하이닉스) 사내 부속의원 공고는 각 회사 채용 사이트의 목록(JSON)에서 직접 본다
_BIGCO_TITLE_RE = re.compile(r"방사선|의료기사|영상의학")


def _bigco_item(org: str, title: str, url: str, deadline: str, region: str) -> Dict[str, Any]:
    return {
        "id": make_job_id("alt_corp", url, title),
        "org": org,
        "title": title,
        "url": url,
        "deadline": deadline,
        "days_left": days_left(deadline) if deadline else None,
        "region": _extract_region(region) if region else ["전국", "전국"],
        "category": "기업 사내·부속의원",
        "source": f"{org} 채용 사이트",
        "salary": "",
        "salary_est": 0,
        "ri_hint": "",
    }


def _scrape_naver_careers() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    today_iso = kst_today().isoformat()
    index = 0
    for _ in range(40):
        try:
            resp = fetch(
                f"https://recruit.navercorp.com/rcrt/loadJobList.do?firstIndex={index}",
                headers={"X-Requested-With": "XMLHttpRequest", "Referer": "https://recruit.navercorp.com/rcrt/list.do"},
                timeout=14,
            )
            items = json.loads(resp.text).get("list") or []
        except Exception as e:
            print(f"[alt naver] {e}")
            break
        new = [it for it in items if it.get("annoId") not in seen]
        if not new:
            break
        index += len(items)
        for it in new:
            seen.add(it.get("annoId"))
            title = (it.get("annoSubject") or "").strip()
            if not _BIGCO_TITLE_RE.search(title):
                continue
            deadline = (it.get("endYmdTime") or "")[:10].replace(".", "-")
            if deadline and deadline < today_iso:
                continue
            url = it.get("jobDetailLink") or f"https://recruit.navercorp.com/rcrt/view.do?annoId={it.get('annoId')}"
            out.append(_bigco_item("NAVER", title, url, deadline, "경기 성남" if "부속의원" in title else ""))
    return out


def _scrape_sk_careers() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    today_iso = kst_today().isoformat()
    try:
        resp = fetch(
            "https://www.skcareers.com/Recruit/GetRecruitList",
            method="POST",
            form_data={"sort": "2", "searchText": "", "corpCode": "", "jobRole": "", "recruitType": "",
                       "workingType": "", "workingRegion": "", "page": 1, "pageSize": 500},
            headers={"X-Requested-With": "XMLHttpRequest", "Referer": "https://www.skcareers.com/Recruit"},
            timeout=14,
        )
        items = json.loads(resp.text).get("list") or []
    except Exception as e:
        print(f"[alt sk] {e}")
        return out
    for it in items:
        title = (it.get("title") or "").strip()
        if not _BIGCO_TITLE_RE.search(title):
            continue
        m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", it.get("end") or "")
        deadline = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""
        if deadline and deadline < today_iso:
            continue
        url = f"https://www.skcareers.com/Recruit/Detail/{it.get('noticeID')}"
        region = "경기 용인" if "용인" in title else "경기 이천" if "이천" in title else "충북 청주" if "청주" in title else ""
        out.append(_bigco_item((it.get("corpName") or "SK").strip(), title, url, deadline, region))
    return out


def _dedup_alt_jobs(jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge duplicates across 나라일터/잡알리오/잡코리아/사람인 by normalized org + title."""
    by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for j in jobs:
        no = re.sub(r"\(주\)|㈜|\(유\)|\s+|[^가-힣a-zA-Z0-9]", "", j["org"]).lower()
        nt = re.sub(r"\[[^\]]*\]|\([^)]*\)|[^가-힣a-zA-Z0-9]", "", j["title"]).lower()[:22]
        key = (no, nt)
        if key not in by_key:
            by_key[key] = dict(j)
        else:
            prev = by_key[key]
            # Merge source labels
            if j["source"] not in prev["source"]:
                prev["source"] = f"{prev['source']}, {j['source']}"
            # Prefer real deadline over empty
            if not prev.get("deadline") and j.get("deadline"):
                prev["deadline"] = j["deadline"]
                prev["days_left"] = j.get("days_left")
            if not prev.get("salary") and j.get("salary"):
                prev["salary"] = j["salary"]
                prev["salary_est"] = j.get("salary_est", 0)
    return list(by_key.values())


def _sort_alt_jobs(jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """마감일이 빠른 순, 상시(마감일 없음)는 뒤. 상세 페이지에서 마감일을 채운 다음에 정렬해야 한다."""
    cat_order = {"공무원·국가기관": 0, "공기업·공공기관": 1, "기업 사내·부속의원": 2, "의료기기·CAS/FSE": 3, "의료AI·CRO": 4, "검사·비파괴·안전": 5}
    return sorted(jobs, key=lambda x: (
        x.get("deadline") or "9999-12-31",
        cat_order.get(x.get("category", ""), 9),
        x.get("org", ""),
    ))


def _enrich_alt_jobs(jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Parallel detail-page enrichment to extract salary & deadline for alt-career postings."""
    targets = [j for j in jobs if j.get("url") and (not j.get("salary") or not j.get("deadline"))][:45]
    if not targets:
        return jobs
    today_iso = kst_today().isoformat()
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        futs = {ex.submit(enrich_job_deadline, j["url"]): j for j in targets}
        for f in concurrent.futures.as_completed(futs):
            j = futs[f]
            try:
                dl, _hint, is_cl, sal_lbl, sal_est = f.result()
            except Exception:
                continue
            if is_cl:
                j["_closed"] = True
                continue
            if dl and not j.get("deadline"):
                j["deadline"] = dl
                j["days_left"] = days_left(dl)
            if sal_lbl and not j.get("salary"):
                j["salary"] = sal_lbl
                j["salary_est"] = sal_est
    return [
        j for j in jobs
        if not j.get("_closed") and not (j.get("deadline") and j["deadline"] < today_iso)
    ]


SITE_BUDGET_SEC = 45


def scrape_all_alt_jobs(prev: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """타직종 사이트를 동시에 읽는다. 한 곳이 느리거나 막혀도 나머지는 쓰고, 그곳은 지난 결과(prev) 중 마감 전인 것을 둔다."""
    fns = {
        "나라일터": _scrape_gojobs, "잡알리오": _scrape_alio_alt, "잡코리아": _scrape_jobkorea_alt, "사람인": _scrape_saramin_alt,
        "기업": _scrape_corp_sites, "네이버": _scrape_naver_careers, "SK": _scrape_sk_careers,
    }
    all_jobs: List[Dict[str, Any]] = []
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=7)
    futs = {ex.submit(fn): name for name, fn in fns.items()}
    done, _late = concurrent.futures.wait(futs, timeout=SITE_BUDGET_SEC)
    ex.shutdown(wait=False)
    got = set()
    for f in done:
        try:
            res = f.result()
        except Exception:
            continue
        if res:
            got.add(futs[f])
            all_jobs.extend(res)
    if not all_jobs:
        return []
    today_iso = kst_today().isoformat()
    for j in prev or []:
        src = str(j.get("source") or "")
        if src in fns and src not in got and str(j.get("deadline") or "") >= today_iso:
            all_jobs.append({**j, "days_left": days_left(j["deadline"])})
    deduped = _dedup_alt_jobs(all_jobs)
    return _sort_alt_jobs(_enrich_alt_jobs(deduped))


if __name__ == "__main__":
    items = scrape_all_alt_jobs()
    print(f"TOTAL ALT JOBS: {len(items)}")
    by_cat: Dict[str, int] = {}
    for it in items:
        by_cat[it["category"]] = by_cat.get(it["category"], 0) + 1
    print("BY CAT:", by_cat)
    for it in items[:20]:
        print(f"  [{it['category']}] ({it['source']}) {it['org']} — {it['title']} | {it['deadline'] or '상시'}")
