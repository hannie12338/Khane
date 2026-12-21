"""Telegram Bot notifier for instant job alerts, failure alerts, recovery, and daily summaries."""
from __future__ import annotations

import html
import json
import os
import time
from typing import Any, Dict, List, Optional

from .classifier import days_left
from .http_client import fetch


class TelegramNotifier:
    def __init__(self, token: Optional[str] = None, chat_id: Optional[str] = None, dashboard_url: str = "") -> None:
        self.token = (token or os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
        self.chat_id = (chat_id or os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
        self.dashboard_url = (dashboard_url or os.environ.get("DASHBOARD_URL") or "").strip()

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def send_message(self, text: str, buttons: Optional[List[List[Dict[str, str]]]] = None) -> bool:
        if not self.enabled:
            print("[Telegram disabled - dry output]\n" + text + "\n---")
            return False

        payload: Dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if buttons:
            payload["reply_markup"] = {"inline_keyboard": buttons}

        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        resp = fetch(
            url,
            method="POST",
            json_bytes=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            timeout=12,
            retries=2,
        )
        data = json.loads(resp.text)
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data}")
        time.sleep(0.35)  # Respect Telegram rate limit comfortably
        return True

    def notify_new_job(self, job: Dict[str, Any]) -> bool:
        tier = job.get("tier", "")
        tier_badge = {
            "상급종합": "🔵 상급종합",
            "2차대학": "🟢 2차대학",
            "공공·의료원": "🟣 공공·의료원",
            "일반종합": "🟠 일반종합",
        }.get(tier, f"🏥 {tier}")
        org = html.escape(job["org"])
        field = html.escape(job["field"])
        dept = html.escape(job.get("dept", "기타"))
        emp = html.escape(job.get("type", ""))
        sub = html.escape(job.get("sub", ""))
        place = html.escape(job.get("place") or job.get("region") or "")
        deadline = job.get("deadline") or ""
        if deadline >= "2090-01-01":
            dl_display = "상시채용 (채용시 마감)"
        elif not deadline:
            dl_display = "공고 확인"
        else:
            left = days_left(deadline)
            if left is None:
                dday_str = ""
            elif left == 0:
                dday_str = " (오늘 마감!)"
            elif left > 0:
                dday_str = f" (D-{left})"
            else:
                dday_str = " (마감)"
            dl_display = f"{deadline}{dday_str}"

        tags = f"#{dept}"
        if emp:
            tags += f" #{emp}"
        if sub:
            tags += f" #{sub}"

        lines = [
            f"🚨 <b>[신규 방사선사 공고]</b> {tier_badge}",
            f"🏥 <b>{org}</b> ({place})",
            f"📌 {field}",
            f"🏷 {tags}",
            f"📅 마감: <b>{html.escape(dl_display)}</b>",
        ]
        if job.get("note"):
            lines.append(f"📝 {html.escape(job['note'])}")

        row = []
        if job.get("url"):
            row.append({"text": "📄 공고 바로가기", "url": job["url"]})
        if job.get("site") and job["site"] != job.get("url"):
            row.append({"text": "🌐 채용사이트", "url": job["site"]})
        buttons = [row] if row else None
        if self.dashboard_url:
            buttons = (buttons or []) + [[{"text": "📊 전체 현황판 보기", "url": self.dashboard_url}]]

        return self.send_message("\n".join(lines), buttons=buttons)

    def notify_first_run_summary(self, jobs: List[Dict[str, Any]], total_hospitals: int, ok_hospitals: int) -> bool:
        lines = [
            "🚀 <b>방사선사 채용 트래커가 시작되었습니다!</b>",
            f"• 모니터링 병원: <b>{ok_hospitals}/{total_hospitals}개</b> 정상 확인",
            f"• 현재 접수 중 공고: <b>{len(jobs)}건</b> (초기 기준선 저장 완료)",
            "",
            "앞으로 새로운 방사선사 공고가 등록되면 즉시 알림을 보내드립니다.",
        ]
        if jobs:
            lines.append("\n<b>[현재 접수 중 주요 공고]</b>")
            for j in jobs[:8]:
                raw_dl = j.get("deadline") or ""
                dl = "상시" if raw_dl >= "2090-01-01" else (raw_dl or "확인")
                lines.append(f"• {html.escape(j['org'])} — {html.escape(j['field'][:40])} (~{dl})")
            if len(jobs) > 8:
                lines.append(f"… 외 {len(jobs) - 8}건")
        buttons = [[{"text": "📊 전체 현황판 열기", "url": self.dashboard_url}]] if self.dashboard_url else None
        return self.send_message("\n".join(lines), buttons=buttons)

    def notify_failures(self, failed_portals: List[Dict[str, Any]]) -> bool:
        if not failed_portals:
            return False
        lines = [
            "⚠️ <b>[수집 실패 감지]</b>",
            "아래 병원 채용 페이지에서 연속 수집 오류가 발생했습니다. 사이트 개편 또는 일시 장애 여부를 확인해 주세요.",
            "",
        ]
        for p in failed_portals:
            hospitals_str = ", ".join(p["hospitals"][:3])
            if len(p["hospitals"]) > 3:
                hospitals_str += f" 외 {len(p['hospitals']) - 3}곳"
            err = html.escape(str(p.get("error", ""))[:120])
            lines.append(f"• <b>{html.escape(hospitals_str)}</b> (연속 {p['consecutive_failures']}회)\n  └ <code>{err}</code>")
        buttons = [[{"text": "📊 현황판에서 상태 확인", "url": self.dashboard_url}]] if self.dashboard_url else None
        return self.send_message("\n".join(lines), buttons=buttons)

    def notify_recoveries(self, recovered_portals: List[Dict[str, Any]]) -> bool:
        if not recovered_portals:
            return False
        names = [", ".join(p["hospitals"][:2]) for p in recovered_portals]
        text = "✅ <b>[수집 정상 복구]</b>\n• " + "\n• ".join(html.escape(n) for n in names)
        return self.send_message(text)

    def notify_daily_summary(
        self,
        open_jobs: List[Dict[str, Any]],
        total_hospitals: int,
        ok_hospitals: int,
        failed_hospitals: int,
    ) -> bool:
        soon = []
        for j in open_jobs:
            raw_dl = j.get("deadline") or ""
            if raw_dl >= "2090-01-01":
                continue
            lf = days_left(raw_dl)
            if lf is not None and 0 <= lf <= 3:
                soon.append((lf, j))
        soon.sort(key=lambda x: x[0])
        lines = [
            "☀️ <b>[일일 방사선사 채용 현황 요약]</b>",
            f"• 병원 모니터링: 정상 <b>{ok_hospitals}</b> / 오류 <b>{failed_hospitals}</b> (총 {total_hospitals}개)",
            f"• 현재 접수 중 공고: <b>{len(open_jobs)}건</b>",
            f"• 3일 이내 마감 임박: <b>{len(soon)}건</b>",
        ]
        if soon:
            lines.append("\n<b>[⏰ 마감 임박 공고]</b>")
            for left, j in soon[:8]:
                badge = "오늘 마감" if left == 0 else f"D-{left}"
                lines.append(f"• [{badge}] <b>{html.escape(j['org'])}</b> — {html.escape(j['field'][:38])}")
        buttons = [[{"text": "📊 전체 현황판 열기", "url": self.dashboard_url}]] if self.dashboard_url else None
        return self.send_message("\n".join(lines), buttons=buttons)
