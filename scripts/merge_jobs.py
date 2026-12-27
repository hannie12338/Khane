#!/usr/bin/env python3
"""Safe merge for docs/jobs.json on track.yml push-retry: preserves KR-only open jobs & unalerted flags pushed by kr_auto.py."""
import json
import sys


def merge_jobs(mine: dict, theirs: dict) -> dict:
    my_jobs = list(mine.get("jobs") or [])
    by_id = {j.get("id"): idx for idx, j in enumerate(my_jobs) if j.get("id")}

    # Determine portals that failed/blocked as kr_only in mine
    my_kr_sites = {
        h.get("site")
        for h in (mine.get("hospitals") or [])
        if h.get("status") == "kr_only" and h.get("site")
    }

    for tj in theirs.get("jobs") or []:
        jid = tj.get("id")
        if not jid:
            continue
        if jid in by_id:
            mj = my_jobs[by_id[jid]]
            # Preserve unalerted flag if remote (Mac kr_auto) added it and mine did not alert it yet
            if tj.get("unalerted") and not mj.get("closed") and "unalerted" not in mj:
                mj["unalerted"] = True
        else:
            # Keep open KR-only jobs or clinic jobs pushed by Mac that GHA couldn't reach
            if not tj.get("closed") and (tj.get("site") in my_kr_sites or tj.get("tier") == "의원·로컬"):
                my_jobs.append(tj)
                by_id[jid] = len(my_jobs) - 1

    out = dict(mine)
    out["jobs"] = my_jobs
    open_h = [j for j in my_jobs if not j.get("closed") and j.get("tier") != "의원·로컬"]
    open_c = [j for j in my_jobs if not j.get("closed") and j.get("tier") == "의원·로컬"]
    summary = dict(out.get("summary") or {})
    summary["open_jobs"] = len(open_h)
    summary["clinic_open_jobs"] = len(open_c)
    out["summary"] = summary
    return out


if __name__ == "__main__":
    mine_path, theirs_path = sys.argv[1], sys.argv[2]
    with open(mine_path, encoding="utf-8") as f:
        mine = json.load(f)
    try:
        with open(theirs_path, encoding="utf-8") as f:
            theirs = json.load(f)
    except (OSError, ValueError):
        theirs = {}
    with open(theirs_path, "w", encoding="utf-8") as f:
        json.dump(merge_jobs(mine, theirs), f, ensure_ascii=False, indent=2)
        f.write("\n")
