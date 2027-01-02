"""새 공고의 원문에서 응시 조건을 읽어 docs/eligibility.json 에 채운다.

- 손으로 확인한 항목("auto" 없음)은 절대 덮어쓰지 않는다.
- 확실한 조건(필수 경력, 병상 기준, 유공자 한정)만 제외 대상으로 표시한다. 졸업예정자 제한은 표시하지 않는다.
- 이미지 공고처럼 글자를 읽을 수 없으면 "원문에서 확인 필요"로 둔다.
"""
from __future__ import annotations

import html as htmllib
import os
import datetime as dt
import hashlib
import sys
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.classifier import is_alba_job, site_employment
from src.detail_readers import detail_html, has_reader
from src.http_client import DEFAULT_HEADERS, SSL_CTX, fetch
from src.storage import load_json, save_json

PATH = Path(__file__).resolve().parent.parent / "docs" / "eligibility.json"
TIERS = ("상급종합", "2차대학", "공공·의료원", "일반종합")
UNKNOWN = "원문에서 확인 필요"
MAX_TRIES = 3
# 그림 마감일 시도 횟수는 맥(Vision)과 서버(tesseract)를 따로 센다. 서버가 못 읽어도 맥은 계속 시도한다.
DL_TRIES_KEY = "dl_tries" if sys.platform == "darwin" else "dl_tries_srv"
MAX_STUCK = 2  # 읽다가 멈춘(강제 종료된) 공고는 이만큼 걸리면 더 읽지 않는다
REQ_VER = 4  # 응시 조건 읽는 방식이 바뀌면 올린다. 조건 없음으로 본 병원 공고와 그림에서 읽은 제외 조건을 다시 읽는다.
# 3: 여러 직종을 한 번에 뽑는 공고에서 다른 직종(간호사 등) 칸의 조건을 방사선사 것으로 읽지 않는다
TIME_VER = 3  # 마감 시각 읽는 방식이 바뀌면 올린다. 시각이 빈 항목을 다시 읽는다.
# 3: 병원 홈페이지·그림 공고·메디잡에서도 시각을 읽는다
# 그림에서 글을 못 읽은 날. 그날은 다시 읽지 않는다.
DL_DAY_KEY = "dl_day" if sys.platform == "darwin" else "dl_day_srv"
SITE_VER = 1  # 채용사이트 상세 페이지에서 마감일·시각을 확인하는 방식
SITE_LIMIT = 40  # 한 번 실행에서 새로 확인하는 공고 수
DEAD_KEY = "dead" if sys.platform == "darwin" else "dead_srv"  # 안 열리는 공고 {주소: 마지막 시도일}
DEAD_CODES = (404, 410, 500)
SITE_HOSTS = ("saramin", "jobkorea", "medijob", "incruit", "nursejob", "work24")
TIME_SITES = ("saramin", "jobkorea", "medijob", "incruit", "nursejob")  # 의원 공고는 이 사이트만 시각을 확인
GRAD_VER = 9  # 졸업예정자 판별 방식이 바뀌면 올린다 (5: 다른 직종 칸 제외, 6: 졸예/소지(예정)자 패턴 보강, 7: 그림 공고 사이트 읽기·면허 소지자 구분, 8: "졸업예정자 가능(…제외)"를 불가로 읽던 것 수정, 9: "27년 2월 졸업자 가능", 의원 공고도 판별)
GRAD_TRIES_KEY = "gt" if sys.platform == "darwin" else "gt_srv"
# 마지막으로 못 읽은 날. 서버(해외 IP)가 실패한 날에도 맥은 따로 시도한다.
GRAD_DAY_KEY = "gtd" if sys.platform == "darwin" else "gtd_srv"
GRAD_LIMIT = 30  # 한 번 실행에서 새로 판별하는 공고 수

_GRAD_NO = re.compile(r"(?:졸업|취득)\s*\(?\s*예정\s*\)?\s*자?(?:(?!가능|환영|포함)[^.■○●▪※]){0,15}?(?:불가|제외|지원\s*할\s*수\s*없)")
_GRAD_YES = re.compile(
    r"졸\s*업\s*\(\s*예\s*정\s*\)|졸업\s*예정(?:\s*(?:인\s*)?자|(?![\s]*(?:증명|확인|일)))"
    r"|졸업\s*(?:및|또는|/|·)\s*(?:졸업\s*)?예정"
    r"|졸예(?:자|\s*가능)?"
    r"|취득\s*\(\s*예정\s*\)|취득\s*예정\s*(?:인\s*)?자|(?:졸업|취득)\s*자?\s*(?:및|또는|/|·)\s*(?:취득\s*)?예정자"
    r"|(?:소지|보유)\s*\(\s*예정\s*\)\s*자?"
    r"|2\d\s*년\s*(?:도\s*)?[1-3]\s*월\s*졸업자?\s*(?:도\s*)?(?:지원\s*)?가능"
    r"|국가\s*(?:고시|시험)\s*합격\s*(?:자|증|확인서)|합격\s*확인서\s*로\s*대체"
    r"|면허\s*발급\s*예정자?|국시\s*합격\s*예정자?"
)


# 제출서류의 '졸업(예정)증명서'는 지원자격이 아니다
_GRAD_DOC = re.compile(r"(?:졸업|취득)\s*\(?\s*예\s*정\s*\)?\s*(?:증\s*명|확\s*인|일)")
# '졸업자(필수)'면 면허 취득예정이 가능해도 재학생은 못 낸다
_GRAD_MUST = re.compile(
    r"(?:졸업\s*자\s*\(\s*필\s*수\s*\)|\[\s*필수\s*\][^\[■○●▪※]{0,30}?졸업\s*자(?!\s*(?:및|또는|/|·|,)))"
    r"(?!.{0,25}?졸업\s*예정)"  # 바로 뒤에 졸업예정자 이야기가 이어지면 그쪽 판정에 맡긴다
)


# 여러 직종을 함께 뽑는 공고에서, 조건이 어느 직종 칸에 붙어 있는지 가장 가까운 직종 이름으로 가린다
_RAD_JOB = re.compile(r"방사선사|방사선\s*(?:과|팀|파트)|영상의학|방사선종양|핵의학")
_OTHER_JOB = re.compile(
    r"간호\s*조무사|간호사|전산\s*직|전산|조리\s*(?:사|원)|임상\s*병리|물리\s*치료|작업\s*치료|약사|영양사|사회\s*복지사"
    r"|치과\s*위생사|의무\s*기록|보건\s*의료\s*정보|행정\s*직|사무\s*직|원무|시설\s*직|미화|보안\s*직|운전\s*원|응급\s*구조사"
    r"|언어\s*재활|연구\s*원|전공의|의사(?!\s*(?:소통|결정|록|표현))"
)
NEAR_JOB = 150


def multi_job(text: str) -> bool:
    """방사선사와 다른 직종을 한 공고에서 같이 뽑는가."""
    return bool(_RAD_JOB.search(text or "")) and bool(_OTHER_JOB.search(text or ""))


def other_job_span(text: str, start: int, end: int) -> bool:
    """text[start:end] 에 가장 가까운 직종 이름이 방사선사가 아닌 다른 직종이면 True."""
    best, other = NEAR_JOB + 1, False
    for rx, is_other in ((_RAD_JOB, False), (_OTHER_JOB, True)):
        for m in rx.finditer(text, max(0, start - NEAR_JOB), min(len(text), end + NEAR_JOB)):
            d = start - m.end() if m.end() <= start else (m.start() - end if m.start() >= end else 0)
            if d < best or (d == best and not is_other):
                best, other = d, is_other
    return other


def _grad_hits(text: str):
    multi = multi_job(text)
    for rx in (_GRAD_NO, _GRAD_MUST):
        for m in rx.finditer(text):
            if multi and other_job_span(text, m.start(), m.end()):
                continue
            yield m


def grad_ok(text: str) -> bool:
    """졸업(예정)자·면허 취득예정자도 지원할 수 있다고 적혀 있는가. 안 적혀 있으면 False."""
    text = re.sub(r"\s+", " ", (text or "").replace("（", "(").replace("）", ")"))
    text = _GRAD_DOC.sub(" ", text)
    return bool(_GRAD_YES.search(text)) and next(_grad_hits(text), None) is None

def grad_no(text: str) -> bool:
    """졸업(예정)자·면허 취득예정자는 지원할 수 없다고 적혀 있는가. 언급이 없으면 False(불가로 단정하지 않는다)."""
    text = re.sub(r"\s+", " ", (text or "").replace("（", "(").replace("）", ")"))
    text = _GRAD_DOC.sub(" ", text)
    return next(_grad_hits(text), None) is not None

_LIC_ONLY = re.compile(r"면허\s*(?:증\s*)?(?:를\s*)?(?:소지|보유|취득)\s*(?:한\s*)?자")


def license_only(text: str) -> bool:
    """'방사선사 면허 소지자'만 적혀 있는가(졸업예정 언급이 없는 경우)."""
    text = re.sub(r"\s+", " ", text or "")
    return bool(_LIC_ONLY.search(text)) and not grad_ok(text) and not grad_no(text)


