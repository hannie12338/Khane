#!/usr/bin/env python3
"""Sanitize hospital_intel.json for public docs/ distribution (official data only).

Strips all open-chat-derived sections and fields (salary, interview, spec,
conversion, culture, tips, summary, infra, total_items, latest_date, general,
future_to) while preserving official public facts:
  - tier, region, place, beds
  - key_equipment, equipment_counts (HIRA / Europe PMC / official hospital sources)
  - core_values, apply_meta, group_policy (official recruitment & hospital pages)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
INTEL_DATA_PATH = ROOT / "data" / "hospital_intel.json"
INTEL_DOCS_PATH = ROOT / "docs" / "hospital_intel.json"

PUBLIC_SOURCE = "공식 공개 정보 통합 (심평원 의료장비 현황 · Europe PMC 논문 · 병원 공식 공고·미션·핵심가치)"
OFFICIAL_HOSPITAL_KEYS = (
    "tier",
    "region",
    "place",
    "beds",
    "key_equipment",
    "equipment_counts",
    "core_values",
    "apply_meta",
    "group_policy",
)


def sanitize_public_intel(intel: Dict[str, Any]) -> Dict[str, Any]:
    """Return a clean public-safe copy of hospital_intel containing official data only."""
    raw_hospitals = intel.get("hospitals") or {}
    clean_hospitals: Dict[str, Dict[str, Any]] = {}

    for name, info in raw_hospitals.items():
        if not isinstance(info, dict):
            continue
        clean_entry: Dict[str, Any] = {}
        for key in OFFICIAL_HOSPITAL_KEYS:
            if key in info and info[key] is not None:
                clean_entry[key] = info[key]
        clean_hospitals[name] = clean_entry

    eq_cnt = sum(
        1 for d in clean_hospitals.values()
        if d.get("key_equipment") and any(d["key_equipment"].values())
    )
    cv_cnt = sum(
        1 for d in clean_hospitals.values()
        if d.get("core_values") and (d["core_values"].get("mission") or d["core_values"].get("values") or d["core_values"].get("issues"))
    )
    am_cnt = sum(1 for d in clean_hospitals.values() if d.get("apply_meta"))
    hira_cnt = sum(
        1 for d in clean_hospitals.values()
        if d.get("equipment_counts") and any(v > 0 for v in d["equipment_counts"].values())
    )

    return {
        "updated": intel.get("updated", ""),
        "source": PUBLIC_SOURCE,
        "stats": {
            "hospitals_count": len(clean_hospitals),
            "equipment_count": eq_cnt,
            "core_values_count": cv_cnt,
            "apply_meta_count": am_cnt,
            "hira_counts_mapped": hira_cnt,
        },
        "hospitals": clean_hospitals,
    }


def write_public_intel(intel: Dict[str, Any], out_path: Path = INTEL_DOCS_PATH) -> Dict[str, Any]:
    clean = sanitize_public_intel(intel)
    out_path.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return clean


def main() -> None:
    src = INTEL_DATA_PATH if INTEL_DATA_PATH.exists() else INTEL_DOCS_PATH
    if not src.exists():
        raise SystemExit("hospital_intel.json not found.")
    intel = json.loads(src.read_text(encoding="utf-8"))
    clean = write_public_intel(intel, INTEL_DOCS_PATH)
    print(f"Sanitized {INTEL_DOCS_PATH} -> {clean['stats']}")


if __name__ == "__main__":
    main()
