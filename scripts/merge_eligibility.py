#!/usr/bin/env python3
"""서버와 맥이 동시에 올렸을 때 eligibility.json 합치기. 사용: merge_eligibility.py <내 결과> <원격 파일(덮어씀)>
원격에만 있는 항목, 원격에서 읽어낸 마감일, 손으로 넣은 항목은 잃지 않는다."""
import json
import sys


def merge(mine, theirs):
    jobs = dict(mine.get("jobs") or {})
    for jid, old in (theirs.get("jobs") or {}).items():
        new = jobs.get(jid)
        if new is None or old.get("auto") is not True or old.get("gm"):  # auto 표시가 없거나 gm 이면 사람이 넣은 것
            jobs[jid] = old
            continue
        merged = dict(new)
        if old.get("deadline") and not merged.get("deadline"):
            merged["deadline"] = old["deadline"]
        if old.get("time") and not merged.get("time"):
            merged["time"] = old["time"]
            if old.get("tv"):
                merged["tv"] = old["tv"]
            if old.get("td"):
                merged["td"] = old["td"]
        if old.get("emp") and not merged.get("emp"):
            merged["emp"] = old["emp"]
        if old.get("cond") and not merged.get("cond"):
            merged["cond"] = old["cond"]
        for k in ("dl_day", "dl_day_srv"):  # 오늘 이미 읽어 본 기록. 잃으면 같은 공고를 또 읽는다
            if (old.get(k) or "") > (merged.get(k) or ""):
                merged[k] = old[k]
        if (old.get("sver", 0), old.get("sday") or "") > (merged.get("sver", 0), merged.get("sday") or ""):
            for k in ("su", "sver", "sd_for", "sday", "sdl", "site_closed", "time", "time_site", "tv", "td"):
                if k in old:
                    merged[k] = old[k]
        if old.get("gv", 0) > merged.get("gv", 0):
            merged["grad"] = old.get("grad")
            merged["gv"] = old["gv"]
            if "gno" in old:
                merged["gno"] = old["gno"]
        jobs[jid] = merged
    dead = {k: {**(theirs.get(k) or {}), **(mine.get(k) or {})} for k in ("dead", "dead_srv") if theirs.get(k) or k in mine}
    return {**mine, **dead, "jobs": jobs, "wk": {**(theirs.get("wk") or {}), **(mine.get("wk") or {})}}


if __name__ == "__main__":
    mine_path, theirs_path = sys.argv[1], sys.argv[2]
    with open(mine_path, encoding="utf-8") as f:
        mine = json.load(f)
    try:
        with open(theirs_path, encoding="utf-8") as f:
            theirs = json.load(f)
    except (OSError, ValueError):
        theirs = {}
    raw = open(mine_path, encoding="utf-8").read()
    indent = 2 if '\n  "' in raw[:200] else (1 if '\n "' in raw[:200] else None)
    with open(theirs_path, "w", encoding="utf-8") as f:
        json.dump(merge(mine, theirs), f, ensure_ascii=False, indent=indent,
                  separators=None if indent else (",", ":"))
