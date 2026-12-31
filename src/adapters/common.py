"""Common dataclass and HTML/date parsing helpers shared across all adapters."""
from __future__ import annotations

import datetime as dt
import html
import re
from dataclasses import dataclass
from typing import Any, Optional, Tuple

from ..classifier import KST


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
    salary: str = ""
    salary_est: int = 0
    emp: str = ""  # 사이트의 고용형태 칸 그대로


def _clean_text(s: str) -> str:
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<script[^>]*>.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style[^>]*>.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"</?(?:em|strong|span|b|i|u|mark)\b[^>]*>", "", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[\ufeff\u200b-\u200d\u2060]", "", html.unescape(s))
    return re.sub(r"\s+", " ", s).strip()


def _is_closed_text(text: str) -> bool:
    """Detect closed status without false-positives on '마감일', '오늘 마감', '17:00 마감', '채용시 마감'."""
    if re.search(r"접수\s*중|진행\s*중|D-\d+|오늘\s*마감|채용\s*시|상시\s*채용", text):
        return False
    return bool(
        re.search(
            r"(?:접수|채용|모집|지원)\s*마감(?!\s*(?:일|시|임박|연장|까지|[:：]|\d))|모집\s*완료|접수\s*종료"
            r"|(?<![가-힣0-9:])(?<![0-9일시분] )마감(?!\s*(?:일|시|임박|연장|까지|박|[:：]|20\d\d))",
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
            hm = f"{d.hour:02d}:{d.minute:02d}" if (d.hour, d.minute) != (0, 0) else None
            return d.strftime("%Y-%m-%d"), hm
        except (OverflowError, OSError, ValueError):
            return "2099-12-31", None
    year, month, day = obj.get("year"), obj.get("month"), obj.get("date")
    if year is not None and month is not None and day is not None:
        y = 1900 + int(year) if int(year) < 500 else int(year)
        if y >= 2090:
            return "2099-12-31", None
        try:
            dt.date(y, int(month) + 1, int(day))
            return f"{y:04d}-{int(month) + 1:02d}-{int(day):02d}", None
        except ValueError:
            return None, None
    return None, None
