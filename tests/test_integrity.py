#!/usr/bin/env python3
"""Repository-wide data, route, privacy, and map integrity checks.

Runs in <1 second without a browser and guards against regressions across
public docs/, hospital_intel.json, geo.json, sw.js, and src/app_server.py.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


def test_json_files_valid() -> None:
    required = [
        "jobs.json",
        "hospital_intel.json",
        "geo.json",
        "kr_provinces.json",
        "kr_sigungu.json",
        "sim_params.json",
        "alt_careers.json",
        "equip_catalog.json",
    ]
    for fname in required:
        p = DOCS / fname
        assert p.exists(), f"Missing required docs file: {fname}"
        json.loads(p.read_text(encoding="utf-8"))
    ec = json.loads((DOCS / "equip_catalog.json").read_text(encoding="utf-8"))
    for slug, meta in (ec.get("photos") or {}).items():
        assert (DOCS / meta["file"]).is_file(), f"Missing equip photo: {meta['file']}"


def test_hospital_intel_completeness() -> None:
    intel = json.loads((DOCS / "hospital_intel.json").read_text(encoding="utf-8"))
    hmap = intel.get("hospitals") or {}
    assert len(hmap) >= 280, f"Unexpectedly small intel DB: {len(hmap)}"

    broken_photos = []
    unknown_blind = []
    sang_missing = []
    for name, h in hmap.items():
        ph = h.get("photo")
        if isinstance(ph, dict):
            src = ph.get("url") or ph.get("src") or ph.get("file") or ""
            if src and not src.startswith("http"):
                # Hospital photos are served from Cloudflare R2 (`photos/<12-hex>.webp`)
                if not re.fullmatch(r"photos/[0-9a-f]{12}\.webp", src) and not (DOCS / src.lstrip("./")).exists():
                    broken_photos.append((name, src))
        if (h.get("blind") or {}).get("type") == "unknown":
            unknown_blind.append(name)
        if h.get("tier") == "상급종합":
            for req in ("apply_meta", "group_policy", "core_values", "equipment_counts", "photo", "desc"):
                if not h.get(req):
                    sang_missing.append((name, req))

    assert not broken_photos, f"Broken photo paths: {broken_photos[:5]}"
    assert not unknown_blind, f"Unclassified blind='unknown' hospitals: {unknown_blind[:5]}"
    assert not sang_missing, f"상급종합 missing fields: {sang_missing[:5]}"


def test_geo_coords_within_south_korea() -> None:
    geo = json.loads((DOCS / "geo.json").read_text(encoding="utf-8"))
    bad = []
    for kind in ("o", "p"):
        for k, v in (geo.get(kind) or {}).items():
            if not (isinstance(v, list) and len(v) == 2):
                bad.append((kind, k, v))
                continue
            lat, lng = v
            if not (32.9 <= lat <= 38.75 and 124.5 <= lng <= 131.05):
                bad.append((kind, k, v))
    assert not bad, f"Coordinates outside South Korea bounds: {bad[:5]}"


def test_frontend_assets_and_app_server_routes() -> None:
    html = (DOCS / "index.html").read_text(encoding="utf-8")
    app_srv = (ROOT / "src" / "app_server.py").read_text(encoding="utf-8")
    refs = sorted(set(re.findall(r'["\']\./([a-zA-Z0-9_./-]+\.(?:json|js|css|png|ico))["\']', html)))
    missing_files = [rf for rf in refs if not (DOCS / rf).exists()]
    missing_routes = [
        rf for rf in refs
        if ("/" + rf) not in app_srv and not rf.startswith(("photos/", "logos/"))
    ]
    assert not missing_files, f"index.html references missing docs/ files: {missing_files}"
    assert not missing_routes, f"app_server.py missing static routes for: {missing_routes}"


def test_public_privacy_clean() -> None:
    leak_re = re.compile(r"\[P\d{3}\]|\[전언\]|evidence_quote|private_full_info")
    leaks = []
    for p in list(DOCS.glob("*.json")) + [DOCS / "index.html"] + list((DOCS / "js").glob("*.js")):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if leak_re.search(txt):
            leaks.append(p.name)
    assert not leaks, f"Privacy leak pattern found in public docs/: {leaks}"


def main() -> None:
    tests = [
        test_json_files_valid,
        test_hospital_intel_completeness,
        test_geo_coords_within_south_korea,
        test_frontend_assets_and_app_server_routes,
        test_public_privacy_clean,
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"ALL {len(tests)} INTEGRITY TESTS PASSED")


if __name__ == "__main__":
    main()
