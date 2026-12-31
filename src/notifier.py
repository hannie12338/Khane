"""Telegram Bot notifier for clean editorial job alerts, grouped digests, failure alerts, and daily summaries."""
from __future__ import annotations

import datetime as dt
import html
import json
import urllib.error
import os
import time
from typing import Any, Dict, List, Optional

from .classifier import KST, days_left
from .http_client import fetch


def is_quiet_hours(now_kst: Optional[dt.datetime] = None) -> bool:
    """밤 조용한 시간(22:00~06:59 KST)에는 텔레그램 알림을 무음으로 보낸다."""
    h = (now_kst or dt.datetime.now(KST)).hour
    return h >= 22 or h < 7


def _format_deadline_short(deadline: str) -> str:
    if not deadline:
        return "공고 확인"
    if deadline >= "2090-01-01":
        return "상시채용"
    md = deadline[5:].replace("-", "/") if len(deadline) >= 10 else deadline
    left = days_left(deadline)
    if left is None:
        return md
    if left == 0:
        return f"오늘 마감 ({md})"
    if left > 0:
        return f"D-{left} ({md})"
    return f"마감 ({md})"


def _format_meta_pills(job: Dict[str, Any]) -> str:
    parts: List[str] = []
    dept = (job.get("dept") or "").strip()
    emp = (job.get("type") or "").strip()
    sub = (job.get("sub") or "").strip()
    if dept and dept != "기타":
        parts.append(dept)
    if emp and emp != "채용공고":
        parts.append(emp)
    if sub and sub not in parts:
        parts.append(sub)
    return " · ".join(parts)


def _clean_note(note: str, deadline: str) -> str:
    if not note:
        return ""
    tokens = [t.strip() for t in note.split("·") if t.strip()]
    out: List[str] = []
    for t in tokens:
        if deadline >= "2090-01-01" and "채용시" in t:
            continue
        if t in ("잡코리아 수집", "인크루트 수집"):
            continue
        out.append(t)
    return " · ".join(out)


