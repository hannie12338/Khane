#!/usr/bin/env python3
"""수집 시작 전 지난 공고를 data/history.json에 채운다. 검색으로 확인한 공고만 (month = 접수 시작 월)."""
import json, hashlib, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.tracker import summarize_history

C, R, P = "계약직", "정규직", "채용공고"
Y = "https://www.meducalcampus.com/recruitment"
ROWS = [
 ("세브란스병원","2026-01","영상의학팀 계약직 (탄력근무) 3명",C,"영상의학과","https://yuhs.recruiter.co.kr/app/jobnotice/view?systemKindCode=MRS2&jobnoticeSn=240986"),
 ("세브란스병원","2026-01","방사선종양학팀 방사선사",P,"방사선종양학과","https://radioactive.hsc.ac.kr/radioactive/community/job.do?mode=view&articleNo=216110"),
 ("세브란스병원","2026-02","영상의학팀 계약직",C,"영상의학과","https://job.incruit.com/jobdb_info/jobpost.asp?job=2602230001662"),
 ("강남세브란스병원","2026-03","영상의학팀 계약직",C,"영상의학과","https://m.jobkorea.co.kr/Recruit/Co_Read/Recruit/C/ydgene"),
 ("강남세브란스병원","2026-07","영상의학과 정규직(전환조건)",R,"영상의학과","https://www.jobkorea.co.kr/company/16152114/recruit"),
 ("연세대학교 원주세브란스기독병원","2025-12","2026회계연도 정규직 공채 (영상의학과·방사선종양학과)",R,"영상의학과","https://jasoseol.com/recruit/101745"),
 ("삼성서울병원","2026-01","영상의학검사실 경력직",P,"영상의학과","https://www.haijob.co.kr/posting/10888"),
 ("삼성서울병원","2026-04","방사선종양학과 경력직 정규직",R,"방사선종양학과","https://www.samsunghospital.com/home/recruit/recruitInfo/recruitNoticeView.do?RECRUIT_CD=2026HAC10012"),
 ("삼성서울병원","2026-08","영상의학검사실 계약직",C,"영상의학과",Y),
 ("서울아산병원","2026-08","2027년 신입 보건직 공채",R,"",Y),
 ("서울아산병원","2026-08","방사선종양팀 기간제",C,"방사선종양학과",Y),
 ("서울아산병원","2026-09","영상의학팀 방사선사",P,"영상의학과",Y),
 ("서울아산병원","2026-10","영상의학팀 방사선사",P,"영상의학과","https://recruit.amc.seoul.kr/recruit/career/list.do"),
 ("서울대학교병원","2026-03","블라인드 정규직 (영상의학과 2명·방사선종양학과 1명)",R,"영상의학과","https://recruit.snuh.org/joining/recruit/view.do?notice_type=E&recruit_id=26031"),
 ("분당서울대학교병원","2026-09","산부인과 초음파 경력직",R,"산부인과","https://kr.indeed.com/q-%EB%8C%80%ED%95%99%EA%B5%90%EB%B3%91%EC%9B%90-%EB%B0%A9%EC%82%AC%EC%84%A0%EC%82%AC-%EC%B1%84%EC%9A%A9%EA%B3%B5%EA%B3%A0.html"),
 ("분당서울대학교병원","2026-09","계약 보건직 (영상의학과·심장혈관센터)",C,"영상의학과","https://kr.indeed.com/q-%EB%B0%A9%EC%82%AC%EC%84%A0%EC%82%AC-%EC%98%A4%EC%A0%84%EA%B7%BC%EB%AC%B4-%EC%B1%84%EC%9A%A9%EA%B3%B5%EA%B3%A0.html"),
 ("가톨릭대학교 서울성모병원","2026-11","영상의학팀 계약직",C,"영상의학과","https://recruit.cmcnu.or.kr/cmcseoul/index.do"),
 ("가톨릭대학교 서울성모병원","2026-11","기능검사팀 계약직",C,"","https://recruit.cmcnu.or.kr/cmcseoul/index.do"),
 ("가톨릭대학교 서울성모병원","2026-11","심뇌혈관병원운영팀 계약직",C,"","https://recruit.cmcnu.or.kr/cmcseoul/index.do"),
 ("가톨릭대학교 여의도성모병원","2026-10","산부인과 초음파실 계약직",C,"산부인과","https://recruit.cmcnu.or.kr/cmcsungmo/index.do"),
 ("가톨릭대학교 여의도성모병원","2026-12","산부인과 초음파실 계약직",C,"산부인과","https://freehire.me/jobs/yeoyidoseongmo-sanbuingwa-coeumpasil-yeongsangyihagtim-gyeyagjig-bangsaseonjig-gatolrigdaehaggyoyeoyidoseongmobyeongweon-6xttif2t"),
 ("고려대학교 구로병원","2026-07","영상의학과 일반촬영 계약직 (대체)",C,"영상의학과",Y),
 ("고려대학교 구로병원","2026-07","영상의학과 MRI 계약직 (대체)",C,"영상의학과",Y),
 ("고려대학교 구로병원","2026-12","방사선종양학과 정규직 신입",R,"방사선종양학과","https://freehire.me/jobs/goryeodaehaggyoyiryoweon-gurobyeongweon-sinibgyojigweon-jeonggyujig-mojib-bangsaseonjongyanghaggwa-bangsaseonsa-kumc-recruiter-co-kr-sxp3nrjm"),
 ("고려대학교 안산병원","2026-06","영상의학과 계약직",C,"영상의학과","https://m.jobkorea.co.kr/company/47123676/Recruit"),
 ("고려대학교 안산병원","2026-07","영상의학과 MRI 계약직",C,"영상의학과","https://m.jobkorea.co.kr/company/47123676/Recruit"),
 ("고려대학교 안산병원","2026-08","영상의학과 정규직 신입",R,"영상의학과",Y),
 ("고려대학교 안산병원","2026-11","영상의학과 CT 계약직 (육아휴직 대체)",C,"영상의학과","https://freehire.me/jobs/yeongsangyihaggwa-gyeyagjigbangsaseonsa-mojib-yugahyujigdaece-goryeodaebusogansanbyeongweon-3ay6uzzs"),
 ("영남대학교병원","2026-09","계약직 (방사선사 등)",C,"","https://m.jobkorea.co.kr/Recruit/GI_Read/50066788"),
 ("아주대학교병원","2026-04","건강증진센터 시간제 계약직",C,"건강증진센터","https://job.incruit.com/jobdb_list/searchjob.asp?ct=1&ty=3&cd=11260"),
 ("아주대학교병원","2026-11","영상의학과 정규직",R,"영상의학과","https://zighang.com/recruitment/c303e45f-7e61-440e-a97a-410d2ce135a5"),
 ("인하대학교병원","2026-09","영상의학과 방사선사",P,"영상의학과","https://inhauh.recruiter.co.kr/"),
 ("성균관대학교 삼성창원병원","2026-09","영상의학과 계약직",C,"영상의학과","https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=54932514"),
 ("전남대학교병원","2026-09","영상의학 방사선사 계약직 (대체)",C,"","https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=54939537"),
 ("원광대학교병원","2025-12","상반기 공채 (영상의학과·방사선종양학과) 인턴",C,"영상의학과","https://jasoseol.com/recruit/101750"),
 ("원광대학교병원","2026-06","하반기 공채 (영상의학과·방사선종양학과) 인턴",C,"영상의학과","https://jasoseol.com/recruit/104754"),
 ("양산부산대학교병원","2026-08","일반직 신입 공채 (방사선사 포함) 정규직",R,"","https://m.catch.co.kr/NCS/RecruitInfoDetails/567833"),
 ("창원경상국립대학교병원","2026-01","계약직 채용 (방사선사 포함)",C,"","https://m.catch.co.kr/NCS/RecruitInfoDetails/536254"),
]

