"""별표(관심·지원예정) 공고의 D-1 알림용 표식.

저장소가 공개라서 data/bookmarks.json 은 올리지 않는다. 대신 텔레그램 봇 토큰을 열쇠로
섞은 HMAC 값만 data/reminders.json 에 올린다. 토큰이 없으면 어떤 공고인지 알 수 없다.
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Tuple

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


def gist_sync_payload(sync_code: str) -> Tuple[Dict[str, Any], str]:
    """비공개 Gist 에서 rad_tracker_sync.json 전체를 읽고 상태('ok'|'fallback'|'error'|'unconfigured')를 반환한다."""
    if not (sync_code or "").strip():
        return {}, "unconfigured"
    m = re.search(r"radsync1:([A-Za-z0-9+/=_-]+)", re.sub(r"\s+", "", sync_code or ""), re.I)
    if not m:
        return {}, "error"
    b64 = m.group(1).replace("-", "+").replace("_", "/")
    status = "ok"
    try:
        cfg = json.loads(base64.b64decode(b64 + "=" * (-len(b64) % 4)))
        token, gist_id = str(cfg["t"]).strip(), str(cfg["g"]).strip()
        url = f"https://api.github.com/gists/{gist_id}"

        def get(headers: Dict[str, str]) -> Dict[str, Any]:
            req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", **headers})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.load(resp)

        try:
            gist = get({"Authorization": f"Bearer {token}"})
        except urllib.error.HTTPError as e:
            # 앱에서 토큰을 바꾸면 여기 넣어 둔 옛 토큰은 거절된다. 비밀 Gist 는 주소만 알면 읽히니 토큰 없이 다시 읽는다
            if e.code not in (401, 403):
                raise
            print("[gist bookmarks] 토큰이 거절돼 토큰 없이 읽음 (앱에서 토큰을 바꿨다면 Actions 의 RAD_SYNC_CODE 도 새 코드로 바꾸면 좋아요)")
            status = "fallback"
            gist = get({})
        f = (gist.get("files") or {}).get(SYNC_FILE) or {}
        content = f.get("content") or ""
        if f.get("truncated") and f.get("raw_url"):
            with urllib.request.urlopen(urllib.request.Request(f["raw_url"]), timeout=15) as resp:
                content = resp.read().decode("utf-8", "replace")
        data = json.loads(content or "{}")
        return (data if isinstance(data, dict) else {}), status
    except Exception as e:  # 코드가 틀리거나 네트워크 문제여도 수집은 계속한다 (값은 출력하지 않음)
        print(f"[gist bookmarks] 읽기 실패: {type(e).__name__}")
        return {}, "error"


def bookmarks_from_sync(data: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for job_id, bm in (data.get("bookmarks") or {}).items():
        if isinstance(bm, dict) and (bm.get("starred") or bm.get("stage")):
            out[job_id] = {"starred": bool(bm.get("starred")), "stage": bm.get("stage") or "", "memo": bm.get("memo") or ""}
    return out


def gist_bookmarks(sync_code: str) -> Dict[str, Any]:
    """폰에서 누른 별표. 앱의 'Mac ↔ 폰 동기화' 코드(RADSYNC1:…)로 비공개 Gist 를 읽는다."""
    data, _ = gist_sync_payload(sync_code)
    return bookmarks_from_sync(data)


EARLY_CLOSE_HM = "11:00"  # 이 시각 이하 마감은 전날 저녁 조기마감 알림 + 당일 06시부터 알림


def extract_closing_time(job: Dict[str, Any], elig_map: Dict[str, Any] = None) -> str:
    """공고의 마감 시각(HH:MM)을 note 또는 eligibility.json 에서 뽑는다."""
    note = str(job.get("note") or "")
    m = re.search(r"(\d{1,2}):(\d{2})\s*마감", note)
    raw = f"{m.group(1)}:{m.group(2)}" if m else ""
    if not raw and isinstance(elig_map, dict):
        el = elig_map.get(job.get("id") or "")
        if isinstance(el, dict) and el.get("time"):
            raw = str(el.get("time") or "").strip()
    m2 = re.match(r"^(\d{1,2}):(\d{2})$", raw)
    if not m2:
        return ""
    hh, mm = int(m2.group(1)), int(m2.group(2))
    if hh == 24 and mm == 0:
        return "23:59"
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return f"{hh:02d}:{mm:02d}"
    return ""


def format_deadline_short_with_time(deadline: str, close_time: str = "") -> str:
    """'2027-01-08', '08:00' -> '1/8 08:00' (시각이 없으면 '1/8')."""
    d_str = str(deadline or "")[:10]
    try:
        d = dt.date.fromisoformat(d_str)
        base = f"{d.month}/{d.day}"
    except ValueError:
        base = d_str
    return f"{base} {close_time}".strip() if close_time else base


def collect_due_bookmark_reminders(
    jobs: List[Dict[str, Any]],
    bookmarks: Dict[str, Any],
    phone_bms: Dict[str, Any],
    remote_keys: set,
    token: str,
    elig_map: Dict[str, Any],
    reminded_map: Dict[str, str],
    now_kst: dt.datetime,
    daily_summary: bool = False,
) -> List[Dict[str, Any]]:
    """관심·지원예정 공고의 마감 리마인드 대상을 시각까지 고려해 추린다.

    - 오전 조기 마감(<=11:00): 전날 17시+ 조기마감 저녁 알림(:eve) 추가, 당일은 06시부터 발송.
    - 당일 마감 시각이 이미 지났으면(hm <= now_hm) 늦은 알림을 보내지 않는다.
    - 일반 마감(>11:00 또는 시각 미기재): 전날·당일 08시+ 발송(또는 daily_summary).
    """
    today = now_kst.date()
    today_iso = today.isoformat()
    kst_hour = now_kst.hour
    now_hm = now_kst.strftime("%H:%M")
    due: List[Dict[str, Any]] = []

    for j in jobs:
        jid = j.get("id") or ""
        bm = (bookmarks or {}).get(jid) or (phone_bms or {}).get(jid) or remote_bookmark(jid, remote_keys, token)
        if not isinstance(bm, dict):
            continue
        stage = bm.get("stage") or ""
        if not bm.get("starred") and stage not in STAGES:
            continue
        if stage in DONE_STAGES:
            continue
        dl = str(j.get("deadline") or "")[:10]
        if not dl or dl >= "2090-01-01":
            continue
        try:
            dl_date = dt.date.fromisoformat(dl)
        except ValueError:
            continue
        lf = (dl_date - today).days
        if lf not in (0, 1):
            continue

        hm = extract_closing_time(j, elig_map)
        early = bool(hm and hm <= EARLY_CLOSE_HM)
        mark = reminder_key(jid, "sent", token) if token else jid

        if lf == 0:
            if hm and hm <= now_hm:
                continue  # 이미 마감 시각이 지남
            if not (daily_summary or kst_hour >= 8 or (early and kst_hour >= 6)):
                continue
            rkey = f"{mark}:{today_iso}"
            if rkey in reminded_map:
                continue
            due.append({
                "job": j,
                "rkey": rkey,
                "days_left": 0,
                "deadline": dl,
                "close_time": hm,
                "kind": "today",
                "stage": stage or "관심",
                "memo": bm.get("memo") or "",
            })
        else:  # lf == 1 (전날)
            if early and kst_hour >= 17:
                rkey_eve = f"{mark}:{today_iso}:eve"
                if rkey_eve not in reminded_map:
                    due.append({
                        "job": j,
                        "rkey": rkey_eve,
                        "days_left": 1,
                        "deadline": dl,
                        "close_time": hm,
                        "kind": "early_eve",
                        "stage": stage or "관심",
                        "memo": bm.get("memo") or "",
                    })
                continue
            if not (daily_summary or kst_hour >= 8):
                continue
            rkey = f"{mark}:{today_iso}"
            if rkey in reminded_map:
                continue
            due.append({
                "job": j,
                "rkey": rkey,
                "days_left": 1,
                "deadline": dl,
                "close_time": hm,
                "kind": "d1",
                "stage": stage or "관심",
                "memo": bm.get("memo") or "",
            })

    due.sort(key=lambda r: (r["days_left"], r["close_time"] or "99:99", str(r["job"].get("org") or "")))
    return due


def extract_app_events(apps: Dict[str, Any], now_kst: dt.datetime) -> List[Dict[str, Any]]:
    """지원 기록의 events[](및 구 next/nextWhat)에서 전날 저녁(D-1, 17시+)·당일 아침(D-0, 7~11시) 알림 대상을 뽑는다."""
    today = now_kst.date()
    hour = now_kst.hour
    out: List[Dict[str, Any]] = []
    for app_id, rec in (apps or {}).items():
        if not isinstance(rec, dict) or rec.get("del"):
            continue
        org = str(rec.get("org") or "").strip()
        if not org:
            continue
        evs: List[Dict[str, Any]] = []
        if isinstance(rec.get("events"), list) and rec["events"]:
            evs = [e for e in rec["events"] if isinstance(e, dict) and e.get("date") and e.get("kind")]
        elif rec.get("next") and rec.get("nextWhat"):
            evs = [{"kind": rec["nextWhat"], "date": rec["next"], "time": "", "place": ""}]
        for ev in evs:
            d_str = str(ev.get("date") or "")[:10]
            try:
                ev_date = dt.date.fromisoformat(d_str)
            except ValueError:
                continue
            diff = (ev_date - today).days
            slot = ""
            if diff == 1 and hour >= 17:
                slot = "d1"
            elif diff == 0 and 7 <= hour <= 11:
                slot = "d0"
            if not slot:
                continue
            kind = str(ev.get("kind") or "일정").strip()
            out.append({
                "key": f"{app_id}:{kind}:{d_str}:{slot}",
                "org": org,
                "role": str(rec.get("role") or "").strip(),
                "kind": kind,
                "date": d_str,
                "time": str(ev.get("time") or "").strip(),
                "place": str(ev.get("place") or "").strip(),
                "days_left": diff,
            })
    out.sort(key=lambda x: (x["date"], x["time"], x["org"]))
    return out
