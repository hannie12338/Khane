#!/usr/bin/env python3
"""Build & enrich docs/geo.json with exact hospital coordinates and full sigungu centroids.

Sources:
1. docs/kr_sigungu.json + docs/kr_provinces.json -> complete 250 sigungu centroids in geo["p"]
2. OpenStreetMap Overpass API (amenity=hospital in KR) -> fast single-batch exact coords
3. Nominatim (countrycodes=kr) fallback for remaining tracked/intel/open hospitals
"""
from __future__ import annotations

import json
import math
import re
import ssl
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
GEO_PATH = ROOT / "docs" / "geo.json"
JOBS_PATH = ROOT / "docs" / "jobs.json"
INTEL_PATH = ROOT / "docs" / "hospital_intel.json"
HOSP_PATH = ROOT / "data" / "hospitals.json"
SGG_PATH = ROOT / "docs" / "kr_sigungu.json"
PROV_PATH = ROOT / "docs" / "kr_provinces.json"

SSL_CTX = ssl._create_unverified_context()
UA = {"User-Agent": "RadJobTrackerGeoBuilder/1.0 (https://github.com/hannie12338/Khane)"}

# Approximate province centers for sanity checking geocoded coordinates
PROV_CENTER: Dict[str, Tuple[float, float]] = {
    "서울": (37.5665, 126.9780), "인천": (37.4563, 126.7052), "경기": (37.4138, 127.5183),
    "강원": (37.8228, 128.1555), "충북": (36.6357, 127.4917), "충남": (36.5184, 126.8000),
    "대전": (36.3504, 127.3845), "세종": (36.4801, 127.2890), "전북": (35.7175, 127.1530),
    "전남": (34.8679, 126.9910), "광주": (35.1595, 126.8526), "경북": (36.4919, 128.8889),
    "대구": (35.8714, 128.6014), "경남": (35.4606, 128.2132), "부산": (35.1796, 129.0756),
    "울산": (35.5384, 129.3114), "제주": (33.4996, 126.5312),
}


def in_kr(lat: float, lng: float) -> bool:
    return 33.0 <= lat <= 38.65 and 124.6 <= lng <= 131.0


