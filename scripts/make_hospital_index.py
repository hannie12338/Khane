"""docs/hospital_intel.json(약 1MB)에서 공고 목록에 필요한 것만 뽑아 docs/hospital_index.json(수십 KB)을 만든다.
사이트는 처음에 이 작은 파일만 받고, 병원 상세·병원정보 탭을 열 때 전체 파일을 받는다."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "hospital_intel.json"
DST = ROOT / "docs" / "hospital_index.json"


def main():
    intel = json.loads(SRC.read_text(encoding="utf-8"))
    out = {}
    MOD_KEYS = ("MRI", "CT", "Angio", "RT", "NM", "US", "Mammo")
    for name, h in (intel.get("hospitals") or {}).items():
        row = {k: h[k] for k in ("tier", "region") if h.get(k)}
        b = h.get("blind")
        if isinstance(b, dict) and b.get("type"):
            row["blind"] = {"type": b["type"]}
        if h.get("blind_type"):
            row["blind_type"] = h["blind_type"]
        ec = h.get("equipment_counts") or {}
        mods = [k for k in MOD_KEYS if (ec.get(k) or 0) > 0]
        if mods:
            row["mods"] = mods
        url = (h.get("photo") or {}).get("url") or ""
        if url.startswith("photos/"):
            row["photo"] = {"url": url}
        out[name] = row
    data = {"updated": intel.get("updated"), "partial": True, "hospitals": out}
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if not DST.exists() or DST.read_text(encoding="utf-8") != text:
        DST.write_text(text, encoding="utf-8")
        print(f"hospital_index.json {len(out)}곳 {len(text.encode()) // 1024}KB")


if __name__ == "__main__":
    main()