# ── 근무 조건 한 줄(학점·계약기간·교대·콜): 화면의 '조건:' 줄에 붙는다. 확실한 표현만 읽고, 애매하면 비워 둔다 ──
_GPA = re.compile(r"(?:평점|학점|성적)[^■○●▪※]{0,25}?4\.([35])\s*(?:점\s*)?만점[^■○●▪※\d]{0,12}?([234]\.\d{1,2})\s*(?:점\s*)?이상")
_TERM_HEAD = r"(?:계약|근무|채용|고용)\s*기간\s*(?:은|:|：|-)?\s*"
_TERM_FROM = r"(?:채용|임용|입사)\s*(?:예정)?\s*(?:시|일)\s*(?:로?부터)?\s*"  # 표에서는 '계약기간' 글자와 값이 떨어져 있다
_TERM_DATE = re.compile(r"(?:" + _TERM_HEAD + r"[^■●▪※]{0,30}?|" + _TERM_FROM + r")[~∼～-]\s*(?:20|[‘’'`]\s*)(\d{2})\s*[.년-]\s*(\d{1,2})\s*[.월-]\s*(\d{1,2})")
_TERM_LEN = re.compile(r"(?:" + _TERM_HEAD + r"(?:" + _TERM_FROM + r"[~∼～-]?\s*)?|" + _TERM_FROM + r"[~∼～-]\s*)(최대\s*)?(?:약\s*)?(?:(\d)\s*년)?\s*(?:(\d{1,2})\s*개월)?(?!\s*(?:이상|미만|이내|전|후))")
_TERM_BARE = re.compile(r"계약직\s*\(?\s*(?:(\d)\s*년|(\d{1,2})\s*개월)(?!\s*(?:이상|미만|이내|차))")
_SHIFT = re.compile(r"([23])\s*교대")
_CALL = re.compile(r"on[\s-]*call|온\s*콜|콜\s*(?:대기|당직|근무)|call\s*당직|응급\s*콜", re.I)
_DUTY = re.compile(r"당직\s*(?:근무|전담|업무|있음|有|가능)|(?:월|한\s*달)\s*(?:에\s*)?(?:\d\s*[~∼-]?\s*\d?\s*(?:번|회)\s*)?당직|야간\s*\(?\s*당직")
_NIGHT = re.compile(r"방사선사\s*\(?\s*야간\s*전담|야간\s*전담\s*\)?\s*방사선사")
_NIGHT_SHIFT = re.compile(r"야간\s*(?:근무|조)\s*[:：]?\s*\(?\s*\d{1,2}\s*[:시]")  # 야간 근무 시간이 적혀 있을 때만
_WEEKEND = re.compile(r"주말\s*근무\s*[:：]?\s*월\s*(\d)(?:\s*[~∼-]\s*(\d))?\s*회")
_BIWEEKLY = re.compile(r"(?:토요일?|\(토\)|토)[^■○●▪※월]{0,25}?격주|격주\s*\(?\s*토")
_ANY_CAREER = re.compile(r"경력\s*(?:사항\s*)?[:：]?\s*(?:무관|관계\s*없음)|신입\s*(?:도\s*)?(?:지원\s*)?가능")


_EMP_LABEL = re.compile(r"(?:고용|채용|계약|근무)\s*(?:형태|구분|유형)\s*[:：•\-]?\s*(?:고용\s*형태\s*)?")
_EMP_FIRST = re.compile(r"[\s\[(<]*(?:정규직|무기\s*계약|공무직|계약직|기간제|기간직|비정규직|임시직|촉탁|파트|시간제|아르바이트|프리랜서|기간의\s*정함이)")
_CONVERT = re.compile(r"정규직\s*(?:으?로\s*)?(?:채용\s*)?(?:전환|검토|기회|심사)|(?:전환|평가)\s*(?:후|시|을 통한)?\s*정규직")


def read_emp(head: str, body: str) -> str:
    """상세 페이지에서 고용형태를 읽는다. '고용형태' 칸이 먼저고, 없으면 본문에 한 가지만 적혀 있을 때만 쓴다."""
    for text, whole in ((head, True), (body, False)):  # 사이트의 칸은 공고 전체에 걸린다
        text = re.sub(r"\s+", " ", text or "")
        multi = not whole and multi_job(text)
        for m in _EMP_LABEL.finditer(text):
            tail = text[m.end():m.end() + 24]
            if not _EMP_FIRST.match(tail) or (multi and other_job_span(text, m.start(), m.end())):
                continue
            tail = re.split(r"\s(?:급여|경력|학력|근무|직급|모집|※|•)", tail.strip())[0]
            kind = site_employment(re.sub(r"\([^)]*(?:\)|$)", " ", tail))
            if kind:
                return kind
    full = re.sub(r"\s+", " ", body or "")
    text = _CONVERT.sub(" ", full)
    kinds = set()
    multi = multi_job(text)
    for m in re.finditer(r"정규직(?!원(?:과|들))|무기\s*계약직|공무직|계약직|기간제(?!\s*[·․]?\s*(?:근로자\s*법|파견|근로자\s*보호))|기간직|촉탁직", text):
        if not (multi and other_job_span(text, m.start(), m.end())):
            kinds.add(site_employment(m.group(0)))
    if len(kinds) == 1:
        return kinds.pop()
    # '1년 후 평가를 거쳐 정규직 전환 기회'는 지금은 계약직이라는 뜻이다
    if not kinds and any(re.search(r"계약|연장|인턴|평가|\d\s*년|개월", full[max(0, m.start() - 40):m.start()]) for m in _CONVERT.finditer(full)):
        return "계약직"
    return ""


def auto_req(req: Optional[str]) -> bool:
    """req 가 프로그램이 쓴 문구인가(비어 있거나 정해진 문구). 사람이 원문을 보고 적은 것이면 False."""
    return not req or bool(re.search(r"원문(?:도|에서)?\s*확인|^공고 경력란:|^방사선사 지원자격:|^경력 보유자 필요$", req))


def work_terms(text: str) -> str:
    """본문에서 확실히 읽히는 근무 조건만 ' · '로 이어 돌려준다. 여러 직종 공고는 방사선사 칸에 붙은 것만 본다."""
    text = re.sub(r"\s+", " ", text or "")
    multi = multi_job(text)

    def other_row(start: int) -> bool:
        """표에서 이 값 바로 앞에 나온 직종이 다른 직종인가(값 뒤에 다음 줄의 '방사선사'가 붙어 있을 수 있다)."""
        head = text[max(0, start - NEAR_JOB):start]
        rad = max((m.end() for m in _RAD_JOB.finditer(head)), default=-1)
        return max((m.end() for m in _OTHER_JOB.finditer(head)), default=-1) > rad

    def first(rx: "re.Pattern[str]"):
        for m in rx.finditer(text):
            if not any(m.groups()) and rx in (_TERM_LEN, _TERM_BARE):
                continue
            tail = text[m.end():m.end() + 14]
            if re.search(r"^[^■○●▪•※,]{0,9}우대|^\s*(?:은|는|이|근무|업무)?\s*(?:없|無|면제|안\s*함)|^\s*(?:근무)?\s*(?:또는|or\b|혹은)|^\s*(?:근무)?\s*(?:자에게|부서)", tail):
                continue
            if multi and (other_job_span(text, m.start(), m.end())
                          or (rx in (_TERM_DATE, _TERM_LEN, _TERM_BARE) and other_row(m.start()))):
                continue
            return m
        return None

    def length(years: Optional[str], months: Optional[str]) -> str:
        total = int(years or 0) * 12 + int(months or 0)
        return " ".join(x for x in (f"{total // 12}년" if total >= 12 else "", f"{total % 12}개월" if total % 12 else "") if x)

    out: List[str] = []
    m = first(_GPA)
    if m:
        out.append(f"학점 {m.group(2)}/4.{m.group(1)} 이상 필수")
    if first(_ANY_CAREER):
        out.append("경력 무관")
    m = first(_TERM_DATE)
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31:
        out.append(f"~20{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}")
    else:
        m = first(_TERM_LEN)
        if m and (m.group(2) or m.group(3)):
            out.append(f"계약 {'최대 ' if m.group(1) else ''}{length(m.group(2), m.group(3))}")
        else:
            m = first(_TERM_BARE)
            # 정규직과 계약직을 함께 적었거나 기간이 여러 가지면 어느 쪽인지 알 수 없어 비워 둔다
            kinds = {x.groups() for x in _TERM_BARE.finditer(text) if any(x.groups())}
            both = m and (re.search(r"정규직\s*(?:\([^)]*\))?\s*,\s*$", text[:m.start()])
                          or re.match(r"\s*(?:\([^)]*\))?\s*,\s*정규직(?!\s*전환)", text[m.end():]))
            if m and not both and len(kinds) == 1:
                out.append(f"계약 {length(m.group(1), m.group(2))}")
    if first(_NIGHT):
        out.append("야간전담")
    m = first(_SHIFT)
    if m:
        out.append(f"{m.group(1)}교대")
    elif not first(_NIGHT) and first(_NIGHT_SHIFT):
        out.append("야간 근무 있음")
    if first(_CALL):
        out.append("콜 근무 있음")
    elif first(_DUTY):
        out.append("당직 있음")
    m = first(_WEEKEND)
    if m:
        out.append(f"주말 근무 월 {m.group(1)}{'~' + m.group(2) if m.group(2) else ''}회")
    if first(_BIWEEKLY):
        out.append("토요일 격주")
    return " · ".join(out)


