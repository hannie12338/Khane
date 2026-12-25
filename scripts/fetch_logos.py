#!/usr/bin/env python3
"""scripts/logo_sources.json 의 병원 홈페이지에서 로고를 찾아 배경을 투명하게 만들고
docs/logos/ 와 docs/logos.json 에 저장한다. 이미 받은 곳은 다시 받지 않는다(home/src 가 바뀌면 다시 받음)."""
import base64, hashlib, io, json, re, subprocess, sys, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "logos"
INDEX = ROOT / "docs" / "logos.json"
RAW = ROOT / "scripts" / "logo_raw"   # 해외 서버에서 안 열리는 곳은 맥이 원본을 여기에 받아 둔다
ORIG = RAW / "orig"   # 받은 원본을 보관해 배경 지우는 방식을 바꿔도 다시 받지 않는다
ALGO = 2   # 배경 지우는 방식을 바꾸면 올린다 → 보관한 원본으로 전부 다시 만든다
keyof = lambda s: s.get("src") or s["home"]
UA = "Mozilla/5.0 rad-job-tracker-logos/1.0 (https://github.com/hannie12338/Khane)"

def get(url, referer=None):
    url = urllib.parse.quote(url, safe=":/?&=%#,+()!*'~@;$-._")
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = urllib.parse.quote(referer, safe=":/?&=%#")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=25) as r:
            return r.read(3_000_000), r.geturl()
    except OSError:
        cmd = ["curl", "-sSfL", "--max-time", "25", "--max-filesize", "3000000", "-w", "\n%{url_effective}"]
        for k, v in headers.items():
            cmd += ["-H", f"{k}: {v}"]
        out = subprocess.run(cmd + [url], capture_output=True, check=True).stdout
        body, _, final = out.rpartition(b"\n")
        return body, final.decode()

def decode(raw):
    m = re.search(rb"charset=[\"']?([\w-]+)", raw[:4000], re.I)
    for enc in ([m.group(1).decode()] if m else []) + ["utf-8", "cp949"]:
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            pass
    return raw.decode("utf-8", "replace")

class Imgs(HTMLParser):
    def __init__(self):
        super().__init__(); self.stack = []; self.found = []; self.n = 0
    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        mark = " ".join([a.get("class", ""), a.get("id", "")]).lower()
        if tag == "img":
            src = a.get("src") or a.get("data-src")
            if src:
                self.n += 1
                ctx = " ".join(m for _, m in self.stack[-4:])
                self.found.append((src, a.get("alt", ""), mark, ctx, [t for t, _ in self.stack[-4:]], self.n))
        elif tag not in ("br", "meta", "link", "input", "hr", "source", "area"):
            self.stack.append((tag, mark))
    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

BAD = re.compile(r"facebook|insta|youtube|blog|kakao|naver|band|sns|banner|popup|인증|보건복지|평가|award|mark_|qr|icon_|/icons?/|btn|arrow|search|menu|close", re.I)

def candidates(html, base, name):
    p = Imgs(); p.feed(html)
    key = re.sub(r"가톨릭대학교|대학교|병원|의료원|서울특별시|국립|\s", "", name)[:2]
    scored = []
    for src, alt, mark, ctx, tags, order in p.found:
        if src.startswith("data:"):
            continue
        s, low = 0, src.lower()
        if "logo" in low or re.search(r"(^|/)ci[_.-]", low): s += 4
        if "logo" in mark or "logo" in ctx: s += 4
        if "로고" in alt or "logo" in alt.lower(): s += 2
        if "병원" in alt or "의료원" in alt or (key and key in alt): s += 3
        if "h1" in tags: s += 3
        if "header" in ctx or "header" in tags or "gnb" in ctx: s += 1
        if order <= 8: s += 1
        if re.search(r"footer|foot_|_foot|bottom", low + " " + ctx): s -= 3
        if re.search(r"white|_w\.|_wh|-w\.", low): s -= 3
        if BAD.search(low) or BAD.search(alt): s -= 6
        if s >= 4:
            scored.append((-s, order, urllib.parse.urljoin(base, src)))
    return [u for _, _, u in sorted(scored)][:6]

