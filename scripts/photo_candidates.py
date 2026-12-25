#!/usr/bin/env python3
"""사진 없는 병원의 홈페이지에서 전경 후보 사진을 모은다 (scripts/photo_targets.json).

국내 IP 가 필요해서 맥(kr_auto.py)에서 돈다. 사진은 올리지 않고 맥의 data/photo_candidates/ 에만 두고,
어떤 사진을 받았는지 목록(scripts/photo_found.json)만 올린다.
"""
import concurrent.futures as cf
import hashlib
import html
import json
import os
import re
import ssl
import struct
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src.http_client import DEFAULT_HEADERS, fetch  # noqa: E402

OUT = Path(os.environ.get("RAD_MAIN") or ROOT) / "data" / "photo_candidates"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE
PAGE_HINT = re.compile(r"전경|둘러보기|병원\s*소개|병원\s*안내|오시는|찾아오|인사말|연혁|시설|갤러리|about|intro|greet|history|location", re.I)
SKIP = re.compile(r"logo|ico[n_\-/]|/icons?/|btn|button|sprite|blank|popup|banner_s|qr|sns|arrow|bullet", re.I)


def get(url):
    r = fetch(url, timeout=10, retries=0)
    if len(r.text) < 3000:  # 첫 화면이 다른 주소로 넘기기만 하는 경우
        m = (re.search(r"""http-equiv=["']?refresh[^>]*url=([^"'>\s]+)""", r.text, re.I)
             or re.search(r"""location(?:\.href)?\s*(?:=|\.replace\()\s*["']([^"']+)["']""", r.text))
        if m:
            r = fetch(urllib.parse.urljoin(r.url, html.unescape(m.group(1))), timeout=10, retries=0)
    return r


def size(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = data[12:16]
        if kind == b"VP8 ":
            return struct.unpack("<H", data[26:28])[0] & 0x3FFF, struct.unpack("<H", data[28:30])[0] & 0x3FFF
        if kind == b"VP8L":
            b = int.from_bytes(data[21:25], "little")
            return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
        if kind == b"VP8X":
            return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            m = data[i + 1]
            if m in (0xC0, 0xC1, 0xC2, 0xC3):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            if m == 0xFF or 0xD0 <= m <= 0xD9 or m == 0x01:
                i += 2 if m != 0xFF else 1
                continue
            i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return 0, 0


def images(resp):
    text = resp.text
    found = re.findall(r"""<img\b[^>]*?\s(?:data-src|src)=["']([^"']+)["']""", text, re.I)
    found += re.findall(r"""url\(\s*["']?([^"')]+\.(?:jpe?g|png|webp))["']?\s*\)""", text, re.I)
    out = []
    for u in found:
        u = urllib.parse.urljoin(resp.url, html.unescape(u.strip()))
        if u.startswith("http") and not SKIP.search(u):
            out.append(u)
    return out


def subpages(resp):
    host = urllib.parse.urlparse(resp.url).netloc
    out = []
    for m in re.finditer(r"""<a\b[^>]*href=["']([^"'#]+)["'][^>]*>(.*?)</a>""", resp.text, re.S | re.I):
        href, label = html.unescape(m.group(1)).strip(), re.sub(r"<[^>]+>", " ", m.group(2))
        if href.lower().startswith(("javascript", "mailto", "tel:")) or not PAGE_HINT.search(label + " " + href):
            continue
        u = urllib.parse.urljoin(resp.url, href)
        if urllib.parse.urlparse(u).netloc == host and u not in out:
            out.append(u)
    out.sort(key=lambda u: 0 if re.search(r"tour|view|gallery|about|intro|location", u, re.I) else 1)
    return out[:7]


def download(url, referer):
    safe = urllib.parse.quote(url, safe=":/?&=%#+,;@!$'()*[]~")
    req = urllib.request.Request(safe, headers={**DEFAULT_HEADERS, "Referer": referer})
    with urllib.request.urlopen(req, timeout=10, context=CTX) as r:
        return r.read(8_000_000)


def collect(item):
    name, home = item
    began = time.time()
    try:
        first = get(home)
    except Exception as e:
        return name, {"error": f"{type(e).__name__}: {e}"[:160], "images": []}
    urls = {u: first.url for u in images(first)}
    for page in subpages(first):
        if time.time() - began > 60:
            break
        try:
            r = get(page)
        except Exception:
            continue
        for u in images(r):
            urls.setdefault(u, r.url)
    kept, seen = [], set()
    key = hashlib.sha1(name.encode()).hexdigest()[:10]
    for u, page in list(urls.items())[:60]:
        if len(kept) >= 14 or time.time() - began > 110:
            break
        try:
            data = download(u, page)
        except Exception:
            continue
        w, h = size(data)
        digest = hashlib.sha1(data).hexdigest()
        if w < 600 or h < 280 or not 1.0 <= w / h <= 3.4 or digest in seen:
            continue
        seen.add(digest)
        fname = f"{key}_{len(kept):02d}.img"
        (OUT / fname).write_bytes(data)
        kept.append({"file": fname, "url": u, "page": page, "w": w, "h": h})
    return name, {"images": kept}


def main():
    targets = json.loads((ROOT / "scripts" / "photo_targets.json").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(max_workers=16) as pool:
        result = dict(pool.map(collect, targets.items()))
    (ROOT / "scripts" / "photo_found.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"photo candidates: {sum(1 for v in result.values() if v['images'])}/{len(result)}")


if __name__ == "__main__":
    main()