_SECTION = re.compile(r"응시\s*자격|지원\s*자격|자격\s*요건|자격\s*조건|필수\s*(?:사항|조건)|\[필수\]")
_EXP = re.compile(
    r"(?:\d{3}\s*병상[^.■○●▪]{0,40}?)?"
    r"(?:(?:\d+\s*(?:년|개월)\s*이상)[^.,■○●▪]{0,15}?(?:경력|경험)(?:자|이\s*있는\s*자)?"
    r"|(?:경력|경험)\s*(?:기간)?\s*\d+\s*(?:년|개월)\s*이상(?:인\s*자|자)?"
    r"|경력\s*(?:보유|소지)\s*자)"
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
    # 그림 파일 이름에 한글·공백이 있으면 그대로는 요청할 수 없다(이미 인코딩된 %는 그대로 둔다)
    url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%~")
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS)
    with urllib.request.urlopen(req, timeout=8, context=SSL_CTX) as resp:
        return resp.read(8_000_000)


def image_urls(raw: str, base: str) -> List[str]:
    """본문 이미지 주소. recruiter.co.kr 은 textarea 안의 본문만 본다."""
    m = re.search(r'<textarea[^>]*id="jobnoticeContents"[^>]*>(.*?)</textarea>', raw, re.S)
    body = htmllib.unescape(m.group(1)) if m else raw
    out: List[str] = []
    for src in re.findall(r'<img[^>]+src=["\']([^"\']+)', body, re.I):
        if src.startswith("data:image/"):  # 본문에 통째로 넣은 그림
            out.append(re.sub(r"\s+", "", htmllib.unescape(src)))
            continue
        url = urllib.parse.urljoin(base, htmllib.unescape(src))
        if url.startswith("http") and url not in out and not re.search(
                r"logo|icon|btn|banner|\.svg|\.gif|/skin/|/common/|/builder/|youtube\.com", url, re.I):
            out.append(url)
    # 게시글에 올린 그림을 먼저 읽는다(홈페이지 장식이 앞에 많으면 본문 그림까지 못 간다)
    return sorted(out, key=lambda u: not re.search(r"upload|userfile|editor|attach|namo|dext|board|bbs", u, re.I))


def vision_ocr_binary() -> str:
    """맥에서는 내장 문자인식(Vision)이 tesseract 보다 정확하고 빠르다. 처음 한 번만 빌드한다."""
    if sys.platform != "darwin":
        return ""
    source = Path(__file__).resolve().parent / "native" / "ocr.swift"
    try:
        name = f"ocr-{hashlib.sha1(source.read_bytes()).hexdigest()[:10]}"
        binary = Path.home() / "Library" / "Caches" / "rad-tracker" / name
        if not binary.exists():
            if subprocess.run(["xcode-select", "-p"], capture_output=True, timeout=10).returncode != 0:
                return ""
            binary.parent.mkdir(parents=True, exist_ok=True)
            built = binary.with_suffix(f".{os.getpid()}")
            subprocess.run(["swiftc", "-O", str(source), "-o", str(built)], capture_output=True, timeout=80, check=True)
            os.replace(built, binary)
        return str(binary)
    except Exception as e:
        print(f"[eligibility vision] {e}")
        return ""


def ocr_images(urls: List[str], getter: Callable[[str], bytes] = fetch_bytes, max_images: int = 4) -> str:
    """큰 이미지만 읽는다(맥은 Vision, 서버는 tesseract). 둘 다 없으면 빈 문자열."""
    vision = vision_ocr_binary()
    if not vision and not shutil.which("tesseract"):
        return ""
    command = [vision] if vision else ["tesseract", "stdin", "stdout", "-l", "kor+eng", "--psm", "6"]
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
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
            res = subprocess.run(command, input=blob, capture_output=True, timeout=30, check=False)
            texts.append(res.stdout.decode("utf-8", "replace"))
        except Exception as e:
            print(f"[eligibility ocr] {e}")
    return re.sub(r"\s+", " ", " ".join(texts)).strip()


_TIME = r"\s*일?\.?\s*(?:\([월화수목금토일](?:요일)?\))?[\s,(]*(?:(자정)|(오전|오후)?\s*(\d{1,2})\s*(?::\s*(\d{2})|시(?:\s*(\d{1,2})\s*분)?))"


def parse_time(text: str, deadline: str) -> str:
    """마감 날짜 바로 뒤에 적힌 시각만 읽는다. 없으면 빈 문자열."""
    m = re.match(r"20(\d\d)-(\d\d)-(\d\d)$", deadline or "")
    if not m or deadline >= "2090":
        return ""
    mon, day = int(m.group(2)), int(m.group(3))
    # 공백이 길게 이어지면 아래 패턴의 \s* 여러 개가 겹쳐 정규식이 사실상 멈춘다(실제로 수집이 15분 제한에 걸림)
    text = re.sub(r"\s+", " ", text)
    pat = rf"(?<![\d:])0?{mon}\s*[.\-/월]\s*0?{day}(?!\d)" + _TIME
    found = re.search(pat, text)
    if not found:
        return ""
    midnight, ampm, hh, mm1, mm2 = found.groups()
    if midnight:
        return "23:59"
    # "1.5.(화) 09:00 ~ 18:00" 은 접수 시간 범위라 끝 시각이 마감이다
    tail = re.match(r"\s*(?:부터\s*[~∼～\-–]?|[~∼～\-–])\s*(오전|오후)?\s*(\d{1,2})\s*(?::\s*(\d{2})|시(?:\s*(\d{1,2})\s*분)?)", text[found.end():])
    if tail:
        ampm, hh, mm1, mm2 = tail.groups()
    hour, minute = int(hh), int(mm1 or mm2 or 0)
    if ampm == "오후" and hour < 12:
        hour += 12
    if (hour, minute) == (24, 0):
        return "23:59"
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else ""


def parse_period_end(text: str) -> str:
    m = re.search(r"접수\s*기간[^~∼]{0,60}[~∼]\s*(20\d\d)\s*[.\-년]\s*(\d{1,2})\s*[.\-월]\s*(\d{1,2})", text)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    # Handle omitted end year like "접수기간: 2026.12.21 ~ 12.28" or "2026.12.28 ~ 01.05"
    m2 = re.search(
        r"접수\s*기간[^2]{0,30}(20\d\d)\s*[.\-년]\s*(\d{1,2})\s*[.\-월]\s*(\d{1,2})[^~∼]{0,25}[~∼]\s*(\d{1,2})\s*[.\-월]\s*(\d{1,2})",
        text,
    )
    if m2:
        sy, sm, em, ed = int(m2.group(1)), int(m2.group(2)), int(m2.group(4)), int(m2.group(5))
        ey = sy + 1 if em < sm else sy
        try:
            return dt.date(ey, em, ed).isoformat()
        except ValueError:
            return ""
    # 끝 날짜만 적은 공고: "접수기간 : 2027.01.04.(월) 12:00 까지"
    m3 = re.search(r"접수\s*기간\s*[:：]?\s*(20\d\d)\s*[.\-년]\s*(\d{1,2})\s*[.\-월]\s*(\d{1,2})(?!\d)[^~∼]{0,25}?까지", text)
    if m3:
        try:
            return dt.date(*(int(x) for x in m3.groups())).isoformat()
        except ValueError:
            return ""
    return ""


_DL_KEY = re.compile(r"(?:접\s*수|제\s*출|모\s*집|지\s*원|공\s*고|응시\s*원서)\s*(?:기\s*간|기\s*한|마\s*감)|원서\s*접수|서류\s*접수|마감\s*일")
_DL_DATE = re.compile(
    r"(?<![\d:])(?:(20\d\d)\s*[.\-/년]\s*|\d\d\s*[.]\s*(?=\d))?(1[0-2]|0?[1-9])\s*[.\-/월]\s*(3[01]|[12]\d|0?[1-9])(?!\d)(?!\s*차)"
)


def parse_image_deadline(text: str, posted: str) -> str:
    """그림에서 읽은 글의 접수 마감일. 오독이 잦으니 애매하면 비워 둔다.
    접수기간 근처의 끝 날짜만 보고, 게시일부터 90일 안이어야 하며, 후보가 갈리면 버린다."""
    try:
        base = dt.date.fromisoformat(posted[:10])
    except ValueError:
        return ""
    found = set()
    for key in _DL_KEY.finditer(text):
        seg = text[key.end():key.end() + 100]
        dates = list(_DL_DATE.finditer(seg))
        tilde = re.search(r"[~∼〜～]|부터", seg)
        if tilde:
            pick = next((d for d in dates if d.start() >= tilde.start()), None)
        else:
            pick = dates[0] if len(dates) == 1 and "까지" in seg[dates[0].end():dates[0].end() + 40] else None
        if not pick:
            continue
        try:
            day = dt.date(int(pick.group(1) or base.year), int(pick.group(2)), int(pick.group(3)))
            if not pick.group(1) and day < base:
                day = day.replace(year=day.year + 1)
        except ValueError:
            continue
        if base <= day <= base + dt.timedelta(days=90):
            found.add(day.isoformat())
    return found.pop() if len(found) == 1 else ""


