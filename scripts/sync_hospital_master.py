#!/usr/bin/env python3
"""Single-source hospital master sync:
- Syncs canonical beds from docs/hospital_intel.json into docs/jobs.json['hospitals'] & docs/sim_params.json
- Populates career_url from data/hospitals.json & docs/jobs.json['hospitals'] into docs/hospital_intel.json
- Rebuilds docs/hospital_index.json with modality flags
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    intel_p = ROOT / "docs" / "hospital_intel.json"
    priv_intel_p = ROOT / "data" / "hospital_intel.json"
    sim_p = ROOT / "docs" / "sim_params.json"
    jobs_p = ROOT / "docs" / "jobs.json"
    hcfg_p = ROOT / "data" / "hospitals.json"

    intel = json.loads(intel_p.read_text(encoding="utf-8"))
    ih = intel.get("hospitals") or {}

    # Collect career URLs from data/hospitals.json and docs/jobs.json
    career_urls = {}
    if hcfg_p.exists():
        hcfg = json.loads(hcfg_p.read_text(encoding="utf-8"))
        for p in hcfg.get("portals") or []:
            u = p.get("site_url") or ""
            if not u:
                continue
            for h in p.get("hospitals") or []:
                nm = h.get("name") or ""
                if nm and nm not in career_urls:
                    career_urls[nm] = u

    jobs = json.loads(jobs_p.read_text(encoding="utf-8")) if jobs_p.exists() else {}
    jh_list = jobs.get("hospitals") or []
    beds_fixed_jobs = 0
    for h in jh_list:
        nm = h.get("name") or ""
        if nm == "강원특별자치도영월의료원":
            nm = "강원특별자치도 영월의료원"
            h["name"] = nm
        u = h.get("site") or ""
        if nm and u and nm not in career_urls:
            career_urls[nm] = u
        if nm in ih and ih[nm].get("beds"):
            if h.get("beds") != ih[nm]["beds"]:
                h["beds"] = ih[nm]["beds"]
                beds_fixed_jobs += 1

    # Sync career_url into docs/hospital_intel.json & data/hospital_intel.json
    urls_added = 0
    for nm, info in ih.items():
        if nm in career_urls and not info.get("career_url"):
            info["career_url"] = career_urls[nm]
            urls_added += 1

    intel["stats"]["hospitals_count"] = len(ih)
    intel["stats"]["apply_meta_count"] = sum(1 for v in ih.values() if v.get("apply_meta"))
    intel_p.write_text(json.dumps(intel, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if priv_intel_p.exists():
        priv = json.loads(priv_intel_p.read_text(encoding="utf-8"))
        ph = priv.get("hospitals") or {}
        for nm, info in ph.items():
            if nm in career_urls and not info.get("career_url"):
                info["career_url"] = career_urls[nm]
        priv_intel_p.write_text(json.dumps(priv, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Sync beds into docs/sim_params.json
    beds_fixed_sim = 0
    if sim_p.exists():
        sim = json.loads(sim_p.read_text(encoding="utf-8"))
        for nm, hp in (sim.get("hospitals") or {}).items():
            if nm in ih and ih[nm].get("beds") and hp.get("beds") != ih[nm]["beds"]:
                hp["beds"] = ih[nm]["beds"]
                beds_fixed_sim += 1
        sim_p.write_text(json.dumps(sim, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if jobs_p.exists() and beds_fixed_jobs:
        jobs_p.write_text(json.dumps(jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Rebuild hospital_index.json
    from scripts.make_hospital_index import main as build_index
    build_index()
    print(f"Master sync done: jobs_beds_fixed={beds_fixed_jobs}, sim_beds_fixed={beds_fixed_sim}, career_urls_added={urls_added}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
