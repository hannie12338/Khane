#!/usr/bin/env python3
"""Fast backend unit tests (<2s) covering classifier, D-N stability, alt_jobs, merge helpers, and app_server security."""
from __future__ import annotations

import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.classifier import (
    classify_dept,
    classify_employment,
    extract_date_range,
    is_radiographer_job,
    make_job_id,
    strip_volatile_title,
)
from src.adapters.aggregators import _parse_mmdd_deadline, canonicalize_display_org
from src.alt_jobs import _classify_alt_cat, _PRIVATE_ALT_RE, _PRIVATE_NOISE_RE
from scripts.merge_eligibility import merge as merge_elig
from scripts.merge_jobs import merge_jobs


def test_volatile_title_and_job_id_stability():
    t1 = "방사선종양학과 계약직원(방사선사) 채용공고 D-5"
    t2 = "방사선종양학과 계약직원(방사선사) 채용공고 D-2"
    t3 = "모집중2026.12.21 00:00~2026.12.27 23:59 방사선종양학과 계약직원(방사선사) 채용공고 자세히 보기"
    assert strip_volatile_title(t1) == strip_volatile_title(t2), (strip_volatile_title(t1), strip_volatile_title(t2))
    assert strip_volatile_title(t1) == strip_volatile_title(t3), (strip_volatile_title(t1), strip_volatile_title(t3))
    url = "https://example.org/recruit/view?idx=123&page=1"
    url2 = "https://example.org/recruit/view?idx=123&page=2"
    assert make_job_id("hosp_a", url, t1) == make_job_id("hosp_a", url2, t2)
    print("PASS test_volatile_title_and_job_id_stability")


def test_classifier_role_emp_dept():
    # Non-radiographer leakage blocked
    assert not is_radiographer_job("안양 평촌 정형외과 도수치료사 모집 공고", "방사선사")
    assert not is_radiographer_job("치기공사 정규직 채용", "방사선사")
    assert is_radiographer_job("영상의학과 방사선사 채용", "")
    # Compound employment types
    assert classify_employment("계약보건직(방사선사) 모집")[0] == "계약직"
    assert classify_employment("영상의학과(정규직전환조건)") == ("계약직", "정규직전환형")
    assert classify_employment("방사선사 육아대체 채용") == ("계약직", "휴직대체")
    assert classify_employment("공무직(방사선사) 채용")[0] == "정규직"
    # Expanded dept matching
    assert classify_dept("정형외과 C-arm 방사선사") == "영상의학과"
    assert classify_dept("방사선실 맘모·BMD 담당") == "영상의학과"
    print("PASS test_classifier_role_emp_dept")


def test_mmdd_deadline_prefers_end_date():
    from src.eligibility import parse_period_end
    dl = _parse_mmdd_deadline("접수기간 12.20 ~ 12.28")
    assert dl is not None and dl.endswith("-12-28"), f"Expected 12-28, got {dl}"
    dl2 = _parse_mmdd_deadline("2026.12.21 ~ 2026.12.30")
    assert dl2 == "2026-12-30", f"Expected 2026-12-30, got {dl2}"
    assert parse_period_end("접수기간: 2026.12.21 ~ 12.28") == "2026-12-28"
    assert parse_period_end("접수기간: 2026.12.28 ~ 01.05") == "2027-01-05"
    print("PASS test_mmdd_deadline_prefers_end_date")


def test_org_aliases_and_alt_jobs_filters():
    assert canonicalize_display_org("강원특별자치도영월의료원") == "강원특별자치도 영월의료원"
    assert canonicalize_display_org("영남대학 영천병원") == "영남대학교 영천병원"
    assert canonicalize_display_org("H+양지병원") == "에이치플러스양지병원"
    assert canonicalize_display_org("/지샘병원") == "지샘병원"
    assert canonicalize_display_org("(복)양친사회복지회 성남중앙병원") == "성남중앙병원"
    assert canonicalize_display_org("가치컨설팅") == ""
    # Private manufacturer researcher must NOT become 공기업·공공기관
    assert _classify_alt_cat("(주)리스템", "연구소 전력전자팀 연구원", "잡코리아") != "공기업·공공기관"
    # Noise filter blocks FW QA and pure sales
    assert _PRIVATE_NOISE_RE.search("(주)레이언스 [신입 가능] FW QA")
    assert _PRIVATE_NOISE_RE.search("(주)온코소프트 국내 영업")
    assert _PRIVATE_ALT_RE.search("지멘스 헬시니어스 의료기기 RA 인허가")
    print("PASS test_org_aliases_and_alt_jobs_filters")


