"""새 공고의 원문에서 응시 조건을 읽어 docs/eligibility.json 에 채운다.

- 손으로 확인한 항목("auto" 없음)은 절대 덮어쓰지 않는다.
- 확실한 조건(필수 경력, 병상 기준, 졸업예정자 불가, 유공자 한정)만 제외 대상으로 표시한다.
- 이미지 공고처럼 글자를 읽을 수 없으면 "원문에서 확인 필요"로 둔다.
"""
from __future__ import annotations

import html as htmllib
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.http_client import DEFAULT_HEADERS, SSL_CTX, fetch
from src.storage import load_json, save_json

PATH = Path(__file__).resolve().parent.parent / "docs" / "eligibility.json"
TIERS = ("상급종합", "2차대학", "공공·의료원")
UNKNOWN = "원문에서 확인 필요"
MAX_TRIES = 3

_SECTION = re.compile(r"응시\s*자격|지원\s*자격|자격\s*요건|자격\s*조건|필수\s*(?:사항|조건)|\[필수\]")
_EXP = re.compile(
    r"(?:\d{3}\s*병상[^.■○●▪]{0,40}?)?"
    r"(?:(?:\d+\s*(?:년|개월)\s*이상)[^.,■○●▪]{0,15}?(?:경력|경험)(?:자|이\s*있는\s*자)?"
    r"|(?:경력|경험)\s*(?:기간)?\s*\d+\s*(?:년|개월)\s*이상(?:인\s*자|자)?)"
)
_PREFER = re.compile(r"우대")
_AFTER_PREF = re.compile(r"[^-■○●▪※①-⑨\[]{0,12}?우대(?!\s*(?:사항|조건))")
_REQUIRE = re.compile(r"필수|응시\s*자격|지원\s*자격|자격\s*요건|자격\s*조건")


def page_text(raw: str) -> str:
    """채용 페이지 HTML → 평문. recruiter.co.kr 은 본문이 textarea 안에 들어 있다."""
    m = re.search(r'<textarea[^>]*id="jobnoticeContents"[^>]*>(.*?)</textarea>', raw, re.S)
    body = htmllib.unescape(m.group(1)) if m else raw
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", body, flags=re.S | re.I)
    body = re.sub(r"<[^>]+>", " ", body)
    return re.sub(r"[\s\u200b]+", " ", htmllib.unescape(body)).strip()


_BED = re.compile(r"(\d{3})\s*병\s*상[^■※]{0,45}?경\s*력")


def fetch_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS)
    with urllib.request.urlopen(req, timeout=8, context=SSL_CTX) as resp:
        return resp.read(8_000_000)


def image_urls(raw: str, base: str) -> List[str]:
    """본문 이미지 주소. recruiter.co.kr 은 textarea 안의 본문만 본다."""
    m = re.search(r'<textarea[^>]*id="jobnoticeContents"[^>]*>(.*?)</textarea>', raw, re.S)
    body = htmllib.unescape(m.group(1)) if m else raw
    out: List[str] = []
    for src in re.findall(r'<img[^>]+src=["\']([^"\']+)', body, re.I):
        url = urllib.parse.urljoin(base, htmllib.unescape(src))
        if url.startswith("http") and not re.search(r"logo|icon|btn|banner|\.svg|\.gif", url, re.I) and url not in out:
            out.append(url)
    return out


def ocr_images(urls: List[str], getter: Callable[[str], bytes] = fetch_bytes, max_images: int = 4) -> str:
    """큰 이미지만 tesseract(한글)로 읽는다. 설치돼 있지 않으면 빈 문자열."""
    if not shutil.which("tesseract"):
        return ""
    texts: List[str] = []
    used = 0
    for url in urls[:10]:
        if used >= max_images:
            break
        try:
            blob = getter(url)
            if len(blob) < 30_000:  # 로고·장식 그림
                continue
            used += 1
            res = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", "kor+eng", "--psm", "6"],
                input=blob, capture_output=True, timeout=45, check=False,
            )
            texts.append(res.stdout.decode("utf-8", "replace"))
        except Exception as e:
            print(f"[eligibility ocr] {e}")
    return re.sub(r"\s+", " ", " ".join(texts)).strip()


_TIME = r"\s*일?\.?\s*(?:\([^)]{1,3}\))?[\s,]*(?:(자정)|(오전|오후)?\s*(\d{1,2})\s*(?::\s*(\d{2})|시(?:\s*(\d{1,2})\s*분)?))"


def parse_time(text: str, deadline: str) -> str:
    """마감 날짜 바로 뒤에 적힌 시각만 읽는다. 없으면 빈 문자열."""
    m = re.match(r"20(\d\d)-(\d\d)-(\d\d)$", deadline or "")
    if not m or deadline >= "2090":
        return ""
    mon, day = int(m.group(2)), int(m.group(3))
    pat = rf"(?<![\d:])0?{mon}\s*[.\-/월]\s*0?{day}(?!\d)" + _TIME
    found = re.search(pat, text)
    if not found:
        return ""
    midnight, ampm, hh, mm1, mm2 = found.groups()
    if midnight:
        return "23:59"
    hour, minute = int(hh), int(mm1 or mm2 or 0)
    if ampm == "오후" and hour < 12:
        hour += 12
    return f"{hour:02d}:{minute:02d}" if hour <= 24 and minute < 60 else ""


