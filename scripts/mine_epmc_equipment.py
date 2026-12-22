#!/usr/bin/env python3
"""Mine clinical imaging equipment model names from Europe PMC Open Access full-text Methods (2023-2026).

Usage:
    python3 scripts/mine_epmc_equipment.py [--limit 62] [--merge]

Zero external dependencies (Python 3.9+ stdlib only). Caches raw extractions to
`data/epmc_equipment_raw.json` with PMCID and publication year provenance.
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
RAW_OUT_PATH = ROOT / "data" / "epmc_equipment_raw.json"
INTEL_DATA_PATH = ROOT / "data" / "hospital_intel.json"
INTEL_DOCS_PATH = ROOT / "docs" / "hospital_intel.json"

SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
FULLTEXT_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"

# 62 Core Hospitals (47 Tertiary + 15 Key Non-Tertiary/Public/Specialty)
HOSPITAL_ENG_MAP: Dict[str, List[str]] = {
    "서울아산병원": ["Asan Medical Center"],
    "세브란스병원": ["Severance Hospital", "Yonsei University College of Medicine"],
    "삼성서울병원": ["Samsung Medical Center"],
    "서울대학교병원": ["Seoul National University Hospital"],
    "가톨릭대학교 서울성모병원": ["Seoul St. Mary's Hospital"],
    "강남세브란스병원": ["Gangnam Severance Hospital"],
    "강북삼성병원": ["Kangbuk Samsung Hospital"],
    "건국대학교병원": ["Konkuk University Medical Center"],
    "경희대학교병원": ["Kyung Hee University Hospital"],
    "고려대학교 안암병원": ["Korea University Anam Hospital"],
    "고려대학교 구로병원": ["Korea University Guro Hospital"],
    "이대목동병원": ["Ewha Womans University Mokdong Hospital"],
    "중앙대학교병원": ["Chung-Ang University Hospital"],
    "한양대학교병원": ["Hanyang University Seoul Hospital", "Hanyang University Hospital"],
    "분당서울대학교병원": ["Seoul National University Bundang Hospital"],
    "아주대학교병원": ["Ajou University Hospital"],
    "고려대학교 안산병원": ["Korea University Ansan Hospital"],
    "순천향대학교 부천병원": ["Soonchunhyang University Bucheon Hospital"],
    "한림대학교성심병원": ["Hallym University Sacred Heart Hospital"],
    "가톨릭대학교 성빈센트병원": ["St. Vincent's Hospital"],
    "가천대 길병원": ["Gachon University Gil Medical Center"],
    "인하대학교병원": ["Inha University Hospital"],
    "가톨릭대학교 인천성모병원": ["Incheon St. Mary's Hospital"],
    "경북대학교병원": ["Kyungpook National University Hospital"],
    "칠곡경북대학교병원": ["Kyungpook National University Chilgok Hospital"],
    "계명대학교 동산병원": ["Keimyung University Dongsan Hospital"],
    "영남대학교병원": ["Yeungnam University Medical Center"],
    "대구가톨릭대학교병원": ["Daegu Catholic University Medical Center"],
    "부산대학교병원": ["Pusan National University Hospital"],
    "양산부산대학교병원": ["Pusan National University Yangsan Hospital"],
    "동아대학교병원": ["Dong-A University Hospital"],
    "고신대학교복음병원": ["Kosin University Gospel Hospital"],
    "인제대학교 부산백병원": ["Inje University Busan Paik Hospital"],
    "울산대학교병원": ["Ulsan University Hospital"],
    "성균관대학교 삼성창원병원": ["Samsung Changwon Hospital"],
    "경상국립대학교병원": ["Gyeongsang National University Hospital"],
    "충남대학교병원": ["Chungnam National University Hospital"],
    "단국대학교병원": ["Dankook University Hospital"],
    "건양대학교병원": ["Konyang University Hospital"],
    "충북대학교병원": ["Chungbuk National University Hospital"],
    "전남대학교병원": ["Chonnam National University Hospital"],
    "화순전남대학교병원": ["Chonnam National University Hwasun Hospital"],
    "조선대학교병원": ["Chosun University Hospital"],
    "전북대학교병원": ["Jeonbuk National University Hospital"],
    "원광대학교병원": ["Wonkwang University Hospital"],
    "강릉아산병원": ["Gangneung Asan Hospital"],
    "연세대학교 원주세브란스기독병원": ["Wonju Severance Christian Hospital"],
    # 15 Key Non-Tertiary / Public / Specialty
    "이대서울병원": ["Ewha Womans University Seoul Hospital"],
    "국립암센터": ["National Cancer Center"],
    "서울특별시 보라매병원": ["Boramae Medical Center"],
    "국민건강보험 일산병원": ["National Health Insurance Service Ilsan Hospital"],
    "국립중앙의료원": ["National Medical Center"],
    "중앙보훈병원": ["Veterans Health Service Medical Center"],
    "가톨릭대학교 여의도성모병원": ["Yeouido St. Mary's Hospital"],
    "가톨릭대학교 의정부성모병원": ["Uijeongbu St. Mary's Hospital"],
    "가톨릭대학교 은평성모병원": ["Eunpyeong St. Mary's Hospital"],
    "가톨릭대학교 부천성모병원": ["Bucheon St. Mary's Hospital"],
    "중앙대학교광명병원": ["Chung-Ang University Gwangmyeong Hospital"],
    "용인세브란스병원": ["Yongin Severance Hospital"],
    "부천세종병원": ["Bucheon Sejong Hospital", "Sejong General Hospital"],
    "분당차병원": ["CHA Bundang Medical Center"],
    "순천향대학교 서울병원": ["Soonchunhyang University Seoul Hospital"],
}

# Modality-specific regex dictionary (excludes mobile OR C-arm CBCT like GE OEC 3D)
MODALITY_PATTERNS: Dict[str, List[Tuple[str, re.Pattern]]] = {
    "CT": [
        ("Siemens", re.compile(r"\b(NAEOTOM\s+Alpha(?:\.Prime|\.Pro)?)\b", re.I)),
        ("Siemens", re.compile(r"\b(SOMATOM\s+(?:Force|Drive|Definition\s+Flash|Definition\s+Edge|Definition\s+AS\+?|X\.cite|X\.ceed|go\.\w+))\b", re.I)),
        ("GE", re.compile(r"\b(Revolution\s+(?:Apex(?:\s+Elite)?|CT|EVO|Frontier|Maxima))\b", re.I)),
        ("GE", re.compile(r"\b(Discovery\s+CT750\s+HD|Optima\s+CT660)\b", re.I)),
        ("Philips", re.compile(r"\b(IQon\s+(?:Elite\s+)?Spectral\s+CT|Spectral\s+CT\s+7500|Incisive\s+CT|Brilliance\s+iCT)\b", re.I)),
        ("Canon", re.compile(r"\b(Aquilion\s+(?:ONE(?:\s+(?:INSIGHT|PRISM|GENESIS|ViSION))?|Prime\s+SP|Exceed\s+LB))\b", re.I)),
    ],
    "MRI": [
        ("Siemens", re.compile(r"\b(MAGNETOM\s+(?:Vida|Sola|Skyra|Prisma|Altea|Lumina|Aera|Verio|Avanto|Cima\.X|Free\.Max))\b", re.I)),
        ("GE", re.compile(r"\b(SIGNA\s+(?:Premier|Architect|Hero|Artist|Voyager|Pioneer|HDxt)|Discovery\s+MR750w?)\b", re.I)),
        ("Philips", re.compile(r"\b(Ingenia\s+(?:Elition(?:\s+X)?|Ambition(?:\s+X)?|CX|Omega)|MR\s+(?:7700|5300)|Achieva(?:\s+dStream)?)\b", re.I)),
        ("Canon", re.compile(r"\b(Vantage\s+(?:Galan|Orian|Fortian))\b", re.I)),
    ],
    "Angio": [
        ("Siemens", re.compile(r"\b(ARTIS\s+(?:icono(?:\s+(?:Biplane|Ceiling))?|Q(?:\s+(?:ceiling|biplane))?|zee(?:go)?|pheno))\b", re.I)),
        ("Philips", re.compile(r"\b(Azurion\s+(?:7\s?[MB]\d{2}|5\s?[MB]\d{2}|3)|Allura\s+(?:Xper|Clarity))\b", re.I)),
        ("GE", re.compile(r"\b(Innova\s+(?:IGS\s+\d+|4100|3100)|Discovery\s+IGS\s+\d+)\b", re.I)),
        ("Canon", re.compile(r"\b(Alphenix)\b", re.I)),
    ],
    "NM": [
        ("Siemens", re.compile(r"\b(Biograph\s+(?:Vision(?:\s+(?:600|Quadra))?|mCT|mMR|Horizon|TruePoint)|Symbia\s+(?:Intevo|T\d+|Pro\.specta))\b", re.I)),
        ("GE", re.compile(r"\b(Discovery\s+(?:MI(?:\s+(?:Gen\s*2|DR))?|IQ|710|690|600|NM/CT\s*\d+|NM530c)|OMNI\s+Legend)\b", re.I)),
        ("Philips", re.compile(r"\b(Vereos|Gemini\s+TF)\b", re.I)),
    ],
    "RT": [
        ("Varian", re.compile(r"\b(TrueBeam(?:\s+STx)?|Halcyon|Ethos|VitalBeam|Clinac\s+iX)\b", re.I)),
        ("Elekta", re.compile(r"\b(Versa\s+HD|Gamma\s+Knife\s+(?:Esprit|Icon|Perfexion)|Unity(?:\s+MR-Linac)?)\b", re.I)),
        ("Accuray", re.compile(r"\b(TomoTherapy|Radixact|CyberKnife)\b", re.I)),
        ("ViewRay", re.compile(r"\b(MRIdian)\b", re.I)),
        ("Other", re.compile(r"\b(ZAP-X|Novalis\s+Tx|ProTom\s+Radiance\s+330|CI-1000)\b", re.I)),
    ],
}

ACQ_CONTEXT_RE = re.compile(
    r"scanned|acquir|perform|obtain|examin|imag(?:ed|ing)|undergo|underwent|treat(?:ed|ment)|deliver|us(?:ed|ing)|system|scanner|unit",
    re.I,
)


def _http_get(url: str, timeout: int = 15, retries: int = 2) -> str:
    headers = {"User-Agent": "RadJobTracker-EPMC-Miner/1.0 (academic-career-info)"}
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception:
            if attempt >= retries:
                raise
            time.sleep(0.5 * (attempt + 1))
    return ""


def _extract_methods_text(xml_text: str) -> str:
    """Extract Materials & Methods sections from JATS fullTextXML."""
    secs = []
    for m in re.finditer(r"<sec[^>]*>(.*?)</sec>", xml_text, re.S | re.I):
        blk = m.group(1)
        if re.search(r"<title[^>]*>[^<]*(?:method|material|imaging|protocol|scanner|equipment|patient|acquisition)[^<]*</title>", blk, re.I):
            clean = re.sub(r"<[^>]+>", " ", blk)
            secs.append(re.sub(r"\s+", " ", clean))
    if secs:
        return " ".join(secs)
    # Fallback: body text without references
    body_m = re.search(r"<body[^>]*>(.*?)</body>", xml_text, re.S | re.I)
    if body_m:
        clean = re.sub(r"<[^>]+>", " ", body_m.group(1))
        return re.sub(r"\s+", " ", clean)[:25000]
    return ""


def _is_single_institution(xml_text: str, aliases: List[str]) -> bool:
    affs = re.findall(r"<aff[^>]*>(.*?)</aff>", xml_text, re.S | re.I)
    if not affs:
        return True
    cleaned = [re.sub(r"<[^>]+>", " ", a).lower() for a in affs]
    alias_l = [a.lower() for a in aliases]
    matched = sum(1 for a in cleaned if any(al in a for al in alias_l))
    # Accept if target hospital is the sole/primary affiliation (<= 2 total affs or majority match)
    return matched >= 1 and (len(cleaned) <= 2 or matched / max(1, len(cleaned)) >= 0.5)


def mine_hospital(hosp_name: str, aliases: List[str], max_papers: int = 12) -> Dict[str, Any]:
    alias_q = " OR ".join(f'AFF:"{a}"' for a in aliases)
    query = (
        f'({alias_q}) AND OPEN_ACCESS:y AND PUB_YEAR:[2023 TO 2026] '
        'AND (CT OR MRI OR PET OR angiography OR radiotherapy OR "SOMATOM" OR "MAGNETOM" OR "Ingenia" OR "Revolution" OR "TrueBeam" OR "Azurion") '
        'AND NOT ("multicenter" OR "multi-center")'
    )
    url = (
        f"{SEARCH_URL}?query={urllib.parse.quote(query)}"
        f"&format=json&pageSize={max_papers}&resultType=lite&sort=CITED%20desc"
    )
    try:
        data = json.loads(_http_get(url))
    except Exception as e:
        return {"error": str(e), "models": {}, "papers_checked": 0}

    results = (data.get("resultList") or {}).get("result") or []
    hits: Dict[str, Dict[str, Dict[str, Any]]] = {m: {} for m in MODALITY_PATTERNS}
    checked = 0

    for r in results:
        pmcid = r.get("pmcid")
        if not pmcid:
            continue
        pub_year = str(r.get("pubYear") or "")
        time.sleep(0.22)
        try:
            xml = _http_get(FULLTEXT_URL.format(pmcid=pmcid), timeout=14, retries=1)
        except Exception:
            continue
        checked += 1
        if not _is_single_institution(xml, aliases):
            continue
        methods = _extract_methods_text(xml)
        if not methods:
            continue

        for mod, pats in MODALITY_PATTERNS.items():
            for vendor, pat in pats:
                for m in pat.finditer(methods):
                    raw_model = re.sub(r"\s+", " ", m.group(1)).strip()
                    if "oec 3d" in raw_model.lower():
                        continue
                    # Context guard
                    ctx = methods[max(0, m.start() - 120):min(len(methods), m.end() + 120)]
                    has_ctx = bool(ACQ_CONTEXT_RE.search(ctx))
                    label = raw_model if vendor == "Other" else f"{vendor} {raw_model}"
                    norm_lbl = label.lower()
                    entry = hits[mod].setdefault(
                        norm_lbl,
                        {"model": label, "pmcids": [], "years": [], "ctx_hits": 0},
                    )
                    if pmcid not in entry["pmcids"]:
                        entry["pmcids"].append(pmcid)
                    if pub_year and pub_year not in entry["years"]:
                        entry["years"].append(pub_year)
                    if has_ctx:
                        entry["ctx_hits"] += 1

    # Keep models verified by >= 2 papers OR explicit acquisition context in single-institution paper
    confirmed: Dict[str, List[Dict[str, Any]]] = {}
    for mod, d in hits.items():
        arr = [
            v for v in d.values()
            if len(v["pmcids"]) >= 2 or v["ctx_hits"] >= 1
        ]
        arr.sort(key=lambda x: (-len(x["pmcids"]), x["model"]))
        confirmed[mod] = arr
    return {"papers_checked": checked, "models": confirmed}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hospitals", nargs="*", help="Specific Korean hospital names to mine (default: all 62)")
    ap.add_argument("--max-papers", type=int, default=10)
    ap.add_argument("--merge", action="store_true", help="Merge confirmed models into hospital_intel.json")
    args = ap.parse_args()

    targets = (
        {k: HOSPITAL_ENG_MAP[k] for k in args.hospitals if k in HOSPITAL_ENG_MAP}
        if args.hospitals else HOSPITAL_ENG_MAP
    )
    raw_cache = json.loads(RAW_OUT_PATH.read_text(encoding="utf-8")) if RAW_OUT_PATH.exists() else {}

    for idx, (hname, aliases) in enumerate(targets.items(), 1):
        res = mine_hospital(hname, aliases, max_papers=args.max_papers)
        raw_cache[hname] = res
        tot_m = sum(len(v) for v in (res.get("models") or {}).values())
        print(f"[{idx}/{len(targets)}] {hname}: {res.get('papers_checked', 0)} papers -> {tot_m} models")
        time.sleep(0.2)

    RAW_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RAW_OUT_PATH.write_text(json.dumps(raw_cache, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved cache to {RAW_OUT_PATH}")

    if args.merge and INTEL_DATA_PATH.exists():
        intel = json.loads(INTEL_DATA_PATH.read_text(encoding="utf-8"))
        hmap = intel["hospitals"]
        added_total = 0
        for hname, res in raw_cache.items():
            if hname not in hmap:
                continue
            eq = hmap[hname].setdefault("key_equipment", {"CT": [], "MRI": [], "RT": [], "NM": [], "Angio": [], "upcoming": []})
            for mod, items in (res.get("models") or {}).items():
                existing_norm = {re.sub(r"[^a-z0-9]", "", x.lower()) for x in eq.get(mod, [])}
                for it in items:
                    model_str = it["model"]
                    mn = re.sub(r"[^a-z0-9]", "", model_str.lower())
                    if any(mn in ex or ex in mn for ex in existing_norm if len(ex) >= 6):
                        continue
                    yr = max(it["years"]) if it.get("years") else "2025"
                    pmcid = it["pmcids"][0] if it.get("pmcids") else ""
                    eq.setdefault(mod, []).append(f"{model_str} (논문 {pmcid}, {yr})")
                    existing_norm.add(mn)
                    added_total += 1
        intel["stats"]["equipment_count"] = sum(
            1 for d in hmap.values() if d.get("key_equipment") and any(d["key_equipment"].values())
        )
        from sanitize_public_intel import write_public_intel
        out_raw = json.dumps(intel, ensure_ascii=False, indent=2)
        INTEL_DATA_PATH.write_text(out_raw, encoding="utf-8")
        write_public_intel(intel, INTEL_DOCS_PATH)
        print(f"Merged +{added_total} new EPMC-verified models into data/ and sanitized docs/hospital_intel.json!")


if __name__ == "__main__":
    main()