def fill_image_deadline(entry: Dict[str, Any], text: str, posted: str) -> None:
    deadline = parse_image_deadline(text, posted)
    if deadline:
        entry.update({"deadline": deadline, "dl_ocr": True, "time": parse_time(text, deadline), "tv": TIME_VER})
    else:
        entry[DL_TRIES_KEY] = entry.get(DL_TRIES_KEY, 0) + 1


def site_time(raw: str, deadline: str) -> str:
    """잡코리아처럼 페이지 안 데이터에 마감 시각이 있는 경우."""
    if not deadline or deadline >= "2090":
        return ""
    m = re.search(r'(?:applicationEndAt|validThrough)\\?"?\s*:\s*\\?"' + re.escape(deadline) + r"T(\d\d:\d\d)", raw)
    return m.group(1) if m else ""


def medijob_time(raw: str, deadline: str) -> str:
    """메디잡 온라인 접수는 마감일 24시에 닫힌다(페이지의 남은시간 계산 기준)."""
    if not deadline or deadline >= "2090" or "메디잡 온라인 접수" not in raw:
        return ""
    return "23:59" if f'calcRecDeadline("{deadline.replace("-", "")}000000")' in raw else ""


def _norm_site_hm(raw: str) -> str:
    """'24:00'/'24시' -> '23:59', '9:00'/'9시' -> '09:00'."""
    s = (raw or "").strip()
    m = re.match(r"^(\d{1,2}):(\d{2})$", s)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
        if hh == 24 and mm == 0:
            return "23:59"
        return f"{hh:02d}:{mm:02d}" if 0 <= hh <= 23 and 0 <= mm <= 59 else ""
    m2 = re.match(r"^(\d{1,2})시$", s)
    if m2:
        hh = int(m2.group(1))
        if hh == 24:
            return "23:59"
        return f"{hh:02d}:00" if 0 <= hh <= 23 else ""
    return ""


def _work24_fetch_url(url: str) -> str:
    """고용24 상세 URL에 infoTypeGroup 이 빠져 있으면 복원한다(알 수 없는 숫자 ID는 빈 문자열)."""
    if "work24" not in url:
        return url
    if "infoTypeGroup=" in url:
        return url
    m = re.search(r"wantedAuthNo=([A-Z0-9]+)", url)
    if not m:
        return ""
    auth = m.group(1)
    if auth[:1].isalpha():
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}infoTypeGroup=tb_workinfoworknet"
    return ""


def site_dates(page: str, url: str, today: str) -> Dict[str, Any]:
    """채용사이트(사람인·잡코리아·메디잡·인크루트·널스잡·고용24) 상세 페이지의 마감일·시각·조기마감.
    목록에서 읽은 날짜보다 우선한다. 페이지에 없는 값은 넣지 않는다(추측하지 않는다)."""
    host = urllib.parse.urlsplit(url).netloc
    day, hm, closed = "", "", False
    if "jobkorea" in host:
        m = re.search(r'(?:applicationEndAt|validThrough)[^0-9a-z]{0,12}(20\d\d-\d\d-\d\d)T(\d\d:\d\d)', page)
        if m:
            day, hm = m.group(1), m.group(2)
        else:  # 외부 공고(/Ext)는 화면 글자에만 마감일이 있다
            m = re.search(r"마감일\s*(20\d\d)[.\-/](\d\d)[.\-/](\d\d)(?!\d)", page_text(page))
            if m:
                day = "-".join(m.groups())
        closed = bool(re.search(r"접수기간\s*[∙·]?\s*방법\s*(?:마감일은[^.]{0,60}있습니다\.?\s*)?마감되었습니다", page_text(page)))
    elif "saramin" in host:
        meta = re.search(r'<meta name="description" content="[^"]*?마감일:\s*([^,"]+)', page)
        value = meta.group(1).strip() if meta else ""
        if value.startswith("채용시") or value.startswith("상시"):
            day = "2099-12-31"
        elif re.match(r"20\d\d-\d\d-\d\d$", value):
            day = value
        if "2000" < day < "2090":
            m = re.search(r"마감일\s*" + day.replace("-", r"\.") + r"\s*(\d\d:\d\d)", page_text(page))
            hm = m.group(1) if m else ""
    elif "medijob" in host:
        txt = page_text(page)
        idx = txt.rfind("접수기간/방법")
        sec = txt[idx:idx + 280] if idx >= 0 else txt
        closed = bool(re.search(r"마감된\s*(?:채용)?공고|접수가?\s*마감되었|채용이?\s*마감되었", sec))
        m = re.search(r"마감일\s*(20\d\d)[.\-/](\d\d)[.\-/](\d\d)(?:\s*\([월화수목금토일]\))?(?:\s*(\d{1,2}:\d{2}))?", sec)
        if m:
            day = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
            hm = _norm_site_hm(m.group(4) or "") or medijob_time(page, day)
        elif re.search(r"마감일\s*(?:채용\s*시\s*마감|채용시까지|상시)|남은시간\s*채용\s*시\s*마감", sec):
            day = "2099-12-31"
    elif "incruit" in host:
        txt = page_text(page)
        idx = txt.rfind("접수기간 및 방법")
        sec = txt[idx:idx + 280] if idx >= 0 else txt
        closed = bool(re.search(r"마감된\s*(?:채용)?공고|접수가?\s*마감되었|채용이?\s*마감되었", sec))
        m = re.search(r"마감(?:일)?\s*(20\d\d)[.\-/](\d\d)[.\-/](\d\d)(?:\s*\([월화수목금토일]\))?(?:\s*(\d{1,2}:\d{2}))?", sec)
        if m:
            day = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
            hm = _norm_site_hm(m.group(4) or "")
        elif re.search(r"채용\s*시\s*마감|채용시까지|상시\s*채용", sec):
            day = "2099-12-31"
    elif "nursejob" in host:
        txt = page_text(page)
        idx = txt.rfind("접수기간/방법")
        sec = txt[idx:idx + 280] if idx >= 0 else txt
        closed = bool(re.search(r"마감된\s*(?:채용)?공고|접수가?\s*마감되었|채용이?\s*마감되었", sec))
        m = re.search(r"마감일\s*(20\d\d)[.\-/](\d\d)[.\-/](\d\d)(?:\s*\([월화수목금토일]\))?(?:\s*(\d{1,2}:\d{2}))?", sec)
        if m:
            day = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
            hm = _norm_site_hm(m.group(4) or "")
        elif re.search(r"채용\s*시\s*마감|별도의\s*마감일이\s*없|채용시까지|상시", sec):
            day = "2099-12-31"
    elif "work24" in host:
        if "구인정보를 확인할 수 없습니다" in page or (len(page) < 5000 and '<form id="frm"' in page):
            return {}
        txt = page_text(page)
        closed = bool(re.search(r"접수\s*마감일이\s*지난|마감된\s*채용공고입니다|공고가\s*마감되었", txt))
        m = re.search(
            r"접수\s*마감일\s*(20\d\d)[.\-/](\d\d)[.\-/](\d\d)(?:\s*\([월화수목금토일]\))?(?:\s*(\d{1,2}:\d{2}|\d{1,2}시))?",
            txt,
        ) or re.search(
            r"접수\s*기간\s*20\d\d[.\-/]\d\d[.\-/]\d\d(?:\s*\([월화수목금토일]\))?\s*~\s*(20\d\d)[.\-/](\d\d)[.\-/](\d\d)(?:\s*\([월화수목금토일]\))?(?:\s*(\d{1,2}:\d{2}|\d{1,2}시))?",
            txt,
        )
        if m:
            day = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
            hm = _norm_site_hm(m.group(4) or "")
        elif re.search(r"접수\s*(?:마감일|기간)\s*(?:20\d\d[.\-/]\d\d[.\-/]\d\d(?:\s*\([월화수목금토일]\))?\s*~?\s*)?(?:채용\s*시\s*까지|채용\s*시\s*마감|상시)", txt):
            day = "2099-12-31"
    else:
        return {}
    if day and day < "2090":
        try:
            if (dt.date.fromisoformat(day) - dt.date.fromisoformat(today)).days > 180:
                day, hm = "2099-12-31", ""  # 채용시까지 받는 공고에 먼 날짜가 적혀 있다
        except ValueError:
            day, hm = "", ""
    out: Dict[str, Any] = {}
    if day:
        out["sdl"] = day
    if hm and day < "2090":
        # 23:59 는 사이트가 날짜만 받을 때 붙이는 기본값이라 따로 표시한다
        out.update({"time": hm, "time_site": hm == "23:59"})
    if closed:
        out["site_closed"] = True
    return out