def parse_period_end(text: str) -> str:
    m = re.search(r"접수\s*기간[^~∼]{0,60}[~∼]\s*(20\d\d)\s*[.\-년]\s*(\d{1,2})\s*[.\-월]\s*(\d{1,2})", text)
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""


def classify_ocr(text: str, title: str = "") -> Optional[Dict[str, Any]]:
    """이미지 판독 결과는 오타가 많아서, 조건이 보일 때만 제외 표시한다."""
    if len(text) < 100:
        return None
    result = classify(text, title)
    if result["block"]:
        return {"req": result["req"] + " (이미지 자동 판독)", "block": True}
    bed = _BED.search(text)
    if bed:
        return {"req": f"{bed.group(1)}병상 이상 병원 경력 조건 (이미지 자동 판독, 원문 확인)", "block": True}
    return {"req": "이미지 공고 — 원문에서 확인 필요", "block": False}


def classify(text: str, title: str = "") -> Dict[str, Any]:
    start = _SECTION.search(text)
    conds: List[str] = []
    if "국가유공자" in title and "채용" in title:
        conds.append("국가유공자 등 취업지원 대상자만")
    if not start or "면허" not in text[start.start():start.start() + 1200]:
        return {"req": " · ".join(conds) or UNKNOWN, "block": bool(conds)}
    area = text[start.start():start.start() + 1200]
    for m in _EXP.finditer(area):
        before = area[:m.start()]
        last_pref = max((x.end() for x in _PREFER.finditer(before)), default=-1)
        last_req = max((x.end() for x in _REQUIRE.finditer(before)), default=-1)
        if last_pref > last_req or _AFTER_PREF.match(area[m.end():m.end() + 20]):
            continue
        conds.append(m.group(0).strip() + " 필요")
        break
    if re.search(r"졸업\s*예정자[^.]{0,10}(?:지원|응시)?\s*(?:불가|할 수 없)", text):
        conds.append("졸업예정자 지원 불가")
    if conds:
        return {"req": " · ".join(conds), "block": True}
    return {"req": "필수 경력 조건 안 보임 (원문도 확인)", "block": False}


def update_eligibility(
    jobs: List[Dict[str, Any]],
    *,
    limit: int = 15,
    path: Path = PATH,
    getter: Optional[Callable[[str], str]] = None,
    image_getter: Callable[[str], bytes] = fetch_bytes,
    today: str = "",
    budget_sec: float = 120,
) -> int:
    """아직 없는 공고만 최대 limit 건 읽는다. 다음 실행에서 이어서 채워진다."""
    getter = getter or (lambda u: fetch(u, timeout=8, retries=0).text)
    data = load_json(path, {"jobs": {}})
    entries: Dict[str, Any] = data.get("jobs") or {}
    done = 0
    started = time.monotonic()
    for j in jobs:
        if done >= limit or time.monotonic() - started > budget_sec:
            break
        url, jid = j.get("url") or "", j.get("id")
        if j.get("closed") or j.get("tier") not in TIERS or not url.startswith("http"):
            continue
        old = entries.get(jid)
        retry = bool(old and old.get("auto") and old.get("req") == UNKNOWN and old.get("tries", 0) < MAX_TRIES)
        if old and not retry and "time" in old:
            continue
        raw, failed = "", False
        try:
            raw = getter(url)
        except Exception as e:  # 한 곳이 실패해도 수집은 계속
            print(f"[eligibility] {j.get('org')}: {e}")
            failed = True
        if old and not retry:
            entry = dict(old)  # 확인한 항목은 그대로 두고 마감 시각만 보충
        else:
            title = j.get("field") or ""
            result = {"req": UNKNOWN, "block": False}
            if not failed:
                result = classify(page_text(raw), title)
                if result["req"] == UNKNOWN:
                    result = classify_ocr(ocr_images(image_urls(raw, url), image_getter), title) or result
            entry = {**result, "auto": True}
            if result["req"] == UNKNOWN:
                entry["tries"] = (old or {}).get("tries", 0) + 1
        if not failed:
            text = page_text(raw) + " " + re.sub(r"<[^>]+>|\s+", " ", raw)
            deadline = j.get("deadline") or ""
            if deadline >= "2090":
                deadline = parse_period_end(text)
                if deadline:
                    entry["deadline"] = deadline
            entry["time"] = parse_time(text, deadline or entry.get("deadline", ""))
        entries[jid] = entry
        done += 1
    # 사라진 공고의 자동 항목만 정리
    alive = {j.get("id") for j in jobs}
    stale = [k for k, v in entries.items() if v.get("auto") and k not in alive]
    for k in stale:
        del entries[k]
    if done or stale:
        data["jobs"] = entries
        if today:
            data["checked"] = today
        save_json(path, data)
    return done
