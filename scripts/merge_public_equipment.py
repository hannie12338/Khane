#!/usr/bin/env python3
"""Official HIRA medical equipment CSV + optional G2B BidPublicInfoService02 enricher.

Reads local `data/hira_equipment.csv` (gitignored, 137MB+ cp949) and maps exact
licensed `equipment_counts` (CT, MRI, RT, NM, Angio) onto `hospital_intel.json`.
"""
from __future__ import annotations

import csv
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
HIRA_CSV_PATH = ROOT / "data" / "hira_equipment.csv"
INTEL_DATA_PATH = ROOT / "data" / "hospital_intel.json"
INTEL_DOCS_PATH = ROOT / "docs" / "hospital_intel.json"

G2B_ENDPOINT = "http://apis.data.go.kr/1230000/BidPublicInfoService02/getBidPblancListInfoServc"

# Exact HIRA `장비대분류명` -> 방사선사가 다루는 장비 분류 (안과 CT 등은 제외)
HIRA_BIGCAT_MAP = {
    "전산화단층촬영장치": "CT",
    "자기공명영상진단기": "MRI",
    "선형가속기": "RT",
    "토모테라피": "RT",
    "감마나이프": "RT",
    "사이버나이프": "RT",
    "양성자치료기": "RT",
    "중입자치료기": "RT",
    "양전자단층촬영장치": "NM",
    "감마카메라": "NM",
    "후장전치료기": "RT",
    "혈관조영촬영장치": "Angio",
    "일반엑스선촬영장치": "XR",
    "엑스선촬영.투시장치": "Fluoro",
    "유방촬영용장치": "Mammo",
    "C-Arm형 엑스선장치": "CArm",
    "초음파영상진단기": "US",
    "골밀도검사기": "BMD",
    "치과용방사선촬영장치": "Dental",
    "치과방사선파노라마장치": "Dental",
    "콘 빔(Cone beam) CT": "Dental",
    "체외충격파쇄석기": "ESWL",
}

EQUIP_ORDER = ("CT", "MRI", "RT", "NM", "Angio", "XR", "Fluoro", "Mammo", "CArm", "US", "BMD", "Dental", "ESWL")


def equip_cat(row: Dict[str, str]):
    """장비 행 -> 분류. 세분류로 방사선사 업무가 아닌 것은 뺀다."""
    cat = HIRA_BIGCAT_MAP.get((row.get("장비대분류명") or "").strip())
    sub = (row.get("장비세분류명") or "").strip()
    if cat == "US" and sub != "범용초음파영상진단기":   # 안과·뇌혈류 전용 제외
        return None
    if cat == "BMD" and "초음파" in sub:                 # 초음파 골밀도(QUS) 제외
        return None
    if cat == "ESWL" and "투시장치 부착" not in sub:
        return None
    return cat

# Non-hospital / group summary cards in hospital_intel.json (not a single HIRA hospital)
NON_SINGLE_HOSPITAL = {
    "근로복지공단 산재병원",
    "지방의료원(공통)",
}


def _norm_hosp(s: str) -> str:
    s = str(s or "").replace("（", "(").replace("）", ")")
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]|\s+|·|-|_", "", s)
    s = re.sub(
        r"^(?:의료법인|학교법인|사회복지법인|재단법인|사단법인|특수법인)+",
        "",
        s,
    )
    s = re.sub(
        r"^[가-힣]{1,10}(?:의료재단|유지재단|장학재단|사회복지재단|공익재단|성직수도회|재단|학원|공사|공단)",
        "",
        s,
    )
    s = re.sub(
        r"한국보훈복지의료공단|한국원자력의학원|국민건강보험공단|근로복지공단|"
        r"연세대학교의과대학|연세대학교|연세대|가톨릭대학교|가톨릭대|성균관대학교|"
        r"인제대학교|인제대|한림대학교|한림대|가톨릭관동대학교|"
        r"차의과학대학교부속|차의과학대학교|순천향대학교부속|순천향대학교|순천향대|"
        r"이화여자대학교의과대학부속|이화여자대학교|이화여대|"
        r"서울특별시|부산광역시|대구광역시|인천광역시|광주광역시|대전광역시|울산광역시|"
        r"경기도의료원|강원특별자치도|경상북도|충청북도|충청남도|전라북도|전라남도|경상남도|제주특별자치도",
        "",
        s,
    )
    s = s.replace("대학교의과대학부속", "대").replace("대학교부속", "대").replace("대학교병원", "대병원").replace("대학병원", "대병원")
    return s.lower()


