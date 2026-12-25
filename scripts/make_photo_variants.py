#!/usr/bin/env python3
"""docs/photos/*.webp 마다 휴대폰용 가벼운 사진(docs/photos/m/*.avif, 가로 960 이하)을 만든다.

사이트는 AVIF를 읽는 브라우저에서 이 파일을 쓰고, 고해상도 큰 화면(맥 등)이나 AVIF를 못 읽는
브라우저에서는 원본 webp를 그대로 쓴다. 원본은 지우지 않는다. 원본이 없어진 변환본은 지운다.
"""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "photos"
OUT = SRC / "m"
MAX_W = 960
QUALITY = 55   # 원본 webp(q78)와 화면에서 차이가 안 보이는 선. 크기는 원본의 절반 안팎


def main() -> None:
    OUT.mkdir(exist_ok=True)
    made, names = 0, set()
    for f in sorted(SRC.glob("*.webp")):
        names.add(f.stem)
        dest = OUT / (f.stem + ".avif")
        if dest.exists():  # 원본 이름이 원본 주소의 해시라, 사진이 바뀌면 이름도 바뀐다
            continue
        im = Image.open(f).convert("RGB")
        im.thumbnail((MAX_W, MAX_W * 3 // 4), Image.LANCZOS)
        im.save(dest, "AVIF", quality=QUALITY, speed=6)
        made += 1
    removed = 0
    for g in OUT.glob("*.avif"):
        if g.stem not in names:
            g.unlink()
            removed += 1
    print(f"휴대폰용 사진 새로 만듦 {made} / 지움 {removed} / 전체 {len(names)}")


if __name__ == "__main__":
    main()