def _emblem_right(ink, w, h):
    """글자 왼쪽에 따로 떨어진 마크가 있으면 마크가 끝나는 x, 없으면 0."""
    cols = [any(ink[y * w + x] for y in range(h)) for x in range(w)]
    x = next((i for i, c in enumerate(cols) if c), w)
    start, gap, end = x, max(3, h // 14), x
    while x < w:
        if cols[x]:
            end = x
        elif x - end >= gap:
            break
        x += 1
    width = end - start + 1
    ys = [y for y in range(h) if any(ink[y * w + i] for i in range(start, end + 1))]
    tall = ys and (ys[-1] - ys[0] + 1) >= h * 0.7
    return end + 1 if tall and h * 0.5 <= width <= h * 2.2 and end < w * 0.75 else 0

def unwhite(im, holes=None, seeds=None):
    """흰 바탕 로고 → 투명 로고. 바깥 흰색과 글자 안쪽(ㅇ·ㅁ)에 갇힌 흰색을 지우고, 글자색과 흰색이 섞인
    가장자리 픽셀은 바로 옆의 진한 색을 기준으로 흰색 몫만 빼서 어두운 화면에서도 흰 테두리가 남지 않게 한다.
    holes: 갇힌 흰색을 지울 가로 구간. None 이면 왼쪽 마크를 뺀 글자 전체, True 면 전체, [왼, 오른] 은 비율,
    False 면 바깥만."""
    from PIL import Image
    w, h = im.size
    px = list(im.convert("RGB").getdata())
    dist = [255 - min(p) for p in px]                       # 흰색에서 떨어진 정도
    outside = bytearray(w * h)
    todo = list(seeds) if seeds else [i for i in range(w * h) if (i < w or i >= w * (h - 1) or i % w in (0, w - 1)) and dist[i] <= 24]
    for i in todo:
        outside[i] = 1
    def spread(todo, limit):
        while todo:
            i = todo.pop(); x = i % w
            for j in ((i - 1) if x else -1, (i + 1) if x < w - 1 else -1, i - w, i + w):
                if 0 <= j < w * h and not outside[j] and dist[j] <= limit:
                    outside[j] = 1; todo.append(j)
    spread(todo, 24)
    if holes is not False:
        if holes is None:
            lo, hi = _emblem_right([0 if outside[i] or dist[i] <= 24 else 1 for i in range(w * h)], w, h), w
        else:
            lo, hi = (0, w) if holes is True else (int(w * holes[0]), int(w * holes[1]))
        todo = [i for i in range(w * h) if lo <= i % w < hi and not outside[i] and dist[i] <= 24]
        for i in todo:
            outside[i] = 1
    # 가장자리: 5x5 안에서 가장 진한 색을 글자 본래 색으로 본다
    def core(i):
        x, y = i % w, i // w
        return max(dist[b * w + a] for b in range(max(0, y - 2), min(h, y + 3)) for a in range(max(0, x - 2), min(w, x + 3)))
    out = [(p[0], p[1], p[2], 0 if outside[i] else 255) for i, p in enumerate(px)]
    def soften(j):   # 섞인 흰색만큼 투명하게. 섞이지 않은 픽셀이면 False
        k = dist[j] / max(60, core(j))
        if k >= 0.93:
            return False
        k = max(k, 0.004)
        out[j] = tuple(max(0, min(255, round(255 - (255 - c) / k))) for c in px[j]) + (round(255 * k),)
        return True
    ring, done = {i for i in range(w * h) if outside[i]}, set()
    if holes is not False:   # 글자 구간은 좁은 틈(ㄹ·ㅂ 사이)까지 전부 본다
        for j in range(w * h):
            if lo <= j % w < hi and not outside[j]:
                done.add(j); soften(j)
    for _ in range(3):
        nxt = set()
        for i in ring:
            x = i % w
            for j in (i - 1, i + 1, i - w, i + w, i - w - 1, i - w + 1, i + w - 1, i + w + 1):
                if 0 <= j < w * h and abs(j % w - x) <= 1 and not outside[j] and j not in done:
                    done.add(j)
                    if soften(j):
                        nxt.add(j)
        ring = nxt
    res = Image.new("RGBA", (w, h)); res.putdata([p if p[3] >= 14 else (p[0], p[1], p[2], 0) for p in out])
    return res

def to_logo(raw, holes=None, keep=None, flat=False):
    """(확장자, 바이트). 쓸 수 없으면 ValueError."""
    from PIL import Image, ImageChops, ImageDraw  # --raw(맥)에서는 필요 없다
    head = raw[:600].lstrip().lower()
    if head.startswith(b"<?xml") or head.startswith(b"<svg") or b"<svg" in head:
        text = decode(raw)
        if re.search(r"<script|<foreignObject|\son\w+\s*=|<image|href\s*=\s*[\"']https?:", text, re.I):
            raise ValueError("svg not safe")
        colors = [c.lower() for c in re.findall(r"(?:fill|stroke|stop-color)\s*[:=]\s*[\"']?(#[0-9a-fA-F]{3,6}|white|none)", text)]
        visible = [c for c in colors if c != "none"]
        if visible and all(c in ("#fff", "#ffffff", "white") for c in visible):
            raise ValueError("white logo")
        return "svg", text.encode()
    im = Image.open(io.BytesIO(raw))
    im = im.convert("RGBA")
    if im.width > 2400 or im.height > 1200:
        raise ValueError("not a logo (too large)")
    alpha = im.getchannel("A")
    opaque = alpha.getextrema()[0] > 250
    hist = alpha.histogram()
    smooth = not opaque and not flat and sum(hist[8:248]) > 0.004 * sum(hist[1:])   # 투명 처리가 잘 된 원본은 그대로 쓴다
    if not smooth:
        sheet = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im).convert("RGB")
        k = min(1, 840 / im.width, 192 / im.height)
        if k < 1:
            size = (round(im.width * k), round(im.height * k))
            sheet, alpha = sheet.resize(size, Image.LANCZOS), alpha.resize(size)
        seeds = None
        if opaque or flat:
            corners = [sheet.getpixel(c) for c in ((0, 0), (sheet.width - 1, 0), (0, sheet.height - 1), (sheet.width - 1, sheet.height - 1))]
            if not all(min(c) >= 238 for c in corners):
                raise ValueError("background is not white")
            padded = Image.new("RGB", (sheet.width + 4, sheet.height + 4), "white")
            padded.paste(sheet, (2, 2)); sheet = padded
        else:
            seeds = [i for i, v in enumerate(alpha.getdata()) if v < 40]
        im = unwhite(sheet, holes, seeds)
    box = im.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    if not box:
        raise ValueError("empty")
    im = im.crop(box)
    if im.width < 48 or im.height < 14 or im.width / im.height > 12:
        raise ValueError(f"bad size {im.size}")
    px = [p for p in im.getdata() if p[3] > 128]
    if sum(1 for p in px if min(p[:3]) > 225) > len(px) * 0.85:
        raise ValueError("white logo")
    im = im.convert("RGBa"); im.thumbnail((420, 96), Image.LANCZOS); im = im.convert("RGBA")
    if keep:   # [왼, 오른] 가로 비율만 남긴다(흰 글씨가 날아간 로고는 마크만 쓴다)
        im = im.crop((int(im.width * keep[0]), 0, int(im.width * keep[1]), im.height))
        im = im.crop(im.getchannel("A").getbbox())
    buf = io.BytesIO(); im.save(buf, "PNG")
    return "png", buf.getvalue()

