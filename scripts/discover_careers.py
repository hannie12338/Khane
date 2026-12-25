"""병원 홈페이지에서 채용 게시판을 찾아 scripts/career_found.json 에 적는다.

국내 IP 가 필요해 맥(kr_auto)에서 한 번 돌린다. 대상은 scripts/career_targets.json.
"""
import concurrent.futures as cf
import html
import json
import re
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.adapters.platforms import scrape_generic_html  # noqa: E402
from src.http_client import fetch  # noqa: E402

TARGETS = ROOT / "scripts/career_targets.json"
OUT = ROOT / "scripts/career_found.json"
PLATFORM = re.compile(r"https?://[\w.-]*(?:recruiter\.co\.kr|ninehire\.site|greetinghr\.com|applyin\.co\.kr|career\.co\.kr/recruit|"
                      r"incruit\.com|recruitin\.co\.kr|incruiter\.kr|jobkorea\.co\.kr/(?:company|Recruit/Co)|saramin\.co\.kr/zf_user/company)[^\"'\s<>)]*", re.I)
WORD = re.compile(r"채용|인재\s*(?:모집|초빙)|입사|recruit|employ|career", re.I)


def get(url):
    r = fetch(url, timeout=10, retries=0)
    body = r.text
    # 첫 화면이 다른 주소로 넘기기만 하는 경우
    if len(body) < 3000:
        m = (re.search(r"""http-equiv=["']?refresh[^>]*url=([^"'>\s]+)""", body, re.I)
             or re.search(r"""location(?:\.href)?\s*(?:=|\.replace\()\s*["']([^"']+)["']""", body))
        if m:
            r = fetch(urllib.parse.urljoin(r.url, html.unescape(m.group(1))), timeout=10, retries=0)
    return r


def links(resp):
    out = []
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", resp.text, re.S | re.I):
        attrs, inner = m.group(1), m.group(2)
        h = re.search(r"""href\s*=\s*["']([^"']*)["']""", attrs, re.I)
        if not h:
            continue
        href = html.unescape(h.group(1)).strip()
        if not href or href.lower().startswith(("javascript", "#", "mailto", "tel")):
            continue
        text = re.sub(r"<[^>]+>", " ", inner) + " " + " ".join(re.findall(r'alt="([^"]*)"', inner))
        text = re.sub(r"\s+", " ", html.unescape(text)).strip()
        score = (5 if re.search(r"채용\s*(?:공고|정보)", text) else 3 if "채용" in text else 1 if WORD.search(text) else 0)
        score += 1 if WORD.search(href) else 0
        if score:
            out.append((score, urllib.parse.urljoin(resp.url, href)))
    for f in re.findall(r"""<(?:frame|iframe)\b[^>]*src=["']([^"']+)["']""", resp.text, re.I):
        out.append((2, urllib.parse.urljoin(resp.url, html.unescape(f))))
    best = {}
    for s, u in out:
        best[u] = max(s, best.get(u, 0))
    return [u for u, _ in sorted(best.items(), key=lambda x: -x[1])]


def parse(url):
    jobs = scrape_generic_html({"id": "probe", "list_url": url, "site_url": url, "strict": True})
    dated = [j for j in jobs if j.start or j.deadline]
    return {"url": url, "n": len(jobs), "dated": len(dated),
            "rad": sum(bool(re.search(r"방사선|영상의학|의료기사", j.title)) for j in jobs),
            "samples": [f"{j.title[:60]} | {j.start or ''}~{j.deadline or ''}" for j in (dated or jobs)[:3]]}


def probe(item):
    name, t = item
    res = {"home": t["home"], "pages": [], "platforms": [], "error": ""}
    try:
        home = get(t["home"])
        seen, queue = set(), links(home)[:5]
        plats = set(PLATFORM.findall(home.text))
        depth2 = []
        for u in queue:
            seen.add(u)
        for stage in (queue, depth2):
            for u in stage[:6]:
                if PLATFORM.match(u):
                    plats.add(u)
                    continue
                try:
                    page = get(u)
                    plats.update(PLATFORM.findall(page.text))
                    if stage is queue:
                        for v in links(page)[:4]:
                            if v not in seen:
                                seen.add(v)
                                depth2.append(v)
                    got = parse(page.url)
                    if got["n"]:
                        res["pages"].append(got)
                except Exception:
                    continue
        res["platforms"] = sorted(plats)[:5]
        res["links"] = queue
        res["pages"] = sorted(res["pages"], key=lambda p: (-p["rad"], -p["dated"], -p["n"]))[:4]
    except Exception as e:
        res["error"] = f"{type(e).__name__}: {e}"[:150]
    return name, res


def main():
    targets = json.loads(TARGETS.read_text(encoding="utf-8"))
    pool = cf.ThreadPoolExecutor(max_workers=16)
    futs = [pool.submit(probe, i) for i in targets.items() if i[1]["home"]]
    done, _ = cf.wait(futs, timeout=600)
    found = dict(f.result() for f in done)
    OUT.write_text(json.dumps(found, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"probed {len(found)}, with board {sum(bool(v['pages'] or v['platforms']) for v in found.values())}")
    sys.stdout.flush()
    import os
    os._exit(0)  # 멈춘 요청을 기다리지 않는다


if __name__ == "__main__":
    main()
