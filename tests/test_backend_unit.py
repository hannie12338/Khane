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
    assert classify_employment("한시임기제 공무원(방사선사) 경력경쟁채용시험") == ("기간제", "")
    assert classify_employment("방사선사 경력직 채용")[1] == "경력"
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


def test_server_restarts_on_new_code() -> None:
    import threading
    import src.app_server as srv

    class Fake:
        stopped = threading.Event()
        def shutdown(self): self.stopped.set()

    orig = srv._code_version, srv._new_code_loads
    ver, ok = ["old"], [False]
    try:
        srv._code_version, srv._new_code_loads = lambda: ver[0], lambda: ok[0]
        fake, restart = Fake(), threading.Event()
        threading.Thread(target=srv._watch_code, args=(fake, restart, "old", 0.01), daemon=True).start()
        assert not restart.wait(0.1)  # 그대로면 안 뜬다
        ver[0] = "broken"
        assert not restart.wait(0.15)  # 깨진 코드면 옛 서버를 지킨다
        with srv.SCAN_LOCK:
            ok[0], ver[0] = True, "new"
            assert not restart.wait(0.15)  # 수집 중이면 기다린다
        assert restart.wait(2) and fake.stopped.wait(2)
    finally:
        srv._code_version, srv._new_code_loads = orig
        for lock in (srv.SCAN_LOCK, srv.GIT_LOCK, srv.DATA_LOCK):
            if lock.locked():
                lock.release()
    print("PASS test_server_restarts_on_new_code")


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
        test_p1_collection_reliability,
        test_site_dates_and_times,
        test_closing_time_reminders,
        test_audit_fixes_1230,
        test_run_failure_alert,
        test_stable_job_list,
        test_audit_fixes_1231,
        test_grad_tag_in_alert,
        test_public_hospital_boards,
        test_server_restarts_on_new_code,
        test_work_terms,
        test_employment_and_names,
        test_unread_jobs_rest_for_a_day,
    ):
        fn()
    print("ALL 23 BACKEND UNIT TESTS PASSED")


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
    # D6: 탄력적근로시간제·선택적근로시간제·대진의료재단·주말근무X 등은 파트타임/알바가 아니다
    from src.classifier import extract_job_specs, is_alba_job
    assert classify_employment("[계약직:탄력적근로시간제] 영상의학팀 방사선사")[0] == "계약직"
    assert classify_employment("시간제 방사선사 모집")[0] == "파트타임"
    sev_title = "[일반-신촌] 방사선사(계약직:탄력적근로시간제) 세브)영상의학팀 26.12 모집"
    assert classify_employment(sev_title)[0] == "계약직"
    assert "단시간" not in extract_job_specs(sev_title)
    assert not is_alba_job({"tier": "상급종합", "type": "계약직", "field": sev_title})
    assert not is_alba_job({"tier": "상급종합", "type": "정규직", "field": "선택적근로시간제 영상의학과 방사선사"})
    assert not is_alba_job({"tier": "일반종합", "type": "정규직", "field": "[대진의료재단 분당제생병원] 영상의학과 방사선사 모집"})
    assert not is_alba_job({"tier": "의원·로컬", "type": "계약직", "field": "●[채용 시 부터~주4일/주말근무X]● 방사선사 계약직 모집"})
    assert not is_alba_job({"tier": "의원·로컬", "type": "정규직", "field": "강남역 재활의학센터 방사선사 추가 채용 (주4일, 주말근무)"})
    assert is_alba_job({"tier": "의원·로컬", "type": "채용공고", "field": "시간제 방사선사 모집"})
    assert is_alba_job({"tier": "일반종합", "type": "파트타임", "field": "[오산세종병원] (토요일 고정알바)"})
    assert is_alba_job({"tier": "의원·로컬", "type": "채용공고", "field": "방사선사 대진 구합니다"})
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


