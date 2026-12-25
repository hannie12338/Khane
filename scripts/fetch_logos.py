#!/usr/bin/env python3
"""scripts/logo_sources.json 의 병원 홈페이지에서 로고를 찾아 배경을 투명하게 만들고
docs/logos/ 와 docs/logos.json 에 저장한다. 이미 받은 곳은 다시 받지 않는다(home/src 가 바뀌면 다시 받음)."""
import hashlib, io, json, re, subprocess, sys, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "logos"
INDEX = ROOT / "docs" / "logos.json"
RAW = ROOT / "scripts" / "logo_raw"   # 해외 서버에서 안 열리는 곳은 맥이 원본을 여기에 받아 둔다
ORIG = RAW / "orig"   # 받은 원본을 보관해 배경 지우는 방식을 바꿔도 다시 받지 않는다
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

def defringe(im):
    """투명 영역에 닿은 밝은 가장자리(흰 배경 찌꺼기)를 흰색을 걷어 낸 반투명으로 바꾼다."""
    from PIL import Image, ImageFilter
    a=im.getchannel('A'); w,h=im.size
    near=a.point(lambda v:255 if v<40 else 0).filter(ImageFilter.MaxFilter(5))
    soft=a.filter(ImageFilter.GaussianBlur(0.6))
    px=im.load(); n=near.load(); s=soft.load(); changed=0
    for y in range(h):
        for x in range(w):
            r,g,b,al=px[x,y]
            if al<8 or not n[x,y]: continue
            m=min(r,g,b)
            if m>150:
                k=max(0.0,min(1.0,(255-m)/105))
                if k<0.06: px[x,y]=(r,g,b,0); changed+=1; continue
                r,g,b=[max(0,min(255,round((c-255*(1-k))/k))) for c in (r,g,b)]
                al=round(al*k); changed+=1
            if al==255: al=min(255,max(150,s[x,y]))   # 계단 현상 완화
            px[x,y]=(r,g,b,al)
    return changed
def punch_holes(im, span=True):
    """글자·테두리 안쪽에 갇힌 흰색(O, A, ㅇ 의 구멍)을 투명하게. 바깥에서 이어 칠하는 방식은 여기에 닿지 못한다.
    흰 글씨가 디자인인 로고가 있어 logo_sources.json 에 "holes": true(전체) 나 [왼, 오른](가로 비율)로
    표시한 곳만 적용한다."""
    from PIL import Image, ImageChops, ImageFilter
    r, g, b, a = im.split()
    white = ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: 255 if v >= 226 else 0)
    hole = ImageChops.darker(white, a.point(lambda v: 255 if v > 0 else 0))
    if span is not True:   # 마크(흰색이 디자인)는 두고 글자 부분만
        keep = Image.new("L", im.size, 0)
        keep.paste(255, (int(im.width * span[0]), 0, int(im.width * span[1]), im.height))
        hole = ImageChops.darker(hole, keep)
    if not hole.getbbox():
        return im
    out = im.copy()
    out.putalpha(ImageChops.subtract(a, hole))
    smooth = out.copy()
    defringe(smooth)
    out.paste(smooth, (0, 0), hole.filter(ImageFilter.MaxFilter(5)))   # 구멍 둘레만 다듬는다
    return out
def to_logo(raw, holes=False, keep=None, flat=False):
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
    if flat:   # 모서리만 투명하고 안쪽에 흰 바탕이 깔린 로고
        im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
    if im.getchannel("A").getextrema()[0] > 250:  # 투명한 곳이 없으면 가장자리와 이어진 흰 배경을 지운다
        rgb = im.convert("RGB")
        padded = Image.new("RGB", (im.width + 2, im.height + 2), "white")
        padded.paste(rgb, (1, 1))
        corners = [rgb.getpixel(c) for c in ((0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1))]
        if not all(min(c) >= 238 for c in corners):
            raise ValueError("background is not white")
        ImageDraw.floodfill(padded, (0, 0), (255, 0, 255), thresh=max(36, 3 * (255 - min(corners[0])) + 24))
        flood = padded.crop((1, 1, im.width + 1, im.height + 1))
        diff = ImageChops.difference(flood, Image.new("RGB", flood.size, (255, 0, 255))).convert("L")
        im.putalpha(diff.point(lambda v: 0 if v == 0 else 255))
    box = im.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    if not box:
        raise ValueError("empty")
    im = im.crop(box)
    if im.width < 48 or im.height < 14 or im.width / im.height > 12:
        raise ValueError(f"bad size {im.size}")
    px = [p for p in im.getdata() if p[3] > 128]
    if sum(1 for p in px if min(p[:3]) > 225) > len(px) * 0.85:
        raise ValueError("white logo")
    im.thumbnail((420, 96), Image.LANCZOS)
    if im.getchannel("A").getextrema()[0] <= 40:
        defringe(im)
    if keep:   # [왼, 오른] 가로 비율만 남긴다(흰 글씨가 날아간 로고는 마크만 쓴다)
        im = im.crop((int(im.width * keep[0]), 0, int(im.width * keep[1]), im.height))
        im = im.crop(im.getchannel("A").getbbox())
    if holes:
        im = punch_holes(im, holes)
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
                raw = load(u)
                ext, data = to_logo(raw, s.get("holes", False), s.get("keep"), s.get("flat", False))
                return name, (ext, data, u, page, raw), None
            except Exception as e:
                last = f"{u}: {e}"
        return name, None, last
    except Exception as e:
        return name, None, f"{s['home']}: {e}"

def raw_one(item):
    """맥에서 원본만 받는다(PIL 필요 없음)."""
    name, s = item
    entry = {"from": keyof(s), "page": "", "files": []}
    try:
        urls, entry["page"] = find_urls(name, s)
        for u in urls[:3]:
            try:
                data = get(u, entry["page"])[0]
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
    if not todo:
        return
    RAW.mkdir(exist_ok=True)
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
        fn = hashlib.sha1(raw).hexdigest()[:12] + ".bin"
        (ORIG / fn).write_bytes(raw)
        orig[name] = {"from": keyof(sources[name]), "file": fn}
    def refetch(name):   # 예전에 받은 로고의 원본만 다시 받아 둔다
        try:
            return name, get(index["logos"][name]["src"], index["logos"][name]["page"])[0]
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
            index["logos"][name] = {"url": f"logos/{fn}", "src": src, "page": page, "from": keyof(sources[name])}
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
