"""Shared atomic JSON storage helpers (used by config, tracker, bookmarks, history)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent.parent
BOOKMARKS_PATH = ROOT / "data" / "bookmarks.json"
HISTORY_PATH = ROOT / "data" / "history.json"
INTEL_PATH = ROOT / "data" / "hospital_intel.json"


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
    data = load_json(BOOKMARKS_PATH, {})
    return data if isinstance(data, dict) else {}


def save_bookmarks(data: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    save_json(BOOKMARKS_PATH, data)
    return data


def load_intel() -> Dict[str, Any]:
    data = load_json(INTEL_PATH, {"hospitals": {}, "general": [], "stats": {"hospitals": 0, "total_items": 0, "general_cards": 0}})
    return data if isinstance(data, dict) else {"hospitals": {}, "general": [], "stats": {}}
