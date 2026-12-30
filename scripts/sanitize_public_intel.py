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

PUBLIC_SOURCE = "공식 공개 정보 통합 (공공 의료장비 현황 · Europe PMC 논문 · 병원 공식 공고·미션·핵심가치)"
OFFICIAL_HOSPITAL_KEYS = (
    "tier",
    "region",
    "place",
    "beds",
    "key_equipment",
    "equipment_counts",
    "public_stats",
    "core_values",
    "apply_meta",
    "blind",
    "group_policy",
    "photo",
    "desc",
    "pay",
    "career_url",
)

# Official-only text overrides removing community-trend / anecdotal phrases
OFFICIAL_APPLY_META_OVERRIDES: Dict[str, Dict[str, str]] = {
    "한양대학교병원": {
        "toeic": "필수 아님 (우대사항: 최근 2년 이내 TOEIC·OPIc·TOEIC Speaking 인정)",
    },
    "건국대학교병원": {
        "toeic": "별도 지원 제한 컷 미명시 (우대사항)",
    },
    "영남대학교병원": {
        "toeic": "공고별 TOEIC 600점 이상(TOEIC-S 110, OPIc IM1) 기준 제시 (기수별 공고 확인 필요)",
    },
    "가천대 길병원": {
        "toeic": "필수 아님 (공고별 확인 필요)",
    },
    "대구가톨릭대학교병원": {
        "toeic": "필수 아님 (공고별 확인 필요)",
    },
    "아주대학교병원": {
        "toeic": "필수 컷 미명시 (우대사항)",
    },
    "인하대학교병원": {
        "toeic": "필수 아님 (우대사항)",
        "test": "AI역량검사 실시 (전략게임·영상면접 포함), 필기시험 없음",
    },
    "고신대학교복음병원": {
        "toeic": "필수 아님 (기독교 재단 특성상 교인증명서 등 요구·우대 확인 필요)",
    },
    "동아대학교병원": {
        "toeic": "별도 필수 컷 미명시 (선택 제출, 공고별 확인 필요)",
    },
    "순천향대학교 부천병원": {
        "toeic": "필수 아님 (선택 기재)",
    },
    "강동경희대학교병원": {
        "toeic": "필수 아님 (2년 이내 공인영어성적 제출 시 참고/우대)",
    },
    "경희대학교병원": {
        "toeic": "필수 아님 (2년 이내 어학성적 가점, 공고별 확인 필요)",
    },
}

CMC_OFFICIAL_GROUP_POLICY = (
    "가톨릭중앙의료원(CMC) 산하 동일 병원 내 중복지원 불가 "
    "(산하 타 기관 간 중복지원 가능 여부 및 전형 일정 중복은 공고별 유의사항 확인 필수)"
)
OFFICIAL_GROUP_POLICY_OVERRIDES: Dict[str, str] = {
    "가톨릭대학교 서울성모병원": CMC_OFFICIAL_GROUP_POLICY,
    "가톨릭대학교 여의도성모병원": CMC_OFFICIAL_GROUP_POLICY,
    "가톨릭대학교 의정부성모병원": CMC_OFFICIAL_GROUP_POLICY,
    "가톨릭대학교 부천성모병원": CMC_OFFICIAL_GROUP_POLICY,
    "가톨릭대학교 인천성모병원": CMC_OFFICIAL_GROUP_POLICY,
    "가톨릭대학교 성빈센트병원": CMC_OFFICIAL_GROUP_POLICY,
}


def sanitize_public_intel(intel: Dict[str, Any]) -> Dict[str, Any]:
    """Return a clean public-safe copy of hospital_intel containing official data only."""
    raw_hospitals = intel.get("hospitals") or {}
    clean_hospitals: Dict[str, Dict[str, Any]] = {}
    try:
        published = json.loads(INTEL_DOCS_PATH.read_text(encoding="utf-8")).get("hospitals") or {}
    except (OSError, ValueError):
        published = {}

    for name, info in raw_hospitals.items():
        if not isinstance(info, dict):
            continue
        clean_entry: Dict[str, Any] = {}
        for key in OFFICIAL_HOSPITAL_KEYS:
            if key in info and info[key] is not None:
                val = info[key]
                if key == "apply_meta" and isinstance(val, dict):
                    val = dict(val)
                    if name in OFFICIAL_APPLY_META_OVERRIDES:
                        val.update(OFFICIAL_APPLY_META_OVERRIDES[name])
                elif key == "group_policy" and name in OFFICIAL_GROUP_POLICY_OVERRIDES:
                    val = OFFICIAL_GROUP_POLICY_OVERRIDES[name]
                clean_entry[key] = val
        # 이미 공개한 공식 정보가 원본에 없으면 지우지 않고 그대로 둔다
        for key in OFFICIAL_HOSPITAL_KEYS:
            if key not in clean_entry and (published.get(name) or {}).get(key) is not None:
                clean_entry[key] = published[name][key]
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
