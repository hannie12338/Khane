#!/usr/bin/env python3
"""심평원 장비 CSV로 key_equipment(방사선사가 다루는 장비 전체)를 "제조사 모델 (N대)" 목록으로 만든다.

- CSV에 있는 분류는 CSV 목록으로 교체한다(합계 = equipment_counts).
- CSV에 없는 신기술 장비(공식 발표)는 해당 분류 끝에 "(대수 미확인)"으로 남긴다.
- upcoming(도입예정)과 CSV에 없는 병원(묶음 카드 등)은 건드리지 않는다.
"""
import csv
import json
import re
from collections import defaultdict

from merge_public_equipment import (EQUIP_ORDER, HIRA_CSV_PATH, INTEL_DATA_PATH,
                                    INTEL_DOCS_PATH, equip_cat, make_matcher, merge_hira_csv)

CATS = EQUIP_ORDER
MAIN_CATS = ("CT", "MRI", "RT", "NM", "Angio")
TOP_N = 6  # 일반촬영 등 종류가 많은 분류는 상위 모델만 적고 나머지는 합쳐 적는다
LABEL = {"CT": "CT", "MRI": "MRI", "RT": "방사선치료", "NM": "핵의학", "Angio": "혈관조영"}
# 심평원 등록 목록에 없어도 남길 가치가 있는 공식 발표 장비
NOTABLE = re.compile(r"NAEOTOM|Cima\.X|BNCT|중성자|AlignRT|C-RAD|근접치료|HDR|Angio-CT|X\.ceed|HyperSight|Ethos", re.I)

VENDORS = (
    ("지멘스", r"SOMATOM|MAGNETOM|Artis|AXIOM|Biograph|Symbia|E\.CAM|ARTISTE|ONCOR|Mevatron|NAEOTOM|Cios|ARCADIS"),
    ("GE", r"Discovery|Revolution|SIGNA|Optima|BrightSpeed|LightSpeed|Innova|Infinia|Millennium|NM 8|NM/CT|Ventri|Omni|OEC|Brivo|Hispeed|Allia"),
    ("필립스", r"Ingenia|Ingenuity|Achieva|Azurion|Allura|Brilliance|IQon|CT 5300|BrightView|GEMINI|Forte|Intera|Gyroscan|MR 7700|Ambition|Elition|Prodiva|Multiva|Incisive|Spectral CT|BV |MX 16|CT Big Bore"),
    ("캐논", r"Aquilion|TSX|INFX|Alphenix|Vantage|Alexion|ZEXIRA|Ultimax"),
    ("배리안", r"TrueBeam|VitalBeam|Halcyon|Clinac|Trilogy"),
    ("아큐레이", r"Radixact|Tomo|CyberKnife"),
    ("엘렉타", r"Versa|Infinity|Synergy|Unity|Leksell|Harmony"),
    ("시마즈", r"Sonialvision|Trinias"),
    ("UIH", r"uCT|uMI|uMR"),
)


def clean_model(raw: str) -> str:
    m = re.sub(r"\([^)]*\)|（[^）]*）", " ", raw or "")
    m = re.sub(r"[™®ⓡ]", "", m)
    m = re.sub(r"(?i),?\s*options? and accessories.*$|,?\s*Model\s*:.*$", "", m)
    m = re.sub(r"(?i)S[OA]+MATOM|SOMATON", "SOMATOM", m)
    m = re.sub(r"(?i)Defininition flash", "Definition Flash", m)
    m = m.replace("AIIura", "Allura")
    m = re.sub(r"(?i)\s*(X-ray Computed Tomography Scanner System|Magnetic Resonance Systems?)$", "", m)
    m = re.sub(r"(?i)^([13]\.[05]T)\s+Signa HDxt", r"Signa HDxt \1", m)
    m = re.sub(r"(?i)^Philips\s+", "", m)
    if "치료용하전입자" in m:
        return "선형가속기"
    if re.search(r"(?i)TomoTherapy HI-?ART", m):
        return "TomoTherapy HI-ART"
    if re.search(r"(?i)TomoTherapy", m) and "TomoHD" in m:
        return "TomoTherapy HD"
    m = re.sub(r"(?i)^Cilnac\s*", "Clinac ", m)
    m = re.sub(r"(?i)^(CT SCANNER|TOSHIBA SCANNER)\s*", "", m)
    m = re.sub(r"(?i)\s*MODEL\s*TSX.*$", "", m)
    m = re.sub(r"(?i)\s*(Positron Emission( Tomography)?.*|PET Diagnostic Imaging.*|PET[/-]CT Imaging [Ss]ystem.*|Gamma Camera System|Imaging System.*|Robotic Radiosurgery System|Treatment Delivery System)$", "", m)
    m = re.sub(r"(?i),\s*Model\s*\d+$", "", m)
    m = re.sub(r"(?i)^Somatom", "SOMATOM", m)
    m = re.sub(r"(?i)^Elekta\s+", "", m) if re.search(r"(?i)^Elekta\s+(Versa|Infinity|Synergy|Unity)", m) else m
    m = re.sub(r"Leksell Gamma Knife\s*-?\s*(Elekta)?\s*", "Leksell Gamma Knife ", m)
    return re.sub(r"\s+", " ", m).strip(" -_,")