# Explicit alias overrides for tricky HIRA official institution names
HIRA_EXPLICIT_ALIASES = {
    "학교법인고려중앙학원고려대학교의과대학부속병원(안암병원)": "고려대학교 안암병원",
    "고려대학교의과대학부속구로병원": "고려대학교 구로병원",
    "고려대학교의과대학부속안산병원": "고려대학교 안산병원",
    "강동경희대학교의대병원": "강동경희대학교병원",
    "학교법인성균관대학삼성창원병원": "성균관대학교 삼성창원병원",
    "동국대학교일산불교병원": "동국대학교 일산병원",
    "동국대학교의과대학경주병원": "동국대학교 경주병원",
    "부산광역시의료원": "부산의료원",
    "재단법인아산사회복지재단부속보령아산병원": "보령아산병원",
    "의료법인온그룹의료재단온병원": "부산 온종합병원",
    "영남대학교의과대학부속영천병원": "영남대학교 영천병원",
    "연세대학교의과대학세브란스병원": "세브란스병원",
    "연세대학교의과대학강남세브란스병원": "강남세브란스병원",
    "연세대학교의과대학용인세브란스병원": "용인세브란스병원",
    "연세대학교원주세브란스기독병원": "연세대학교 원주세브란스기독병원",
    "학교법인연세대학교원주세브란스기독병원": "연세대학교 원주세브란스기독병원",
    "재단법인아산사회복지재단서울아산병원": "서울아산병원",
    "강릉아산병원": "강릉아산병원",
    "보령아산병원": "보령아산병원",
    "정읍아산병원": "정읍아산병원",
    "이화여자대학교의과대학부속목동병원": "이대목동병원",
    "이화여자대학교의과대학부속서울병원": "이대서울병원",
    "삼성생명공익재단삼성서울병원": "삼성서울병원",
    "강북삼성병원": "강북삼성병원",
    "성균관대학교삼성창원병원": "성균관대학교 삼성창원병원",
    "의료법인길의료재단길병원": "가천대 길병원",
    "가천대길병원": "가천대 길병원",
    "인하대학교의과대학부속병원": "인하대학교병원",
    "서울특별시보라매병원": "서울특별시 보라매병원",
    "서울특별시서울의료원": "서울특별시 서울의료원",
    "서울특별시서남병원": "서울특별시 서남병원",
    "국민건강보험공단일산병원": "국민건강보험 일산병원",
    "한국원자력의학원원자력병원": "한국원자력의학원 원자력병원",
    "동남권원자력의학원": "동남권원자력의학원",
    "동남권원자력의학원원자력병원": "동남권원자력의학원",
    "한국보훈복지의료공단 인천보훈병원": "인천보훈병원",
    "경북대학교치과병원": "경북대학교치과병원",
    "온종합병원": "부산 온종합병원",
    "의료법인온그룹의료재단온종합병원": "부산 온종합병원",
    "의료법인혜원의료재단세종병원": "부천세종병원",
    "의료법인혜원의료재단인천세종병원": "인천세종병원",
    "의료법인명지의료재단명지병원": "명지병원",
    "의료법인한마음국제의료재단창원한마음병원": "창원한마음병원",
    "의료법인영서의료재단천안충무병원": "천안충무병원",
    "의료법인안양샘병원": "안양샘병원",
    "효산의료재단안양샘병원": "안양샘병원",
    "의료법인에스포항병원": "에스포항병원",
    "의료법인대자인병원": "대자인병원",
    "의료법인은성의료재단좋은삼선병원": "좋은삼선병원",
    "의료법인포항성모병원": "포항성모병원",
    "재단법인포항성모병원": "포항성모병원",
    "의료법인한성재단포항세명기독병원": "포항세명기독병원",
    "충청북도청주의료원": "청주의료원",
    "대구광역시대구의료원": "대구의료원",
    "성남시의료원": "성남시의료원",
    "인천광역시의료원": "인천광역시의료원",
    "국립중앙의료원": "국립중앙의료원",
    "국립암센터": "국립암센터",
    "경찰병원": "경찰병원",
    "국립소방병원": "국립소방병원",
    "중앙보훈병원": "중앙보훈병원",
    "부산보훈병원": "부산보훈병원",
    "대전보훈병원": "대전보훈병원",
    "인천보훈병원": "인천보훈병원",
    "세종충남대학교병원": "세종충남대학교병원",
    "가톨릭대학교대전성모병원": "가톨릭대학교 대전성모병원",
    "한림대학교강남성심병원": "한림대학교강남성심병원",
    "한림대학교동탄성심병원": "한림대학교동탄성심병원",
    "한림대학교한강성심병원": "한림대학교한강성심병원",
    "한림대학교춘천성심병원": "한림대학교춘천성심병원",
    "영남대학교영천병원": "영남대학교 영천병원",
    "차의과학대학교부속구미차병원": "구미차병원",
    "의정부을지대학교병원": "의정부을지대학교병원",
    "건국대학교충주병원": "건국대학교 충주병원",
    "제주대학교병원": "제주대학교병원",
    "경상북도안동의료원": "경상북도 안동의료원",
    "경상북도김천의료원": "경상북도 김천의료원",
    "경기도의료원수원병원": "경기도의료원 수원병원",
    "경기도의료원의정부병원": "경기도의료원 의정부병원",
    "경기도의료원파주병원": "경기도의료원 파주병원",
    "경기도의료원이천병원": "경기도의료원 이천병원",
    "경기도의료원안성병원": "경기도의료원 안성병원",
    "경기도의료원포천병원": "경기도의료원 포천병원",
    "서울특별시동부병원": "서울특별시 동부병원",
    "서울특별시북부병원": "서울특별시 북부병원",
}


