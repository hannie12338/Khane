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
            {"id": "b", "closed": False, "tier": "상급종합", "site": "https://kr.hosp", "unalerted": True},
        ]},
    )
    by_id = {j["id"]: j for j in m_j["jobs"]}
    # 서버가 이미 알린 a 에 맥의 '알림 대기' 표시를 다시 붙이면 두 번 알림이 간다
    assert "unalerted" not in by_id["a"]
    # 서버가 못 본 국내 전용 공고 b 는 표시째로 이어받아 다음 실행에 알린다
    assert by_id["b"].get("unalerted") is True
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


def test_autostart_requires_collector_flag():
    import tempfile
    import src.app_server as srv
    orig_root = srv.ROOT
    try:
        with tempfile.TemporaryDirectory() as td:
            srv.ROOT = Path(td)
            res = srv.set_autostart(True, 15)
            assert "error" in res and "collector.flag" in res["error"], res
    finally:
        srv.ROOT = orig_root
    print("PASS test_autostart_requires_collector_flag")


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
        test_review_fixes_1228,
        test_autostart_requires_collector_flag,
    ):
        fn()
    print("ALL 10 BACKEND UNIT TESTS PASSED")


def test_review_fixes_1228():
    import datetime as dt
    from src.tracker import _checked_recently, long_failed, mac_down, kr_only_stale
    from src.eligibility import grad_no, grad_ok
    from src.classifier import classify_employment
    from src.tracker import KST
    # R1: 서버가 '확인 시각'만 갱신한 국내 전용 병원은 실제 성공 시각으로 판단해 맥이 건너뛰지 않는다
    stuck = {"status": "kr_only", "last_checked": "2026-12-28 21:00", "last_ok": "2026-12-27 14:01"}
    assert not _checked_recently(stuck, "2026-12-28 21:10")
    fresh = {"status": "kr_only", "last_checked": "2026-12-28 21:00", "last_ok": "2026-12-28 20:00"}
    assert _checked_recently(fresh, "2026-12-28 21:10")
    # R2: 한 번도 성공 못 한 국내 전용 사이트도 '오래됨'
    assert long_failed([{"name": "메디잡", "status": "kr_only", "last_ok": ""}], dt.date(2026, 12, 28))
    now = dt.datetime(2026, 12, 28, 21, 0, tzinfo=KST)
    assert kr_only_stale({"status": "kr_only", "last_ok": "2026-12-27 14:01"}, now)
    assert not kr_only_stale({"status": "kr_only", "last_ok": "2026-12-28 19:00"}, now)
    # R3: 낮에 3시간, 밤에도 8시간 넘게 맥 신호가 없으면 멈춤
    assert mac_down("2026-12-28 17:00", now) and not mac_down("2026-12-28 19:30", now)
    assert not mac_down("2026-12-28 23:40", dt.datetime(2026, 12, 29, 6, 0, tzinfo=KST))
    assert mac_down("2026-12-28 21:00", dt.datetime(2026, 12, 29, 6, 0, tzinfo=KST))
    # D1: 1.5T·2.5년·학점은 마감일이 아니다
    for t in ("MRI 1.5T 경력 우대", "경력 2.5년 이상", "4.5 만점 3.5 이상", "연봉 3.2천"):
        assert _parse_mmdd_deadline(t) is None, t
    assert _parse_mmdd_deadline("MRI 1.5T 01/09(금)").endswith("-01-09")
    # D6: 탄력적근로시간제는 파트타임이 아니다
    assert classify_employment("[계약직:탄력적근로시간제] 영상의학팀 방사선사")[0] == "계약직"
    assert classify_employment("시간제 방사선사 모집")[0] == "파트타임"
    # M4: 졸업예정자 '불가'는 적혀 있을 때만
    assert grad_no("졸업예정자 지원 불가") and not grad_no("방사선사 면허 소지자")
    assert grad_ok("면허 취득예정자 지원 가능") and not grad_no("면허 취득예정자 지원 가능")
    # 여러 직종 공고: 간호사 칸의 '임상 경력 3년'·조리사 칸의 '고등학교 졸업자'를 방사선사 조건으로 읽지 않는다
    from src.eligibility import classify_ocr
    multi = ("■ 채용정보 응시 부문 지원 자격 업무 내용\n"
             "[필수] 전문학사 학위 이상 소지자 간호처 간호사 (진료지원)\n[필수] 간호사 면허 소지자\n[필수] 임상 경력 3년 이상인 자\n"
             "[필수] 전문학사 학위 이상 소지자 진료처 방사선사 [필수] 최종학력 평점 3.0 이상인 자\n[필수] 방사선사 면허 소지자\n"
             "[필수] 고등학교 이상 졸업자 조리사 [필수] 한식 조리사 면허 소지자\n")
    assert not classify_ocr(multi)["block"] and not grad_no(multi)
    assert classify_ocr(multi.replace("[필수] 방사선사 면허 소지자", "[필수] 방사선사 면허 소지자 [필수] 임상 경력 2년 이상인 자"))["block"]
    print("PASS test_review_fixes_1228")


if __name__ == "__main__":
    main()