def test_merge_helpers():
    m_e = merge_elig(
        {"jobs": {"j1": {"req": "무관", "auto": True, "time": "17:00", "gv": 1, "grad": False}}, "wk": {"w1": "토"}},
        {"jobs": {"j1": {"req": "무관", "auto": True, "deadline": "2026-12-30", "gv": 2, "grad": True}}, "wk": {"w2": "일"}},
    )
    assert m_e["jobs"]["j1"]["deadline"] == "2026-12-30"
    assert m_e["jobs"]["j1"]["time"] == "17:00"
    assert m_e["jobs"]["j1"]["grad"] is True and m_e["jobs"]["j1"]["gv"] == 2
    assert set(m_e["wk"].keys()) == {"w1", "w2"}

    m_j = merge_jobs(
        {"hospitals": [{"site": "https://kr.hosp", "status": "kr_only"}], "jobs": [{"id": "a", "closed": False, "tier": "상급종합"}]},
        {"jobs": [
            {"id": "a", "closed": False, "tier": "상급종합", "unalerted": True},
            {"id": "b", "closed": False, "tier": "상급종합", "site": "https://kr.hosp"},
        ]},
    )
    by_id = {j["id"]: j for j in m_j["jobs"]}
    assert by_id["a"].get("unalerted") is True
    assert "b" in by_id
    print("PASS test_merge_helpers")


def test_app_server_security_guards():
    from src.app_server import AppHandler

    class Dummy:
        def __init__(self, headers):
            self.headers = headers

    ok_d = Dummy({"Host": "127.0.0.1:8765", "Origin": "http://127.0.0.1:8765", "Content-Type": "application/json; charset=utf-8"})
    bad_origin = Dummy({"Host": "127.0.0.1:8765", "Origin": "https://evil.example", "Content-Type": "application/json"})
    bad_ct = Dummy({"Host": "127.0.0.1:8765", "Origin": "http://127.0.0.1:8765", "Content-Type": "text/plain"})
    bad_host = Dummy({"Host": "evil.example:8765", "Origin": "http://127.0.0.1:8765", "Content-Type": "application/json"})
    assert AppHandler._is_safe_local_post(ok_d) is True
    assert AppHandler._is_safe_local_post(bad_origin) is False
    assert AppHandler._is_safe_local_post(bad_ct) is False
    assert AppHandler._is_safe_local_post(bad_host) is False
    print("PASS test_app_server_security_guards")


def test_parttime_dates_and_long_failed():
    import datetime as dt
    from src.tracker import _are_duplicate_agg_jobs, long_failed

    job = lambda t: {"org": "삼성본신경외과", "field": t, "type": "파트타임", "note": "메디잡 수집", "dept": "영상의학과", "deadline": "2027-01-06"}
    assert not _are_duplicate_agg_jobs(job("1/16 (토) 방사선사 아르바이트"), job("1/6(수), 1/15(금) 방사선사 아르바이트"))
    assert _are_duplicate_agg_jobs(job("토요일 알바 모집"), job("토요일 알바 모집"))

    h = lambda name, status, last: {"name": name, "status": status, "last_ok": last}
    got = long_failed(
        [h("a", "kr_only", "2027-01-01 09:00"), h("b", "kr_only", "2027-01-03 09:00"), h("c", "ok", "2027-01-01 09:00"),
         h("d", "error", "2026-12-20 09:00"), h("e", "error", "")],
        dt.date(2027, 1, 4),
    )
    assert [x["name"] for x in got] == ["a", "d"], got
    print("PASS test_parttime_dates_and_long_failed")


def test_extract_date_range():
    # 기본 YYYY.MM.DD ~ YYYY.MM.DD / 시각 포함 / 한글 년월일
    assert extract_date_range("접수기간 2026.12.21 ~ 2026.12.28") == ("2026-12-21", "2026-12-28")
    assert extract_date_range("2026-12-21 09:00 ~ 2026-12-31 17:00 마감") == ("2026-12-21", "2026-12-31")
    assert extract_date_range("2026년 12월 21일 ~ 2027년 1월 5일") == ("2026-12-21", "2027-01-05")
    # 2자리 연도
    assert extract_date_range("기간: 26.12.20 ~ 26.12.29") == ("2026-12-20", "2026-12-29")
    # 종료일 연도 생략 + 연말→연초 롤오버
    assert extract_date_range("접수: 2026.12.21 ~ 12.28") == ("2026-12-21", "2026-12-28")
    assert extract_date_range("접수: 2026.12.28 ~ 01.05") == ("2026-12-28", "2027-01-05")
    # 등록일이 먼저 나오는 3개 날짜 텍스트에서 명시적 범위 우선
    assert extract_date_range("등록일 2026.12.15 | 접수기간 2026.12.20 ~ 2026.12.29") == ("2026-12-20", "2026-12-29")
    # "12월 5차" 는 날짜가 아니라 회차로 무시해야 함
    assert extract_date_range("2026년 12월 5차 정규직 채용 (2026.12.21 ~ 2026.12.28)") == ("2026-12-21", "2026-12-28")
    # 단일 날짜 / 잘못된 달력 날짜 / 빈 문자열
    assert extract_date_range("마감일 2026.12.30") == ("2026-12-30", None)
    assert extract_date_range("2026.02.31 ~ 2026.03.05") == ("2026-03-05", None)
    assert extract_date_range("") == (None, None)
    print("PASS test_extract_date_range")


def main():
    for fn in (
        test_volatile_title_and_job_id_stability,
        test_classifier_role_emp_dept,
        test_mmdd_deadline_prefers_end_date,
        test_org_aliases_and_alt_jobs_filters,
        test_merge_helpers,
        test_app_server_security_guards,
        test_parttime_dates_and_long_failed,
        test_extract_date_range,
    ):
        fn()
    print("ALL 8 BACKEND UNIT TESTS PASSED")


if __name__ == "__main__":
    main()