def _sido(s: str) -> str:
    s = str(s or "")
    for long, short in (("경상북", "경북"), ("경상남", "경남"), ("충청북", "충북"),
                        ("충청남", "충남"), ("전라북", "전북"), ("전라남", "전남")):
        if s.startswith(long):
            return short
    return s[:2]


def make_matcher(hmap: Dict[str, Any]):
    """HIRA 행 -> 병원 카드 이름. 동명 병원(지역·종별이 다른 곳)은 매칭하지 않는다."""
    nk = {_norm_hosp(k): k for k in hmap if k not in NON_SINGLE_HOSPITAL and _norm_hosp(k)}
    alias = {re.sub(r"\s+", "", k): v for k, v in HIRA_EXPLICIT_ALIASES.items() if v in hmap}

    def match(row: Dict[str, str]):
        org = (row.get("요양기관명") or "").strip()
        if not org:
            return None
        named = org if org in hmap else alias.get(re.sub(r"\s+", "", org))
        target = named or nk.get(_norm_hosp(org))
        if not target:
            return None
        region = hmap[target].get("region")
        if region and _sido(row.get("시도명")) != _sido(region):
            return None
        if not named and (row.get("요양종별") or "").strip() not in ("상급종합", "상급종합병원", "종합병원"):
            return None
        return target

    return match


def merge_hira_csv(intel: Dict[str, Any]) -> Dict[str, Any]:
    if not HIRA_CSV_PATH.exists():
        print(f"[HIRA] Skip: {HIRA_CSV_PATH} not found.")
        return {"matched": 0, "unmatched": []}

    hmap = intel["hospitals"]
    match = make_matcher(hmap)

    counts_by_hosp: Dict[str, Dict[str, int]] = {}
    with HIRA_CSV_PATH.open("r", encoding="cp949", newline="", errors="replace") as f:
        reader = csv.DictReader(f)
        for row in reader:
            cat = equip_cat(row)
            if not cat:
                continue
            target = match(row)
            if not target:
                continue
            cnt_raw = (row.get("장비수") or "").strip()
            try:
                cnt = int(re.sub(r"[^0-9]", "", cnt_raw)) if cnt_raw else 1
            except ValueError:
                cnt = 1
            if cnt <= 0:
                cnt = 1
            d = counts_by_hosp.setdefault(target, {})
            d[cat] = d.get(cat, 0) + cnt

    for hname, h in hmap.items():
        if hname not in NON_SINGLE_HOSPITAL and hname not in counts_by_hosp:
            h.pop("equipment_counts", None)

    for hname, cnts in counts_by_hosp.items():
        # Store in consistent modality order
        ordered = {k: cnts[k] for k in EQUIP_ORDER if cnts.get(k, 0) > 0}
        hmap[hname]["equipment_counts"] = ordered

    all_single = [k for k in hmap if k not in NON_SINGLE_HOSPITAL]
    unmatched = sorted(k for k in all_single if k not in counts_by_hosp)
    print(f"[HIRA] Matched {len(counts_by_hosp)}/{len(all_single)} single hospitals (unmatched: {len(unmatched)})")
    if unmatched:
        print("[HIRA] Unmatched:", unmatched)
    return {"matched": len(counts_by_hosp), "total_single": len(all_single), "unmatched": unmatched}


def query_g2b_public_bids(intel: Dict[str, Any]) -> int:
    api_key = os.environ.get("G2B_API_KEY", "").strip()
    if not api_key:
        print("[G2B] Skip: G2B_API_KEY env var not set.")
        return 0

    hmap = intel["hospitals"]
    pub_hosps = [k for k, v in hmap.items() if v.get("tier") in ("공공·의료원", "상급종합")][:15]
    hits = 0
    for hname in pub_hosps:
        params = urllib.parse.urlencode({
            "serviceKey": api_key,
            "numOfRows": 10,
            "pageNo": 1,
            "type": "json",
            "inqryDiv": 1,
            "bidNtceNm": f"{hname} 유지보수",
        })
        try:
            with urllib.request.urlopen(f"{G2B_ENDPOINT}?{params}", timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            items = ((data.get("response") or {}).get("body") or {}).get("items") or []
            if items:
                hits += len(items)
        except Exception:
            continue
    print(f"[G2B] Checked {len(pub_hosps)} hospitals -> {hits} bid notices.")
    return hits


from sanitize_public_intel import write_public_intel


def main() -> None:
    if not INTEL_DATA_PATH.exists():
        print("hospital_intel.json not found.")
        return
    intel = json.loads(INTEL_DATA_PATH.read_text(encoding="utf-8"))
    res = merge_hira_csv(intel)
    c2 = query_g2b_public_bids(intel)
    if res["matched"] > 0 or c2 > 0:
        intel.setdefault("stats", {})["hira_counts_mapped"] = res["matched"]
        raw = json.dumps(intel, ensure_ascii=False, indent=2)
        INTEL_DATA_PATH.write_text(raw, encoding="utf-8")
        write_public_intel(intel, INTEL_DOCS_PATH)
        print("Saved updated hospital_intel.json to data/ and sanitized docs/.")


if __name__ == "__main__":
    main()