def find_urls(name, s):
    """(후보 주소들, 기준 페이지)"""
    home = s["home"] if "://" in s["home"] else "https://" + s["home"]
    if s.get("src"):
        return [s["src"]], home
    raw, page = get(home)
    html = decode(raw)
    jump = re.search(r"(?:location(?:\.href)?\s*=\s*|location\.replace\(|http-equiv=[\"']refresh[\"'][^>]*url=)[\"']?([^\"'>\s);]+)", html, re.I)
    if jump and len(html) < 4000:
        raw, page = get(urllib.parse.urljoin(page, jump.group(1)))
        html = decode(raw)
    return candidates(html, page, name), page

def fetch_one(item):
    name, s, saved = item
    try:
        if saved:
            page = saved["page"]
            urls = {f["url"]: RAW / f["file"] for f in saved["files"]}
            load = lambda u: urls[u].read_bytes()
        else:
            urls, page = find_urls(name, s)
            load = lambda u: get(u, page)[0]
        last = "로고 후보 없음"
        for u in urls:
            try:
                raw = load(u) if saved else inline(load(u), s.get("inline"))
                ext, data = to_logo(raw, s.get("holes"), s.get("keep"), s.get("flat", False))
                return name, (ext, data, u, page, raw), None
            except Exception as e:
                last = f"{u}: {e}"
        return name, None, last
    except Exception as e:
        return name, None, f"{s['home']}: {e}"

