"""서버(GitHub Actions) 수집이 실패했을 때 텔레그램으로 알린다.

수집 코드가 깨져서 실패했을 수 있으므로 src 를 불러오지 않고 표준 라이브러리만 쓴다.
15분마다 같은 알림이 쌓이지 않게 연속 실패의 1번째, 4번째, 그 뒤로는 24번째마다만 보낸다.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

KST = dt.timezone(dt.timedelta(hours=9))
SECRET_ENV = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "RAD_SYNC_CODE", "SARAMIN_ACCESS_KEY", "GITHUB_TOKEN")


def should_alert(streak: int) -> bool:
    return streak in (1, 4) or streak % 24 == 0


def count_streak(runs, run_id: str) -> int:
    """이번 실행을 포함한 연속 실패 횟수. 취소된 실행은 성공도 실패도 아니라 건너뛴다."""
    n = 1
    for r in sorted(runs, key=lambda x: str(x.get("created_at") or ""), reverse=True):
        if str(r.get("id")) == str(run_id) or r.get("status") != "completed" or r.get("conclusion") in ("cancelled", "skipped"):
            continue
        if r.get("conclusion") == "success":
            break
        n += 1
    return n


def last_error(log: str, secrets=()) -> str:
    """로그의 마지막 오류 한 줄. 토큰 같은 비밀값은 가린다."""
    hits = re.findall(r"^[\w.]*(?:Error|Exception|Interrupt|Exit|Expired)\b.*$", log, re.M)
    line = hits[-1].strip() if hits else ""
    for s in secrets:
        if s:
            line = line.replace(s, "***")
    return re.sub(r"bot\d+:[\w-]+", "bot***", line)[:200]


def build_message(outcome: str, error: str, streak: int, now: dt.datetime) -> str:
    if outcome == "success":
        what = "수집은 됐는데 결과를 저장(업로드)하지 못했어요."
    elif outcome == "failure":
        what = "공고 수집이 중간에 멈췄어요."
    elif outcome == "cancelled":
        what = "공고 수집이 취소되거나 시간이 초과됐어요."
    else:
        what = "수집을 시작하기 전 준비 단계에서 실패했어요."
    lines = [f"<b>[서버 수집 실패] {now:%m/%d %H:%M}</b>", what]
    if streak > 1:
        lines.append(f"연속 {streak}번째 실패예요. 그동안 새 공고 알림이 늦거나 안 올 수 있어요.")
    if error:
        lines.append(f"<code>{html.escape(error)}</code>")
    elif outcome == "failure":
        lines.append("오류 글이 없어요. 15분 제한에 걸렸을 수 있어요.")
    if streak == 1:
        lines.append("다음 실행에서 저절로 풀릴 수 있어요. 4번 연속 실패하면 다시 알려 드려요.")
    return "\n".join(lines)


def recent_runs(repo: str, token: str):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/track.yml/runs?branch=main&per_page=100",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "rad-tracker", **({"Authorization": f"Bearer {token}"} if token else {})},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r).get("workflow_runs") or []


def main() -> int:
    env = os.environ.get
    token, chat = env("TELEGRAM_BOT_TOKEN", ""), env("TELEGRAM_CHAT_ID", "")
    run_id, repo = env("GITHUB_RUN_ID", ""), env("GITHUB_REPOSITORY", "")
    if not token or not chat:
        print("텔레그램 설정이 없어 보내지 않음")
        return 0
    try:
        streak = count_streak(recent_runs(repo, env("GITHUB_TOKEN", "")), run_id)
    except Exception as e:  # 횟수를 모르면 놓치는 것보다 알리는 편이 낫다
        print(f"지난 실행을 확인하지 못함: {type(e).__name__}")
        streak = 1
    if not should_alert(streak):
        print(f"연속 {streak}번째 실패: 이번에는 보내지 않음")
        return 0
    try:
        log = Path(env("TRACKER_LOG", "")).read_text(encoding="utf-8", errors="replace")
    except OSError:
        log = ""
    now = dt.datetime.now(KST)
    text = build_message(env("TRACKER_OUTCOME", ""), last_error(log, [env(k, "") for k in SECRET_ENV]), streak, now)
    body = {
        "chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True,
        "disable_notification": now.hour >= 22 or now.hour < 7,  # 밤에는 무음
        "reply_markup": {"inline_keyboard": [[{"text": "실행 기록 보기 ↗", "url": f"https://github.com/{repo}/actions/runs/{run_id}"}]]},
    }
    for attempt in range(3):
        try:
            req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                         data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=15):
                print(f"실패 알림 보냄 (연속 {streak}번째)")
                return 0
        except Exception as e:  # 오류 글에 토큰이 든 주소가 섞일 수 있어 종류만 남긴다
            print(f"알림 보내기 실패 {attempt + 1}/3: {type(e).__name__}")
            time.sleep(3 * (attempt + 1))
    return 1


if __name__ == "__main__":
    sys.exit(main())
