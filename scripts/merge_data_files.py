#!/usr/bin/env python3
"""Union-merge helper for data/history.json and data/clinic_cache.json during CI push retries (R5)."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def _read(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def merge_history(incoming_path: Path, current_path: Path) -> None:
    inc = _read(incoming_path)
    cur = _read(current_path)
    if not isinstance(inc, dict) or not isinstance(cur, dict):
        return
    merged = dict(cur)
    for hosp, entries in inc.items():
        if not isinstance(entries, list):
            continue
        prev = merged.get(hosp) or []
        by_key = {}
        for e in prev + entries:
            if not isinstance(e, dict):
                continue
            k = e.get("id") or f"{e.get('month','')}|{e.get('field','')}"
            by_key[k] = e
        merged[hosp] = sorted(by_key.values(), key=lambda x: str(x.get("month") or ""), reverse=True)[:120]
    current_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def merge_clinic_cache(incoming_path: Path, current_path: Path) -> None:
    inc = _read(incoming_path)
    cur = _read(current_path)
    if not isinstance(inc, dict) or not isinstance(cur, dict):
        return
    out = dict(cur)
    if float(inc.get("synced_ts") or 0) >= float(cur.get("synced_ts") or 0):
        out["synced_ts"] = inc.get("synced_ts")
        out["synced_at"] = inc.get("synced_at", cur.get("synced_at", ""))
        # 전체 수집 결과는 더 최근 것을 통째로 쓴다. 합치면 이미 내려간 공고가 되살아난다
        for k in ("clinic_jobs", "deep_hospital_jobs", "runner"):
            if k in inc:
                out[k] = inc[k]
    if float(inc.get("alt_synced_ts") or 0) > float(cur.get("alt_synced_ts") or 0):
        out["alt_synced_ts"] = inc["alt_synced_ts"]
        out["alt_jobs"] = inc.get("alt_jobs") or cur.get("alt_jobs") or []
    kr_ts = max(float(inc.get("kr_synced_ts") or 0), float(cur.get("kr_synced_ts") or 0))
    if kr_ts:
        out["kr_synced_ts"] = int(kr_ts)
    ph = dict(cur.get("portal_health") or {})
    ph.update(inc.get("portal_health") or {})
    if ph:
        out["portal_health"] = ph
    current_path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(2)
    inc, cur = Path(sys.argv[1]), Path(sys.argv[2])
    if cur.name == "history.json":
        merge_history(inc, cur)
    elif cur.name == "clinic_cache.json":
        merge_clinic_cache(inc, cur)


if __name__ == "__main__":
    main()
