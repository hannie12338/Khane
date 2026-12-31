#!/usr/bin/env python3
"""Safe merge for docs/jobs.json on track.yml push-retry: preserves KR-only open jobs & unalerted flags pushed by kr_auto.py."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.classifier import is_excluded_non_radiographer_title


def merge_jobs(mine: dict, theirs: dict) -> dict:
    my_jobs = [j for j in (mine.get("jobs") or []) if not is_excluded_non_radiographer_title(j.get("field", ""))]
    by_id = {j.get("id"): idx for idx, j in enumerate(my_jobs) if j.get("id")}

    # Determine portals that failed/blocked as kr_only in mine
    my_kr_sites = {
        h.get("site")
        for h in (mine.get("hospitals") or [])
        if h.get("status") == "kr_only" and h.get("site")
    }

    mine_titles = {(j.get("org"), j.get("field")) for j in my_jobs}
    for tj in theirs.get("jobs") or []:
        jid = tj.get("id")
        if not jid or is_excluded_non_radiographer_title(tj.get("field", "")):
            continue
        if jid in by_id:
            # 내 쪽(서버)에 이미 있는 공고는 서버가 이번 실행에서 알렸거나(표시 없음) 실패해 다시 보낼 것(표시 있음)이다.
            # 맥 쪽 '알림 대기' 표시를 다시 붙이면 같은 알림이 두 번 가므로 내 쪽 것을 그대로 둔다
            continue
        else:
            # Keep open KR-only jobs or clinic jobs pushed by Mac that GHA couldn't reach
            if not tj.get("closed") and (tj.get("site") in my_kr_sites or tj.get("tier") == "의원·로컬"
                                          or (tj.get("unalerted") and (tj.get("org"), tj.get("field")) not in mine_titles)):  # 아직 안 알린 새 공고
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