def apply_site_dates(jobs: List[Dict[str, Any]], entries: Dict[str, Any]) -> None:
    """확인한 상세 페이지의 날짜를 공고에 덮어쓴다. 확인한 주소와 같은 공고만(병원 공식 공고는 건드리지 않는다)."""
    for j in jobs:
        e = entries.get(j.get("id")) or {}
        if not e.get("su") or e["su"] != j.get("url"):
            continue
        if "sd_for" in e and (j.get("deadline") or "") not in ("", e["sd_for"], e.get("sdl")):
            continue  # 확인한 뒤에 목록 날짜가 바뀌었다(연장·단축). 새 날짜를 쓰고 상세를 다시 확인한다
        if e.get("sdl"):
            j["deadline"] = e["sdl"]
        if e.get("site_closed"):
            j["closed"] = True


_ROLL = re.compile(r"채용\s*(?:(?:완료\s*)?시\s*(?:까지|마감|조기\s*마감)|될\s*때\s*까지)")


def rolling_close(text: str) -> bool:
    """'채용 시 마감'처럼 마감일 전에도 닫힐 수 있는 공고."""
    return bool(_ROLL.search(text or ""))


def find_time(info: Dict[str, str], deadline: str) -> Dict[str, Any]:
    """본문 → 페이지 머리글 → 페이지 데이터 순서로 마감 시각을 찾는다."""
    found = parse_time(info.get("body", ""), deadline) or parse_time(info.get("head", ""), deadline)
    if found:
        return {"time": found, "tv": TIME_VER, "td": deadline}
    found = site_time(info.get("page", ""), deadline) or medijob_time(info.get("page", ""), deadline)
    roll = {"roll": True} if not found and rolling_close(info.get("body", "")) else {}
    return {"time": found, "tv": TIME_VER, "td": deadline, **roll, **({"time_site": True} if found else {})}


def _keep_time(entry: Dict[str, Any], old: Optional[Dict[str, Any]]) -> None:
    """이미 읽은 마감 시각은 다시 읽기에 실패해도 지우지 않는다."""
    if old and old.get("time") and not entry.get("time"):
        entry["time"] = old["time"]


def classify_ocr(text: str, title: str = "") -> Optional[Dict[str, Any]]:
    """이미지 판독 결과는 오타가 많아서, 조건이 보일 때만 제외 표시한다."""
    if len(text) < 100:
        return None
    result = classify(text, title)
    if result["block"]:
        return {"req": result["req"] + " (이미지 자동 판독)", "block": True}
    bed = _BED.search(text)
    if bed and multi_job(text) and other_job_span(text, bed.start(), bed.end()):
        bed = None
    if bed:
        return {"req": f"{bed.group(1)}병상 이상 병원 경력 조건 (이미지 자동 판독, 원문 확인)", "block": True}
    return {"req": "이미지 공고 — 원문에서 확인 필요", "block": False}


_RAD_ROW = re.compile(r"방사선사\s*면허(?:증)?\s*(?:를\s*)?(?:소지|취득)(?:한)?\s*(?:자|후)")
_RAD_EXP = re.compile(
    r"^\s*(?:로서|로써|로|이며|이면서|이고|,|및)?[^■○●▪\[\]]{0,30}?"
    r"(?:(?:경력|경험)[^■○●▪\[\].]{0,10}?(\d+\s*(?:년|개월))\s*이상"
    r"|(\d+\s*(?:년|개월))\s*이상[^■○●▪\[\].]{0,25}?(?:경력|경험))"
)


def radiographer_career(text: str) -> Optional[Dict[str, Any]]:
    """"방사선사 면허 소지자로서 … N개월 이상" 처럼 방사선사 칸에 직접 붙은 경력 조건.
    제목이 '신입'이어도 방사선사 칸만 경력을 요구하는 통합 공고가 있다."""
    rows, need = 0, []
    for m in _RAD_ROW.finditer(text):
        tail = re.split(r"면허|[■○●▪\[\]]", text[m.end():m.end() + 80])[0]
        rows += 1
        found = _RAD_EXP.match(tail)
        if found and "우대" not in tail[:found.end() + 12] and not _BOTH_OK.search(tail[:found.end()]):
            need.append(found.group(1) or found.group(2))
    if not need:
        return None
    if len(need) == rows:
        return {"req": f"방사선사 지원자격: {need[0]} 이상 경력 필수", "block": True}
    return {"req": f"방사선사 일부 분야는 {need[0]} 이상 경력 필요 (원문 확인)", "block": False}


_BOTH_OK = re.compile(r"신입\s*(?:및|또는|/|·|,|&|or)\s*경력|경력(?:직|자)?\s*(?:및|또는|/|·|,|&|or)\s*신입")


def classify(text: str, title: str = "") -> Dict[str, Any]:
    start = _SECTION.search(text)
    conds: List[str] = []
    if "국가유공자" in title and "채용" in title:
        conds.append("국가유공자 등 취업지원 대상자만")
    rad = None if _BOTH_OK.search(title) and not multi_job(text) else radiographer_career(text)
    if rad:
        return {"req": " · ".join(conds + [rad["req"]]), "block": rad["block"] or bool(conds)}
    if _BOTH_OK.search(title) or (start and _BOTH_OK.search(text[start.start():start.start() + 400])):
        return {"req": " · ".join(conds) or "신입·경력 모두 모집 (원문도 확인)", "block": bool(conds)}
    if not start or not re.search(r"면허|자격증", text[start.start():start.start() + 1200]):
        return {"req": " · ".join(conds) or UNKNOWN, "block": bool(conds)}
    area = text[start.start():start.start() + 1200]
    multi = multi_job(text)
    other_only = False
    for m in _EXP.finditer(area):
        if multi and other_job_span(area, m.start(), m.end()):  # 간호사 등 다른 직종 칸의 경력 조건
            other_only = True
            continue
        before = area[:m.start()]
        last_pref = max((x.end() for x in _PREFER.finditer(before)), default=-1)
        last_req = max((x.end() for x in _REQUIRE.finditer(before)), default=-1)
        if last_pref > last_req or _AFTER_PREF.match(area[m.end():m.end() + 20]):
            continue
        conds.append(m.group(0).strip() + " 필요")
        break
    if conds:
        return {"req": " · ".join(conds), "block": True}
    if other_only:
        return {"req": "다른 직종만 경력 조건 있음, 방사선사 칸은 안 보임 (원문도 확인)", "block": False}
    return {"req": "필수 경력 조건 안 보임 (원문도 확인)", "block": False}


# ── 수집 사이트(일반종합) 공고: 사이트가 주는 "경력" 칸 + 본문 ──────────────
_NEW_OK = re.compile(
    r"신입\s*(?:및|/|·|,|&|or|또는)\s*[^ ]{0,10}\s?경력|경력(?:직|자)?\s*(?:및|/|·|,|&|또는)\s*신입"
    r"|신입\s*(?:도\s*)?(?:지원\s*)?(?:가능|환영|채용|모집)|신입\s*\(|신규\s*(?:졸업|면허)[^.]{0,10}(?:가능|환영)"
    r"|신규\s*지원|졸업\s*예정자[^.]{0,8}지원\s*가능|경력\s*(?::\s*)?무관"
)
_PREF_YEARS = re.compile(r"경력\s*자?\s*우대|우대[^■○●▪]{0,25}?경력\s*\d+\s*(?:년|개월)")


def classify_agg(career: str, body: str) -> Dict[str, Any]:
    """잘못 거르지 않는 쪽으로: 본문에 신입 가능 표현이 있으면 제외하지 않는다."""
    career = re.sub(r"\s+", " ", career or "").strip()
    newcomer = bool(_NEW_OK.search(body))
    if career.startswith("경력") and "무관" not in career and "신입" not in career:
        label = f"공고 경력란: {career}"
        if newcomer:
            return {"req": f"{label}, 본문엔 신입 가능 표현 있음 (원문 확인)", "block": False}
        if _PREF_YEARS.search(body):
            return {"req": f"{label}, 본문엔 우대로 표기 (원문 확인)", "block": False}
        return {"req": label, "block": True}
    multi = multi_job(body)
    if not newcomer or career == "":
        for start in _SECTION.finditer(body):
            area = body[start.start():start.start() + 400]
            for m in _EXP.finditer(area):
                if multi and other_job_span(area, m.start(), m.end()):  # 간호사 등 다른 직종 칸의 조건
                    continue
                before = area[:m.start()]
                pref = max((x.end() for x in _PREFER.finditer(before)), default=-1)
                req = max((x.end() for x in _REQUIRE.finditer(before)), default=-1)
                if pref > req or _AFTER_PREF.match(area[m.end():m.end() + 20]) or newcomer:
                    continue
                return {"req": m.group(0).strip() + " 필요", "block": True}
    bed = _BED.search(body)
    if bed and multi and other_job_span(body, bed.start(), bed.end()):
        bed = None
    if bed and not newcomer and "우대" not in body[bed.start():bed.end() + 20]:
        return {"req": f"{bed.group(1)}병상 이상 병원 경력 조건 (원문 확인)", "block": True}
    if not career:
        return {"req": UNKNOWN, "block": False}
    return {"req": f"공고 경력란: {career}", "block": False}


