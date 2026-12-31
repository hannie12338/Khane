"""Reusable recruitment platform adapters: Recruiter.co.kr, Ninehire, and Generic HTML boards."""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import shutil
import threading
import time
import urllib.parse
from typing import Any, Dict, List, Optional

from ..classifier import BODY_CONFIRMED, extract_date_range, is_excluded_non_radiographer_title, kst_today, parse_date_str
from ..http_client import fetch
from .common import RawJob, _clean_text, _epoch_ms_to_kst_date, _is_closed_text


# 제목에 '방사선'이 없는 통합 공고(예: '계약보건직_신입')는 본문까지 확인한다.
# 공고 번호별 결과는 tracker 가 state.json 에 저장해 다시 읽지 않는다.
BODY_HAS_RAD: Dict[str, bool] = {}
_GENERIC_TITLE = re.compile(r"보건직|의료기술|의료기사|의료직|기술직|직원|신입|공개\s*채용|계약직|정규직|기간제|휴직\s*대체|단시간|통합")
_OTHER_ONLY = re.compile(r"전문의|전공의|전임의|인턴|교수|간호|사무|연구원|약사|영양|조리|미화|보안|운전")
_HEALTH_TRACK = re.compile(r"보건직|의료기술|의료기사|기술직")
_RAD_IN_BODY = re.compile(r"방\s*사\s*선\s*사|방사선직|촬영기사|radiolog", re.I)
_RAD_IN_OCR = re.compile(r"방\s*사\s*선")  # 그림 판독은 글자가 빠지는 일이 있어 느슨하게
_JOBFLEX = re.compile(r"/career/jobs/(\d+)")
# 원문을 눈으로 확인한 공고. 그림 판독이 틀린 경우를 바로잡는다.
BODY_CHECKED = {"pnuh.recruiter.co.kr:275976": False}  # 청년인턴: 임상병리사만 모집
OCR_BUDGET_SEC = 150.0  # 한 번 실행에서 본문 그림 판독에 쓰는 시간 상한
_ocr_spent = [0.0]
_ocr_lock = threading.Lock()  # tesseract 는 한 번에 하나씩 (동시에 여러 개면 급격히 느려진다)
BODY_WINDOW_SEC = 240.0  # 수집을 시작하고 이 시간이 지나면 새 본문 확인은 다음 실행으로
_body_deadline = [0.0]


def start_body_window() -> None:
    _ocr_spent[0] = 0.0
    _body_deadline[0] = time.monotonic() + BODY_WINDOW_SEC


def recruiter_page(url: str, *, timeout: int = 10) -> str:
    """recruiter.co.kr 공고 원문. 새 화면(/career/jobs/N)은 본문이 API 에만 있어 받아서 뒤에 붙인다."""
    raw = fetch(url, timeout=timeout, retries=1).text
    if 'id="jobnoticeContents"' in raw:
        return raw
    m = _JOBFLEX.search(raw)
    if not m:
        return raw
    host = urllib.parse.urlsplit(url).netloc
    api = f"https://api-recruiter.recruiter.co.kr/position/v2/jobflex/{m.group(1)}"
    headers = {"prefix": host, "Origin": f"https://{host}", "Referer": f"https://{host}/"}
    body = json.loads(fetch(api, headers=headers, timeout=timeout, retries=1).text).get("jobDescription") or ""
    return f'{raw}<textarea id="jobnoticeContents">{html.escape(body)}</textarea>'


def _body_has_rad(url: str) -> Optional[bool]:
    """본문에 방사선사가 있는지. 그림 공고인데 지금 판독할 수 없으면 None(다음에 다시)."""
    from ..eligibility import image_urls, ocr_images, page_text, vision_ocr_binary

    if _body_deadline[0] and time.monotonic() > _body_deadline[0]:
        return None
    raw = recruiter_page(url)
    text = page_text(raw)
    if _RAD_IN_BODY.search(raw) or _RAD_IN_BODY.search(text):
        return True
    images = image_urls(raw, url) if 'id="jobnoticeContents"' in raw else []
    if not images or len(text) > 300:
        return False
    if not shutil.which("tesseract") and not vision_ocr_binary():
        return None
    with _ocr_lock:
        if _ocr_spent[0] >= OCR_BUDGET_SEC or (_body_deadline[0] and time.monotonic() > _body_deadline[0]):
            return None
        started = time.monotonic()
        seen = ocr_images(images, max_images=3)
        _ocr_spent[0] += time.monotonic() - started
    return bool(_RAD_IN_OCR.search(seen)) if seen else None