def inline(raw, pattern):
    """CSS·HTML 안에 글자로 들어 있는 로고(data: 주소, <svg>)를 꺼낸다."""
    if not pattern:
        return raw
    m = re.search(pattern, decode(raw), re.S)
    if not m:
        raise ValueError("페이지 안에서 로고를 못 찾음")
    body = m.group(1)
    if body.lstrip().startswith("<svg"):
        if "xmlns=" not in body[:400]:
            body = body.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
        return body.encode()
    if "%3C" in body[:200]:
        return urllib.parse.unquote(body).strip().encode()
    return base64.b64decode(body)

def raw_one(item):
    """맥에서 원본만 받는다(PIL 필요 없음)."""
    name, s = item
    entry = {"from": keyof(s), "page": "", "files": []}
    try:
        urls, entry["page"] = find_urls(name, s)
        for u in urls[:3]:
            try:
                data = inline(get(u, entry["page"])[0], s.get("inline"))
            except Exception as e:
                entry["error"] = f"{u}: {e}"[:200]
                continue
            if 0 < len(data) <= 600_000:
                fn = hashlib.sha1(data).hexdigest()[:12] + ".bin"
                (RAW / fn).write_bytes(data)
                entry["files"].append({"url": u, "file": fn})
    except Exception as e:
        entry["error"] = str(e)[:200]
    return name, entry

def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

