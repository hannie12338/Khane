#!/usr/bin/env python3
"""심평원 장비 CSV의 모델명으로 key_equipment의 빈 분류만 채운다. 기존 항목은 건드리지 않음."""
import csv, json, re
from collections import defaultdict

from merge_public_equipment import (HIRA_BIGCAT_MAP, HIRA_CSV_PATH, HIRA_EXPLICIT_ALIASES,
    INTEL_DATA_PATH, INTEL_DOCS_PATH, NON_SINGLE_HOSPITAL, _norm_hosp)

MAX_PER_CAT = 8

def collect(names):
    nk = {_norm_hosp(k): k for k in names if k not in NON_SINGLE_HOSPITAL}
    alias = {re.sub(r"\s+", "", k): v for k, v in HIRA_EXPLICIT_ALIASES.items() if v in names}
    out = defaultdict(lambda: defaultdict(dict))  # 병원 -> 분류 -> {소문자: [표기, 대수]}
    with HIRA_CSV_PATH.open(encoding="cp949", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            cat = HIRA_BIGCAT_MAP.get((r.get("장비대분류명") or "").strip())
            if not cat:
                continue
            org = (r.get("요양기관명") or "").strip()
            t = org if org in names else alias.get(re.sub(r"\s+", "", org)) or nk.get(_norm_hosp(org))
            model = re.sub(r"\s+", " ", r.get("모델명") or "").strip()
            if not t or len(model) < 2 or not re.search(r"[A-Za-z가-힣]", model):
                continue
            n = int(re.sub(r"\D", "", r.get("장비수") or "") or 1) or 1
            item = out[t][cat].setdefault(model.lower(), [model, 0])
            item[1] += n
    return out

def main():
    docs = json.loads(INTEL_DOCS_PATH.read_text(encoding="utf-8"))
    found = collect(set(docs["hospitals"]))
    for path in (INTEL_DOCS_PATH, INTEL_DATA_PATH):
        data = json.loads(path.read_text(encoding="utf-8"))
        filled = set()
        for name, cats in found.items():
            h = data["hospitals"].get(name)
            if h is None:
                continue
            eq = h.get("key_equipment") or {}
            for cat in ("CT", "MRI", "RT", "NM", "Angio"):
                if eq.get(cat) or cat not in cats:
                    continue
                top = sorted(cats[cat].values(), key=lambda x: (-x[1], x[0]))[:MAX_PER_CAT]
                eq[cat] = [f"{m} ({n}대 · 심평원)" if n > 1 else f"{m} (심평원)" for m, n in top]
                filled.add(name)
            if eq:
                h["key_equipment"] = eq
        text = path.read_text(encoding="utf-8")
        indent = 2 if '\n  "' in text else None
        path.write_text(json.dumps(data, ensure_ascii=False, indent=indent,
            separators=None if indent else (",", ":")), encoding="utf-8")
        print(path.parent.name, "채운 병원", len(filled))
    empty = [k for k, v in docs["hospitals"].items() if k not in found]
    print("심평원에서 못 찾음:", empty)

if __name__ == "__main__":
    main()