def add_roundup(hist):
    """data/history_roundup.json(병원·부서·고용형태·올라온 날만 정리한 목록) 병합. 같은 달·부서·구분이 이미 있으면 그만큼 건너뛴다."""
    rows = json.loads((ROOT/"data"/"history_roundup.json").read_text(encoding="utf-8"))
    key = lambda org, month, dept, typ: (org, month, dept, typ == "정규직")
    have = {}
    for org, lst in hist.items():
        for x in lst:
            if not str(x.get("id", "")).startswith("ru-"):
                k = key(org, x.get("month"), x.get("dept"), x.get("type"))
                have[k] = have.get(k, 0) + 1
    ids = {x.get("id") for lst in hist.values() for x in lst}
    added = 0
    for r in rows:
        k = key(r["org"], r["date"][:7], r["dept"], r["type"])
        if have.get(k, 0) > 0:
            have[k] -= 1
            continue
        hid = "ru-" + hashlib.sha1(f"{r['org']}|{r['date']}|{r['field']}".encode()).hexdigest()[:13]
        if hid in ids:
            continue
        ids.add(hid)
        hist.setdefault(r["org"], []).append({"id": hid, "month": r["date"][:7], "field": r["field"], "type": r["type"],
                                              "dept": r["dept"], "deadline": "", "src": r.get("src", "")})
        added += 1
    return added

