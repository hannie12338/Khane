"""별표(관심·지원예정) 공고의 D-1 알림용 표식.

저장소가 공개라서 data/bookmarks.json 은 올리지 않는다. 대신 텔레그램 봇 토큰을 열쇠로
섞은 HMAC 값만 data/reminders.json 에 올린다. 토큰이 없으면 어떤 공고인지 알 수 없다.
"""
import base64
import hashlib
import hmac
import json
import re
import urllib.request
from typing import Any, Dict

STAGES = ("지원예정", "관심")
DONE_STAGES = ("지원완료", "서류합격", "면접", "불합격")


def reminder_key(job_id: str, stage: str, token: str) -> str:
    return hmac.new(token.encode(), f"{stage}:{job_id}".encode(), hashlib.sha256).hexdigest()


def build_reminders(bookmarks: Dict[str, Any], token: str) -> Dict[str, Any]:
    keys = []
    for job_id, bm in (bookmarks or {}).items():
        if not isinstance(bm, dict):
            continue
        stage = bm.get("stage") or ""
        if stage in DONE_STAGES or not (bm.get("starred") or stage in STAGES):
            continue
        keys.append(reminder_key(job_id, "지원예정" if stage == "지원예정" else "관심", token))
    return {"v": 1, "keys": sorted(keys)}


def remote_bookmark(job_id: str, keys: set, token: str):
    """올라온 표식에 이 공고가 있으면 bookmarks.json 과 같은 모양으로 돌려준다."""
    if token:
        for stage in STAGES:
            if reminder_key(job_id, stage, token) in keys:
                return {"starred": True, "stage": stage}
    return None


SYNC_FILE = "rad_tracker_sync.json"


def gist_bookmarks(sync_code: str) -> Dict[str, Any]:
    """폰에서 누른 별표. 앱의 'Mac ↔ 폰 동기화' 코드(RADSYNC1:…)로 비공개 Gist 를 읽는다.

    GitHub Actions 에 RAD_SYNC_CODE 비밀값이 있을 때만 쓴다. 맥이 꺼져 있어도 폰 별표의 D-1 알림이 가게 한다.
    """
    m = re.search(r"radsync1:([A-Za-z0-9+/=_-]+)", re.sub(r"\s+", "", sync_code or ""), re.I)
    if not m:
        return {}
    b64 = m.group(1).replace("-", "+").replace("_", "/")
    try:
        cfg = json.loads(base64.b64decode(b64 + "=" * (-len(b64) % 4)))
        token, gist_id = str(cfg["t"]).strip(), str(cfg["g"]).strip()
        req = urllib.request.Request(
            f"https://api.github.com/gists/{gist_id}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            files = json.load(resp).get("files") or {}
        data = json.loads((files.get(SYNC_FILE) or {}).get("content") or "{}")
    except Exception as e:  # 코드가 틀리거나 네트워크 문제여도 수집은 계속한다 (값은 출력하지 않음)
        print(f"[gist bookmarks] 읽기 실패: {type(e).__name__}")
        return {}
    out: Dict[str, Any] = {}
    for job_id, bm in (data.get("bookmarks") or {}).items():
        if isinstance(bm, dict) and (bm.get("starred") or bm.get("stage")):
            out[job_id] = {"starred": bool(bm.get("starred")), "stage": bm.get("stage") or "", "memo": bm.get("memo") or ""}
    return out
