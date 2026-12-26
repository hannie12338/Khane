#!/usr/bin/env python3
"""서버와 맥이 동시에 올렸을 때 eligibility.json 합치기. 사용: merge_eligibility.py <내 결과> <원격 파일(덮어씀)>
원격에만 있는 항목, 원격에서 읽어낸 마감일, 손으로 넣은 항목은 잃지 않는다."""
import json
import sys


def merge(mine, theirs):
    jobs = dict(mine.get("jobs") or {})
    for jid, old in (theirs.get("jobs") or {}).items():
        new = jobs.get(jid)
        if new is None or old.get("auto") is False or (old.get("deadline") and not new.get("deadline")):
            jobs[jid] = old
        elif old.get("gv", 0) > new.get("gv", 0):  # 한쪽이 읽어낸 졸업예정자 판별은 남긴다
            jobs[jid] = {**new, "grad": old.get("grad"), "gv": old["gv"]}
    return {**mine, "jobs": jobs, "wk": {**(theirs.get("wk") or {}), **(mine.get("wk") or {})}}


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