def apply_official(hist):
    """data/history_official.json(병원 공식 채용게시판에서 확인한 목록) 반영.
    1년치가 다 남아 있는 게시판(full)은 톡방·검색 보강분을 공식 목록으로 바꾸고, 일부만 남는 곳은 모자란 만큼만 더한다."""
    rows = json.loads((ROOT/"data"/"history_official.json").read_text(encoding="utf-8"))
    since = "2025-12"
    orgs = {r["org"]: r["full"] for r in rows}
    added = 0
    for org, full in orgs.items():
        lst = [x for x in hist.get(org, []) if not str(x.get("id", "")).startswith("of-")]
        checked = next(r.get("checked", "") for r in rows if r["org"] == org)
        dropped = []
        if full:
            # 확인한 날 이전 공고는 공식 목록이 전부다(수집분과 겹쳐 두 번 세지 않게). 그 뒤에 새로 모인 공고는 남긴다.
            dropped = [x for x in lst if since <= str(x.get("month")) <= checked[:7]
                       and not (str(x.get("deadline") or "") > checked and not str(x.get("id", "")).startswith(("ru-", "bf-")))]
            lst = [x for x in lst if x not in dropped]
        have = list(lst)
        seq = {}
        for r in (r for r in rows if r["org"] == org):
            same = [x for x in have if x.get("month") == r["month"] and (not full or x.get("dept") == r["dept"])]
            if same:
                have.remove(same[0])
                continue
            typ = r["type"] or next((x.get("type") for x in dropped if x.get("month") == r["month"] and x.get("dept") == r["dept"]), "") or "채용공고"
            key = f"{org}|{r['month']}|{r['dept']}|{typ}"
            seq[key] = seq.get(key, 0) + 1
            hid = "of-" + hashlib.sha1(f"{key}|{seq[key]}".encode()).hexdigest()[:13]
            field = f"{r['dept']} {typ}" if typ != "채용공고" else r["dept"]
            lst.append({"id": hid, "month": r["month"], "field": field, "type": typ, "dept": r["dept"], "deadline": "", "src": r["src"]})
            added += 1
        hist[org] = lst
    return added

def main():
    hp, jp = ROOT/"data"/"history.json", ROOT/"docs"/"jobs.json"
    hist = json.loads(hp.read_text(encoding="utf-8"))
    added = 0
    for org, month, field, typ, dept, url in ROWS:
        lst = hist.setdefault(org, [])
        hid = "bf-" + hashlib.sha1(f"{org}|{month}|{field}".encode()).hexdigest()[:13]
        if any(x.get("id") == hid for x in lst):
            continue
        lst.append({"id": hid, "month": month, "field": field, "type": typ, "dept": dept, "deadline": "", "src": url})
        added += 1
    added += add_roundup(hist)
    added += apply_official(hist)
    hp.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")
    jobs = json.loads(jp.read_text(encoding="utf-8"))
    for h in jobs.get("hospitals", []):
        h["history"] = summarize_history(hist.get(h["name"]) or [])
    jp.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
    print("added", added)

if __name__ == "__main__":
    main()
