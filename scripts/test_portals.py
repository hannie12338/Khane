#!/usr/bin/env python3
"""채용 게시판 후보(scripts/portal_candidates.json)를 실제 수집기로 읽어 본다.

국내 IP 가 필요해서 맥(kr_auto.py)에서 돌고, 결과는 scripts/portal_test.json 에 남긴다.
"""
import concurrent.futures as cf
import datetime as dt
import json
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.adapters import scrape_portal  # noqa: E402
from src.classifier import is_radiographer_job  # noqa: E402

TODAY = (dt.datetime.utcnow() + dt.timedelta(hours=9)).strftime("%Y-%m-%d")


def run(portal):
    try:
        jobs = scrape_portal(portal)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"[:200]}
    live = [j for j in jobs if not j.closed and (not j.deadline or j.deadline >= TODAY)]
    return {
        "n": len(jobs),
        "open": len(live),
        "dated": sum(1 for j in jobs if j.deadline),
        "samples": [[j.title[:90], j.deadline, j.url[:160]] for j in jobs[:6]],
        # 등록하면 새 공고 알림이 나갈 것들. 옛날 글이 섞이는지 보고 등록한다
        "rad": [[j.title[:90], j.deadline, j.url[:160], (j.extra_text or "")[:220]]
                for j in live if is_radiographer_job(j.title, "")],
    }


def probe(item):
    name, cand = item
    out = []
    for url in cand.get("urls") or []:
        portal = {"id": "test", "adapter": "generic_html", "list_url": url, "site_url": url, "strict": True}
        out.append({"adapter": "generic_html", "url": url, **run(portal)})
    for url in cand.get("platforms") or []:
        host = urllib.parse.urlparse(url).netloc
        if host.endswith("recruiter.co.kr"):
            portal = {"id": "test", "adapter": "recruiter", "host": host, "list_url": url, "site_url": f"https://{host}/"}
        elif "ninehire" in host:
            portal = {"id": "test", "adapter": "ninehire", "host": host, "list_url": url, "site_url": url}
        else:
            continue
        out.append({"adapter": portal["adapter"], "url": url, **run(portal)})
    return name, out


def main():
    cands = json.loads((ROOT / "scripts" / "portal_candidates.json").read_text(encoding="utf-8"))
    with cf.ThreadPoolExecutor(max_workers=12) as pool:
        result = dict(pool.map(probe, cands.items()))
    (ROOT / "scripts" / "portal_test.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    ok = sum(1 for v in result.values() if any(r.get("n") for r in v))
    print(f"tested {len(result)}, readable {ok}")


if __name__ == "__main__":
    main()