def _strip_chrome_and_neighbors(raw: str) -> str:
    """Remove nav/header/footer/aside and 이전글·다음글 blocks so sibling postings never poison body checks."""
    s = re.sub(r"<(nav|header|footer|aside)\b[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    # Remove common Korean board prev/next post rows/list items (이전글 / 다음글)
    s = re.sub(r"<(tr|li|div|dl|p)\b[^>]*>(?:(?!</\1>).){0,300}?(?:이전\s*글|다음\s*글)(?:(?!</\1>).){0,500}?</\1>", " ", s, flags=re.S | re.I)
    return s


def _generic_body_has_rad(url: str) -> Optional[bool]:
    """일반 홈페이지형 공고의 상세 본문·첨부파일명·이미지에서 방사선사 모집 여부를 확인한다."""
    from ..eligibility import image_urls, ocr_images, page_text, vision_ocr_binary

    if _body_deadline[0] and time.monotonic() > _body_deadline[0]:
        return None
    from ..detail_readers import detail_html, has_reader

    raw = detail_html(url) if has_reader(url) else fetch(url, timeout=10, retries=1).text
    cleaned_raw = _strip_chrome_and_neighbors(raw)
    text = page_text(cleaned_raw)
    if _RAD_IN_BODY.search(text):
        return True
    # 첨부파일명·링크 텍스트에 방사선사 키워드가 있는 경우
    for m in re.finditer(r'(?:download|file|attach)[^>]*>([^<]{2,120})<', cleaned_raw, re.I):
        if _RAD_IN_BODY.search(m.group(1)):
            return True
    images = image_urls(cleaned_raw, url)
    if not images or len(text) > 400:
        return False
    if not shutil.which("tesseract") and not vision_ocr_binary():
        return None
    with _ocr_lock:
        if _ocr_spent[0] >= OCR_BUDGET_SEC or (_body_deadline[0] and time.monotonic() > _body_deadline[0]):
            return None
        started = time.monotonic()
        seen = ocr_images(images, max_images=2)
        _ocr_spent[0] += time.monotonic() - started
    return bool(_RAD_IN_OCR.search(seen)) if seen else None


def _needs_body_check(title: str) -> bool:
    if "방사선" in title or "영상의학" in title or not _GENERIC_TITLE.search(title):
        return False
    if is_excluded_non_radiographer_title(title):
        return False
    return bool(_HEALTH_TRACK.search(title)) or not _OTHER_ONLY.search(title)


def scrape_recruiter(portal: Dict[str, Any]) -> List[RawJob]:
    """Covers 23+ recruiter.co.kr hospital portals (35+ university hospitals)."""
    host = portal["host"]
    url = f"https://{host}/app/jobnotice/list.json"
    jobs: List[RawJob] = []
    body_budget = 15  # 병원 한 곳에서 한 번에 새로 읽는 본문 수

    for page in (1, 2, 3):
        resp = fetch(
            url,
            method="POST",
            form_data={"systemKindCode": "MRS2", "currentPage": page, "pageSize": 25},
            headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"https://{host}/"},
        )
        items = json.loads(resp.text).get("list") or []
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
            if state and state != "접수중":
                notes.append(state)
            for k in ("recruitTypeName", "careerTypeName", "workPlaceName"):
                val = (it.get(k) or "").strip() if isinstance(it.get(k), str) else ""
                if val and val != "일반채용":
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
            if sn and not closed and _needs_body_check(title):
                key = f"{host}:{sn}"
                if key not in BODY_HAS_RAD and body_budget > 0:
                    body_budget -= 1
                    try:
                        found = _body_has_rad(job_url)
                        if found is not None:
                            BODY_HAS_RAD[key] = found
                    except Exception as e:  # 다음 실행에서 다시 시도
                        print(f"[recruiter body] {host} {sn}: {e}")
                if BODY_CHECKED.get(key, BODY_HAS_RAD.get(key)):
                    extra += f" {BODY_CONFIRMED}"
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


