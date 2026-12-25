#!/usr/bin/env python3
"""scripts/logo_sources.json 의 병원 홈페이지에서 로고를 찾아 배경을 투명하게 만들고
docs/logos/ 와 docs/logos.json 에 저장한다. 이미 받은 곳은 다시 받지 않는다(home/src 가 바뀌면 다시 받음)."""
import hashlib, io, json, re, subprocess, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "logos"
INDEX = ROOT / "docs" / "logos.json"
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

def to_logo(raw):
    """(확장자, 바이트). 쓸 수 없으면 ValueError."""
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
    if im.getchannel("A").getextrema()[0] > 250:  # 투명한 곳이 없으면 가장자리와 이어진 흰 배경을 지운다
        rgb = im.convert("RGB")
        padded = Image.new("RGB", (im.width + 2, im.height + 2), "white")
        padded.paste(rgb, (1, 1))
        corners = [rgb.getpixel(c) for c in ((0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1))]
        if not all(min(c) >= 238 for c in corners):
            raise ValueError("background is not white")
        ImageDraw.floodfill(padded, (0, 0), (255, 0, 255), thresh=36)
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
    buf = io.BytesIO(); im.save(buf, "PNG")
    return "png", buf.getvalue()

def fetch_one(item):
    name, s = item
    home = s["home"] if "://" in s["home"] else "https://" + s["home"]
    try:
        if s.get("src"):
            urls, page = [s["src"]], home
        else:
            raw, page = get(home)
            html = decode(raw)
            jump = re.search(r"(?:location(?:\.href)?\s*=\s*|location\.replace\(|http-equiv=[\"']refresh[\"'][^>]*url=)[\"']?([^\"'>\s);]+)", html, re.I)
            if jump and len(html) < 4000:
                raw, page = get(urllib.parse.urljoin(page, jump.group(1)))
                html = decode(raw)
            urls = candidates(html, page, name)
        last = "로고 후보 없음"
        for u in urls:
            try:
                ext, data = to_logo(get(u, page)[0])
                return name, (ext, data, u, page), None
            except Exception as e:
                last = f"{u}: {e}"
        return name, None, last
    except Exception as e:
        return name, None, f"{home}: {e}"

def main():
    sources = json.loads((ROOT / "scripts" / "logo_sources.json").read_text(encoding="utf-8"))
    index = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {"logos": {}, "failed": {}}
    OUT.mkdir(exist_ok=True)
    keyof = lambda s: s.get("src") or s["home"]
    todo = [(n, s) for n, s in sources.items() if index["logos"].get(n, {}).get("from") != keyof(s)]
    failed = {}
    with ThreadPoolExecutor(8) as pool:
        for name, got, err in pool.map(fetch_one, todo):
            if not got:
                failed[name] = err[:300]
                continue
            ext, data, src, page = got
            fn = hashlib.sha1(data).hexdigest()[:12] + "." + ext
            (OUT / fn).write_bytes(data)
            index["logos"][name] = {"url": f"logos/{fn}", "src": src, "page": page, "from": keyof(sources[name])}
    index["failed"] = failed
    used = {v["url"].split("/")[-1] for v in index["logos"].values()}
    for f in OUT.iterdir():
        if f.name not in used:
            f.unlink()
    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장 {len(index['logos'])} / 실패 {len(failed)}")

if __name__ == "__main__":
    main()
