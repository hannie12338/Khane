"""별표(관심·지원예정) 공고의 D-1 알림용 표식.

저장소가 공개라서 data/bookmarks.json 은 올리지 않는다. 대신 텔레그램 봇 토큰을 열쇠로
섞은 HMAC 값만 data/reminders.json 에 올린다. 토큰이 없으면 어떤 공고인지 알 수 없다.
"""
import hashlib
import hmac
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