def display(model: str) -> str:
    for vendor, pat in VENDORS:
        if re.match(r"(?i)(%s)" % pat, model):
            return f"{vendor} {model}"
    return model


def collect(hmap):
    match = make_matcher(hmap)
    out = defaultdict(lambda: defaultdict(dict))  # 병원 -> 분류 -> {키: [표기, 대수]}
    with HIRA_CSV_PATH.open(encoding="cp949", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            cat = equip_cat(r)
            t = match(r) if cat else None
            if not t:
                continue
            model = clean_model(r.get("모델명")) or (r.get("장비대분류명") or "").strip()
            n = int(re.sub(r"\D", "", r.get("장비수") or "") or 1) or 1
            key = re.sub(r"[^0-9a-z가-힣]", "", model.lower())
            item = out[t][cat].setdefault(key, [model, 0])
            item[1] += n
    return out


def brachy_hospitals(hmap):
    match = make_matcher(hmap)
    with HIRA_CSV_PATH.open(encoding="cp949", errors="replace", newline="") as f:
        return {match(r) for r in csv.DictReader(f)
                if (r.get("장비대분류명") or "").strip() == "후장전치료기"} - {None}


def apply(data, found):
    dropped = []
    for name, cats in found.items():
        h = data["hospitals"].get(name)
        if h is None:
            continue
        eq = h.get("key_equipment") or {}
        legacy = eq.pop("extra", [])  # 옛 "분류 · 모델" 줄은 해당 분류로 옮긴다
        for cat in CATS:
            rows = sorted(cats.get(cat, {}).values(), key=lambda x: (-x[1], x[0]))
            have = [clean_model(m).lower() for m, _ in rows]
            keep = []
            olds = (eq.get(cat) or []) + [x.split(" · ", 1)[1] for x in legacy if x.startswith(LABEL.get(cat, cat) + " · ")]
            for old in olds:
                if "심평원" in old or re.search(r"\(\d+대\)$", old):
                    continue
                base = re.sub(r"\s*\([^)]*\)", "", old).strip()
                bare = re.sub(r"^(지멘스|Siemens|GE|필립스|Philips|캐논|Canon|배리안|Varian|아큐레이|Accuray)\s+", "", base).lower()
                if any(bare in x or x in bare for x in have if x):
                    continue
                if old.endswith("(대수 미확인)") or NOTABLE.search(old):
                    item = f"{base} (대수 미확인)"
                    if item not in keep:
                        keep.append(item)
                else:
                    dropped.append((name, cat, old))
            if rows and cat not in MAIN_CATS and len(rows) > TOP_N + 1:
                rest = rows[TOP_N:]
                eq[cat] = [f"{m} ({n}대)" for m, n in rows[:TOP_N]]
                eq[cat].append(f"그 외 {len(rest)}종 ({sum(n for _, n in rest)}대)")
            elif rows:
                eq[cat] = [f"{display(m) if cat in MAIN_CATS else m} ({n}대)" for m, n in rows]
            else:
                eq.pop(cat, None)
            if keep:
                eq[cat] = eq.get(cat, []) + keep
        h["key_equipment"] = eq
    return dropped


def strip_label(data):
    """CSV에 없는 병원의 남은 표기 정리."""
    for h in data["hospitals"].values():
        for cat, arr in (h.get("key_equipment") or {}).items():
            h["key_equipment"][cat] = [re.sub(r"\s*·\s*심평원\)", ")", re.sub(r"\s*\(심평원\)", "", x)) for x in arr]


def main():
    docs = json.loads(INTEL_DOCS_PATH.read_text(encoding="utf-8"))
    found = collect(docs["hospitals"])
    brachy = brachy_hospitals(docs["hospitals"])
    for path in (INTEL_DOCS_PATH, INTEL_DATA_PATH):
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        merge_hira_csv(data)
        dropped = apply(data, found)
        for name in brachy:  # 근접치료기가 CSV에 있으면 "(대수 미확인)" 중복 제거
            eq = (data["hospitals"].get(name) or {}).get("key_equipment") or {}
            if eq.get("RT"):
                eq["RT"] = [x for x in eq["RT"] if not (x.endswith("(대수 미확인)") and re.search(r"근접치료|HDR", x))]
        strip_label(data)
        indent = 2 if '\n  "' in text else None
        path.write_text(json.dumps(data, ensure_ascii=False, indent=indent,
            separators=None if indent else (",", ":")), encoding="utf-8")
        print(path.parent.name, "병원", len(found), "제외한 옛 항목", len(dropped))


if __name__ == "__main__":
    main()
