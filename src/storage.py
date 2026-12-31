"""Shared atomic JSON storage helpers (used by config, tracker, bookmarks, history)."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent.parent
BOOKMARKS_PATH = ROOT / "data" / "bookmarks.json"
HISTORY_PATH = ROOT / "data" / "history.json"
INTEL_PATH = ROOT / "data" / "hospital_intel.json"
BEDS_PATH = ROOT / "data" / "hospital_beds.json"
_BEDS_INDEX: Optional[Dict[str, int]] = None


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data: Any, *, chmod_mode: Optional[int] = None) -> None:
    """Thread-safe atomic JSON write so concurrent HTTP requests never collide on a shared .tmp file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.{os.getpid()}.{threading.get_ident()}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        if chmod_mode is not None:
            try:
                os.chmod(tmp, chmod_mode)
            except OSError:
                pass
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def load_bookmarks() -> Dict[str, Dict[str, Any]]:
    """별표. 파일이 깨졌으면 원본을 옆에 남겨 두고 직전 저장본을 쓴다(빈 목록으로 덮어쓰지 않게)."""
    bak = BOOKMARKS_PATH.with_name(BOOKMARKS_PATH.name + ".bak")
    data = load_json(BOOKMARKS_PATH, None)
    if not isinstance(data, dict):
        if BOOKMARKS_PATH.exists():
            os.replace(BOOKMARKS_PATH, BOOKMARKS_PATH.with_name(BOOKMARKS_PATH.name + ".corrupt"))
        data = load_json(bak, {})
        if isinstance(data, dict) and data:
            save_json(BOOKMARKS_PATH, data)
    return data if isinstance(data, dict) else {}


def save_bookmarks(data: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    old = load_json(BOOKMARKS_PATH, None)
    if isinstance(old, dict) and old:
        save_json(BOOKMARKS_PATH.with_name(BOOKMARKS_PATH.name + ".bak"), old)
    save_json(BOOKMARKS_PATH, data)
    return data


def load_intel() -> Dict[str, Any]:
    data = load_json(INTEL_PATH, {"hospitals": {}, "general": [], "stats": {"hospitals": 0, "total_items": 0, "general_cards": 0}})
    return data if isinstance(data, dict) else {"hospitals": {}, "general": [], "stats": {}}


def _norm_bed_key(name: str) -> str:
    s = str(name or "").replace("（", "(").replace("）", ")")
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]|\s+|·|-", "", s)
    s = re.sub(
        r"^(?:의료법인|학교법인|사회복지법인|재단법인|사단법인|특수법인)+",
        "",
        s,
    )
    s = re.sub(
        r"^[가-힣]{1,8}(?:의료재단|유지재단|장학재단|사회복지재단|사회복지회|공익재단|재단|학원)",
        "",
        s,
    )
    s = re.sub(
        r"가톨릭대학교|가톨릭대|연세대학교|연세대|성균관대학교|인제대학교|인제대|한림대학교|한림대|"
        r"순천향대학교부속|순천향대학교|순천향대|가톨릭관동대학교|차의과학대학교부속|차의과학대학교|"
        r"서울특별시|부산광역시|대구광역시|인천광역시|강원특별자치도|경상북도",
        "",
        s,
    )
    s = s.replace("대학교부속", "대").replace("대학교병원", "대병원").replace("대학교의료원", "대병원").replace("대학의료원", "대병원")
    return s.lower()


def lookup_hospital_beds(org: str) -> int:
    """Return official licensed bed count for a hospital name, or 0 if unknown."""
    global _BEDS_INDEX
    if _BEDS_INDEX is None:
        raw = load_json(BEDS_PATH, {})
        idx: Dict[str, int] = {}
        if isinstance(raw, dict):
            for k, v in raw.items():
                try:
                    n = int(v)
                except Exception:
                    continue
                if n > 0:
                    idx[k.strip()] = n
                    nk = _norm_bed_key(k)
                    if nk:
                        idx[nk] = n
        _BEDS_INDEX = idx
    raw_name = str(org or "").strip()
    if not raw_name:
        return 0
    if raw_name in _BEDS_INDEX:
        return _BEDS_INDEX[raw_name]
    nk = _norm_bed_key(raw_name)
    return _BEDS_INDEX.get(nk, 0)