def test_p1_collection_reliability() -> None:
    import datetime as dt, gzip, json
    from pathlib import Path
    from src.adapters import ADAPTERS
    from src.adapters import hospitals as ho_mod
    from src.adapters import platforms as pl_mod
    from src import http_client as hc_mod
    from src.classifier import BODY_CONFIRMED, is_radiographer_job
    from src.tracker import KST, update_scan_baseline
    import scripts.kr_auto as kr_auto

    # 1-1: 새 포함 키워드 및 통합 공고 본문 확인
    assert not is_radiographer_job("2027년도 보건직 신규채용")
    assert is_radiographer_job("2027년도 보건직 신규채용", "모집분야: 방사선사 2명")
    assert is_radiographer_job("2027년도 보건직 신규채용", BODY_CONFIRMED)
    assert is_radiographer_job("종합병원 CT실 야간전담 채용")
    assert is_radiographer_job("MRI실 정규직 모집")
    assert is_radiographer_job("X-ray 촬영기사 채용")
    assert is_radiographer_job("엑스레이 일반촬영 담당자")
    assert is_radiographer_job("Radiology technologist")
    assert is_radiographer_job("의료기사 정규직 모집")
    assert not is_radiographer_job("의료기사(임상병리사) 채용")
    assert not is_radiographer_job("영상의학과 간호사 채용")
    # 비방사선사 직종은 BODY_CONFIRMED(이전글·다음글 오탐 등)가 붙더라도 무조건 차단해야 한다
    for bad_title in (
        "재활의학과 계약직원(언어재활사) 채용 공고",
        "응급의학과 계약직원(응급구조사) 채용 공고",
        "[서울병원] 국가검진센터 계약직 임상병리사 공개채용 공고",
        "기간제(물리치료사) 채용공고",
        "조건부정규직 의료업무보조(전산처리사) 모집공고",
        "핵의학과 특수전문학자 초빙",
        "[부산] 초음파실 초음파 보조(업무지원직) 모집",
        "영상의학팀 의료지원직(계약직) 모집",
        "서울송파정형외과 총괄 실장 채용",
    ):
        assert not is_radiographer_job(bad_title, BODY_CONFIRMED), f"Should reject: {bad_title}"
        assert not is_radiographer_job(bad_title, "방사선사"), f"Should reject with extra: {bad_title}"
        assert not pl_mod._needs_body_check(bad_title), f"Should skip body check: {bad_title}"
    # 방사선사가 제목에 명시된 동시채용 공고 및 다직종 보건직 통합 공고(본문 확인)는 정상 통과
    assert is_radiographer_job("특수검진 출장팀 채용 - 간호사/임상병리사/방사선사/프런트")
    assert is_radiographer_job("심장초음파사(경력) 채용")
    assert is_radiographer_job("계약직(보건직,시설직) 공개채용 모집 공고", BODY_CONFIRMED)
    assert is_radiographer_job("2026년도 12월 블라인드 공개채용 계약직 (간호직,보건직,행정직) 모집 공고", BODY_CONFIRMED)
    assert not is_radiographer_job("보건직(임상병리사) 공개채용", BODY_CONFIRMED)
    assert not is_radiographer_job("2027년 동아대학교의료원 진단검사의학실 정규직 임상병리사 공개채용 공고", BODY_CONFIRMED)
    assert not is_radiographer_job("[일반-신촌] 의학물리사(정규직 전환조건 계약직) 연세암)방사선종양학팀 26.12")
    assert not is_radiographer_job("방사선종양학과 간호사 채용 공고")
    assert is_radiographer_job("[일반-용인] 방사선종양학팀 방사선사(계약직) 신규채용 26.12")
    # 이전글/다음글에 방사선사가 있어도 현재 글 본문에 없으면 오탐 금지
    neighbor_html = '<html><body><div class="content">물리치료사 채용</div><table><tr><th>다음글</th><td>방사선종양학과 계약직원(방사선사) 채용 공고</td></tr></table></body></html>'
    assert "방사선사" not in pl_mod._strip_chrome_and_neighbors(neighbor_html)
    assert pl_mod._needs_body_check("2027년도 보건직 신규채용")
    assert pl_mod._needs_body_check("2027년도 일반직 공개채용")
    assert not pl_mod._needs_body_check("간호사 신규채용")

    # generic_html 통합 공고 본문 열어 BODY_CONFIRMED 부착 테스트
    list_html = '<table><tr><td><a href="/view?id=99">2027년도 보건직 신규채용</a></td><td>2026-12-20 ~ 2027-01-10</td></tr></table>'
    detail_html = '<html><body><div>모집분야: 방사선사 3명 (면허 소지자)</div></body></html>'
    orig_pl_fetch = pl_mod.fetch
    orig_bhr = dict(pl_mod.BODY_HAS_RAD)
    try:
        pl_mod.BODY_HAS_RAD.clear()
        def fake_gh_fetch(url, **kw):
            if "view?id=99" in url:
                return hc_mod.HttpResponse(200, url, detail_html, {})
            return hc_mod.HttpResponse(200, url, list_html, {})
        pl_mod.fetch = fake_gh_fetch
        gh_jobs = pl_mod.scrape_generic_html({
            "id": "test_gh",
            "list_url": "https://example.org/list",
            "site_url": "https://example.org/list",
        })
        assert len(gh_jobs) == 1
        assert BODY_CONFIRMED in gh_jobs[0].extra_text
        assert is_radiographer_job(gh_jobs[0].title, gh_jobs[0].extra_text)
    finally:
        pl_mod.fetch = orig_pl_fetch
        pl_mod.BODY_HAS_RAD.clear()
        pl_mod.BODY_HAS_RAD.update(orig_bhr)

    # 1-2: 7일 중앙값 기준선 급감 경고 테스트
    prev = {"scan_hist": {"2026-12-24": 20, "2026-12-25": 22, "2026-12-26": 21, "2026-12-27": 19, "2026-12-28": 20}}
    hist_ok, med_ok, drop_ok = update_scan_baseline(prev, 18, "2026-12-29")
    assert med_ok == 20.0 and not drop_ok and hist_ok["2026-12-29"] == 18
    _, med_bad, drop_bad = update_scan_baseline(prev, 2, "2026-12-29")
    assert med_bad == 20.0 and drop_bad  # 2 < 20 * 0.2 = 4.0
    _, med_short, drop_short = update_scan_baseline({"scan_hist": {"2026-12-28": 20}}, 0, "2026-12-29")
    assert med_short is None and not drop_short  # 3일 미만은 경고 보류

    # 1-3: 대표 포털 20곳 HTML/JSON 픽스처 회귀 테스트
    fix_dir = Path(__file__).resolve().parent / "fixtures" / "portals"
    manifest = json.loads((fix_dir / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest) >= 20, f"Expected >=20 portal fixtures, got {len(manifest)}"
    orig_hc = hc_mod.fetch
    orig_pl = pl_mod.fetch
    orig_ho = ho_mod.fetch
    orig_nbc = pl_mod._needs_body_check
    try:
        pl_mod._needs_body_check = lambda t: False
        for item in manifest:
            with gzip.open(fix_dir / item["file"], "rt", encoding="utf-8") as f:
                data = json.load(f)
            resps = list(data["responses"])
            idx = [0]
            def replay_fetch(url, **kw):
                i = min(idx[0], len(resps) - 1)
                idx[0] += 1
                r = resps[i]
                return hc_mod.HttpResponse(r["status"], r["final_url"], r["text"], {})
            hc_mod.fetch = replay_fetch
            pl_mod.fetch = replay_fetch
            ho_mod.fetch = replay_fetch
            parsed = ADAPTERS[item["adapter"]](data["portal"])
            assert len(parsed) >= item["min_jobs"], f"Fixture {item['id']} parsed {len(parsed)} < {item['min_jobs']}"
            assert all(j.title and j.url for j in parsed[:3]), f"Fixture {item['id']} missing title/url"
    finally:
        hc_mod.fetch = orig_hc
        pl_mod.fetch = orig_pl
        ho_mod.fetch = orig_ho
        pl_mod._needs_body_check = orig_nbc

    # 1-6: 본진/보조 수집기 우선순위 테스트
    import tempfile
    now = dt.datetime(2026, 12, 29, 15, 0, tzinfo=KST)
    with tempfile.TemporaryDirectory() as td:
        rdir = Path(td)
        (rdir / "data").mkdir()
        assert not kr_auto.should_run_collector(rdir, "2026-12-29 14:50", now)[0]
        (rdir / "data/collector_backup.flag").write_text("1")
        assert not kr_auto.should_run_collector(rdir, "2026-12-29 14:30", now)[0]  # 본진 정상 -> 보조 대기
        assert kr_auto.should_run_collector(rdir, "2026-12-29 12:30", now)[0]      # 2.5h 침묵 -> 보조 가동
        (rdir / "data/collector.flag").write_text("1")
        assert kr_auto.should_run_collector(rdir, "2026-12-29 14:59", now) == (True, "primary")

    # 2-1 / A3: 지원 일정 D-1 저녁·D-0 아침 리마인드 및 조용한 시간
    from src.reminders import extract_app_events
    from src.notifier import is_quiet_hours
    sample_apps = {
        "a:1": {
            "org": "세브란스병원",
            "role": "방사선사(영상)",
            "events": [
                {"kind": "1차 면접", "date": "2026-12-30", "time": "10:00", "place": "신촌 본관"},
                {"kind": "최종 발표", "date": "2027-01-05", "time": "", "place": ""},
            ],
        },
        "a:2": {"org": "서울아산병원", "next": "2026-12-29", "nextWhat": "필기"},
        "a:del": {"org": "삭제병원", "del": True, "next": "2026-12-30", "nextWhat": "면접"},
    }
    ev_eve = extract_app_events(sample_apps, dt.datetime(2026, 12, 29, 18, 0, tzinfo=KST))
    assert len(ev_eve) == 1 and ev_eve[0]["org"] == "세브란스병원" and ev_eve[0]["days_left"] == 1
    ev_morn = extract_app_events(sample_apps, dt.datetime(2026, 12, 29, 8, 30, tzinfo=KST))
    assert len(ev_morn) == 1 and ev_morn[0]["org"] == "서울아산병원" and ev_morn[0]["days_left"] == 0
    assert is_quiet_hours(dt.datetime(2026, 12, 29, 23, 10, tzinfo=KST))
    assert is_quiet_hours(dt.datetime(2026, 12, 29, 5, 30, tzinfo=KST))
    assert not is_quiet_hours(dt.datetime(2026, 12, 29, 9, 0, tzinfo=KST))

    # P3: S3 GET Host 검사 & D2/D7 NUL·앞슬래시 정리
    from src.adapters.aggregators import canonicalize_display_org
    from src.app_server import AppHandler
    assert canonicalize_display_org("/지샘병원") == "지샘병원"
    assert "\x00" not in canonicalize_display_org("삼성\x00서울병원")
    h_ok = AppHandler.__new__(AppHandler)
    h_ok.headers = {"Host": "127.0.0.1:8765"}
    assert h_ok._is_safe_local_host()
    h_bad = AppHandler.__new__(AppHandler)
    h_bad.headers = {"Host": "evil.example.com:8765"}
    assert not h_bad._is_safe_local_host()

    # Phase 1 회귀: tracker.py 스코프 검사 + eligibility 졸예 확장 + alt_careers 스키마 무결성
    import inspect
    from src import tracker as tr_mod
    from src.eligibility import grad_ok as _grad_ok
    for fn_name in ("_run_scan_locked", "_run_clinic_sweep_locked"):
        src_code = inspect.getsource(getattr(tr_mod, fn_name))
        assert "today = kst_today()" in src_code, f"{fn_name} must define today"
    assert "portal_health[pid]" not in inspect.getsource(tr_mod._run_clinic_sweep_locked)
    from src.eligibility import image_urls, license_only
    from src.detail_readers import detail_html, has_reader
    import json as _json

    assert license_only("자격요건: 방사선사 면허증 소지자만 지원 가능")
    assert not license_only("면허 소지자 또는 2027년 2월 취득 예정자")
    assert image_urls('<img src="data:image/png;base64,iconAAAA">', "https://x/")[0].startswith("data:image/")

    def fake_send(url, data=None, headers=None):
        if "getJobAllList" in url:
            return _json.dumps({"resultData": [{"projectidx": 7, "jobidx": 99}]})
        if "getProjectJob" in url:
            assert _json.loads(data) == {"projectidx": 7, "jobidx": 99}
            return _json.dumps({"resultData": [{"contents": "<img src=a.png>"}]})
        if "AnnouncementDetail" in url:
            return _json.dumps({"recruitAnnouncementDetail": {"recrDesc": "<p>본문</p>"}})
        if "UIDL" in url:
            return 'for(;;);' + _json.dumps([{"state": {"9": {"text": "<p>면허 소지자</p>"}}}])
        uidl = {"Vaadin-Security-Key": "k", "syncId": 0, "state": {"5": {"caption": "영상의학팀 방사선사 채용"}}}
        return _json.dumps({"v-uiId": 1, "uidl": _json.dumps(uidl)})

    schmc = "https://jobapplication.schmc.ac.kr/x#project=7"
    chamc = "https://recruit.chamc.co.kr/page.ckd#/recruit/announcement/RG1-001/RG1"
    uuh = "https://recruit.uuh.ulsan.kr:8443/uuhrecruit/"
    assert has_reader(schmc) and has_reader(chamc) and has_reader(uuh)
    assert detail_html(schmc, send=fake_send) == "<img src=a.png>"
    assert detail_html(chamc, send=fake_send) == "<p>본문</p>"
    assert "면허" in detail_html(uuh, "영상의학팀 방사선사 채용", send=fake_send)
    assert detail_html(uuh, "없는 공고", send=fake_send) == ""

    assert _grad_ok("방사선사 면허 소지(예정)자")
    assert _grad_ok("2027년 2월 졸업예정자 및 면허 발급예정자")
    assert _grad_ok("졸예 가능")
    assert not _grad_ok("방사선사 면허 소지자 (졸업예정자 지원 불가)")
    assert not _grad_ok("제출서류: 졸업예정증명서 1부")
    alt_doc = json.loads((Path(__file__).resolve().parent.parent / "docs" / "alt_careers.json").read_text(encoding="utf-8"))
    cat_ids = {c["id"] for c in alt_doc.get("categories") or []}
    for tr in alt_doc.get("tracks") or []:
        assert tr.get("category") in cat_ids, f"Invalid category in alt track {tr.get('id')}"
        assert isinstance(tr.get("eligibility"), list), f"eligibility must be list in {tr.get('id')}"
        assert isinstance(tr.get("exam_subjects"), list), f"exam_subjects must be list in {tr.get('id')}"
        assert isinstance((tr.get("pros_cons") or {}).get("pros"), list), f"pros_cons.pros must be list in {tr.get('id')}"
        assert isinstance(tr.get("official_urls"), list), f"official_urls must be list in {tr.get('id')}"
    print("PASS test_p1_collection_reliability")


def test_site_dates_and_times() -> None:
    from src import eligibility as e
    import re
    from src.adapters import aggregators as a
    # 사람인 상세: 실제 시각
    p='<meta name="description" content="x, 마감일:2026-12-31, y"><div>마감일 2026.12.31 14:00</div>'
    r=e.site_dates(p,"https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=1","2026-12-30"); assert r=={"sdl":"2026-12-31","time":"14:00","time_site":False},r
    r=e.site_dates('<meta name="description" content="마감일:채용시">',"https://www.saramin.co.kr/x?rec_idx=1","2026-12-30"); assert r=={"sdl":"2099-12-31"},r
    jk="https://www.jobkorea.co.kr/Recruit/GI_Read/1"
    r=e.site_dates('"validThrough": "2027-01-15T23:59" <p>접수기간 · 방법 마감되었습니다.</p>',jk,"2026-12-30"); assert r["sdl"]=="2027-01-15" and r["site_closed"] and r["time_site"],r
    assert e.site_dates('"validThrough":"2027-11-03T15:00"',jk,"2026-12-30")=={"sdl":"2099-12-31"}
    assert e.site_dates("<p>빈 페이지</p>",jk,"2026-12-30")=={}
    # 확인한 주소가 아니면(병원 공식 공고) 덮어쓰지 않는다
    js=[{"id":"a","url":"https://hosp.example/1","deadline":"2027-01-05"},{"id":"b","url":jk,"deadline":"2027-02-05"}]
    e.apply_site_dates(js,{"a":{"su":jk,"sdl":"2027-01-01"},"b":{"su":jk,"sdl":"2027-01-15"}})
    assert [j["deadline"] for j in js]==["2027-01-05","2027-01-15"]
    # 그림에서 읽은 동아대 형식, 메디잡 24시
    assert e.parse_time("접수기간 : 2026.12.29.(화) ~ 2027.1.8.(금) 08:00까지 마감.","2027-01-08")=="08:00"
    raw='메디잡 온라인 접수 calcRecDeadline("20261231000000");'
    assert e.medijob_time(raw,"2026-12-31")=="23:59" and e.medijob_time(raw,"2027-01-01")==""

    # 잡코리아 목록 카드가 태그 중간에서 잘려도 class="px-2.5" 를 2월 5일로 읽지 않는다
    card = 'data-sentry-component="CardJob" https://www.jobkorea.co.kr/Recruit/GI_Read/9 ' + "x" * 3900 + '<button class="h-[32px] px-2.5 rounded">'
    assert a._parse_mmdd_deadline(a._clean_text(re.sub(r"<[^<>]*$", "", card[:4000]))) is None

    # 잡코리아 목록 데이터의 접수 마감일(번호별), 2070년은 채용 시 마감. 외부 공고 /Ext 는 같은 공고로 본다
    page = r'"id":"11","legacyJobNo":"11","x":1,"applicationPeriod":{"start":"2026-12-01T00:00:00+09:00","end":"2027-01-31T23:00:00+09:00"},' \
           r'"id":"12","legacyJobNo":"12","x":1,"id":"13","legacyJobNo":"13","applicationPeriod":{"start":null,"end":"2070-01-01T00:00:00+09:00"}'
    want = {"11": "2027-01-31", "13": "2099-12-31"}
    assert a._jobkorea_period_ends(page) == want and a._jobkorea_period_ends(page.replace('"', '\\"')) == want
    from src.classifier import canonicalize_url
    assert canonicalize_url(jk + "/Ext?siteCode=WN") == canonicalize_url(jk)
    assert e.agg_detail(jk + "/Ext?siteCode=WN", lambda u: 1 / 0) is None

    # 메디잡·인크루트·널스잡·고용24 상세 마감일·시각 대조
    mj = "https://www.medijob.cc/com/cpn/com_cpn_100_view_02?recruitSeqno=1"
    r = e.site_dates('<div>접수기간/방법 남은시간 시작일 2026.12.01 (화) 마감일 2027.01.08 (금) 지원방법 메디잡 온라인 접수</div>calcRecDeadline("20270108000000")', mj, "2026-12-30")
    assert r == {"sdl": "2027-01-08", "time": "23:59", "time_site": True}, r
    r = e.site_dates('<div>접수기간/방법 남은시간 채용 시 마감 시작일 2026.12.01 마감일 채용 시 마감</div>', mj, "2026-12-30")
    assert r == {"sdl": "2099-12-31"}, r

    inc = "https://job.incruit.com/jobdb_info/jobpost.asp?job=1"
    r = e.site_dates('<div>접수기간 및 방법 남은 기간 : 시작 2026.12.24 (목) 00:00 마감 2027.01.03 (일) 17:30</div>', inc, "2026-12-30")
    assert r == {"sdl": "2027-01-03", "time": "17:30", "time_site": False}, r

    nj = "https://www.nursejob.co.kr/recruit/recruit_view.php?r_idx=1"
    r = e.site_dates('<div>접수기간/방법 구직자 현황</div><div>접수기간/방법 시작일 2026-12-20 마감일 2027-01-25</div>', nj, "2026-12-30")
    assert r == {"sdl": "2027-01-25"}, r
    r = e.site_dates('<div>접수기간/방법 이 채용공고는 인재 채용 시 마감되는 채용공고로서 별도의 마감일이 없습니다.</div>', nj, "2026-12-30")
    assert r == {"sdl": "2099-12-31"}, r

    w24 = "https://www.work24.go.kr/wk/a/b/1500/empDetailAuthView.do?wantedAuthNo=K180012612290018&infoTypeCd=VALIDATION&infoTypeGroup=tb_workinfoworknet"
    r = e.site_dates('<div>접수 마감일 2027.01.05 (화) 24:00 접수 방법</div>', w24, "2026-12-30")
    assert r == {"sdl": "2027-01-05", "time": "23:59", "time_site": True}, r
    r = e.site_dates('<div>접수 기간 2026.12.29 (화) ~ 2027.01.26 (화) 마감일까지</div>', w24, "2026-12-30")
    assert r == {"sdl": "2027-01-26"}, r
    r = e.site_dates('<div>접수 마감일 채용시까지 (마감시간 : 24시)</div>', w24, "2026-12-30")
    assert r == {"sdl": "2099-12-31"}, r
    assert e.site_dates("<script>var msgStr = '구인정보를 확인할 수 없습니다.';</script>", w24, "2026-12-30") == {}
    assert e._work24_fetch_url("https://www.work24.go.kr/wk/a/b/1500/empDetailAuthView.do?wantedAuthNo=K160012612170036&infoTypeCd=VALIDATION").endswith("infoTypeGroup=tb_workinfoworknet")
    assert e._work24_fetch_url("https://www.work24.go.kr/wk/a/b/1500/empDetailAuthView.do?wantedAuthNo=19395106&infoTypeCd=VALIDATION") == ""
    print("PASS test_site_dates_and_times")


def test_closing_time_reminders() -> None:
    import datetime as dt
    from src.reminders import collect_due_bookmark_reminders, extract_closing_time, format_deadline_short_with_time
    from src.notifier import TelegramNotifier

    KST = dt.timezone(dt.timedelta(hours=9))
    jobs = [
        {"id": "donga", "org": "동아대학교병원", "field": "방사선사 채용", "deadline": "2027-01-08", "note": "", "url": "https://donga.example/1"},
        {"id": "gachon", "org": "가천대 길병원", "field": "핵의학팀 채용", "deadline": "2027-01-08", "note": "17:00 마감", "url": "https://gil.example/1"},
    ]
    elig = {"donga": {"time": "08:00"}}
    bms = {"donga": {"starred": True, "stage": "지원예정"}, "gachon": {"starred": True, "stage": "관심"}}

    assert extract_closing_time(jobs[0], elig) == "08:00"
    assert extract_closing_time(jobs[1], elig) == "17:00"
    assert format_deadline_short_with_time("2027-01-08", "08:00") == "1/8 08:00"

    # 1) D-1 저녁 18:00: 오전 조기마감(동아대 08:00)은 전날 저녁 조기마감 알림이 떠야 한다(이미 아침 알림을 받았어도)
    reminded = {"donga:2027-01-07": "2027-01-07 08:00", "gachon:2027-01-07": "2027-01-07 08:00"}
    eve = collect_due_bookmark_reminders(jobs, bms, {}, set(), "", elig, reminded, dt.datetime(2027, 1, 7, 18, 10, tzinfo=KST))
    assert len(eve) == 1 and eve[0]["job"]["id"] == "donga" and eve[0]["kind"] == "early_eve" and eve[0]["close_time"] == "08:00", eve

    # 2) D-0 06:30: 오전 조기마감(동아대 08:00)은 8시 전이라도 미리 알림, 오후 마감(가천 17:00)은 아직 대기
    early_d0 = collect_due_bookmark_reminders(jobs, bms, {}, set(), "", elig, {}, dt.datetime(2027, 1, 8, 6, 30, tzinfo=KST))
    assert len(early_d0) == 1 and early_d0[0]["job"]["id"] == "donga", early_d0

    # 3) D-0 08:05: 동아대(08:00)는 이미 지나 알림 제외, 가천(17:00)만 알림
    late_d0 = collect_due_bookmark_reminders(jobs, bms, {}, set(), "", elig, {}, dt.datetime(2027, 1, 8, 8, 5, tzinfo=KST))
    assert len(late_d0) == 1 and late_d0[0]["job"]["id"] == "gachon" and late_d0[0]["close_time"] == "17:00", late_d0

    # 4) 텔레그램 메시지에 "1/8 08:00" 시각 및 "내일 조기마감" 표기가 들어가는지 확인
    sent_msgs = []
    n = TelegramNotifier(token="t", chat_id="c")
    n.send_message = lambda text, **kw: (sent_msgs.append(text), True)[1]
    assert n.notify_bookmark_reminders(eve)
    assert "내일 조기마감" in sent_msgs[0] and "1/8 08:00" in sent_msgs[0], sent_msgs[0]
    print("PASS test_closing_time_reminders")


def test_audit_fixes_1230():
    """2026-12-30 전체 점검에서 고친 것들."""
    from src import app_server, eligibility as e
    from src.adapters.common import _is_closed_text
    from src.classifier import is_radiographer_job, strip_view_count
    from src.tracker import _are_duplicate_agg_jobs, _sanitize_cached_job, make_job_fingerprint
    import json, tempfile
    from pathlib import Path
    from scripts.merge_data_files import merge_clinic_cache as merge_files

    def merge_clinic_cache(cur, inc):
        with tempfile.TemporaryDirectory() as td:
            ci, cc = Path(td) / "inc.json", Path(td) / "cur.json"
            ci.write_text(json.dumps(inc)); cc.write_text(json.dumps(cur))
            merge_files(ci, cc)
            return json.loads(cc.read_text())

    # 졸업예정 가능 문구를 불가로 읽지 않는다
    for x in ("졸업예정자 지원 가능(군 미필자 제외)", "방사선(학)과 졸업자(졸업예정자 포함)"):
        assert e.grad_ok(x) and not e.grad_no(x), x
    assert e.grad_no("졸업예정자는 지원 불가") and not e.grad_ok("졸업예정자는 지원 불가")
    # 접수 시작 시각을 마감 시각으로 쓰지 않는다
    assert e.parse_time("2027. 1. 5.(화) 09:00 ~ 18:00", "2027-01-05") == "18:00"
    assert e.parse_time("1/5 오전 9시부터 오후 5시까지", "2027-01-05") == "17:00"
    assert e.parse_time("2027년 01월 07일 09시 00분", "2027-01-07") == "09:00"
    # 신입도 뽑는 공고는 막지 않고, 경력만 뽑는 공고는 그대로 막는다
    assert not e.classify("자격요건 방사선사 면허 소지자. 신입 또는 경력 1년 이상")["block"]
    assert e.classify("자격요건 방사선사 면허증 소지자 경력 3년 이상")["block"]
    # 목록 마감일이 연장되면 예전 확인값으로 덮지 않는다
    jk = "https://www.jobkorea.co.kr/Recruit/GI_Read/1"
    ent = {"a": {"su": jk, "sdl": "2027-01-05", "sd_for": "2027-01-05"}}
    js = [{"id": "a", "url": jk, "deadline": "2027-01-20"}]
    e.apply_site_dates(js, ent)
    assert js[0]["deadline"] == "2027-01-20"
    # 병합: 사람이 넣은 것(auto 표시 없음·gm)은 자동 값이 덮지 않는다
    m = merge_elig({"jobs": {"x": {"req": "손", "block": False}, "y": {"req": "손", "auto": True, "gm": 1}}},
                   {"jobs": {"x": {"req": "기계", "auto": True}, "y": {"req": "기계", "auto": True}}})["jobs"]
    assert m["x"]["req"] == "손" and m["y"]["req"] == "손"
    # 의원 캐시: 더 최근 수집을 통째로 쓰고 내려간 공고를 되살리지 않는다
    c = merge_clinic_cache({"synced_ts": 10, "clinic_jobs": [{"id": "old"}], "kr_synced_ts": 10},
                           {"synced_ts": 20, "clinic_jobs": [{"id": "new"}], "kr_synced_ts": 5})
    assert [j["id"] for j in c["clinic_jobs"]] == ["new"] and c["kr_synced_ts"] == 10
    # 마감 판정·직종 판정
    for x in ("~ 2026.12.31 17:00 마감", "채용 공고(마감연장) ~ 2027.01.10", "접수마감일 2027-01-10"):
        assert not _is_closed_text(x), x
    for x in ("[마감] 방사선사", "접수마감", "지원 마감 제2026-88호"):
        assert _is_closed_text(x), x
    assert is_radiographer_job("영상의학과 신규직원 채용 안내", "") and not is_radiographer_job("영상의학과 진료 안내", "")
    # 조회수는 제목이 아니고, 괄호 속 부서가 다르면 다른 공고다
    assert strip_view_count("방사선사 채용 2026.08.14 1234") == "방사선사 채용 2026.08.14" == strip_view_count("방사선사 채용 2026.08.14 조회수 1235")
    assert make_job_fingerprint("가병원", "영상의학팀(MR) 방사선사") != make_job_fingerprint("가병원", "영상의학팀(일반촬영) 방사선사")
    a = {"org": "중앙병원", "field": "방사선사 모집", "region": "서울", "deadline": "2027-01-05", "note": ""}
    assert _are_duplicate_agg_jobs(a, dict(a)) and not _are_duplicate_agg_jobs(a, {**a, "region": "부산"})
    # 캐시 공고는 처음 본 날이 아니라 마지막으로 확인한 날로 버린다
    cj = {"id": "1", "org": "가의원", "field": "방사선사", "tier": "의원·로컬", "deadline": "2099-12-31", "first_seen": "2026-12-01 09:00"}
    assert _sanitize_cached_job({**cj, "_verified": "2026-12-30 09:00"}, {}, "2026-12-25") and not _sanitize_cached_job(cj, {}, "2026-12-25")
    # '이미 마감됨'은 내보낼 때만 적용한다
    d = app_server.apply_dismissed({"jobs": [{"id": "1", "tier": "상급종합"}, {"id": "2", "tier": "상급종합"}]}, {"1": "2026-12-30"})
    assert d["jobs"][0]["closed"] and d["summary"]["open_jobs"] == 1
    print("PASS test_audit_fixes_1230")


def test_run_failure_alert():
    """서버 수집 실패 알림: 연속 횟수, 보내는 때, 비밀값 가리기, 실제로 보내는 내용(모의)."""
    import io, json, os, tempfile
    from unittest import mock
    from scripts import alert_run_failure as f

    run = lambda i, c, st="completed": {"id": i, "status": st, "conclusion": c, "created_at": f"2026-12-31T{i:02d}:00:00Z"}
    assert f.count_streak([run(1, "failure"), run(2, "success"), run(5, None, "in_progress")], "5") == 1
    assert f.count_streak([run(1, "success"), run(2, "failure"), run(3, "cancelled"), run(4, "failure")], "5") == 3
    assert [n for n in range(1, 50) if f.should_alert(n)] == [1, 4, 24, 48]
    log = "Traceback (most recent call last):\n  File x\nNameError: name 'today' is not defined\n"
    assert f.last_error(log) == "NameError: name 'today' is not defined"
    leak = f.last_error("URLError: https://api.telegram.org/bot123456:AbC-d/x key=SECRET", ["SECRET"])
    assert "AbC" not in leak and "SECRET" not in leak, leak

    sent = []

    def fake(req, timeout=0):
        if "api.github.com" in req.full_url:
            return io.BytesIO(json.dumps({"workflow_runs": [run(4, "success")]}).encode())
        sent.append((req.full_url, json.loads(req.data)))
        return io.BytesIO(b"{}")

    with tempfile.NamedTemporaryFile("w", suffix=".log") as t:
        t.write(log); t.flush()
        env = {"TELEGRAM_BOT_TOKEN": "T", "TELEGRAM_CHAT_ID": "C", "GITHUB_RUN_ID": "5", "GITHUB_REPOSITORY": "a/b",
               "TRACKER_OUTCOME": "failure", "TRACKER_LOG": t.name}
        with mock.patch.dict(os.environ, env), mock.patch.object(f.urllib.request, "urlopen", fake):
            assert f.main() == 0
    assert len(sent) == 1 and "NameError" in sent[0][1]["text"] and sent[0][1]["reply_markup"]["inline_keyboard"][0][0]["url"].endswith("/runs/5")
    print("PASS test_run_failure_alert")


def test_stable_job_list():
    """맥과 서버가 같은 공고를 다르게 보지 않게: 마감 판정, 조회수 제목, 이름 정리, 합치는 순서."""
    import itertools
    from src.adapters.aggregators import _CLOSED_DETAIL_RE as closed, _JS_CLOSED_RE as js
    from src.classifier import strip_view_count
    from src import tracker as t

    # 모든 페이지에 있는 메뉴·버튼 안내는 마감이 아니다
    for live in ("마감 임박 공고 마감된 채용공고 온라인 문의", "6. 마감된 채용정보 본 정보는 인크루트의 동의 없이"):
        assert not closed.search(live), live
    for live in ("alert('삭제되었습니다.')", 'alert("즐겨찾기를 삭제했습니다.")'):
        assert not js.search(live), live
    for dead in ("접수기간/방법 마감된 공고입니다.", "접수기간 · 방법 마감되었습니다", "삭제된 공고"):
        assert closed.search(dead), dead
    assert js.search('alert("마감된 지원입니다.")') and js.search("alert('존재하지 않는 페이지입니다')")

    assert strip_view_count("초음파사 채용 (출산휴가 대체) 총무팀 92") == strip_view_count("초음파사 채용 (출산휴가 대체) 총무팀 1,086")
    assert strip_view_count("영상의학과 방사선사 2명 채용") == "영상의학과 방사선사 2명 채용"
    org = t._stable_org("H+양지병원", "영상의학팀 방사선사 모집")
    assert org == t._stable_org(org, "영상의학팀 방사선사 모집")

    def job(i, field, dl, src):
        return {"id": i, "org": "가나병원", "tier": "일반종합", "region": "광주", "dept": "영상의학과", "field": field, "deadline": dl, "note": f"{src} 수집"}
    far, near = (t.kst_today() + t.dt.timedelta(days=n) for n in (25, 5))
    cover = job("a", "영상의학실 방사선사 구인 (육아휴직 대체)", far.isoformat(), "잡코리아")
    plain = job("b", "영상의학실 방사선사 채용", near.isoformat(), "사람인")
    assert not t._are_duplicate_agg_jobs(cover, plain)
    # 대표가 정해져 있으면 나머지 순서가 달라도 결과가 같다
    rest = [plain, job("c", "영상의학실 방사선사 채용", near.isoformat(), "고용24"), job("d", "영상의학실 방사선사 구인 (육아휴직 대체)", far.isoformat(), "메디잡")]
    base = {j["id"]: j for j in [cover] + rest}
    seen = {tuple(sorted(j["field"] + j["deadline"] for j in t._merge_duplicate_jobs([dict(cover)] + [dict(x) for x in o], base))) for o in itertools.permutations(rest)}
    assert len(seen) == 1 and len(next(iter(seen))) == 2, seen
    print("PASS test_stable_job_list")


def test_audit_fixes_1231():
    """12/31 전체 점검에서 고친 것: 지역·급여·졸예·경력 판독, 별표 파일 보호, 마감 변경 알림, 병합."""
    import tempfile
    from pathlib import Path
    from unittest import mock
    from src import eligibility as e, storage as st
    from src.adapters import aggregators as a
    from src.alt_jobs import _ri_hint
    from src.reminders import reminder_key
    from scripts.merge_jobs import merge_jobs

    for text, want in (("전남광주 서구", ("광주", "광주 서구")), ("전남광주통합특별시 순천시", ("전남", "전남 순천시")), ("전남광주 영암군", ("전남", "전남 영암군")),
                       ("부산전체", ("부산", "부산")), ("서울 > 강남구", ("서울", "서울 강남구")), ("서울 중구", ("서울", "서울 중구")), ("광주 북구", ("광주", "광주 북구"))):
        assert a._extract_region(text) == want, (text, a._extract_region(text))
    assert a._extract_salary_from_text("연봉 1,000~1,500만원")[1] != 6000 and a._extract_salary_from_text("1,800만원")[1] == 0
    assert a._extract_salary_from_text("월 350만원")[1] == 4200
    assert a.canonicalize_display_org("의료법인 청언의료재단", "영상의학과 방사선사 모집") == "순천제일병원"

    assert e.grad_ok("방사선사 면허증 소지자 (27년 2월 졸업자 가능)") and not e.grad_ok("방사선사 면허증 소지자")
    assert e.grad_ok("방사선사 면허증 소지자 또는 국가시험 합격자") and e.grad_ok("방사선사 면허증 소지자 또는 국가고시 합격확인서")
    assert e.parse_period_end("1. 접수기간 : 2027.01.04.( 월 ) 12:00 까지 2. 접수방법") == "2027-01-04"
    assert e.parse_period_end("접수기간 : 2026.12.28 ~ 01.05") == "2027-01-05"
    assert not e.classify_agg("경력", "자격요건 방사선사 면허 경력자 우대(연수 무관)")["block"]
    assert e.classify("지원자격 방사선사 면허증 소지자, 방사선 치료 경력 보유자")["block"]
    assert not e.classify("지원자격 방사선사 면허증 소지자. 우대사항 방사선 치료 경력 보유자")["block"]

    assert not _ri_hint("MRI솔루션 영업") and _ri_hint("SRI 면허 필수") and _ri_hint("RI 면허 우대")
    assert "병원" not in reminder_key("i:가나병원|영상:면접:2027-01-05:d1", "event", "T")

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "bookmarks.json"
        with mock.patch.object(st, "BOOKMARKS_PATH", path):
            assert st.load_bookmarks() == {}
            st.save_bookmarks({"a": {"starred": True}})
            st.save_bookmarks({"a": {"starred": True}, "b": {"starred": True}})
            path.write_text('{"a": {"sta', encoding="utf-8")
            assert st.load_bookmarks() == {"a": {"starred": True}}
            assert path.with_name("bookmarks.json.corrupt").exists()

    new = {"id": "n", "org": "다병원", "field": "방사선사 모집", "tier": "일반종합", "site": "m", "unalerted": True}
    assert [j["id"] for j in merge_jobs({"jobs": []}, {"jobs": [new]})["jobs"]] == ["n"]
    assert not merge_jobs({"jobs": []}, {"jobs": [{**new, "unalerted": False}]})["jobs"]
    print("PASS test_audit_fixes_1231")


def test_work_terms():
    """새 공고 본문에서 근무 조건 읽기: 확실한 것만, 다른 직종 칸·없다는 말·둘 중 하나인 조건은 비워 둔다."""
    import tempfile
    from pathlib import Path
    from src import eligibility as e
    from scripts.merge_eligibility import merge
    for text, want in (
        ("방사선사 면허 소지자, 최종학력 평점 (4.5만점 기준) 3.0 이상인 자", "학점 3.0/4.5 이상 필수"),
        ("영상의학팀 방사선사 • 계약기간: 1년 • 주 40시간 근무, 3교대 근무", "계약 1년 · 3교대"),
        ("방사선사 계약기간 22개월", "계약 1년 10개월"),
        ("채용기간 보수 방사선사 1명 검진 업무 채용 시부터 ~ 2027.12.31.", "~2027-12-31"),
        ("방사선사 경력 무관(신입 지원 가능) On Call 근무 가능자 토 08:30~13:00(격주)", "경력 무관 · 콜 근무 있음 · 토요일 격주"),
        ("치과위생사 면허 소지자 * 계약기간: 임용일로부터 ~ 2027.9.30.까지 방사선사 1명 상근 * 계약기간: 임용일로부터 ~ 2027.5.31.까지", "~2027-05-31"),
        ("영상의학팀 방사선사 주말근무 월 2-3회 야간근무 (17:30-익일 08:30)", "야간 근무 있음 · 주말 근무 월 2~3회"),
        ("방사선사 야간근무 수당 별도, 야간근무자 식권 지급", ""),
        ("방사선사 C-arm 및 야간 당직 없습니다.", ""),
        ("방사선사 정규직 (수습 3개월), 계약직 3개월", ""),
        ("방사선사 3교대 근무 또는 통상근무", ""),
        ("방사선사 당직근무 가능자 우대", ""),
        ("방사선사 접수기간 2026.12.28 ~ 2027.01.04", ""),
        ("", ""),
    ):
        assert e.work_terms(text) == want, (text, e.work_terms(text))
    assert e.auto_req("") and e.auto_req(e.UNKNOWN) and e.auto_req("필수 경력 조건 안 보임 (원문도 확인)")
    assert not e.auto_req("경력 조건 없음 · 3교대") and not e.auto_req("경력 무관")
    body = "<p>영상의학과 방사선사 채용. 지원자격: 방사선사 면허 소지자. 계약기간: 1년. 3교대 근무.</p>" + "안내 " * 40
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "e.json"
        base = {"tier": "상급종합", "deadline": "2027-01-20", "closed": False, "site": "https://h.example/list"}
        jobs = [{**base, "id": "new", "org": "가", "field": "방사선사 채용", "url": "https://h.example/1"},
                {**base, "id": "title", "org": "나", "field": "방사선사 채용(졸업예정자 가능)", "url": "https://h.example/2"},
                {**base, "id": "hand", "org": "다", "field": "방사선사 채용", "url": "https://h.example/3"}]
        e.save_json(path, {"jobs": {"hand": {"req": "경력 조건 없음 · 2교대", "block": False, "auto": True, "rv": e.REQ_VER}}})
        e.update_eligibility(jobs, path=path, getter=lambda u: body, image_getter=lambda u: b"", today="2026-12-31")
        got = e.load_json(path, {})["jobs"]
    assert got["new"]["cond"] == "계약 1년 · 3교대", got["new"]
    assert got["title"]["cond"] == "계약 1년 · 3교대" and got["title"]["grad"] is True, got["title"]
    assert "cond" not in got["hand"] and got["hand"]["req"] == "경력 조건 없음 · 2교대", got["hand"]
    merged = merge({"jobs": {"a": {"auto": True, "req": ""}}}, {"jobs": {"a": {"auto": True, "req": "", "cond": "3교대"}}})
    assert merged["jobs"]["a"]["cond"] == "3교대"
    print("PASS test_work_terms")


def test_grad_tag_in_alert():
    """새 공고 텔레그램: 졸예 가능일 때만 표시하고, 못 읽어도 알림은 그대로 나간다."""
    import tempfile
    from pathlib import Path
    from unittest import mock
    from src import eligibility as e, tracker as t
    from src.notifier import TelegramNotifier
    from src.storage import load_json, save_json

    n = TelegramNotifier(token="x", chat_id="1")
    sent = []
    n.send_message = lambda text, **k: sent.append(text) or True
    job = {"id": "a", "org": "가병원", "field": "방사선사 모집", "tier": "일반종합", "deadline": "2027-01-05", "url": "https://a.kr"}
    n.notify_new_job(job); n.notify_new_job({**job, "grad_ok": True})
    n.notify_new_jobs_digest([job]); n.notify_new_jobs_digest([{**job, "grad_ok": True}])
    assert ["졸예" in x for x in sent] == [False, True, False, True]
    assert sent[1].replace("  |  <b>졸예 가능</b>", "") == sent[0] and sent[3].replace(" · <b>졸예 가능</b>", "") == sent[2]

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "e.json"
        save_json(path, {"jobs": {"a": {"grad": True, "gv": e.GRAD_VER, "auto": True}, "old": {"grad": True, "auto": True}}})
        jobs = [job, {**job, "id": "b"}, {**job, "id": "c", "field": "방사선사 모집(졸업예정자 가능)"}]
        asked = []

        def fake(js, day, only_new=False):
            asked.append(([j["id"] for j in js], only_new))
            return "ok"

        with mock.patch.object(e, "PATH", path), mock.patch.object(t, "_run_eligibility", fake):
            out = t.tag_grad_ok(jobs, "2026-12-31")
            assert [bool(j.get("grad_ok")) for j in out] == [True, False, True] and "grad_ok" not in job
            assert asked == [(["b", "c"], True)]
        with mock.patch.object(e, "PATH", path), mock.patch.object(t, "_run_eligibility", side_effect=RuntimeError("x")):
            assert [j["id"] for j in t.tag_grad_ok(jobs, "2026-12-31")] == ["a", "b", "c"]
        e.update_eligibility([{**job, "url": ""}], path=path, getter=lambda u: "", today="2026-12-31", prune=False)
        assert "old" in load_json(path, {})["jobs"]
    print("PASS test_grad_tag_in_alert")


def test_public_hospital_boards():
    """서울시 공용 게시판·그리팅·onclick 게시판 읽기, 나라일터 마감일로 채우기."""
    import json
    from types import SimpleNamespace
    from unittest import mock
    from src import tracker as t
    from src.adapters import platforms as p
    from src.classifier import make_job_id
    from src.detail_readers import detail_html, has_reader

    today = p.kst_today().isoformat()
    page = lambda text: SimpleNamespace(text=text, url="http://b.kr/list.do")
    rows = [{"nttNo": 1, "sj": "기간제(방사선사) 채용 공고", "writngDe": f"{today} 09:00.00", "etcData12": "2099-01-02"},
            {"nttNo": 2, "sj": "방사선사 채용 공고", "writngDe": "2020-01-01 09:00.00"},
            {"nttNo": 3, "sj": "방사선사 채용 재공고", "writngDe": f"{today} 09:00.00", "etcData12": "2020-01-01"}]
    board = json.dumps({"listVO": {"listObject": rows}, "boardEtcDataList": [{"etcIemNo": 12, "etcIemNm": "채용마감일자"}]})
    site = "https://sbhosp.seoul.go.kr/recruitment-exam"
    with mock.patch.object(p, "fetch", lambda u, **k: page(board)):
        jobs = p.scrape_seoulboard({"id": "x", "board_no": 7005, "site_url": site})
    assert [(j.deadline, j.closed) for j in jobs] == [("2099-01-02", False), ("", True), ("", False)]
    assert has_reader(jobs[0].url) and make_job_id("x", jobs[0].url, "가") != make_job_id("x", jobs[1].url, "가")
    asked = []
    detail = json.dumps({"bbsTypeVO": {"cn": "<p>본문</p>", "bbsFileList": [{"orginlFileNm": "방사선사 공고.hwpx"}]}})
    assert "방사선사 공고" in detail_html(jobs[0].url, send=lambda u, *a: asked.append(u) or detail)
    assert asked == ["https://seoulboard.seoul.go.kr/front/1/bbs.json?bbsNo=7005"]

    def greeting(openings):
        q = [{"queryKey": ["openings"], "state": {"data": openings}}] if openings is not None else []
        body = json.dumps({"props": {"pageProps": {"dehydratedState": {"queries": q}}}})
        with mock.patch.object(p, "fetch", lambda u, **k: page(f'<script id="__NEXT_DATA__" type="application/json">{body}</script>')):
            return p.scrape_greeting({"list_url": "https://a.career.greetinghr.com/ko/guide"})

    job = greeting([{"openingId": 7, "title": "방사선사 모집", "deploy": True, "openDate": "2026-12-30T15:30:00Z", "dueDate": "2027-01-05T09:00:00Z"}])[0]
    assert (job.start, job.deadline, job.note, job.url) == ("2026-12-31", "2027-01-05", "18:00 마감", "https://a.career.greetinghr.com/ko/o/7")
    assert greeting([]) == []
    try:
        greeting(None)
        raise AssertionError("목록이 없으면 오류여야 한다")
    except ValueError:
        pass

    html_rows = "<tr><td><a href=\"javascript:void(0);\" onclick=\"fnView('28', 'B');\">방사선사 채용 공고</a></td><td>" + today + "</td></tr>" \
                "<tr><td><a href=\"/v.do;jsessionid=AB12?no=3\">방사선사 모집 재공고</a></td><td>" + today + "</td></tr>"
    with mock.patch.object(p, "fetch", lambda u, **k: page(html_rows)):
        got = p.scrape_generic_html({"id": "y", "list_url": "http://b.kr", "site_url": "http://b.kr/list.do", "strict": True,
                                     "onclick_re": r"fnView\('(\d+)'", "onclick_url": "http://b.kr/v.do?n={0}"})
    assert [j.url for j in got] == ["http://b.kr/v.do?n=28", "http://b.kr/v.do?no=3"]

    mine = {"org": "국립재활원", "field": "한시임기제 공무원(방사선사) 채용시험 재공고", "tier": "공공·의료원", "deadline": ""}
    gov = {"org": "보건복지부 국립재활원", "title": "국립재활원 한시임기제 공무원(방사선사) 채용시험 재공고", "source": "나라일터", "deadline": "2027-01-06"}
    a, b = dict(mine), dict(mine)
    t.fill_deadline_from_gojobs([a], [gov], "2026-12-31")
    t.fill_deadline_from_gojobs([b], [gov, {**gov, "deadline": "2027-01-09"}], "2026-12-31")
    assert a["deadline"] == "2027-01-06" and b["deadline"] == ""
    print("PASS test_public_hospital_boards")


def test_employment_and_names():
    """고용형태를 사이트 칸·원문에서 읽기, 지난 하루 알바 빼기, 병원 이름 나뉨 막기."""
    import datetime as dt

    from src import eligibility as e, tracker as t
    from src.adapters import aggregators as a
    from src.classifier import employment_with_site, oneday_passed, site_employment

    assert [site_employment(x) for x in ("정규직", "계약직,협의", "정규직·계약직", "")] == ["정규직", "계약직", "정규직·계약직", ""]
    assert employment_with_site("방사선사 모집", "", "정규직")[0] == "정규직"
    assert employment_with_site("방사선사 계약직 모집", "", "정규직")[0] == "계약직"
    assert employment_with_site("방사선사 하루 알바", "", "정규직")[0] == "파트타임"
    assert e.read_emp("고용형태 : 정규직 (수습 3개월)", "") == "정규직"
    assert e.read_emp("", "정규직원과 같이 복리후생 제공") == ""

    today = dt.date(2026, 12, 31)
    for title, passed in (("알바(12/28일~12/31일까지)", False), ("12/23~ 장단기 가능 알바", False), ("12월28일부터 알바", False),
                          ("12월 29일, 1월 12, 13일 알바", False), ("알바 주 2회", False), ("12월4,5일 알바", True),
                          ("9월 14~16일, 3일간 단기알바", True), ("알바 12/26(토), 12/28(월)", True)):
        assert oneday_passed(title, today) is passed, title

    assert a._STALE_POST.search("7달전 등록") and a._STALE_POST.search("2년전 등록") and not a._STALE_POST.search("5달전 등록")
    name = a.canonicalize_display_org
    assert name("우리병원", "[정규직] 포천우리병원에서 함께") == "포천우리병원" and name("우리병원", "수원 우리병원 영상") == "우리병원"
    assert a.region_org("부민병원", "서울") == "서울 부민병원" and a.region_org("부민병원", "부산") == "부민병원"

    copy = {"org": "일산차병원", "field": "심혈관센터 방사선사 채용", "type": "계약직", "deadline": "2027-01-07", "dept": "혈관조영"}
    mine = {**copy, "type": "채용공고", "note": "", "closed": False}
    other = {**mine, "field": "초음파실 모집", "deadline": "2027-02-01", "dept": "초음파"}
    t._lend_type(copy, t._norm_org("일산차병원"), [mine, other])
    assert (mine["type"], other["type"]) == ("계약직", "채용공고")

    from src.classifier import extract_date_range
    assert extract_date_range("[검진팀] 초음파사 채용 2026-12-09 ~ 2999-12-31 총무팀 92") == ("2026-12-09", "2099-12-31")
    assert extract_date_range("2026-12-09 ~ 2026-12-20") == ("2026-12-09", "2026-12-20")
    assert name("안동의료재단", "방사선사 채용") == "안동병원"
    assert name("㈔한국건강관리협회 대구지부", "방사선사") == name("한국건강관리협회대구지부", "방사선사") == "한국건강관리협회 대구지부"
    ext = "접수기간 · 방법 마감일은 기업의 사정으로 인해 조기 마감 또는 변경될 수 있습니다 %s시작일 2026.12.21(월) 마감일 2027.02.15(월)"
    url = "https://www.jobkorea.co.kr/Recruit/GI_Read/1"
    assert e.site_dates(ext % "마감되었습니다. ", url, "2026-12-31").get("site_closed") is True
    assert not e.site_dates(ext % "", url, "2026-12-31").get("site_closed")
    gone = {"org": "가나의원", "field": "(12월 28일 당일만) 방사선사 구함", "type": "채용공고", "tier": "의원·로컬", "deadline": "2099-12-31", "_verified": "2099-01-01"}
    assert t.ONLY_THAT_DAY_RE.search(gone["field"]) and oneday_passed(gone["field"], today)
    # 보건협회·보건소·공립병원은 의원·로컬이 아니라 공공이다
    pub = lambda org: a._classify_aggregator_org(org, "방사선사 채용", "")
    for org in ("한국건강관리협회 대구지부", "㈔한국건강관리협회 부산서부", "대한산업보건협회 대구지역본부", "대한결핵협회서울시지부", "인구보건복지협회 울산광역시지회 가족보건의원",
                "강남구보건소", "가나군보건의료원", "울산광역시립노인병원", "칠곡군립노인요양병원", "울산광역시 울주군 울주병원"):
        assert pub(org) == "공공·의료원", org
    for org in ("보건소앞내과의원", "연세국민건강내과의원", "가나검진의원", "가나요양병원", "한국의학연구소"):
        assert pub(org) == "의원·로컬", org
    assert name("대한결핵협회서울시지부", "") == name("대한결핵협회 서울특별시지부", "") == "대한결핵협회 서울특별시지부"
    assert name("한국건강관리협회 부산서부", "") == "한국건강관리협회 부산서부지부"
    official = {"org": "대한결핵협회", "region": "서울", "deadline": "2027-01-03"}
    assert t._assoc_key(official) == t._assoc_key({**official, "org": "대한결핵협회 서울특별시지부"}) != t._assoc_key({**official, "region": "경기"})
    assert t._assoc_key({**official, "deadline": "2099-12-31"}) is None and t._assoc_key({**official, "org": "가나의원"}) is None
    # 메디잡: 등록도 수정도 반년 넘은 '채용시 마감' 글만 뺀다. 최근에 고친 글과 상세를 못 읽은 글은 남긴다
    from types import SimpleNamespace as NS
    dates = {"old": "2025.02.17", "renewed": "2026.12.30", "dated": "2025.02.17"}
    posts = [a.RawJob(title=k, url=k, deadline="2027-01-31" if k == "dated" else "2099-12-31") for k in ("old", "renewed", "dated", "broken", "recent")]
    real_fetch = a.fetch
    a.fetch = lambda url, **kw: NS(text=f"최근 업데이트일 <b>{dates[url]}</b>")  # broken 은 KeyError = 읽기 실패
    try:
        kept = a._drop_stale_medijob(posts, {"old": "20250217", "renewed": "20250217", "dated": "20250217", "broken": "20250217", "recent": "20261201"}, today)
    finally:
        a.fetch = real_fetch
    assert [j.url for j in kept] == ["renewed", "dated", "broken", "recent"]
    from src.classifier import last_year_post
    assert last_year_post("2025년 가나시보건소 방사선사 채용", "2099-12-31", today) and not last_year_post("2026년 방사선사 채용", "2099-12-31", dt.date(2027, 2, 1))
    assert not last_year_post("2025년 방사선사 채용", "2027-01-08", today)
    # 요양·치과·안과·이비인후과·외과 등도 '방사선사' 공고면 의원·로컬로 모은다
    tier = lambda org, title: a._classify_aggregator_org(org, title, "")
    for org, title in (("가나요양병원", "방사선사 구인"), ("가나 유 외과", "방사선사 정규직 모집"), ("가나치과병원", "방사선사 모집"),
                       ("가나이비인후과", "방사선사 채용"), ("가나안과병원", "방사선사 모집"), ("(주) 가나의료재단 다라노인요양병원", "방사선사 모집"),
                       ("(의)가나의료재단", "다라요양병원에서 방사선사 구인")):
        assert tier(org, title) == "의원·로컬", org
    for org, title in (("가나요양병원", "간호조무사 모집"), ("가나치과의원", "치과위생사 모집"), ("가나치과재료(주)", "방사선사 우대"),
                       ("(주)가나커리어", "[다라요양병원] 방사선사 채용"), ("가나안과의원", "해외영업 방사선사"), ("(주)가나메디칼", "의료기기 임상 방사선사")):
        assert tier(org, title) is None, org
    assert "병원" not in name("의료법인 가나의료재단", "요양병원 방사선사 모집") and name("(의)가나의료재단", "다라요양병원에서 구인") == "다라요양병원"
    from src.classifier import is_radiographer_job
    assert is_radiographer_job("정밀/입체 초음파 기사 모집") and not is_radiographer_job("초음파 기사장비 관리 간호사")
    print("PASS test_employment_and_names")


def test_unread_jobs_rest_for_a_day():
    """안 열리는 공고는 그날 다시 읽지 않고, 못 읽은 의원 공고를 '졸예 언급 없음'으로 굳히지 않는다."""
    import tempfile
    from unittest import mock
    from urllib.error import HTTPError
    from src import eligibility as e
    asked = []

    def missing(url):
        asked.append(url)
        raise HTTPError(url, 404, "Not Found", {}, None)

    def run(path, job, getter, day="2026-12-31"):
        asked.clear()
        e.update_eligibility([job], path=path, getter=getter, image_getter=lambda u: b"", today=day)
        return e.load_json(path, {})

    with tempfile.TemporaryDirectory() as td:
        base = {"deadline": "2027-01-20", "closed": False, "site": "https://h.example/list", "field": "방사선사 채용"}
        hosp = {**base, "id": "h", "org": "가", "tier": "상급종합", "url": "https://h.example/1"}
        path = Path(td) / "h.json"
        run(path, hosp, missing)
        run(path, hosp, missing)
        assert not [u for u in asked if u == hosp["url"]][e.MAX_TRIES:] and hosp["url"] in e.load_json(path, {})[e.DEAD_KEY]
        clinic = {**base, "id": "c", "org": "나의원", "tier": "의원·로컬", "url": "https://www.medijob.cc/1"}
        path = Path(td) / "c.json"
        e.save_json(path, {"jobs": {"c": {"req": "", "block": False, "auto": True, "time": "18:00", "tv": e.TIME_VER, "td": clinic["deadline"],
                                            "su": clinic["url"], "sver": e.SITE_VER, "sdl": clinic["deadline"], "sday": "2026-12-31"}}})
        got = run(path, clinic, missing)
        assert asked and "gv" not in got["jobs"]["c"], got
        run(path, clinic, missing)
        assert not asked  # 같은 날은 쉰다
        run(path, clinic, missing, day="2027-01-01")
        assert asked  # 다음 날 다시 본다
        # 마감일 없는 그림 공고: 글을 못 읽으면 그날은 그만
        picture = {**hosp, "id": "p", "deadline": "", "tier": "일반종합"}
        path = Path(td) / "p.json"
        e.save_json(path, {"jobs": {"p": {"req": "경력 무관", "block": False, "auto": True, "cv": 1, "rv": e.REQ_VER, "time": "", "tv": e.TIME_VER, "gv": e.GRAD_VER}}})
        page = lambda u: asked.append(u) or "<p>그림 공고</p>"
        with mock.patch.object(e, "ocr_images", lambda *a, **k: ""):
            got = run(path, picture, page)
            assert asked and got["jobs"]["p"][e.DL_DAY_KEY] == "2026-12-31"
            run(path, picture, page)
            assert not asked
    both = merge_elig({"dead": {"a": "1"}, "jobs": {"x": {"auto": True}}}, {"dead": {"b": "1"}, "jobs": {"x": {"auto": True, "dl_day": "2026-12-31"}}})
    assert both["dead"] == {"a": "1", "b": "1"} and both["jobs"]["x"]["dl_day"] == "2026-12-31"
    print("PASS test_unread_jobs_rest_for_a_day")


if __name__ == "__main__":
    main()