def _work24_careers(getter_post: Optional[Callable] = None) -> Dict[str, str]:
    """고용24 상세는 비어 있어서, 검색 목록의 경력 칸을 읽는다."""
    out: Dict[str, str] = {}
    for page in ("1", "2", "3"):
        form = {
            "srcKeyword": "방사선사", "keyword": "방사선사", "keywordWantedTitle": "Y",
            "keywordBusiNm": "Y", "keywordJobCont": "Y", "keywordStaAreaNm": "Y",
            "currentPageNo": page, "pageIndex": page, "resultCnt": "50",
            "sortField": "DATE", "sortOrderBy": "DESC", "codeDepth1Info": "11000", "keywordFlag": "Y",
        }
        url = "https://www.work24.go.kr/wk/a/b/1200/retriveDtlEmpSrchList.do"
        try:
            text = fetch(url, method="POST", form_data=form, headers={"Referer": url}, timeout=15, retries=1).text
        except Exception as e:
            print(f"[eligibility work24] {e}")
            continue
        for row in re.findall(r'<tr\s+id="list\d+"[^>]*>.*?</tr>', text, re.S):
            auth = re.search(r"wantedAuthNo=([A-Z0-9]+)", row)
            career = re.search(r"경력\s*무관|신입\s*/\s*경력|신입|경력\s*\d+\s*(?:년|개월)(?:\s*이상)?", page_text(row))
            if auth and career:
                out[auth.group(1)] = career.group(0)
    return out


def agg_detail(url: str, getter: Callable[[str], str]) -> Optional[Dict[str, str]]:
    """수집 사이트별로 (경력 칸, 본문 평문, 본문 HTML). 모르는 사이트는 None."""
    host = urllib.parse.urlsplit(url).netloc
    if "saramin" in host:
        m_rec = re.search(r"rec_idx=(\d+)", url)
        if not m_rec:
            return None
        rec = m_rec.group(1)
        page = getter(f"https://www.saramin.co.kr/zf_user/jobs/view?rec_idx={rec}")
        raw = getter(f"https://www.saramin.co.kr/zf_user/jobs/relay/view-detail?rec_idx={rec}&rec_seq=0")
        m = re.search(r'name="description" content="[^"]*?경력:\s*([^,"]+)', page)
        return {"career": m.group(1) if m else "", "body": page_text(raw), "raw": raw,
                "head": page_text(page), "page": page}
    if "jobkorea" in host:
        m_gno = re.search(r"GI_Read/(\d+)", url)
        if not m_gno or "/Ext" in url:  # 외부 공고는 잡코리아에 본문이 없다
            return None
        gno = m_gno.group(1)
        page = getter(f"https://www.jobkorea.co.kr/Recruit/GI_Read/{gno}")
        raw = getter(f"https://www.jobkorea.co.kr/Recruit/GI_Read_Comt_Ifrm?Gno={gno}")
        m = re.search(r'name="description" content="[^"]*?경력\s*:\s*([^,"]+)', page)
        return {"career": m.group(1) if m else "", "body": page_text(raw), "raw": raw,
                "head": page_text(page), "page": page}
    if any(k in host for k in ("medijob", "nursejob", "incruit")):
        raw = getter(url)
        text = page_text(raw)
        m = re.search(r"(?<!\S)경력 (.{1,20}?) (?:학력|근무지역)", text)
        career = m.group(1).strip() if m else ""
        if career and not career.startswith(("경력", "신입")):
            career = "경력무관" if career == "무관" else f"경력 {career}"
        start, end = 0, len(text)
        if "medijob" in host:
            a, b = text.find("병원정보 지원자 현황"), text.find("접수기간/방법 남은시간")
            start, end = max(a, 0), b if b > 0 else end
        elif "nursejob" in host:
            a, b = text.find("모집분야 및 지원자격"), text.find("구직자 현황 통계")
            start, end = max(a, 0), b if b > 0 else end
        else:
            a, b = text.find("상세내용"), text.find("접수기간 및 방법")
            start, end = max(a, 0), b if b > 0 else end
        return {"career": career, "body": text[start:end], "raw": raw, "head": text, "page": raw}
    return None


def _get_page(url: str) -> str:
    if has_reader(url) and "uuhrecruit" not in url:
        return detail_html(url)
    if "recruiter.co.kr/app/" in url:
        from src.adapters.platforms import recruiter_page

        return recruiter_page(url, timeout=8)
    if "work24.go.kr" in url:
        return fetch(
            url,
            headers={"Referer": "https://www.work24.go.kr/wk/a/b/1200/retriveDtlEmpSrchList.do"},
            timeout=12,
            retries=0,
        ).text
    return fetch(url, timeout=8, retries=0).text


