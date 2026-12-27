"""Dedicated scrapers for individual major hospital portals (YUMC, CMC, Hallym, SMC, AMC, SCHMC, UUH, CHAMC)."""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import urllib.parse
from typing import Any, Dict, List, Tuple

from ..classifier import KST, extract_date_range, parse_date_str
from ..http_client import fetch
from .common import RawJob, _clean_text, _is_closed_text


def scrape_yumc(portal: Dict[str, Any]) -> List[RawJob]:
    """영남대학교병원 (정규직 agp=10 + 계약직 agp=20)."""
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
            emp_col = tds[1] or label
            role_col = tds[2]
            title = tds[3] or row_text[:100]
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
                    closed=_is_closed_text(row_text),
                    extra_text=f"{emp_col} {role_col} {row_text}",
                )
            )
    return jobs


def scrape_cmc(portal: Dict[str, Any]) -> List[RawJob]:
    """가톨릭중앙의료원 통합채용 (서울·성빈센트·은평·여의도·의정부·부천·대전성모)."""
    resp = fetch(portal["list_url"])
    jobs: List[RawJob] = []
    seen = set()
    for block in re.findall(r"<li\b[^>]*>.*?</li>", resp.text, re.S | re.I):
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
        if (href, title) in seen:
            continue
        seen.add((href, title))
        start, deadline = extract_date_range(text)
        jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=_is_closed_text(text), extra_text=text))
    return jobs


def scrape_hallym(portal: Dict[str, Any]) -> List[RawJob]:
    """한림대학교의료원 (평촌·강남·동탄·한강·춘천성심병원)."""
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
            deadline, start = start, None
        closed = _is_closed_text(text)
        jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=closed, extra_text=text))
    return jobs


def scrape_smc(portal: Dict[str, Any]) -> List[RawJob]:
    """삼성서울병원 (1~5p 스캔)."""
    jobs: List[RawJob] = []
    seen = set()
    for page in range(1, 6):
        url = portal["list_url"] if page == 1 else f"{portal['list_url']}?cPage={page}"
        resp = fetch(url)
        found, open_cnt = 0, 0
        for block in re.findall(r"<tr\b[^>]*>.*?</tr>", resp.text, re.S | re.I):
            m = re.search(r'<a[^>]+href=["\']([^"\']*recruitNoticeView\.do[^"\']*)["\'][^>]*>(.*?)</a>', block, re.S | re.I)
            if not m:
                continue
            href = urllib.parse.urljoin(resp.url, html.unescape(m.group(1)))
            if href in seen:
                continue
            seen.add(href)
            found += 1
            title = _clean_text(m.group(2))
            row_text = _clean_text(block)
            start, deadline = extract_date_range(row_text)
            closed = _is_closed_text(row_text)
            if not closed:
                open_cnt += 1
            jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=closed, extra_text=row_text))
        if found == 0 or (page >= 2 and open_cnt == 0):
            break
    return jobs


def scrape_amc(portal: Dict[str, Any]) -> List[RawJob]:
    """서울아산병원 (1~4p 스캔 + fnDetail 상세 링크 생성)."""
    jobs: List[RawJob] = []
    seen = set()
    for page in (1, 2, 3, 4):
        url = portal["list_url"] if page == 1 else f"{portal['list_url']}?pageIndex={page}"
        resp = fetch(url)
        found = 0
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
            if (title, href) in seen:
                continue
            seen.add((title, href))
            found += 1
            start, deadline = extract_date_range(row_text)
            jobs.append(RawJob(title=title, url=href, start=start, deadline=deadline, closed=_is_closed_text(row_text), extra_text=row_text))
        if found == 0:
            break
    return jobs


def scrape_schmc(portal: Dict[str, Any]) -> List[RawJob]:
    """순천향대의료원 (부천·서울·천안·구미 통합 JSON API)."""
    ep = "https://jobapplication.schmc.ac.kr/recruit/biz/job/getJobAllListFromFrontNew"
    payload = json.dumps(
        {"searchword": "", "currentpage": 1, "recordnumberperpage": 60, "totalcount": 0, "departmentidx": 0, "careeridx": 0}
    ).encode("utf-8")
    r = fetch(
        ep,
        method="POST",
        json_bytes=payload,
        headers={"X-Requested-With": "XMLHttpRequest", "Referer": portal["list_url"]},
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
        m_tm = re.search(r"(\d{2}:\d{2})", str(it.get("realedate") or ""))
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


def scrape_uuh(portal: Dict[str, Any]) -> List[RawJob]:
    """울산대학교병원 (Vaadin UIDL 초기 부트스트랩 POST)."""
    base = "https://recruit.uuh.ulsan.kr:8443/uuhrecruit/"
    ts_ms = str(int(dt.datetime.now(KST).timestamp() * 1000))
    resp = fetch(
        f"{base}?v-{ts_ms}",
        method="POST",
        form_data={
            "v-browserDetails": "1",
            "theme": "dashboard",
            "v-appId": "uuhrecruit-589680522",
            "v-sh": "1080", "v-sw": "1920", "v-cw": "1440", "v-ch": "900",
            "v-curdate": ts_ms, "v-tzo": "-540", "v-dstd": "0",
            "v-rtzo": "-540", "v-dston": "false", "v-vw": "1440", "v-vh": "900",
            "v-loc": base, "v-wn": "uuhrecruit",
        },
        headers={"Referer": base},
        timeout=15,
    )
    uidl = json.loads(json.loads(resp.text).get("uidl") or "{}")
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
        norm_date_line = re.sub(r"(\d)\s+([년월일])", r"\1\2", date_line)
        start, deadline = extract_date_range(norm_date_line)
        status_str = " ".join(right_texts)
        closed = _is_closed_text(status_str)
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


def scrape_chamc(portal: Dict[str, Any]) -> List[RawJob]:
    """차병원그룹 (분당차병원·강남차병원 등 JSON API)."""
    ep = "https://recruit.chamc.co.kr/recruit/announcement/recruitAnnouncementListRe.ckd"
    resp = fetch(
        ep,
        method="POST",
        json_bytes=json.dumps({"pageIndex": 1, "pageSize": 100, "recordCountPerPage": 100}).encode("utf-8"),
        headers={"Referer": "https://recruit.chamc.co.kr/page.ckd", "X-Requested-With": "XMLHttpRequest"},
        timeout=15,
    )
    items = json.loads(resp.text).get("recruitAnnouncementListRe") or []
    hosp_keywords = ("분당차병원", "강남차병원", "일산차병원", "구미차병원", "차병원")
    jobs: List[RawJob] = []
    for it in items:
        psitn = str(it.get("psitnNm") or "").strip()
        title = str(it.get("recrNm") or "").strip()
        if not title or not any(k in psitn or k in title for k in hosp_keywords):
            continue
        start = parse_date_str(str(it.get("rcritStaDt") or ""))
        end_raw = str(it.get("rcritEndDt") or "")
        deadline = parse_date_str(end_raw)
        if not deadline and str(it.get("recrDtTp") or "") == "all":
            deadline = "2099-12-31"
        m_tm = re.search(r"\b(\d{1,2}:\d{2})\b", end_raw)
        end_note = f"{m_tm.group(1)} 마감" if (m_tm and deadline and deadline < "2090") else ""
        closed = str(it.get("closYn") or "").upper() == "Y" or _is_closed_text(str(it.get("recrStatus") or ""))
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
                note=end_note,
                extra_text=f"{psitn} {it.get('recrTpNm') or ''}".strip(),
            )
        )
    return jobs
