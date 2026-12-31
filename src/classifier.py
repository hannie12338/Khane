"""Radiographer job filtering, department/employment classification, URL canonicalization, and date parsing."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import urllib.parse
from typing import List, Optional, Tuple

KST = dt.timezone(dt.timedelta(hours=9))

# Positive patterns indicating a radiographer (방사선사 / 방사선직) position
INCLUDE_RE = re.compile(
    r"방사선사|방사선직|방사선\s*기사|방사선\s*면허|방사선실|방사선팀|방사선과|영상의학팀|영상의학과|영상의학실|영상의학검사실|핵의학팀|핵의학과|핵의학실|방사선종양|방사선치료|혈관조영실|혈관조영팀|혈관중재|심뇌혈관조영실|심장혈관촬영|심혈관촬영|심장혈관센터|초음파실|심장초음파|의료기사|CT실|MRI실|X-?ray|엑스레이|radiolog|촬영기사",
    re.I,
)

# Strict explicit radiographer role keywords
DIRECT_ROLE_RE = re.compile(
    r"방사선사|방사선직|방사선\s*기사|방사선\s*면허|소노그래퍼|sonographer|심장초음파사|초음파사|초음파\s*기사(?!장)|(?:보건직|의료기술직|기술직|진료지원)\s*\([^)]*방사선[^)]*\)|(?<!비)방사선(?=\s*[\)/,·]|분야|파트|업무)",
    re.I,
)

# Roles to exclude unless the title itself explicitly includes radiographer / sonographer
EXCLUDE_OTHER_ROLE_RE = re.compile(
    r"간호|임상병리|물리치료|도수치료|작업치료|치과위생|치위생|치기공|피부관리|상담실장|총괄\s*실장|중간\s*관리자|약사|약무|의사|촉탁의|전문의|전공의|교수|교원|레지던트|임상강사|진료교수|수련의|(?<!의학)연구원|행정직|사무직|원무|진료접수|수납|사회복지|영양사|영양직|조리|배식|미화|보안|경비|시설|기사장|응급구조|의무기록|보건의료정보|안경사|언어재활|언어치료|청능사|임상심리|의학물리|물리학자|특수전문학자|전문학자|초빙|도짐|선량|코디네이터|전산(?!화)|개발자|주차|이송|보조사원|보조원|초음파\s*보조|의료지원직|업무지원직|안내(?:직|원|데스크)|^(?!.*(?:채용|모집|구인)).*안내|운전|의공|보철",
    re.I,
)

# Explicit radiographer/sonographer ROLE token (NOT bare department names like 방사선종양학팀) that overrides EXCLUDE_OTHER_ROLE_RE
EXPLICIT_RAD_TITLE_RE = re.compile(
    r"방사선사|방사선직|방사선\s*기사|방사선\s*면허|소노그래퍼|sonographer|심장초음파사|초음파사|초음파\s*기사(?!장)|(?:보건직|의료기술직|기술직|진료지원)\s*\([^)]*방사선[^)]*\)",
    re.I,
)

# Multi-track omnibus hospital hiring titles (e.g. "계약직(보건직,시설직)" or "(간호직,보건직,행정직)")
# Allowed to proceed to BODY_CONFIRMED verification UNLESS 보건직 itself is explicitly qualified as another role.
OMNIBUS_HEALTH_RE = re.compile(
    r"(?:보건직|의료기술직)(?!\s*\([^)]*(?:임상병리|물리치료|작업치료|치과위생|치위생|치기공|언어재활|응급구조|임상심리|영양|약사|의무기록|보건의료정보|안경사)[^)]*\))",
    re.I,
)

# 통합 공고 본문(그림 포함)에서 방사선사를 직접 확인했을 때 붙이는 표시
BODY_CONFIRMED = "본문확인:방사선사"

_VOLATILE_QUERY_KEYS = frozenset({"cpage", "page", "pageno", "pageindex", "innlist", "listno", "logpath", "oem_code", "stext"})


# 모집이 아닌 안내 글(합격자 발표, 전형 결과, 면접 일정 등)
RESULT_NOTICE_RE = re.compile(
    r"합격\s*(?:자)?\s*(?:발표|공고|안내|명단|공지)|전형\s*(?:결과|합격)|결과\s*(?:발표|공고|안내)|후보자\s*등록"
    r"|(?:면접|필기)\s*(?:시험|전형)?\s*(?:일정|장소|시간|대상자)\s*(?:안내|공고|공지|발표)"
)


AD_RE = re.compile(r"손해\s*보험|생명\s*보험|신한\s*(?:라이프|금융)|보험\s*(?:전문|컨설)|컨설팅\s*(?:과장|팀장)|개원\s*컨설팅")


def is_ad(title: str, org: str = "") -> bool:
    """채용 공고가 아닌 보험·컨설팅 모집 광고."""
    return bool(AD_RE.search(f"{org} {title}"))


def is_result_notice(title: str) -> bool:
    return bool(RESULT_NOTICE_RE.search(title or ""))


def is_excluded_non_radiographer_title(title: str) -> bool:
    """Return True if the title explicitly targets a non-radiographer role and does NOT mention radiographer or omnibus 보건직."""
    s = title or ""
    if not s:
        return False
    if AD_RE.search(s):  # 보험 설계사·개원 컨설팅 모집 광고
        return True
    if EXPLICIT_RAD_TITLE_RE.search(s) or OMNIBUS_HEALTH_RE.search(s):
        return False
    return bool(EXCLUDE_OTHER_ROLE_RE.search(s))


def is_radiographer_job(title: str, extra_text: str = "") -> bool:
    """Return True if the posting is for a radiographer (방사선사)."""
    t = f"{title} {extra_text}".strip()
    if not t or is_result_notice(title):
        return False
    # Hard title-level exclusion BEFORE BODY_CONFIRMED / extra_text so sibling posts or site menus can never leak other roles
    if is_excluded_non_radiographer_title(title):
        return False
    if DIRECT_ROLE_RE.search(title) or BODY_CONFIRMED in extra_text:
        return True
    if DIRECT_ROLE_RE.search(extra_text):
        return True
    if INCLUDE_RE.search(title) or INCLUDE_RE.search(extra_text):
        return True
    return False


def classify_dept(title: str, note: str = "") -> str:
    t = f"{title} {note}"
    if re.search(r"초음파|소노그래퍼|sonographer", t, re.I):
        return "초음파"
    if re.search(r"혈관조영|혈관중재|중재시술|인터벤션|심뇌혈관|심혈관|심장혈관|심장센터|조영실|angio|심장\s*전기\s*생리|EP실|부정맥|심방세동", t, re.I):
        return "혈관조영"
    if re.search(r"핵의학|PET|동위원소", t, re.I):
        return "핵의학과"
    if re.search(r"방사선종양|방사선치료|선형가속|치료실|선량\s*설계", t):
        return "방사선종양학과"
    if re.search(r"건강증진|검진|건진|차움", t):
        return "건강검진"
    if re.search(r"영상|\bCT\b|\bMR[IA]?\b|일반촬영|촬영|방사선\s*검사|방사선실|방사선팀|X-?ray|C-?arm|맘모|BMD|골밀도", t, re.I):
        return "영상의학과"
    return "기타"


BOTH_EMP = "정규직·계약직"  # 한 공고에서 정규직과 계약직을 함께 뽑는 경우

# '탄력적근로시간제', '선택적근로시간제', '유연근무시간제' 등 정규/계약 근무제도 표기와
# '대진의료재단', '주말근무X' 같은 오탐 표현을 알바 판별 전에 제거한다.
_NON_ALBA_WORK_SYSTEM = re.compile(
    r"(?:탄력적?|선택적?|유연|단축|교대|시차)?\s*(?:근로|근무|출퇴근)?\s*(?:탄력|선택|유연|근로|근무|교대)\s*시간제"
    r"|대진\s*(?:의료|병원|재단|대학|고등)"
    r"|주말\s*근무\s*(?:X|x|없음|없|안함|안|휴무|제외|무|NO)\b",
    re.I,
)
_ALBA_EXPLICIT = re.compile(
    r"알바|아르바이트|파트\s*타임|시간제|초?단시간|대진(?!\s*(?:의료|병원|재단|대학))",
    re.I,
)
_ALBA_SCHEDULE = re.compile(
    r"주\s*[12]\s*[회일](?!\s*(?:휴|야간|당직|off))|격\s*주\s*토요일"
    r"|매주\s*[월화수목금토일]요일"
    r"|주말\s*(?:알바|아르바이트|만|전담|파트)"
    r"|토요일?\s*(?:만|알바|아르바이트|근무자|파트)"
    r"|(?<![~∼])(?<![~∼]\s)\d{1,2}\s*(?:/|월)\s*\d{1,2}\s*일?\s*\(\s*[월화수목금토일]\s*\)(?!\s*(?:까지|마감))",
    re.I,
)
_ALBA_WORD = re.compile(
    r"파트\s*타임|시간제|단시간|아르바이트|알바|대진(?!\s*(?:의료|병원|재단|대학))|단기(?!\s*(?:계약|임시|대체|휴직))|주\s*[12]\s*[회일](?!\s*(?:휴|야간|당직|off))|격\s*주\s*토요일"
    r"|매주\s*[월화수목금토일]요일|(?<![~∼])(?<![~∼]\s)\d{1,2}\s*(?:/|월)\s*\d{1,2}\s*일?\s*\(\s*[월화수목금토일]\s*\)(?!\s*(?:까지|마감))",
    re.I,
)


def strip_non_alba_terms(text: str) -> str:
    """알바 키워드 매칭 전에 '탄력적근로시간제', '대진의료재단', '주말근무X' 등 비알바 표현을 제거한다."""
    return _NON_ALBA_WORK_SYSTEM.sub(" ", text or "")


def is_alba_title(title: str, *, emp_type: str = "") -> bool:
    """제목이 실제 알바·파트타임·단시간·대진 자리인지 판별한다 (탄력적근로시간제 등 오탐 방지)."""
    clean = strip_non_alba_terms(title)
    if _ALBA_EXPLICIT.search(clean):
        return True
    if _ALBA_SCHEDULE.search(clean):
        return True
    # '주말 근무' 단독 표기는 정규직/계약직이 아닐 때만 알바로 본다
    if emp_type not in ("정규직", "계약직", BOTH_EMP, "임시직", "기간제") and re.search(r"주말\s*근무", clean):
        return True
    return False


def is_alba_job(job: dict) -> bool:
    """공고 dict가 알바 탭 대상인지 판별하는 단일 진실 공급원."""
    emp = str(job.get("type") or "")
    if emp == "파트타임":
        return True
    return is_alba_title(str(job.get("field") or ""), emp_type=emp)


def site_employment(text: str) -> str:
    """채용사이트의 고용형태 칸('정규직·계약직', '계약직,협의', '기간의 정함이 없는 근로계약')을 우리 분류로. 모르면 빈 문자열."""
    t = strip_non_alba_terms(text or "")
    t = re.sub(r"비\s*정규직", "계약직", t)
    t = re.sub(r"정규직\s*(?:으?로\s*)?(?:전환|채용\s*전환|검토)", " ", t)
    regular = bool(re.search(r"정규직(?!원(?:과|들))|무기\s*계약|공무직|기간의\s*정함이\s*없는", t))
    contract = bool(re.search(r"(?<!무기)(?<!무기 )계약직|기간제|기간직|촉탁|기간의\s*정함이\s*있는", t))
    if regular and contract:
        return BOTH_EMP
    if regular:
        return "정규직"
    if contract:
        return "계약직"
    if re.search(r"파트|시간제|아르바이트|알바", t):
        return "파트타임"
    return next((k for k in ("임시직", "프리랜서") if k in t), "")


def employment_with_site(title: str, note: str, site_emp: str) -> Tuple[str, str]:
    """제목에 적힌 고용형태가 먼저고, 제목으로 알 수 없으면 사이트의 고용형태 칸을 쓴다."""
    emp_type, sub = classify_employment(title, note)
    known = site_employment(site_emp)
    clean_title = strip_non_alba_terms(title)
    # '오후근무자 모집'은 근무 시간 이야기일 수 있다. 알바라고 적힌 게 아니면 사이트 칸을 믿는다
    guessed = emp_type == "파트타임" and not _ALBA_WORD.search(clean_title)
    if emp_type == "채용공고" and _ALBA_WORD.search(clean_title):
        emp_type = "파트타임"  # 하루·주 1~2회 자리는 사이트에 '정규직'으로 올라와도 알바다
    elif known and (emp_type == "채용공고" or guessed):
        emp_type = known
    return emp_type, sub


_ONEDAY = re.compile(r"(?<![\d./])(\d{1,2})\s*(?:월|/)\s*(\d{1,2})(?!\s*(?:회|시|명|만|세|개월|\d|/))((?:\s*일?\s*(?:\([^)]*\))?\s*[,~∼·-]\s*(?:\d{1,2}\s*월\s*)?\d{1,2}(?=\s*일(?!간)))*)")


def last_year_post(title: str, deadline: str, today: dt.date) -> bool:
    """'2025년 … 채용'처럼 지난 연도로 시작하는 '채용시 마감' 공고. 내리지 않고 남겨 둔 글이다. 1~3월에는 작년 말에 낸 공고가 아직 살아 있을 수 있어 한 해 더 봐준다."""
    m = re.match(r"\W*(20\d{2})\s*년", title or "")
    return bool(m) and (deadline or "2099") >= "2090" and int(m.group(1)) < today.year - (1 if today.month <= 3 else 0)


ONLY_THAT_DAY_RE = re.compile(r"당일\s*만|하루\s*만")  # 고용형태가 안 적혀도 하루짜리인 제목


def oneday_passed(title: str, today: dt.date) -> bool:
    """제목에 적힌 근무 날짜가 모두 지난 하루·단기 알바인가. 날짜가 없거나 '~부터'면 False."""
    if re.search(r"부터(?!.{0,12}까지)|이후|시작|오픈|개원|고정|매주|상시|\d\s*일?\s*(?:\([^)]*\)\s*)?[~∼](?!\s*\(?\s*\d)", title):
        return False
    days = []
    for m in _ONEDAY.finditer(title):
        month = int(m.group(1))
        pairs = [(month, int(m.group(2)))]
        for mm, dd in re.findall(r"(?:(\d{1,2})\s*월\s*)?(\d{1,2})(?=\s*(?:일|[,~∼·-]|$))", re.sub(r"\([^)]*\)", "", m.group(3))):
            month = int(mm) if mm else month
            pairs.append((month, int(dd)))
        for mo, d in pairs:
            near = []
            for y in (today.year - 1, today.year, today.year + 1):
                try:
                    near.append((dt.date(y, mo, d) - today).days)
                except ValueError:
                    pass
            ahead = [n for n in near if 0 <= n <= 90]  # 석 달 안에 올 날짜면 앞으로의 일, 아니면 지난 일
            if not near:
                return False
            days.append(ahead[0] if ahead else -1)
    return bool(days) and max(days) < 0


def classify_employment(title: str, note: str = "") -> Tuple[str, str]:
    """Return (employment_type, sub_tag)."""
    t = f"{title} {note}"
    sub = ""
    if re.search(r"휴직\s*대체|육아\s*(?:휴직|대체)|출산\s*(?:휴가|대체)|분만|대체\s*인력|대체근로", t):
        sub = "휴직대체"
    elif re.search(r"전환\s*조건|전환형|정규직\s*전환", t):
        sub = "정규직전환형"
    elif re.search(r"신입", t) and re.search(r"경력", t):
        sub = ""  # 신입·경력 모두 모집
    elif re.search(r"신입", t):
        sub = "신입"
    elif re.search(r"경력(?!\s*경쟁)", t):  # 경력경쟁채용은 공무원 채용 방식 이름
        sub = "경력"

    t_clean = strip_non_alba_terms(t)
    if re.search(r"정규직|무기계약|공무직", t) and not re.search(r"비정규직|정규직\s*전환|전환\s*조건", t):
        emp_type = "정규직"
    elif re.search(r"파트\s*타임|시간제|초?단시간|아르바이트|알바|오전\s*근무|오후\s*근무", t_clean):
        emp_type = "파트타임"
    elif re.search(r"임시직", t):
        emp_type = "임시직"
    elif re.search(r"기간제|기간직|한시\s*임기제", t):
        emp_type = "기간제"
    elif re.search(r"계약직|계약\s*보건|계약\s*직원|촉탁|비정규|대체|인턴|전환\s*조건|정규직\s*전환", t):
        emp_type = "계약직"
    else:
        emp_type = "채용공고"
    return emp_type, sub


_SPEC_RULES = [
    ("MR", re.compile(r"\bMR[IA]?\b|자기공명", re.I)),
    ("CT", re.compile(r"(?<![A-Z])CT(?![A-Z])|전산화단층", re.I)),
    ("초음파", re.compile(r"초음파|소노그래퍼|sonographer", re.I)),
    ("혈관조영", re.compile(r"혈관조영|혈관중재|심뇌혈관|심장혈관|심혈관|인터벤션|angio", re.I)),
    ("핵의학", re.compile(r"핵의학|\bPET\b|동위원소", re.I)),
    ("방사선종양", re.compile(r"방사선종양|방사선치료|선형가속")),
    ("일반촬영", re.compile(r"일반촬영|X-?ray|엑스레이", re.I)),
    ("C-arm", re.compile(r"C-?arm|씨암|시암", re.I)),
    ("유방·골밀도", re.compile(r"맘모|유방촬영|BMD|골밀도", re.I)),
    ("신입", re.compile(r"신입|신규\s*채용")),
    ("경력", re.compile(r"경력(?!\s*경쟁)")),
    ("전환형", re.compile(r"전환\s*조건|전환형|정규직\s*전환")),
    ("야간·당직", re.compile(r"야간\s*전담|야간\s*근무|당직|교대\s*근무")),
    ("단시간", re.compile(r"초?단시간|4시간|시간제|파트\s*타임|(?<!월\s)오전\s*근무(?!\s*\d+\s*회)|오후\s*근무")),
]


def extract_job_specs(title: str, note: str = "", extra: str = "") -> List[str]:
    """Extract concise modality & work-condition micro-badges for fast scanning."""
    hay = f"{title} {note} {extra}"
    hay_clean = strip_non_alba_terms(hay)
    specs: List[str] = []
    for label, pat in _SPEC_RULES:
        target = hay_clean if label == "단시간" else hay
        if pat.search(target) and label not in specs:
            specs.append(label)
    return specs[:5]


def _valid_ymd(y: int, mo: int, d: int) -> Optional[str]:
    try:
        dt.date(y, mo, d)
        return f"{y:04d}-{mo:02d}-{d:02d}"
    except ValueError:
        return None


def parse_date_str(raw: str) -> Optional[str]:
    """Normalize a date string like 2026.12.23 or 2026-12-23 or 26.12.23 to validated YYYY-MM-DD."""
    if not raw:
        return None
    m = re.search(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})", raw)
    if m:
        return _valid_ymd(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m2 = re.search(r"(?<!\d)(\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})(?!\d)", raw)
    if m2:
        return _valid_ymd(2000 + int(m2.group(1)), int(m2.group(2)), int(m2.group(3)))
    return None


_FOREVER = re.compile(r"(?<!\d)(?:2[1-9]\d\d|9999)\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}(?!\d)")


def open_ended(text: str) -> str:
    """'~ 2999-12-31'처럼 끝이 없다는 뜻의 날짜를 우리가 쓰는 2099-12-31(상시)로 바꾼다."""
    return _FOREVER.sub("2099-12-31", text or "")


def extract_date_range(text: str) -> Tuple[Optional[str], Optional[str]]:
    """Extract (start_date, deadline_date) from text, preferring explicit `date1 ~ date2` ranges."""
    if not text:
        return None, None
    text = open_ended(text)
    date_pat = r"(?:(20\d{2})|(?<!\d)(2[4-9]|3\d))\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?!\d)(?!\s*차(?![가-힣]))"  # "12월 5차" 는 날짜가 아니다
    gap_pat = r"(?:(?!\d{2,4}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월])[^~\n]){0,28}~\s*"
    # Prefer explicit start ~ end range (avoids grabbing 등록일 as start/deadline when 3 dates appear)
    range_m = re.search(date_pat + gap_pat + date_pat, text)
    if range_m:
        y1 = int(range_m.group(1)) if range_m.group(1) else 2000 + int(range_m.group(2))
        d1 = _valid_ymd(y1, int(range_m.group(3)), int(range_m.group(4)))
        y2 = int(range_m.group(5)) if range_m.group(5) else 2000 + int(range_m.group(6))
        d2 = _valid_ymd(y2, int(range_m.group(7)), int(range_m.group(8)))
        if d1 and d2:
            return d1, d2

    # Fallback: year-omitted end date like "2026.12.21 ~ 12.28"
    short_m = re.search(date_pat + gap_pat + r"(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?!\d)", text)
    if short_m:
        y1 = int(short_m.group(1)) if short_m.group(1) else 2000 + int(short_m.group(2))
        mo1 = int(short_m.group(3))
        d1 = _valid_ymd(y1, mo1, int(short_m.group(4)))
        mo2, day2 = int(short_m.group(5)), int(short_m.group(6))
        y2 = y1 + (1 if mo2 < mo1 and (mo1 - mo2) >= 6 else 0)
        d2 = _valid_ymd(y2, mo2, day2)
        if d1 and d2:
            return d1, d2

    dates = []
    for m in re.finditer(date_pat, text):
        y = int(m.group(1)) if m.group(1) else 2000 + int(m.group(2))
        val = _valid_ymd(y, int(m.group(3)), int(m.group(4)))
        if val:
            dates.append(val)
    if len(dates) >= 2:
        return dates[-2], dates[-1]
    if len(dates) == 1:
        return dates[0], None
    return None, None


def kst_today() -> dt.date:
    return dt.datetime.now(KST).date()


def kst_now_str() -> str:
    return dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")


def days_left(deadline: Optional[str]) -> Optional[int]:
    if not deadline:
        return None
    try:
        d = dt.date.fromisoformat(deadline[:10])
        return (d - kst_today()).days
    except ValueError:
        return None


def canonicalize_url(url: str) -> str:
    """Strip volatile pagination/tracking query parameters so job IDs remain stable across pages."""
    u = (url or "").strip()
    if not u:
        return ""
    try:
        u = re.sub(r"(jobkorea\.co\.kr/Recruit/GI_Read/\d+)/Ext\?.*$", r"\1", u)  # 링크 모양만 다른 같은 공고
        parts = urllib.parse.urlsplit(u)
        q_pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        filtered = [(k, v) for k, v in q_pairs if k.lower() not in _VOLATILE_QUERY_KEYS]
        filtered.sort()
        new_query = urllib.parse.urlencode(filtered)
        # Preserve SPA job-id fragments (SCHMC #project=..., CHAMC #/recruit/...)
        frag = parts.fragment if (parts.fragment.startswith("project=") or parts.fragment.startswith("/recruit/")
                                   or parts.fragment.startswith("view/")) else ""  # 서울시립병원 게시판 #view/글번호
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, frag))
    except Exception:
        return u


_VOLATILE_TITLE_BADGE_RE = re.compile(
    r"(?:\s*[\[\(]?\s*D\s*[-+]\s*\d+\s*[\]\)]?|\s*D\s*-\s*DAY"
    r"|^\s*(?:모집중|접수중|진행중|마감(?=\s*(?:20\d{2}[./-]|정규직|계약직)))\s*(?:20\d{2}[./-]\d{1,2}[./-]\d{1,2}(?:\s+\d{1,2}:\d{2})?\s*~\s*20\d{2}[./-]\d{1,2}[./-]\d{1,2}(?:\s+\d{1,2}:\d{2})?)?"
    r"|\s*(?:자세히\s*보기|상세\s*보기|지원하기|공고보기)\s*$)",
    re.I,
)


def strip_volatile_title(title: str) -> str:
    """Strip dynamic countdown/status tokens (D-5, D -2, 모집중..., 자세히 보기) to prevent nightly ID churn."""
    s = re.sub(r"\s+", " ", title or "").strip()
    prev = None
    while s != prev:
        prev = s
        s = _VOLATILE_TITLE_BADGE_RE.sub("", s).strip()
    return re.sub(r"\s+", " ", s).strip() or (title or "").strip()


def strip_view_count(title: str) -> str:
    """제목 끝에 붙은 게시판 조회수를 뗀다. 조회수가 오를 때마다 다른 공고로 세지 않게."""
    s = re.sub(r"\s*조회\s*수?\s*:?\s*[\d,]+\s*$", "", title or "")
    s = re.sub(r"(?<=[\s)\]])(?:총무|인사|행정|원무|관리|경영)[가-힣]{0,4}(?:팀|과|부|실)\s+[\d,]{1,7}$", "", s).strip()  # '총무팀 92'
    return re.sub(r"(20\d\d[.\-/]\s?\d{1,2}[.\-/]\s?\d{1,2}\.?)\s+\d{1,6}$", r"\1", s).strip() or (title or "").strip()


def make_job_id(source_id: str, url: str, title: str) -> str:
    """Stable unique ID per job posting for deduplication & Telegram alert tracking."""
    norm_title = strip_volatile_title(title)
    canon_url = canonicalize_url(url)
    key = f"{source_id}|{canon_url}|{norm_title}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