def update_eligibility(
    jobs: List[Dict[str, Any]],
    *,
    limit: int = 15,
    path: Path = PATH,
    getter: Optional[Callable[[str], str]] = None,
    image_getter: Callable[[str], bytes] = fetch_bytes,
    today: str = "",
    budget_sec: float = 120,
    prune: bool = True,
) -> int:
    """아직 없는 공고만 최대 limit 건 읽는다. 다음 실행에서 이어서 채워진다.

    prune=False: 공고 일부만 넘길 때. 목록에 없는 공고의 기록을 지우지 않는다."""
    getter = getter or _get_page
    data = load_json(path, {"jobs": {}})
    entries: Dict[str, Any] = data.get("jobs") or {}
    data["jobs"] = entries
    # 지난 실행이 이 공고를 읽다가 멈춰 강제로 끝났으면 기록해 두고, 반복되면 건너뛴다
    stuck: Dict[str, int] = data.get("stuck") or {}
    data["stuck"] = stuck
    prev = data.pop("inflight", None)
    if prev:
        stuck[prev] = stuck.get(prev, 0) + 1
        print(f"[eligibility] 지난번에 읽다 멈춘 공고: {prev} ({stuck[prev]}회)")

    def begin(jid: Any) -> None:
        """읽기 시작 전에 표시해 둔다. 중간에 강제 종료돼도 다음 실행이 알 수 있게."""
        data["inflight"] = jid
        save_json(path, data)

    def finish() -> None:
        data.pop("inflight", None)
        if today:
            data["checked"] = today
        save_json(path, data)

    done = 0
    work24: Optional[Dict[str, str]] = None
    fails: Dict[str, int] = {}  # 접속이 막힌 사이트는 이번 실행에서 건너뛴다
    started = time.monotonic()
    # 채용사이트(사람인·잡코리아·메디잡·인크루트·널스잡·고용24) 공고는 상세 페이지의 마감일·시각을 기준으로 삼는다
    day_now = today or dt.date.today().isoformat()
    base_day = dt.date.fromisoformat(day_now)
    soon, week_ago = (base_day + dt.timedelta(days=3)).isoformat(), (base_day - dt.timedelta(days=7)).isoformat()
    # 404·500 으로 안 열리는 공고는 하루 한 번만 시도한다(같은 사이트의 다른 공고까지 막지 않게)
    dead: Dict[str, str] = {u: d for u, d in (data.get(DEAD_KEY) or {}).items() if d == day_now}
    data[DEAD_KEY] = dead

    def failed_read(url: str, host: str, err: Exception) -> None:
        code = getattr(err, "code", 0)
        if code in DEAD_CODES:
            dead[url] = day_now
        if code not in (404, 410):
            fails[host] = fails.get(host, 0) + 1

    checked_sites = 0
    for j in sorted(jobs, key=lambda x: (x.get("tier") not in TIERS, x.get("deadline") or "9999")):
        if checked_sites >= SITE_LIMIT or time.monotonic() - started > budget_sec * 0.4:
            break
        url, jid = j.get("url") or "", j.get("id")
        host = urllib.parse.urlsplit(url).netloc
        if j.get("closed") or not any(k in host for k in SITE_HOSTS) or fails.get(host, 0) >= 2:
            continue
        old = entries.get(jid) or {}
        if dead.get(url):
            continue
        seen_before = old.get("su") == url and old.get("sver", 0) >= SITE_VER
        if "/Ext" in url and not old.get("sdl") and (old.get("sday") or "") < day_now:
            seen_before = False  # 예전에 마감일을 못 읽던 외부 공고
        if seen_before and (j.get("deadline") or "") in (old.get("sd_for"), old.get("sdl")):
            # 마감이 연장되거나 일찍 닫힐 수 있다: 마감 3일 전부터는 매일, 병원 공고는 일주일에 한 번 다시 본다
            sdl, sday = old.get("sdl") or "", old.get("sday") or ""
            near = "2000" < sdl <= soon and sday < day_now
            weekly = j.get("tier") in TIERS and sday < week_ago
            if not (near or weekly):
                continue
        fetch_url = _work24_fetch_url(url) if "work24" in host else url
        if not fetch_url:
            continue
        m = re.search(r"rec_idx=(\d+)", fetch_url)
        try:
            page = getter(f"https://www.saramin.co.kr/zf_user/jobs/view?rec_idx={m.group(1)}" if m else fetch_url)
        except Exception as e:
            print(f"[eligibility 원문] {j.get('org')}: {e}")
            failed_read(url, host, e)
            continue
        info = site_dates(page, fetch_url, day_now)
        if not info and "work24" in host:
            continue  # 빈 화면·오류 페이지는 원문 확인 완료로 기록하지 않는다
        if not info and seen_before and old.get("sdl"):  # 다시 봤는데 못 읽었으면 먼저 읽은 값을 지킨다
            entries[jid] = {**old, "sday": day_now}
            checked_sites += 1
            finish()
            continue
        base = {k: v for k, v in old.items() if k not in ("sdl", "site_closed")} or {"req": "", "block": False, "auto": True}
        if old.get("time") and info.get("sdl") == (old.get("td") or info.get("sdl")) \
                and (old.get("auto") is not True or (info.get("time_site") and not old.get("time_site"))):
            info.pop("time", None)  # 손으로 넣었거나 본문에서 읽은 시각을 사이트 기본값(23:59)으로 덮지 않는다
            info.pop("time_site", None)
        listed = j.get("deadline") or ""
        if seen_before and listed == old.get("sdl"):
            listed = old.get("sd_for") or ""  # 공고 날짜는 이미 확인값으로 바뀐 것이라 목록 날짜를 그대로 둔다
        entry = {**base, **info, "su": url, "sver": SITE_VER, "sd_for": listed, "sday": day_now}
        if info.get("sdl"):
            if not info.get("time") and base.get("td") != info["sdl"]:  # 다른 날짜의 시각은 버린다
                entry.pop("time", None)
                entry.pop("time_site", None)
            entry.update({"tv": TIME_VER, "td": info["sdl"]})
            entry.setdefault("time", "")
        entries[jid] = entry
        checked_sites += 1
        finish()
    apply_site_dates(jobs, entries)

    for j in sorted(jobs, key=lambda x: (x.get("tier") not in TIERS, x.get("id") in entries)):  # 병원·새 공고 먼저
        if done >= limit or time.monotonic() - started > budget_sec:
            break
        url, jid = j.get("url") or "", j.get("id")
        if j.get("closed") or not url.startswith("http") or stuck.get(jid, 0) >= MAX_STUCK or dead.get(url):
            continue
        old = entries.get(jid)
        deadline = j.get("deadline") or ""
        if old and old.get("td") and old["td"] != deadline:  # 마감일이 바뀌면 예전에 읽은 시각은 버린다
            old = entries[jid] = {k: v for k, v in old.items() if k not in ("time", "time_site", "tv", "td")}
        stale_time = bool(old) and not old.get("time") and old.get("tv", 0) < TIME_VER
        retry = bool(old and old.get("auto") and old.get("req") == UNKNOWN and old.get("tries", 0) < MAX_TRIES)
        if j.get("tier") not in TIERS:  # 의원 등: 마감 시각만
            host = urllib.parse.urlsplit(url).netloc
            if (old and not stale_time) or not any(k in host for k in TIME_SITES) \
                    or not "2000" < deadline < "2090" or fails.get(host, 0) >= 2 \
                    or re.search(r"\d{1,2}:\d{2} 마감", str(j.get("note") or "")):
                continue
            begin(jid)
            try:
                info = agg_detail(url, getter)
            except Exception as e:
                print(f"[eligibility] {j.get('org')}: {e}")
                failed_read(url, host, e)
                continue
            entries[jid] = {**(old or {"req": "", "block": False, "auto": True}), **(find_time(info, deadline) if info else {"tv": TIME_VER, "td": deadline})}  # 외부 공고는 읽을 본문이 없다
            done += 1
            finish()
            continue
        recheck = bool(old and old.get("auto") and old.get("rv", 0) < REQ_VER
                       and j.get("tier") in TIERS and j.get("tier") != "일반종합")
        # 마감일만 먼저 확인된 채용사이트 공고는 경력 조건·본문 시각을 아직 안 읽었다
        need_req = bool(old and old.get("auto") and not old.get("cv") and j.get("tier") == "일반종합"
                        and (not old.get("req") or (old.get("block") and _BOTH_OK.search(j.get("field") or ""))))
        # 경력 필수로 막아 둔 공고는 판독 방식이 바뀌면 한 번 더 읽는다(잘못 막으면 기회를 놓친다)
        need_req = need_req or bool(old and old.get("auto") and old.get("block") and old.get("rv", 0) < REQ_VER and j.get("tier") == "일반종합")
        retry = retry or recheck or need_req
        if old and not retry and "time" in old and not stale_time:
            continue
        if j.get("tier") == "일반종합":
            if old and not stale_time and not retry:
                continue
            title = j.get("field") or ""
            host = urllib.parse.urlsplit(url).netloc
            if fails.get(host, 0) >= 2:
                continue
            begin(jid)
            try:
                if "work24" in url:
                    if work24 is None:
                        work24 = _work24_careers()
                    m_auth = re.search(r"wantedAuthNo=([A-Z0-9]+)", url)
                    if not m_auth or m_auth.group(1) not in work24:
                        continue
                    auth = m_auth.group(1)
                    info = {"career": work24[auth], "body": "", "raw": ""}
                else:
                    info = agg_detail(url, getter)
                if info is None:  # 병원 자체 홈페이지: 마감 시각만 읽는다
                    raw = getter(url)
                    entries[jid] = {**(old or {"req": "", "block": False, "auto": True}),
                                    **find_time({"body": page_text(raw), "page": raw}, deadline), "cv": 1}
                    _keep_time(entries[jid], old)
                    done += 1
                    finish()
                    continue
                result = classify_agg(info["career"], info["body"])
                if not info["body"].strip("  ") or len(info["body"]) < 50:  # 그림 공고
                    seen = classify_ocr(ocr_images(image_urls(info["raw"], url), image_getter), title)
                    if seen and seen["block"] and not result["block"]:
                        result = seen
                # 이미 확인한 마감일·졸업예정자 판정은 남기고 응시 조건만 새로 쓴다
                entry = {**(old or {}), **result, "auto": True, "cv": 1, "rv": REQ_VER, **find_time(info, deadline)}
                if entry.get("time") and "time_site" not in find_time(info, deadline):
                    entry.pop("time_site", None)
                if old and not retry:  # 응시 조건은 그대로, 시각만 보충
                    entry = {**old, **find_time(info, deadline)}
            except Exception as e:  # 기록하지 않고 다음 실행(또는 맥)에서 다시
                print(f"[eligibility] {j.get('org')}: {e}")
                failed_read(url, host, e)
                continue
            if entry["req"] == UNKNOWN:
                entry["tries"] = (old or {}).get("tries", 0) + 1
            _keep_time(entry, old)
            entries[jid] = entry
            done += 1
            finish()
            continue
        raw, failed = "", False
        begin(jid)
        try:
            raw = getter(url)
        except Exception as e:  # 한 곳이 실패해도 수집은 계속
            print(f"[eligibility] {j.get('org')}: {e}")
            failed_read(url, urllib.parse.urlsplit(url).netloc, e)
            failed = True
        if failed and recheck:
            continue
        if old and not retry:
            entry = dict(old)  # 확인한 항목은 그대로 두고 마감 시각만 보충
        else:
            title = j.get("field") or ""
            result = {"req": UNKNOWN, "block": False}
            if not failed:
                agg = agg_detail(url, getter) if any(k in url for k in SITE_HOSTS) else None
                result = classify_agg(agg["career"], agg["body"]) if agg else classify(page_text(raw), title)
                if result["req"] == UNKNOWN:
                    result = classify_ocr(ocr_images(image_urls(raw, url), image_getter), title) or result
            if recheck and result["req"] == UNKNOWN:
                if old.get("block"):  # 그림을 다시 못 읽었으면 예전 제외 판정을 그대로 둔다
                    result = {"req": old.get("req", UNKNOWN), "block": True}
                else:
                    result = {"req": old.get("req", UNKNOWN), "block": False}
            # 조건만 새로 쓰고 이미 확인한 마감일·졸예 판정은 남긴다
            entry = {**{k: v for k, v in (old or {}).items() if k not in ("req", "block", "tries")}, **result, "auto": True, "rv": REQ_VER}
            if result["req"] == UNKNOWN:
                entry["tries"] = (old or {}).get("tries", 0) + 1
        if not failed:
            text = page_text(raw) + " " + re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw))
            deadline = j.get("deadline") or ""
            if not deadline or deadline >= "2090":
                deadline = parse_period_end(text)
                if deadline:
                    entry["deadline"] = deadline
            day = deadline or entry.get("deadline", "")
            found_time = parse_time(text, day) or medijob_time(raw, day)
            if not found_time and day and not entry.get("time"):  # 그림으로 올린 공고
                found_time = parse_time(ocr_images(image_urls(raw, url), image_getter), day)
            entry["time"] = found_time
            entry["tv"] = TIME_VER
            entry["td"] = j.get("deadline") or ""
        _keep_time(entry, old)
        entries[jid] = entry
        done += 1
        finish()
    # 졸업예정자 지원 가능 여부: 본문 글 → 없으면 그림을 읽는다. 조금씩 나눠서 하고 결과는 다시 안 읽는다.
    checked = 0
    custom = getter is _get_page
    for j in sorted(jobs, key=lambda x: (x.get("tier") not in TIERS, x.get("tier") == "일반종합", x.get("deadline") or "9999")):
        if checked >= GRAD_LIMIT or time.monotonic() - started > budget_sec + 10:
            break
        url, jid = j.get("url") or "", j.get("id")
        reader = has_reader(url)
        clinic = j.get("tier") not in TIERS  # 의원은 채용 사이트 본문 글만 읽는다(그림은 안 읽음)
        host = urllib.parse.urlsplit(url).netloc
        if clinic and (not any(k in url for k in TIME_SITES) or dead.get(url) or fails.get(host, 0) >= 2):
            continue
        if j.get("closed") or not url.startswith("http") \
                or (url == j.get("site") and not reader) or stuck.get(jid, 0) >= MAX_STUCK:
            continue
        entry = dict(entries.get(jid) or {"req": "", "block": False, "auto": True})
        if entry.get("gm") or entry.get("gv", 0) >= GRAD_VER:  # gm: 사람이 원문을 보고 정한 것
            continue
        # 여러 번 못 읽은 공고도 버리지 않고 하루에 한 번은 다시 본다(기회를 놓치지 않게)
        if entry.get(GRAD_TRIES_KEY, 0) >= MAX_TRIES and entry.get(GRAD_DAY_KEY) == day_now:
            continue
        title = j.get("field") or ""
        found = grad_ok(title)
        body, unread = "", False
        if not found or not clinic or j.get("type") == "채용공고":  # 제목에 졸예가 적혀 있어도 병원 공고는 근무 조건을 읽으러 간다
            begin(jid)
            try:
                if reader and custom:
                    info, raw = None, detail_html(url, title)
                    body = page_text(raw)
                else:
                    info = agg_detail(url, getter)
                    raw = info["raw"] if info else getter(url)
                    body = info["body"] if info else page_text(raw)
                if not clinic and not (grad_ok(body) and work_terms(body)):  # 글에 없으면 본문 그림도 읽는다
                    pictures = image_urls(raw, url)
                    seen = ocr_images(pictures, image_getter)
                    unread = bool(pictures) and not seen
                    body = f"{body} {seen}"
            except Exception as e:
                print(f"[eligibility 졸예] {j.get('org')}: {e}")
                failed_read(url, host, e)
                body = ""
                if clinic and not found:  # 못 읽은 의원 공고를 '졸예 언급 없음'으로 굳히지 않는다
                    checked += 1
                    finish()
                    continue
            found = found or grad_ok(body)
            checked += 1
            lic = license_only(body)
            # 못 읽었으면 '없음'으로 단정하지 않는다
            if not clinic and not (found or lic or grad_no(body)) and (unread or not re.search(r"면허|자격요건|자격조건|응시자격|지원자격", body)):
                entry[GRAD_TRIES_KEY] = entry.get(GRAD_TRIES_KEY, 0) + 1
                entry[GRAD_DAY_KEY] = day_now
                entries[jid] = entry
                done += 1
                finish()
                continue
        no = (not found) and grad_no(body)
        entry.update({"grad": found, "gno": no, "lic": (not found) and license_only(body), "gv": GRAD_VER})
        if rolling_close(body):
            entry["roll"] = True
        if body and not clinic and auto_req(entry.get("req")):  # 사람이 적은 조건이 있으면 덧붙이지 않는다
            terms = work_terms(body)
            if terms:
                entry["cond"] = terms
        if body and not clinic and entry.get("auto") and entry.get("req") in ("", UNKNOWN, None):  # 읽은 김에 경력 조건도
            result = classify_agg(info["career"], body) if info else classify(body, title)
            if result["req"] != UNKNOWN:
                entry.update(result)
        if body and j.get("type") == "채용공고" and not entry.get("emp"):  # 제목·목록으로 모르는 고용형태는 본문에서
            emp = read_emp(info["head"] if info else "", body)
            if emp:
                entry["emp"] = emp
        entries[jid] = entry
        done += 1
        finish()

    # 마감일이 비어 있는 그림 공고는 그림을 읽어 마감일을 채운다(성공하면 다시 안 읽는다)
    for j in jobs:
        url, jid = j.get("url") or "", j.get("id")
        if time.monotonic() - started > budget_sec + 20:
            break
        if j.get("closed") or j.get("deadline") or j.get("tier") not in TIERS \
                or not url.startswith("http") or url == j.get("site"):
            continue
        if jid not in entries and j.get("tier") != "일반종합":
            continue
        entry = dict(entries.get(jid) or {"req": "", "block": False, "auto": True})
        if entry.get("deadline") or entry.get(DL_TRIES_KEY, 0) >= MAX_TRIES \
                or entry.get(DL_DAY_KEY) == day_now or dead.get(url):
            continue
        try:
            info = agg_detail(url, getter)
            text = ocr_images(image_urls(info["raw"] if info else getter(url), url), image_getter)
        except Exception as e:
            print(f"[eligibility 그림] {j.get('org')}: {e}")
            failed_read(url, urllib.parse.urlsplit(url).netloc, e)
            finish()
            continue
        if not text:  # 문자인식이 없는 환경이거나 그림이 없음: 내일 다시 본다
            entries[jid] = {**entry, DL_DAY_KEY: day_now}
            finish()
            continue
        fill_image_deadline(entry, text, str(j.get("start") or j.get("first_seen") or ""))
        entries[jid] = entry
        done += 1
        finish()

    # 사라진 공고의 자동 항목만 정리
    alive = {j.get("id") for j in jobs}
    if not prune:
        alive |= set(entries) | set(stuck) | set(data.get("wk") or {})
    stale = [k for k, v in entries.items() if v.get("auto") and k not in alive]
    for k in stale:
        del entries[k]
    for k in [k for k in stuck if k not in alive]:
        del stuck[k]
    wk = data.get("wk")
    if isinstance(wk, dict):
        stale_wk = [k for k in wk if k not in alive]
        for k in stale_wk:
            del wk[k]
    if not stuck:
        data.pop("stuck", None)
    if done or checked_sites or stale or prev or "inflight" in data:
        finish()
    return done + checked_sites