def dist_km(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    dlat = (a[0] - b[0]) * 111.0
    dlng = (a[1] - b[1]) * 88.0
    return math.hypot(dlat, dlng)


def norm_name(s: str) -> str:
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", s or "")
    s = re.sub(
        r"^(?:의료법인|학교법인|사회복지법인|재단법인|사단법인|국립|특수법인|한국보훈복지의료공단|근로복지공단|대한적십자사|서울특별시|인천광역시|부산광역시|대구광역시|대전광역시|광주광역시|울산광역시|경기도|강원특별자치도|충청북도|충청남도|전북특별자치도|전라북도|전라남도|경상북도|경상남도|제주특별자치도)\s*",
        "",
        s.strip(),
    )
    s = re.sub(r"\s+", "", s)
    s = s.replace("대학교병원", "대병원").replace("대학교부속", "대").replace("대학교", "대")
    return s


def point_in_ring(lng: float, lat: float, ring: List[List[float]]) -> bool:
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def find_province_for_point(lat: float, lng: float, prov_feats: List[dict]) -> str:
    for f in prov_feats:
        g = f.get("geometry") or {}
        gtype = g.get("type")
        polys = [g.get("coordinates", [])] if gtype == "Polygon" else (g.get("coordinates") or [])
        for poly in polys:
            if poly and point_in_ring(lng, lat, poly[0]):
                return (f.get("properties") or {}).get("name") or ""
    # Nearest province center fallback
    return min(PROV_CENTER.keys(), key=lambda p: dist_km((lat, lng), PROV_CENTER[p]))


def backfill_sigungu_places(geo: dict) -> int:
    sgg = json.loads(SGG_PATH.read_text(encoding="utf-8"))
    prov = json.loads(PROV_PATH.read_text(encoding="utf-8"))
    prov_feats = prov.get("features") or []
    p_map = geo.setdefault("p", {})
    added = 0
    for f in sgg.get("features") or []:
        props = f.get("properties") or {}
        name = (props.get("n") or "").strip()
        c = props.get("c")
        if not name or not c or len(c) != 2:
            continue
        lat, lng = round(float(c[0]), 4), round(float(c[1]), 4)
        if not in_kr(lat, lng):
            continue
        reg = find_province_for_point(lat, lng, prov_feats)
        if not reg:
            continue
        # Register both full ("경기 수원시") and short ("전남 화순") variants
        variants = [f"{reg} {name}"]
        if name.endswith(("시", "군")) and len(name) >= 3:
            variants.append(f"{reg} {name[:-1]}")
        for key in variants:
            if key not in p_map:
                p_map[key] = [lat, lng]
                added += 1
        # Also ensure base province exists
        if reg not in p_map:
            pc = PROV_CENTER.get(reg)
            if pc:
                p_map[reg] = [round(pc[0], 4), round(pc[1], 4)]
                added += 1
    return added


def fetch_overpass_hospitals() -> List[Tuple[str, float, float]]:
    query = (
        '[out:json][timeout:45];'
        'area["ISO3166-1"="KR"][admin_level=2]->.kr;'
        '(node["amenity"~"hospital|clinic"]["name"](area.kr);'
        ' way["amenity"="hospital"]["name"](area.kr);'
        ' relation["amenity"="hospital"]["name"](area.kr););'
        'out center tags;'
    )
    data = urllib.parse.urlencode({"data": query}).encode("utf-8")
    for endpoint in (
        "https://overpass-api.de/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    ):
        try:
            req = urllib.request.Request(endpoint, data=data, headers=UA)
            with urllib.request.urlopen(req, timeout=55, context=SSL_CTX) as r:
                js = json.loads(r.read().decode("utf-8"))
            out = []
            for el in js.get("elements") or []:
                tags = el.get("tags") or {}
                nm = tags.get("name:ko") or tags.get("name") or ""
                lat = el.get("lat") or (el.get("center") or {}).get("lat")
                lon = el.get("lon") or (el.get("center") or {}).get("lon")
                if nm and lat is not None and lon is not None and in_kr(float(lat), float(lon)):
                    out.append((nm.strip(), round(float(lat), 5), round(float(lon), 5)))
                    for alt_k in ("alt_name", "official_name", "short_name"):
                        av = (tags.get(alt_k) or "").strip()
                        if av:
                            for part in re.split(r"[;,/]", av):
                                if part.strip():
                                    out.append((part.strip(), round(float(lat), 5), round(float(lon), 5)))
            print(f"[overpass] loaded {len(out)} hospital/clinic POIs from {endpoint}")
            return out
        except Exception as e:
            print(f"[overpass] {endpoint} failed: {e}")
    return []


def nominatim_lookup(query: str, hint_region: str = "") -> Optional[Tuple[float, float]]:
    params = urllib.parse.urlencode({
        "q": query,
        "format": "json",
        "countrycodes": "kr",
        "accept-language": "ko",
        "limit": 3,
    })
    url = f"https://nominatim.openstreetmap.org/search?{params}"
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=12, context=SSL_CTX) as r:
            arr = json.loads(r.read().decode("utf-8"))
        for item in arr:
            lat, lon = float(item["lat"]), float(item["lon"])
            if not in_kr(lat, lon):
                continue
            if hint_region and hint_region in PROV_CENTER:
                if dist_km((lat, lon), PROV_CENTER[hint_region]) > 140:
                    continue
            return (round(lat, 5), round(lon, 5))
    except Exception:
        return None
    return None


def main() -> None:
    geo = json.loads(GEO_PATH.read_text(encoding="utf-8"))
    o_map: Dict[str, List[float]] = geo.setdefault("o", {})
    p_map: Dict[str, List[float]] = geo.setdefault("p", {})

    sgg_added = backfill_sigungu_places(geo)
    print(f"[sigungu] backfilled {sgg_added} place entries (total geo.p={len(p_map)})")

    # Collect target hospitals with region hints
    targets: Dict[str, str] = {}
    hcfg = json.loads(HOSP_PATH.read_text(encoding="utf-8"))
    for p in hcfg.get("portals") or []:
        for h in p.get("hospitals") or []:
            nm = (h.get("name") or "").strip()
            if nm:
                targets[nm] = (h.get("region") or "").strip()

    intel = json.loads(INTEL_PATH.read_text(encoding="utf-8")).get("hospitals") or {}
    for nm, info in intel.items():
        targets.setdefault(nm.strip(), (info.get("region") or "").strip())

    jobs_doc = json.loads(JOBS_PATH.read_text(encoding="utf-8"))
    for j in jobs_doc.get("jobs") or []:
        if not j.get("closed"):
            nm = (j.get("org") or "").strip()
            if nm:
                targets.setdefault(nm, (j.get("region") or "").strip())

    o_norm_existing = {norm_name(k): v for k, v in o_map.items()}
    # Step 1: exact-norm match against existing geo.o (e.g. '고려대학교 안암병원' vs '고려대학교안암병원')
    reused = 0
    missing: List[Tuple[str, str]] = []
    for nm, reg in targets.items():
        if nm in o_map:
            continue
        nk = norm_name(nm)
        if nk in o_norm_existing:
            o_map[nm] = o_norm_existing[nk]
            reused += 1
        else:
            missing.append((nm, reg))
    print(f"[existing] reused {reused} normalized matches; remaining missing={len(missing)}")

    # Step 2: Overpass batch matching
    pois = fetch_overpass_hospitals()
    poi_by_exact: Dict[str, List[Tuple[float, float]]] = {}
    poi_by_norm: Dict[str, List[Tuple[float, float]]] = {}
    for pnm, lat, lon in pois:
        poi_by_exact.setdefault(pnm.replace(" ", ""), []).append((lat, lon))
        poi_by_norm.setdefault(norm_name(pnm), []).append((lat, lon))

    def pick_best(cands: List[Tuple[float, float]], reg: str) -> Optional[Tuple[float, float]]:
        if not cands:
            return None
        if reg and reg in PROV_CENTER:
            pc = PROV_CENTER[reg]
            good = [c for c in cands if dist_km(c, pc) <= 130]
            if good:
                return min(good, key=lambda c: dist_km(c, pc))
            return None
        return cands[0]

    ov_matched = 0
    still_missing: List[Tuple[str, str]] = []
    for nm, reg in missing:
        cands = poi_by_exact.get(nm.replace(" ", "")) or poi_by_norm.get(norm_name(nm)) or []
        best = pick_best(cands, reg)
        if best:
            o_map[nm] = [best[0], best[1]]
            ov_matched += 1
        else:
            still_missing.append((nm, reg))
    print(f"[overpass] matched {ov_matched} exact hospitals/clinics; remaining={len(still_missing)}")

    # Step 3: Nominatim fallback ONLY for tracked/intel/non-clinic hospitals (fast & high value)
    priority_set = set(intel.keys())
    for p in hcfg.get("portals") or []:
        for h in p.get("hospitals") or []:
            priority_set.add((h.get("name") or "").strip())
    for j in jobs_doc.get("jobs") or []:
        if not j.get("closed") and j.get("tier") != "의원·로컬":
            priority_set.add((j.get("org") or "").strip())

    prio_missing = [(nm, reg) for nm, reg in still_missing if nm in priority_set]
    print(f"[nominatim] querying {len(prio_missing)} priority hospitals...")
    nom_matched = 0
    for nm, reg in prio_missing:
        q = f"{nm} {reg}".strip() if reg and reg != "전국" else nm
        pt = nominatim_lookup(q, reg)
        if not pt and " " in nm:
            pt = nominatim_lookup(nm.replace(" ", ""), reg)
        if not pt:
            short = norm_name(nm)
            if short and short != nm:
                pt = nominatim_lookup(f"{short} {reg}".strip(), reg)
        if pt:
            o_map[nm] = [pt[0], pt[1]]
            nom_matched += 1
        time.sleep(1.05)
    print(f"[nominatim] matched {nom_matched}/{len(prio_missing)} priority hospitals")

    GEO_PATH.write_text(json.dumps(geo, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # Summary stats
    active_h = [h["name"] for h in jobs_doc.get("hospitals") or [] if h.get("active")]
    hit_h = sum(1 for n in active_h if n in o_map or norm_name(n) in {norm_name(k) for k in o_map})
    open_j = [j for j in jobs_doc.get("jobs") or [] if not j.get("closed")]
    hit_oh = sum(1 for j in open_j if j.get("tier") != "의원·로컬" and j["org"] in o_map)
    tot_oh = sum(1 for j in open_j if j.get("tier") != "의원·로컬")
    hit_oc = sum(1 for j in open_j if j.get("tier") == "의원·로컬" and j["org"] in o_map)
    tot_oc = sum(1 for j in open_j if j.get("tier") == "의원·로컬")
    print(f"DONE geo.json: geo.o={len(o_map)}, geo.p={len(p_map)}")
    print(f"  Active tracked hospitals exact: {hit_h}/{len(active_h)} ({hit_h*100//max(1,len(active_h))}%)")
    print(f"  Open hospital jobs exact:       {hit_oh}/{tot_oh} ({hit_oh*100//max(1,tot_oh)}%)")
    print(f"  Open clinic jobs exact:         {hit_oc}/{tot_oc} ({hit_oc*100//max(1,tot_oc)}%)")


if __name__ == "__main__":
    main()