def scrape_ninehire(portal: Dict[str, Any]) -> List[RawJob]:
    """Ninehire SSR __NEXT_DATA__ scraper (강북삼성병원 등)."""
    list_url = portal["list_url"].rstrip("/")
    origin = "/".join(list_url.split("/")[:3])
    resp = fetch(list_url)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
    if not m:
        raise ValueError("Ninehire __NEXT_DATA__ not found")
    page_props = json.loads(m.group(1)).get("props", {}).get("pageProps", {})

    raw_list: List[Dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if ("title" in node or "externalTitle" in node) and ("addressKey" in node or "deadlineType" in node or "reception" in node or "jobPostingIsActive" in node):
                raw_list.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for x in node:
                walk(x)

    walk(page_props)

    # 첫 화면에는 1페이지(10건)만 실려 있어, 나머지는 목록 API 로 받는다.
    m_cid = re.search(r'"companyId":"([0-9a-f-]{36})"', m.group(1))
    if m_cid:
        try:
            for page in (1, 2, 3):
                api = f"{origin}/_backend/identity-access/homepage/recruitments?companyId={m_cid.group(1)}&page={page}&countPerPage=100&order=created_at_desc"
                data = json.loads(fetch(api).text)
                walk(data.get("results") or [])
                if page * 100 >= int(data.get("count") or 0):
                    break
        except Exception as e:  # API 가 바뀌어도 1페이지는 수집
            print(f"[ninehire] {list_url}: {e}")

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
        start = parse_date_str(str(rec.get("startAt") or it.get("startAt") or it.get("startDate") or ""))
        end_raw = str(rec.get("endAt") or it.get("endAt") or it.get("deadline") or "")
        dl_type = str(it.get("deadlineType") or "")
        if dl_type in ("until_filled", "always") or (not end_raw and it.get("status") == "in_progress"):
            deadline = "2099-12-31"
            note_parts = ["채용시 마감"]
        else:
            # Convert ISO UTC timestamp (e.g. 2026-12-23T14:59:59Z) to KST date
            m_iso = re.match(r"^(20\d{2}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.\d+)?Z$", end_raw.strip())
            if m_iso:
                import datetime as _dt
                from ..classifier import KST as _KST
                utc_dt = _dt.datetime.strptime(f"{m_iso.group(1)}T{m_iso.group(2)}", "%Y-%m-%dT%H:%M:%S").replace(tzinfo=_dt.timezone.utc)
                deadline = utc_dt.astimezone(_KST).strftime("%Y-%m-%d")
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
        jobs.append(
            RawJob(
                title=title,
                url=job_url,
                start=start,
                deadline=deadline,
                note=" · ".join(note_parts),
                closed=closed,
                extra_text=f"{jg} {jt} {' '.join(emp_kr)} {tags}",
            )
        )
    return jobs


def scrape_kdh(portal: Dict[str, Any]) -> List[RawJob]:
    """강동성심병원 채용 사이트 (div 목록)."""
    body = fetch(portal["list_url"]).text
    jobs: List[RawJob] = []
    for block in body.split('class="main_list_line">')[1:]:
        m = re.search(r'main_list_line_tit[^>]*>\s*<div>(.*?)</div>', block, re.S)
        if not m:
            continue
        title = _clean_text(m.group(1))
        dates = re.findall(r"20\d\d\.\d\d\.\d\d", block[:900])
        deadline = dates[0].replace(".", "-") if dates else ""
        jobs.append(RawJob(title=title, url=portal["site_url"], start="", deadline=deadline,
                           closed=False, extra_text=title))
    return jobs


def scrape_jesus(portal: Dict[str, Any]) -> List[RawJob]:
    """예수병원 채용 공개 API."""
    data = json.loads(fetch("https://www.jesushospital.com/api/public/recruit?langCd=ko").text)
    jobs: List[RawJob] = []
    for x in data.get("noticeList") or []:
        title = _clean_text(str(x.get("title") or ""))
        if not title:
            continue
        st = str(x.get("applyStDt") or "")[:10].replace(".", "-")
        ed = str(x.get("applyEdDt") or "")[:10].replace(".", "-")
        jobs.append(RawJob(title=title, url="https://www.jesushospital.com/recruit/" + str(x.get("recruitId") or ""),
                           start=st, deadline=ed, closed=False,
                           extra_text=title + " " + str(x.get("deptNm") or "")))
    return jobs


def scrape_hanheart(portal: Dict[str, Any]) -> List[RawJob]:
    """창원한마음병원 채용 사이트 (카드 목록)."""
    resp = fetch(portal["list_url"])
    jobs: List[RawJob] = []
    for href, inner in re.findall(r'<a\s+href="([^"]*mode=view[^"]*)"[^>]*>(.*?)</a>', resp.text, re.S):
        m = re.search(r"<h4[^>]*>(.*?)</h4>", inner, re.S)
        if not m:
            continue
        text = _clean_text(inner)
        start, deadline = extract_date_range(text)
        jobs.append(RawJob(title=_clean_text(m.group(1)),
                           url=urllib.parse.urljoin(resp.url, html.unescape(href)),
                           start=start, deadline=deadline,
                           closed="지원마감" in text, extra_text=text))
    return jobs


def scrape_seoulboard(portal: Dict[str, Any]) -> List[RawJob]:
    """서울시 공용 게시판(은평·어린이·서북병원 채용시험). 화면이 부르는 공개 목록을 그대로 읽는다."""
    from ..classifier import is_radiographer_job, is_result_notice

    oldest = (kst_today() - dt.timedelta(days=int(portal.get("max_age_days") or 60))).isoformat()
    jobs: List[RawJob] = []
    seen = set()
    for page in (1, 2):
        data = json.loads(fetch(f"https://seoulboard.seoul.go.kr/front/bbs.json?bbsNo={portal['board_no']}&curPage={page}").text)
        rows = (data.get("listVO") or {}).get("listObject")
        if rows is None:
            raise ValueError("서울시 게시판 목록 없음")
        due_key = next((f"etcData{e.get('etcIemNo')}" for e in data.get("boardEtcDataList") or [] if "마감" in str(e.get("etcIemNm"))), "")
        for x in rows:
            title, no = _clean_text(str(x.get("sj") or "")), x.get("nttNo")
            if not title or not no or no in seen:
                continue
            seen.add(no)
            posted = str(x.get("writngDe") or "")[:10]
            deadline = parse_date_str(str(x.get(due_key) or "")) or ""
            if deadline and deadline < posted:
                deadline = ""  # 게시일보다 앞선 마감일은 잘못 적은 값
            url = f"{portal['site_url']}#view/{no}"
            closed, text = not deadline and posted < oldest, title
            if not closed and not is_result_notice(title) and _needs_body_check(title) and not is_radiographer_job(title, ""):
                key = f"gh:{url}"
                if key not in BODY_HAS_RAD:
                    try:
                        found = _generic_body_has_rad(url)
                        if found is not None:
                            BODY_HAS_RAD[key] = found
                    except Exception as e:
                        print(f"[seoulboard body] {portal.get('id')} {no}: {e}")
                if BODY_HAS_RAD.get(key):
                    text = f"{text} {BODY_CONFIRMED}"
            jobs.append(RawJob(title=title, url=url, start=posted, deadline=deadline, closed=closed, extra_text=text))
    return jobs


def scrape_greeting(portal: Dict[str, Any]) -> List[RawJob]:
    """그리팅(greetinghr.com) 채용 페이지. 공고가 0건이어도 목록 칸이 있어야 정상으로 본다."""
    resp = fetch(portal["list_url"])
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
    queries = (json.loads(m.group(1))["props"]["pageProps"].get("dehydratedState") or {}).get("queries") or [] if m else []
    lists = [q["state"].get("data") for q in queries if (q.get("queryKey") or [""])[0] == "openings"]
    if not lists or not isinstance(lists[0], list):
        raise ValueError("그리팅 공고 목록 없음")

    def kst(value: Any) -> Optional[dt.datetime]:
        try:
            return dt.datetime.strptime(str(value)[:16], "%Y-%m-%dT%H:%M") + dt.timedelta(hours=9)
        except ValueError:
            return None

    origin = "/".join(portal["list_url"].split("/")[:3])
    jobs: List[RawJob] = []
    for x in lists[0]:
        title = _clean_text(str(x.get("title") or ""))
        if not title or x.get("deploy") is False or "인재풀" in title:
            continue
        opened, due = kst(x.get("openDate")), kst(x.get("dueDate"))
        roles = " ".join(str((p.get(k) or {}).get(n) or "") for p in (x.get("openingJobPosition") or {}).get("openingJobPositions") or []
                         for k, n in (("workspaceOccupation", "occupation"), ("workspaceJob", "job")))
        jobs.append(RawJob(title=title, url=f"{origin}/ko/o/{x.get('openingId')}", start=opened.date().isoformat() if opened else "",
                           deadline=due.date().isoformat() if due else "", closed=False,
                           note=f"{due:%H:%M} 마감" if due else "", extra_text=f"{title} {roles}".strip()))
    return jobs


def scrape_generic_html(portal: Dict[str, Any]) -> List[RawJob]:
    """Generic HTML <tr>/<li> notice-board scraper."""
    resp = fetch(portal["list_url"])
    body = resp.text
    for extra_url in portal.get("more_pages") or []:  # 접수 중인 공고가 뒤 페이지로 밀리는 게시판
        try:
            body += fetch(extra_url).text
        except Exception as e:
            print(f"[more_pages] {portal.get('id')}: {e}")
    if portal.get("strict"):
        # 긴 class·아이콘 때문에 행이 길이 제한에 걸리지 않게 정리
        body = re.sub(r"<svg\b.*?</svg>", "", body, flags=re.S | re.I)
        body = re.sub(r'\s(?:class|style)="[^"]*"', "", body)
    jobs: List[RawJob] = []
    seen_titles = set()
    body_budget = 8  # 일반 게시판 한 곳에서 한 번에 새로 여는 통합 공고 본문 수
    from ..classifier import is_radiographer_job, open_ended, strip_view_count, strip_volatile_title

    blocks = re.findall(r"<tr\b[^>]*>.*?</tr>", body, re.S | re.I)
    blocks.extend(re.findall(r"<li\b[^>]*>.*?</li>", body, re.S | re.I))

    for block in blocks:
        if len(block) > 4000 or block.lower().count("<li") > 2 or block.lower().count("<tr") > 2:
            continue
        text = _clean_text(block)
        if len(text) < 8:
            continue

        start, deadline = extract_date_range(text)
        has_recruit_word = bool(re.search(r"채용|모집|공고|방사선|영상의학|핵의학|초음파", text))
        if not start and not deadline and not has_recruit_word:
            continue

        anchors = re.findall(r'<a\b[^>]*href=["\']([^"\']*)["\'][^>]*>(.*?)</a>', block, re.S | re.I)
        title = ""
        href = portal["site_url"]
        for raw_href, a_inner in anchors:
            cand = _clean_text(a_inner)
            if len(cand) >= 5 and cand not in ("자세히 보기", "자세히보기", "지원하기", "공고보기", "상세보기", "바로가기", "더보기", "온라인접수"):
                title = cand
                raw_href_clean = html.unescape(raw_href).strip()
                if raw_href_clean and not raw_href_clean.lower().startswith(("javascript", "#", "mailto:")):
                    href = re.sub(r";jsessionid=[^?#]*", "", urllib.parse.urljoin(resp.url, raw_href_clean), flags=re.I)
                elif portal.get("onclick_re"):  # 글 번호가 onclick 에만 있는 게시판
                    m_no = re.search(portal["onclick_re"], block)
                    if m_no:
                        href = portal["onclick_url"].format(m_no.group(1))
                break

        if not title:
            if has_recruit_word and (start or deadline):
                title = text[:120]
            else:
                continue

        # "… 모집 D-3 ~ 2026-12-29" 처럼 날마다 바뀌는 꼬리표를 떼어 같은 공고가 매일 새 글로 세어지지 않게 한다
        title = re.sub(r"\s*(?:오늘\s*마감|내일\s*마감|D\s*-\s*\d+)\s*~\s*20\d\d-\d\d-\d\d$", "", title.replace("\x00", " "))
        title = strip_view_count(strip_volatile_title(open_ended(title)))
        title = re.sub(r"^20\d\d[.\-/]\d{1,2}[.\-/]\d{1,2}\s+(?=\S)", "", title)  # 게시판의 등록일이 제목 앞에 붙은 것

        # Extract closing HH:MM from trailing/embedded "YYYY-MM-DD HH:MM(:SS)? ~ YYYY-MM-DD HH:MM(:SS)?" (e.g., 이대목동/이대서울)
        _range_time_re = re.compile(
            r"\s*(?:20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?)\s*~\s*"
            r"(?:20\d{2}[.\-/])?\d{1,2}[.\-/]\d{1,2}(?:\s+(\d{1,2}:\d{2})(?::\d{2})?)?\s*"
        )
        m_end_hm = _range_time_re.search(title) or _range_time_re.search(text)
        extracted_hm = m_end_hm.group(1) if (m_end_hm and m_end_hm.group(1)) else ""
        title = _range_time_re.sub(" ", title).strip()

        max_age = portal.get("max_age_days")
        if max_age:  # "… 시행 : 2026-12-01 마감 : …" 꼬리표가 붙은 같은 글이 두 번 잡히지 않게
            title = re.sub(r"\s*(?:시행|접수)\s*:\s*20\d\d.*$", "", title)
            # "1 의료기사 … 2026-10-08 ~ 채용시 까지 - 접수중" 처럼 붙은 글 번호·접수 기간 제거
            title = re.sub(r"\s*20\d\d-\d\d-\d\d\s*~.*$", "", title)
            title = re.sub(r"^\d{1,4}\s+(?=\D)", "", title).strip()

        if len(title) > 200 or title in seen_titles:
            continue
        # strict: 진료과 메뉴 같은 링크를 공고로 잡지 않는다
        if portal.get("strict") and not re.search(r"채용|모집|공고|방사선사|직원", title):
            continue
        if re.match(r"^(채용공고|인재채용|채용안내|채용정보|입사지원|공지사항|지원서작성)$", title):
            continue

        note = f"{extracted_hm} 마감" if (extracted_hm and deadline and deadline < "2090") else ""
        if not deadline and re.search(r"~\s*채용\s*시", text):
            deadline, note = "2099-12-31", "채용시 마감"

        closed = _is_closed_text(text)
        if max_age and not deadline:  # 마감일 없는 옛날 글이 새 공고 알림으로 나가지 않게
            posted = re.findall(r"(20\d\d)[.\-/]\s?(\d{1,2})[.\-/]\s?(\d{1,2})", text)
            newest = max((f"{y}-{int(m):02d}-{int(d):02d}" for y, m, d in posted), default="")
            if newest and newest < (kst_today() - dt.timedelta(days=max_age)).isoformat():
                closed = True
        if max_age and re.search(r"\[\s*(?:종료|완료|채용\s*완료)\s*\]", title):
            closed = True

        extra_text = text
        if (
            not closed
            and href != portal["site_url"]
            and _needs_body_check(title)
            and not is_radiographer_job(title, text)
        ):
            key = f"gh:{href}"
            if key not in BODY_HAS_RAD and body_budget > 0:
                body_budget -= 1
                try:
                    found = _generic_body_has_rad(href)
                    if found is not None:
                        BODY_HAS_RAD[key] = found
                except Exception as e:
                    print(f"[generic body] {portal.get('id')} {href[:60]}: {e}")
            if BODY_CHECKED.get(key, BODY_HAS_RAD.get(key)):
                extra_text = f"{extra_text} {BODY_CONFIRMED}"

        seen_titles.add(title)
        jobs.append(
            RawJob(
                title=title,
                url=href,
                note=note,
                start=start,
                deadline=deadline,
                closed=closed,
                extra_text=extra_text,
            )
        )
    return jobs