def weekend_days(title: str, body: str) -> str:
    """알바 공고의 근무 요일 중 토·일. '토요일 휴무' 처럼 쉰다는 말은 뺀다."""
    found = set()
    for text in (title, body):
        for m in re.finditer(r"주말|토요일|일요일|격주\s*토|\(토\)|\(일\)", text or ""):
            if re.search(r"휴무|휴진|휴일|휴원|off|OFF|제외|쉽니다|없", text[m.end():m.end() + 14]):
                continue
            w = m.group(0)
            found.add("주말" if w == "주말" else "일" if "일요" in w or w == "(일)" else "토")
    if "주말" in found:
        return "주말"
    return "·".join(d for d in ("토", "일") if d in found)


def update_weekend(
    jobs: List[Dict[str, Any]],
    *,
    limit: int = 20,
    path: Path = PATH,
    getter: Optional[Callable[[str], str]] = None,
    budget_sec: float = 30,
) -> int:
    """알바 공고 본문을 읽어 토·일 근무를 eligibility.json 의 wk 에 적는다. 못 읽은 공고는 다음에 다시."""
    getter = getter or _get_page
    data = load_json(path, {"jobs": {}})
    wk: Dict[str, str] = data.setdefault("wk", {})
    done, fails, started = 0, {}, time.monotonic()
    day_now = dt.date.today().isoformat()
    dead: Dict[str, str] = {u: d for u, d in (data.get(DEAD_KEY) or {}).items() if d == day_now}
    data[DEAD_KEY] = dead
    for j in jobs:
        url, jid, title = j.get("url") or "", j.get("id"), j.get("field") or ""
        if done >= limit or time.monotonic() - started > budget_sec:
            break
        if jid in wk or j.get("closed") or not url.startswith("http"):
            continue
        if not is_alba_job(j):
            continue
        host = urllib.parse.urlsplit(url).netloc
        if fails.get(host, 0) >= 2 or dead.get(url):
            continue
        try:
            info = agg_detail(url, getter)
            body = info["body"] if info else page_text(getter(url))
        except Exception as e:
            print(f"[weekend] {j.get('org')}: {e}")
            code = getattr(e, "code", 0)
            if code in DEAD_CODES:
                dead[url] = day_now
                save_json(path, data)
            if code not in (404, 410):
                fails[host] = fails.get(host, 0) + 1
            continue
        wk[jid] = weekend_days(title, body)
        done += 1
        save_json(path, data)
    return done


if __name__ == "__main__":
    # tracker.py 가 따로 띄우는 응시 조건 읽기. 사용법: python -m src.eligibility 공고목록.json 오늘날짜 [--new]
    # --new: 알림 보내기 전에 새 공고 몇 건만 짧게 읽는다
    import faulthandler
    import json
    import sys

    # 멈추면 어디서 멈췄는지 로그에 남긴다 (부모가 150초에 강제 종료하기 전에)
    faulthandler.dump_traceback_later(130, exit=False)
    with open(sys.argv[1], encoding="utf-8") as f:
        _jobs = json.load(f)
    _new = "--new" in sys.argv
    _n = update_eligibility(_jobs, limit=30, budget_sec=25 if _new else 90, today=sys.argv[2] if len(sys.argv) > 2 else "", prune=not _new)
    print(f"[eligibility] 응시 조건 {_n}건 확인", flush=True)
    if not _new:
        print(f"[weekend] 알바 근무 요일 {update_weekend(_jobs)}건 확인", flush=True)
    sys.stdout.flush()
    os._exit(0)
