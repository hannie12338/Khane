#!/usr/bin/env python3
"""scripts/photo_sources.json 의 병원 사진을 받아 docs/photos/*.webp 로 압축 저장하고
docs/hospital_intel.json 의 photo 를 그 파일로 바꾼다. 실패한 곳은 기존 값을 그대로 둔다."""
import base64, hashlib, io, json, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path
from PIL import Image, ImageOps, ImageEnhance

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "photos"
INTEL = ROOT / "docs" / "hospital_intel.json"
UA = "rad-job-tracker-photos/1.0 (https://github.com/hannie12338/Khane)"

def download(src, page):
    url = urllib.parse.quote(src, safe=":/?&=%#,+()!*'~@;$-._")
    headers = {"User-Agent": UA}
    if "wikimedia" not in url:
        headers = {"User-Agent": "Mozilla/5.0 " + UA, "Referer": urllib.parse.quote(page, safe=":/?&=%#")}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            return r.read(15_000_000)
    except OSError:
        # 일부 병원 서버는 urllib 접속만 실패한다. 시스템 curl 로 한 번 더 시도(인증서 검증 유지).
        cmd = ["curl", "-sSfL", "--max-time", "30", "--max-filesize", "15000000"]
        for k, v in headers.items():
            cmd += ["-H", f"{k}: {v}"]
        return subprocess.run(cmd + [url], capture_output=True, check=True).stdout

def to_webp(raw, dest, crop=None, bright=None):
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    if crop:  # [왼, 위, 오른, 아래] 비율 — 글자 띠·빈 도로 등을 잘라낸다
        l, t, r, b = crop
        im = im.crop((int(im.width * l), int(im.height * t), int(im.width * r), int(im.height * b)))
    if im.width < 280 or im.height < 150:
        raise ValueError(f"too small {im.size}")
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, "white")
        im = Image.alpha_composite(bg, im)
    im = im.convert("RGB")
    if bright:  # 원본에 어두운 막이 씌워진 배너는 밝기를 되살린다
        im = ImageEnhance.Brightness(im).enhance(bright)
    im.thumbnail((1280, 960), Image.LANCZOS)
    im.save(dest, "WEBP", quality=78, method=6)

def tiny_preview(path):
    im = Image.open(path).convert("RGB")
    im.thumbnail((24, 24), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=40, method=6)
    return base64.b64encode(buf.getvalue()).decode()

def main():
    sources = json.loads((ROOT / "scripts" / "photo_sources.json").read_text(encoding="utf-8"))
    intel = json.loads(INTEL.read_text(encoding="utf-8"))
    OUT.mkdir(exist_ok=True)
    failed, used = [], set()
    for name, s in sources.items():
        future = name.startswith("신설:")   # 신설·TO 카드의 조감도. hospital_intel.json 의 to_photos 에 넣는다
        if not future and name not in intel["hospitals"]:
            failed.append(f"{name}: 병원 이름 없음"); continue
        err = None
        for c in [s] + [{**s, **x} for x in s.get("alt", [])]:  # 첫 주소가 안 받아지면 alt 를 차례로
            key = c["src"] + (json.dumps(c["crop"]) if c.get("crop") else "") + (f"b{c['bright']}" if c.get("bright") else "") + "|1280"
            dest = OUT / (hashlib.sha1(key.encode()).hexdigest()[:12] + ".webp")
            try:
                if not dest.exists():
                    to_webp(download(c["src"], c["page"]), dest, c.get("crop"), c.get("bright"))
                    time.sleep(1)
                s, err = c, None
                break
            except Exception as e:
                err = e
        if err:
            failed.append(f"{name}: {err}"); continue
        used.add(dest.name)
        holder = intel.setdefault("to_photos", {}).setdefault(name[3:], {}) if future else intel["hospitals"][name].setdefault("photo", {})
        holder.clear()
        holder.update({"url": f"photos/{dest.name}", "page": s["page"],
                                             "credit": s["credit"], "license": s["license"],
                                             "thumb": tiny_preview(dest)})
        if s.get("pos"):
            holder["pos"] = s["pos"]
    INTEL.write_text(json.dumps(intel, ensure_ascii=False, indent=2), encoding="utf-8")
    photos = [h["photo"] for h in intel["hospitals"].values() if h.get("photo")] + list(intel.get("to_photos", {}).values())
    referenced = {p["url"].split("/")[-1] for p in photos}
    for f in OUT.glob("*.webp"):
        if f.name not in referenced:
            f.unlink()
    print(f"저장 {len(used)} / 실패 {len(failed)}")
    for f in failed:
        print("  -", f)

if __name__ == "__main__":
    main()
