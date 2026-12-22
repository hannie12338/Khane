#!/usr/bin/env python3
"""Optional public-data equipment enricher (HIRA equipment CSV + G2B BidPublicInfoService02 API).

1. Place HIRA medical equipment CSV at `data/hira_equipment.csv` (from data.go.kr)
   to map exact `equipment_counts` (CT, MRI, LINAC, PET, Angio) onto all 109 hospitals.
2. Set `G2B_API_KEY` env var to query Nara Jangteo (조달청 나라장터) maintenance bids
   for public hospitals (`BidPublicInfoService02`).

Both sources fail-safe skip cleanly when the CSV or API key is not yet provided.
"""
from __future__ import annotations

import csv
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
HIRA_CSV_PATH = ROOT / "data" / "hira_equipment.csv"
INTEL_DATA_PATH = ROOT / "data" / "hospital_intel.json"
INTEL_DOCS_PATH = ROOT / "docs" / "hospital_intel.json"

G2B_ENDPOINT = "http://apis.data.go.kr/1230000/BidPublicInfoService02/getBidPblancListInfoServc"

EQUIP_KEY_MAP = {
    "CT": ("전산화단층촬영장치", "CT"),
    "MRI": ("자기공명영상촬영장치", "MRI"),
    "RT": ("선형가속기", "토모테라피", "감마나이프", "사이버나이프", "양성자", "중입자"),
    "NM": ("양전자방출단층촬영장치", "PET", "감마카메라", "SPECT"),
    "Angio": ("혈관조영촬영장치", "혈관조영"),
}


def _norm_hosp(s: str) -> str:
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]|\s+|·|-", "", str(s or ""))
    s = re.sub(
        r"의료법인|학교법인|사회복지법인|가톨릭대학교|가톨릭대|연세대학교|연세대|성균관대학교|"
        r"인제대학교|인제대|한림대학교|한림대|가톨릭관동대학교|서울특별시|부산광역시|대구광역시|인천광역시",
        "",
        s,
    )
    return s.replace("대학교병원", "대병원").lower()


def merge_hira_csv(intel: Dict[str, Any]) -> int:
    if not HIRA_CSV_PATH.exists():
        print(f"[HIRA] Skip: {HIRA_CSV_PATH} not found (download from data.go.kr when ready).")
        return 0

    hmap = intel["hospitals"]
    nk_to_name = {_norm_hosp(k): k for k in hmap}
    counts_by_hosp: Dict[str, Dict[str, int]] = {}

    for enc in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            with HIRA_CSV_PATH.open("r", encoding=enc, newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    org = row.get("요양기관명") or row.get("병원명") or ""
                    equip = row.get("장비명") or row.get("의료장비명") or ""
                    cnt_raw = row.get("장비대수") or row.get("대수") or "0"
                    try:
                        cnt = int(re.sub(r"[^0-9]", "", str(cnt_raw)) or "0")
                    except ValueError:
                        cnt = 0
                    if cnt <= 0:
                        continue
                    target = org if org in hmap else nk_to_name.get(_norm_hosp(org))
                    if not target:
                        continue
                    for cat, kws in EQUIP_KEY_MAP.items():
                        if any(kw in equip for kw in kws):
                            d = counts_by_hosp.setdefault(target, {})
                            d[cat] = d.get(cat, 0) + cnt
                            break
            break
        except UnicodeDecodeError:
            continue

    for hname, cnts in counts_by_hosp.items():
        hmap[hname]["equipment_counts"] = cnts
    print(f"[HIRA] Mapped equipment_counts for {len(counts_by_hosp)} hospitals.")
    return len(counts_by_hosp)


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


def main() -> None:
    if not INTEL_DATA_PATH.exists():
        print("hospital_intel.json not found.")
        return
    intel = json.loads(INTEL_DATA_PATH.read_text(encoding="utf-8"))
    c1 = merge_hira_csv(intel)
    c2 = query_g2b_public_bids(intel)
    if c1 > 0 or c2 > 0:
        raw = json.dumps(intel, ensure_ascii=False, indent=2)
        INTEL_DATA_PATH.write_text(raw, encoding="utf-8")
        INTEL_DOCS_PATH.write_text(raw, encoding="utf-8")
        print("Saved updated hospital_intel.json.")


if __name__ == "__main__":
    main()