def collect_raw():
    sources = read_json(ROOT / "scripts" / "logo_sources.json", {})
    failed = read_json(INDEX, {}).get("failed", {})
    tried = read_json(RAW / "index.json", {})
    todo = [(n, sources[n]) for n in failed if n in sources and tried.get(n, {}).get("from") != keyof(sources[n])]
    RAW.mkdir(exist_ok=True)
    orig, logos = read_json(ORIG / "index.json", {}), read_json(INDEX, {}).get("logos", {})
    for n, v in logos.items():   # 해외 서버(Actions)가 원본을 못 받은 기존 로고
        if n in sources and n not in orig and not v["url"].endswith(".svg"):
            try:
                data = inline(get(v["src"], v["page"])[0], sources[n].get("inline"))
                if b"<html" in data[:2000].lower() or len(data) > 600_000:
                    raise ValueError("그림이 아님")
                ORIG.mkdir(parents=True, exist_ok=True)
                fn = hashlib.sha1(data).hexdigest()[:12] + ".bin"
                (ORIG / fn).write_bytes(data)
                orig[n] = {"from": keyof(sources[n]), "file": fn}
            except Exception as e:
                orig[n] = {"from": keyof(sources[n]), "file": None}; print("원본 실패", n, str(e)[:80])
    if orig:
        (ORIG / "index.json").write_text(json.dumps(orig, ensure_ascii=False, indent=1), encoding="utf-8")
    if not todo:
        return
    with ThreadPoolExecutor(6) as pool:
        tried.update(pool.map(raw_one, todo))
    (RAW / "index.json").write_text(json.dumps(tried, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"원본 받기 {len(todo)}곳, 성공 {sum(bool(tried[n]['files']) for n, _ in todo)}곳")

def main():
    sources = read_json(ROOT / "scripts" / "logo_sources.json", {})
    index = read_json(INDEX, {"logos": {}, "failed": {}})
    tried = read_json(RAW / "index.json", {})
    OUT.mkdir(exist_ok=True)
    # 주소를 고친 곳은 예전 로고(잘못 받은 것)를 먼저 버린다
    index["logos"] = {n: v for n, v in index["logos"].items() if n in sources and v.get("from") == keyof(sources[n])}
    todo = []
    for n, s in sources.items():
        if n in index["logos"]:
            continue
        saved = tried.get(n)
        usable = saved and saved["from"] == keyof(s) and all((RAW / f["file"]).exists() for f in saved["files"]) and saved["files"]
        todo.append((n, s, saved if usable else None))
    ORIG.mkdir(parents=True, exist_ok=True)
    orig = {n: v for n, v in read_json(ORIG / "index.json", {}).items() if n in sources and v["from"] == keyof(sources[n])}
    def keep_orig(name, raw):
        if b"<html" in raw[:2000].lower() or b"<!doctype" in raw[:200].lower():
            return   # 그림 대신 오류 페이지가 온 경우
        fn = hashlib.sha1(raw).hexdigest()[:12] + ".bin"
        (ORIG / fn).write_bytes(raw)
        orig[name] = {"from": keyof(sources[name]), "file": fn}
    def refetch(name):   # 예전에 받은 로고의 원본만 다시 받아 둔다
        try:
            return name, inline(get(index["logos"][name]["src"], index["logos"][name]["page"])[0], sources[name].get("inline"))
        except Exception as e:
            print("원본 실패", name, str(e)[:100])
            return name, None
    with ThreadPoolExecutor(8) as pool:
        for name, raw in pool.map(refetch, [n for n, v in index["logos"].items() if n not in orig and not v["url"].endswith(".svg")]):
            if raw:
                keep_orig(name, raw)
    failed = {}
    with ThreadPoolExecutor(8) as pool:
        for name, got, err in pool.map(fetch_one, todo):
            if not got:
                failed[name] = err[:300]
                continue
            ext, data, src, page, raw = got
            if ext != "svg":
                keep_orig(name, raw)
            fn = hashlib.sha1(data).hexdigest()[:12] + "." + ext
            (OUT / fn).write_bytes(data)
            index["logos"][name] = {"url": f"logos/{fn}", "src": src, "page": page, "from": keyof(sources[name]), "algo": ALGO}
    for name, v in index["logos"].items():
        if v.get("algo") == ALGO or not (orig.get(name) or {}).get("file") or v["url"].endswith(".svg"):
            continue
        s = sources[name]
        try:
            ext, data = to_logo((ORIG / orig[name]["file"]).read_bytes(), s.get("holes"), s.get("keep"), s.get("flat", False))
        except Exception as e:
            print("다시 만들기 실패", name, str(e)[:100])
            continue
        fn = hashlib.sha1(data).hexdigest()[:12] + "." + ext
        (OUT / fn).write_bytes(data)
        v.update(url=f"logos/{fn}", algo=ALGO)
    index["failed"] = failed
    used = {v["url"].split("/")[-1] for v in index["logos"].values()}
    for f in OUT.iterdir():
        if f.name not in used:
            f.unlink()
    (ORIG / "index.json").write_text(json.dumps(orig, ensure_ascii=False, indent=1), encoding="utf-8")
    kept = {v["file"] for v in orig.values()}
    for f in ORIG.glob("*.bin"):
        if f.name not in kept:
            f.unlink()
    for f in RAW.glob("*.bin"):   # 처리한 원본은 지운다(시도 기록은 남긴다)
        f.unlink()
    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장 {len(index['logos'])} / 실패 {len(failed)}")

if __name__ == "__main__":
    collect_raw() if "--raw" in sys.argv else main()