class TelegramNotifier:
    def __init__(self, token: Optional[str] = None, chat_id: Optional[str] = None, dashboard_url: str = "") -> None:
        self.token = (token or os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
        self.chat_id = (chat_id or os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
        self.dashboard_url = (dashboard_url or os.environ.get("DASHBOARD_URL") or "").strip()

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def send_message(
        self,
        text: str,
        buttons: Optional[List[List[Dict[str, str]]]] = None,
        silent: bool = False,
    ) -> bool:
        eff_silent = bool(silent) or is_quiet_hours()
        if not self.enabled:
            mode = "silent" if eff_silent else "sound"
            print(f"[Telegram disabled - dry output ({mode})]\n" + text + "\n---")
            return False

        payload: Dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "disable_notification": eff_silent,
        }
        if buttons:
            payload["reply_markup"] = {"inline_keyboard": buttons}

        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            resp = fetch(url, method="POST", json_bytes=body, timeout=12, retries=2)
        except urllib.error.HTTPError as e:
            # 429(너무 자주 보냄)는 텔레그램이 알려 준 시간만큼 기다렸다가 한 번 더 보낸다
            if e.code != 429:
                raise
            try:
                wait = int(json.loads(e.read().decode("utf-8", "replace")).get("parameters", {}).get("retry_after", 5))
            except Exception:
                wait = 5
            time.sleep(min(max(wait, 1), 30))
            resp = fetch(url, method="POST", json_bytes=body, timeout=12, retries=1)
        data = json.loads(resp.text)
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data}")
        time.sleep(0.35)  # Respect Telegram rate limit comfortably
        return True

    def notify_new_job(self, job: Dict[str, Any], silent: bool = False) -> bool:
        """Ultra-slim editorial card for 1~3 immediate job alerts."""
        tier = html.escape(job.get("tier") or "")
        org = html.escape(job["org"])
        place = html.escape(job.get("place") or job.get("region") or "")
        field = html.escape(job["field"])
        dl_raw = job.get("deadline") or ""
        dl_text = html.escape(_format_deadline_short(dl_raw))
        meta = html.escape(_format_meta_pills(job))
        note = html.escape(_clean_note(job.get("note") or "", dl_raw))

        header = f"<b>[{tier}] {org}</b>" + (f" · {place}" if place else "")
        detail_parts: List[str] = []
        if meta:
            detail_parts.append(f"<code>{meta}</code>")
        detail_parts.append(f"마감 <b>{dl_text}</b>")
        if job.get("grad_ok"):
            detail_parts.append("<b>졸예 가능</b>")

        lines = [
            header,
            field,
            "",
            "  |  ".join(detail_parts),
        ]
        if note:
            lines.append(f"<i>{note}</i>")

        target_url = job.get("url") or job.get("site") or ""
        buttons = [[{"text": "공고 바로가기 ↗", "url": target_url}]] if target_url.startswith(("http://", "https://")) else None
        return self.send_message("\n".join(lines), buttons=buttons, silent=silent)

    def notify_new_jobs_digest(
        self,
        jobs: List[Dict[str, Any]],
        silent: bool = False,
        heading: Optional[str] = None,
    ) -> bool:
        """Grouped 1-message briefing when multiple jobs arrive together (prevents alert flooding)."""
        if not jobs:
            return False

        tier_order = ["상급종합", "2차대학", "공공·의료원", "일반종합"]
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for j in jobs:
            grouped.setdefault(j.get("tier") or "기타", []).append(j)

        title = heading or f"신규 방사선사 공고 {len(jobs)}건"
        lines = [f"<b>{html.escape(title)}</b>"]
        shown = 0
        max_items = 20

        ordered_tiers = [t for t in tier_order if t in grouped] + [t for t in grouped if t not in tier_order]
        for tier in ordered_tiers:
            tjobs = grouped[tier]
            if shown >= max_items:
                break
            lines.append("")
            lines.append(f"<b>▸ {html.escape(tier)} ({len(tjobs)})</b>")
            for j in tjobs:
                if shown >= max_items:
                    break
                org = html.escape(j["org"])
                fld = html.escape(j["field"][:44] + ("…" if len(j["field"]) > 44 else ""))
                url = j.get("url") or j.get("site") or ""
                dl = html.escape(_format_deadline_short(j.get("deadline") or ""))
                meta = html.escape(_format_meta_pills(j))
                if url:
                    item_head = f"• <a href=\"{html.escape(url, quote=True)}\"><b>{org}</b> — {fld}</a>"
                else:
                    item_head = f"• <b>{org}</b> — {fld}"
                sub_line = f"  {meta} · {dl}" if meta else f"  {dl}"
                if j.get("grad_ok"):
                    sub_line += " · <b>졸예 가능</b>"
                lines.append(item_head)
                lines.append(sub_line)
                shown += 1

        if len(jobs) > shown:
            lines.append(f"\n… 외 {len(jobs) - shown}건 (앱/현황판에서 전체 확인)")

        buttons = [[{"text": "전체 현황판 열기 ↗", "url": self.dashboard_url}]] if self.dashboard_url.startswith(("http://", "https://")) else None
        return self.send_message("\n".join(lines), buttons=buttons, silent=silent)

    def notify_first_run_summary(self, jobs: List[Dict[str, Any]], total_hospitals: int, ok_hospitals: int) -> bool:
        lines = [
            "<b>방사선사 채용 트래커 시작</b>",
            f"모니터링 병원 <b>{ok_hospitals}/{total_hospitals}개</b> 정상 · 접수 중 <b>{len(jobs)}건</b> (기준선 저장 완료)",
            "앞으로 새로운 방사선사 공고가 올라오면 즉시 알려드립니다.",
        ]
        if jobs:
            lines.append("")
            lines.append("<b>현재 접수 중 주요 공고</b>")
            for j in jobs[:8]:
                dl = html.escape(_format_deadline_short(j.get("deadline") or ""))
                org = html.escape(j["org"])
                fld = html.escape(j["field"][:38])
                url = j.get("url") or j.get("site") or ""
                if url:
                    lines.append(f"• <a href=\"{html.escape(url, quote=True)}\"><b>{org}</b> — {fld}</a> · {dl}")
                else:
                    lines.append(f"• <b>{org}</b> — {fld} · {dl}")
            if len(jobs) > 8:
                lines.append(f"… 외 {len(jobs) - 8}건")
        buttons = [[{"text": "전체 현황판 열기 ↗", "url": self.dashboard_url}]] if self.dashboard_url.startswith(("http://", "https://")) else None
        return self.send_message("\n".join(lines), buttons=buttons)

    def notify_failures(self, failed_portals: List[Dict[str, Any]]) -> bool:
        if not failed_portals:
            return False
        lines = [
            "<b>[수집 오류 감지]</b>",
            "아래 병원 채용 페이지에서 연속 수집 오류가 발생했습니다.",
            "",
        ]
        for p in failed_portals:
            hospitals_str = ", ".join(p["hospitals"][:3])
            if len(p["hospitals"]) > 3:
                hospitals_str += f" 외 {len(p['hospitals']) - 3}곳"
            err = html.escape(str(p.get("error", ""))[:120])
            lines.append(f"• <b>{html.escape(hospitals_str)}</b> (연속 {p['consecutive_failures']}회)\n  <code>{err}</code>")
        buttons = [[{"text": "현황판에서 확인 ↗", "url": self.dashboard_url}]] if self.dashboard_url else None
        return self.send_message("\n".join(lines), buttons=buttons, silent=True)

    def notify_stale(self, hospitals: List[Dict[str, Any]]) -> bool:
        if not hospitals:
            return False
        lines = ["<b>[3일 넘게 수집 실패]</b>", "아래 병원은 새 공고를 확인하지 못하고 있습니다. 채용 페이지를 직접 확인해 주세요.", ""]
        for h in hospitals[:15]:
            lines.append(f"• <b>{html.escape(h['name'])}</b> — 마지막 성공 {h['last_ok']}")
        if len(hospitals) > 15:
            lines.append(f"… 외 {len(hospitals) - 15}곳")
        return self.send_message("\n".join(lines), silent=True)

    def notify_recoveries(self, recovered_portals: List[Dict[str, Any]]) -> bool:
        if not recovered_portals:
            return False
        names = [", ".join(p["hospitals"][:2]) for p in recovered_portals]
        text = "<b>[수집 정상 복구]</b>\n• " + "\n• ".join(html.escape(n) for n in names)
        return self.send_message(text, silent=True)

    def notify_alt_jobs(self, alt_jobs: List[Dict[str, Any]]) -> bool:
        """Send digest Telegram notification for newly discovered public/alt-career postings."""
        if not alt_jobs:
            return False
        lines = [f"<b>[공공·타직종 주요 공채] 신규 {len(alt_jobs)}건</b>", ""]
        for j in alt_jobs[:10]:
            org = html.escape(str(j.get("org") or ""))
            title = html.escape(str(j.get("title") or j.get("field") or "")[:60])
            cat = html.escape(str(j.get("category") or "공공·타직종"))
            dl = str(j.get("deadline") or "")
            dl_txt = "상시" if dl >= "2090-01-01" else (dl[5:].replace("-", ".") if len(dl) >= 10 else "공고 확인")
            url = str(j.get("url") or "")
            link = f'<a href="{html.escape(url, quote=True)}">{org} — {title}</a>' if url.startswith(("http://", "https://")) else f"<b>{org}</b> — {title}"
            lines.append(f"• {link}\n  {cat} · 마감 {dl_txt}")
        if len(alt_jobs) > 10:
            lines.append(f"\n… 외 {len(alt_jobs) - 10}건")
        buttons = [[{"text": "타직종 공고 보기 ↗", "url": self.dashboard_url}]] if self.dashboard_url else None
        return self.send_message("\n".join(lines), buttons=buttons, silent=False)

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
            "<b>일일 방사선사 채용 브리핑</b>",
            f"병원 <b>{ok_hospitals}/{total_hospitals}</b> 정상" + (f" (오류 {failed_hospitals})" if failed_hospitals else ""),
            f"접수 중 <b>{len(open_jobs)}건</b> · 3일 내 마감 <b>{len(soon)}건</b>",
        ]
        if soon:
            lines.append("")
            lines.append("<b>마감 임박 (3일 이내)</b>")
            for left, j in soon[:8]:
                badge = "오늘 마감" if left == 0 else f"D-{left}"
                org = html.escape(j["org"])
                fld = html.escape(j["field"][:36])
                url = j.get("url") or j.get("site") or ""
                if url:
                    lines.append(f"• <b>[{badge}]</b> <a href=\"{html.escape(url, quote=True)}\">{org} — {fld}</a>")
                else:
                    lines.append(f"• <b>[{badge}]</b> {org} — {fld}")
        buttons = [[{"text": "전체 현황판 열기 ↗", "url": self.dashboard_url}]] if self.dashboard_url.startswith(("http://", "https://")) else None
        return self.send_message("\n".join(lines), buttons=buttons)

    def notify_deadline_changes(self, changes: List[Dict[str, Any]]) -> bool:
        """Notify when an existing job's deadline is extended, shortened, or closed early."""
        if not changes:
            return False
        lines = [f"<b>[마감일 변경 감지] {len(changes)}건</b>", ""]
        for c in changes[:10]:
            j = c["job"]
            kind = html.escape(c["kind"])
            org = html.escape(j["org"])
            fld = html.escape(j["field"][:40])
            old_dl = html.escape(c.get("old_deadline") or "-")
            new_dl = html.escape(c.get("new_deadline") or "조기마감")
            url = j.get("url") or j.get("site") or ""
            link = f'<a href="{html.escape(url, quote=True)}"><b>{org}</b> — {fld}</a>' if url else f"<b>{org}</b> — {fld}"
            lines.append(f"• <code>{kind}</code> {link}\n  {old_dl} → <b>{new_dl}</b>")
        if len(changes) > 10:
            lines.append(f"외 {len(changes) - 10}건은 현황판에서 볼 수 있어요.")
        return self.send_message("\n".join(lines), silent=False)

    def notify_bookmark_reminders(self, reminders: List[Dict[str, Any]]) -> bool:
        """D-1 / D-0 / early-closing evening reminder for user-starred or planned-application jobs."""
        if not reminders:
            return False
        from src.reminders import format_deadline_short_with_time

        lines = [f"<b>[관심 공고 마감 리마인드] {len(reminders)}건</b>", ""]
        for r in reminders[:10]:
            j = r["job"]
            left = r["days_left"]
            dl = r.get("deadline") or j.get("deadline") or ""
            hm = r.get("close_time") or ""
            dt_str = format_deadline_short_with_time(dl, hm)
            if r.get("kind") == "early_eve":
                badge = f"내일 조기마감 · {dt_str}" if dt_str else "내일 조기마감"
            elif left == 0:
                badge = f"오늘 마감 · {dt_str}" if dt_str else "오늘 마감"
            else:
                badge = f"D-{left} · {dt_str}" if dt_str else f"D-{left}"
            org = html.escape(j["org"])
            fld = html.escape(j["field"][:42])
            stage = html.escape(r.get("stage") or "관심")
            memo = html.escape((r.get("memo") or "").strip()[:50])
            url = j.get("url") or j.get("site") or ""
            link = f'<a href="{html.escape(url, quote=True)}"><b>{org}</b> — {fld}</a>' if url else f"<b>{org}</b> — {fld}"
            sub = f"  <code>{stage}</code>" + (f" · {memo}" if memo else "")
            lines.append(f"• <b>[{html.escape(badge)}]</b> {link}\n{sub}")
        return self.send_message("\n".join(lines), silent=False)

    def notify_app_events(self, events: List[Dict[str, Any]]) -> bool:
        """전형 일정(면접·필기·발표 등) D-1 저녁 / 당일 아침 텔레그램 리마인드."""
        if not events:
            return False
        lines = [f"<b>[전형 일정 리마인드] {len(events)}건</b>", ""]
        for ev in events[:10]:
            badge = "오늘" if ev.get("days_left") == 0 else "내일 (D-1)"
            org = html.escape(str(ev.get("org") or ""))
            kind = html.escape(str(ev.get("kind") or "일정"))
            tm = html.escape(str(ev.get("time") or ""))
            pl = html.escape(str(ev.get("place") or ""))
            extra = " · ".join(x for x in (tm, pl) if x)
            lines.append(f"• <b>[{badge}] {org}</b> — {kind}" + (f"\n  {extra}" if extra else ""))
        return self.send_message("\n".join(lines), silent=False)

    def notify_weekly_summary(self, open_jobs: List[Dict[str, Any]], new_week_count: int) -> bool:
        """일요일 저녁 주간 요약 브리핑."""
        t1 = sum(1 for j in open_jobs if j.get("tier") == "상급종합")
        t2 = sum(1 for j in open_jobs if j.get("tier") == "2차대학")
        t3 = sum(1 for j in open_jobs if j.get("tier") == "공공·의료원")
        next_week = []
        for j in open_jobs:
            dl = j.get("deadline") or ""
            if dl and dl < "2090-01-01":
                lf = days_left(dl)
                if lf is not None and 0 <= lf <= 7:
                    next_week.append((lf, j))
        next_week.sort(key=lambda x: x[0])
        lines = [
            "<b>주간 방사선사 채용 요약</b>",
            f"현재 접수 중 <b>{len(open_jobs)}건</b> (상급 {t1} · 2차대학 {t2} · 공공 {t3})",
            f"최근 7일 신규 공고 <b>{new_week_count}건</b> · 다음 주 마감 <b>{len(next_week)}건</b>",
        ]
        if next_week:
            lines.append("")
            lines.append("<b>이번 주 마감 주요 공고</b>")
            for lf, j in next_week[:8]:
                badge = "오늘" if lf == 0 else f"D-{lf}"
                org = html.escape(j["org"])
                fld = html.escape(j["field"][:34])
                url = j.get("url") or j.get("site") or ""
                if url:
                    lines.append(f"• <b>[{badge}]</b> <a href=\"{html.escape(url, quote=True)}\">{org} — {fld}</a>")
                else:
                    lines.append(f"• <b>[{badge}]</b> {org} — {fld}")
        buttons = [[{"text": "전체 현황판 열기 ↗", "url": self.dashboard_url}]] if self.dashboard_url.startswith(("http://", "https://")) else None
        return self.send_message("\n".join(lines), buttons=buttons, silent=False)
