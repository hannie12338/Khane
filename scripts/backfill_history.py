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
]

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
    hp.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")
    jobs = json.loads(jp.read_text(encoding="utf-8"))
    for h in jobs.get("hospitals", []):
        h["history"] = summarize_history(hist.get(h["name"]) or [])
    jp.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
    print("added", added)

if __name__ == "__main__":
    main()
