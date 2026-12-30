#!/usr/bin/env python3
"""Local desktop control-center server for Radiographer Job Tracker (macOS)."""
from __future__ import annotations

import datetime as dt
import base64
import fcntl
import gzip
import json
import os
import plistlib
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_secrets, load_settings, save_secrets, save_settings
from src.http_client import fetch
from src.notifier import TelegramNotifier
from src.reminders import build_reminders
from src.storage import load_bookmarks, load_intel, load_json, save_bookmarks, save_json
from src.tracker import CLINIC_CACHE_PATH, DOCS_JOBS_PATH, HOSPITALS_PATH, LOCK_PATH, STATE_PATH, run_clinic_sweep, run_scan

APP_UI_PATH = ROOT / "docs" / "index.html"
PLIST_LABEL = "com.radtracker.agent"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{PLIST_LABEL}.plist"
LOG_PATH = ROOT / "data" / "background.log"
HOST = "127.0.0.1"
DEFAULT_PORT = 8765

SCAN_LOCK = threading.Lock()
GIT_LOCK = threading.Lock()
DATA_LOCK = threading.Lock()
DISMISSED_PATH = ROOT / "data" / "dismissed_local.json"  # '이미 마감됨' 기록. git 에 없는 파일이라 수집·갱신과 부딪히지 않는다
# 다시 만들 수 있는 수집 결과. 동기화 전에 되돌려 충돌을 막는다
REGENERATED = ("docs/jobs.json", "docs/eligibility.json", "data/history.json", "data/clinic_cache.json",
               "data/state.json", "data/alt_body_cache.json")


def apply_dismissed(docs: Dict[str, Any], dismissed: Dict[str, Any]) -> Dict[str, Any]:
    """내가 '이미 마감됨'으로 누른 공고를 마감으로 바꿔 내보낸다."""
    jobs = docs.get("jobs")
    if not dismissed or not isinstance(jobs, list):
        return docs
    for j in jobs:
        if j.get("id") in dismissed:
            j["closed"] = True
    opened = [j for j in jobs if not j.get("closed")]
    summary = docs.setdefault("summary", {})
    summary["open_jobs"] = sum(j.get("tier") != "의원·로컬" for j in opened)
    summary["clinic_open_jobs"] = sum(j.get("tier") == "의원·로컬" for j in opened)
    return docs

CACHE_LOCK = threading.Lock()
_FILE_CACHE: Dict[str, tuple[int, bytes, bytes]] = {}
_INTEL_CACHE: Dict[str, Any] = {"key": None, "raw": b"", "gz": b""}
SCAN_STATE: Dict[str, Any] = {"running": False, "mode": "", "last_error": "", "last_result": None}


def _read_cached_file(fpath: Path, compressible: bool = True) -> tuple[bytes, bytes]:
    """Return (raw_bytes, gzip_bytes) cached by file mtime_ns."""
    key = str(fpath)
    mtime_ns = fpath.stat().st_mtime_ns
    with CACHE_LOCK:
        hit = _FILE_CACHE.get(key)
        if hit and hit[0] == mtime_ns:
            return hit[1], hit[2]
    raw = fpath.read_bytes()
    gz = gzip.compress(raw, compresslevel=5) if (compressible and len(raw) >= 1024) else b""
    with CACHE_LOCK:
        if len(_FILE_CACHE) > 128:
            _FILE_CACHE.clear()
        _FILE_CACHE[key] = (mtime_ns, raw, gz)
    return raw, gz


def get_autostart_status() -> Dict[str, Any]:
    installed = PLIST_PATH.exists()
    interval = None
    if installed:
        try:
            with PLIST_PATH.open("rb") as f:
                pl = plistlib.load(f)
            interval = int(pl.get("StartInterval", 900)) // 60
        except Exception:
            pass
    loaded = False
    if installed:
        try:
            r = subprocess.run(
                ["launchctl", "list", PLIST_LABEL],
                capture_output=True,
                text=True,
                timeout=3,
            )
            loaded = r.returncode == 0
        except Exception:
            loaded = False
    mode = (
        "primary" if (ROOT / "data" / "collector.flag").exists()
        else "backup" if (ROOT / "data" / "collector_backup.flag").exists()
        else "none"
    )
    return {
        "enabled": installed and loaded,
        "installed": installed,
        "interval_minutes": interval,
        "plist_path": str(PLIST_PATH),
        "mode": mode,
    }


def set_autostart(enabled: bool, interval_minutes: int) -> Dict[str, Any]:
    interval_sec = max(1, min(1440, int(interval_minutes))) * 60
    has_flag = (ROOT / "data" / "collector.flag").exists() or (ROOT / "data" / "collector_backup.flag").exists()
    if enabled and not has_flag:
        st = get_autostart_status()
        st["error"] = "수집 맥(data/collector.flag 또는 data/collector_backup.flag)에서만 자동 수집을 켤 수 있습니다."
        return st
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Always unload existing agent first
    if PLIST_PATH.exists():
        subprocess.run(["launchctl", "unload", str(PLIST_PATH)], capture_output=True)

    if not enabled:
        if PLIST_PATH.exists():
            PLIST_PATH.unlink()
        return get_autostart_status()

    plist_data = {
        "Label": PLIST_LABEL,
        "ProgramArguments": [sys.executable, str(ROOT / "scripts" / "kr_auto.py")],
        "WorkingDirectory": str(ROOT),
        "StartInterval": interval_sec,
        "RunAtLoad": True,
        "StandardOutPath": str(LOG_PATH),
        "StandardErrorPath": str(LOG_PATH),
        "EnvironmentVariables": {
            "PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin",
            "PYTHONUNBUFFERED": "1",
        },
    }
    with PLIST_PATH.open("wb") as f:
        plistlib.dump(plist_data, f)

    r = subprocess.run(["launchctl", "load", str(PLIST_PATH)], capture_output=True, text=True)
    status = get_autostart_status()
    if r.returncode != 0:
        status["error"] = (r.stderr or r.stdout or "launchctl load failed").strip()
    return status


def trigger_scan_async(send_alerts: bool = True, mode: str = "fast") -> bool:
    if not SCAN_LOCK.acquire(blocking=False):
        return False
    SCAN_STATE["running"] = True
    SCAN_STATE["mode"] = mode
    SCAN_STATE["last_error"] = ""

    def worker() -> None:
        try:
            if mode == "clinics_only":
                res = run_clinic_sweep(write_docs=True)
            elif mode == "full":
                res = run_scan(dry_run=not send_alerts, write_docs=True, deep_clinics=True, auto_deep=True)
            else:
                res = run_scan(dry_run=not send_alerts, write_docs=True, deep_clinics=False, auto_deep=False)
            SCAN_STATE["last_result"] = res.get("summary")
        except Exception as e:
            SCAN_STATE["last_error"] = f"{type(e).__name__}: {e}"
        finally:
            SCAN_STATE["running"] = False
            SCAN_STATE["mode"] = ""
            SCAN_LOCK.release()

    threading.Thread(target=worker, daemon=True).start()
    return True


def get_git_status() -> Dict[str, Any]:
    if not (ROOT / ".git").exists():
        return {"initialized": False, "remote_url": ""}
    r = subprocess.run(["git", "-C", str(ROOT), "remote", "get-url", "origin"], capture_output=True, text=True)
    remote = r.stdout.strip() if r.returncode == 0 else ""
    return {"initialized": True, "remote_url": remote}


def sync_settings_to_github(remote_url: str = "") -> Dict[str, Any]:
    if not (ROOT / ".git").exists():
        return {"ok": False, "error": "Git 저장소가 초기화되지 않았습니다."}
    if not GIT_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "이미 GitHub 동기화가 진행 중입니다."}
    git_lock_file = None
    try:
        git_lock_file = open(ROOT / "data" / ".git.lock", "w")
        try:
            fcntl.flock(git_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return {"ok": False, "error": "백그라운드 자동 동기화가 진행 중입니다. 잠시 후 다시 시도해 주세요."}
        if remote_url.strip():
            cur = get_git_status().get("remote_url", "")
            cmd = ["git", "-C", str(ROOT), "remote", "set-url" if cur else "add", "origin", remote_url.strip()]
            subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if not get_git_status().get("remote_url"):
            return {"ok": False, "error": "먼저 GitHub 저장소 URL을 입력해 주세요."}

        token = load_secrets().get("telegram_bot_token", "")
        if token:  # 별표 원본 대신 표식만 올린다 (src/reminders.py)
            save_json(ROOT / "data" / "reminders.json", build_reminders(load_bookmarks(), token))
        add_targets = [p for p in ("data/settings.json", "data/hospitals.json", "data/general_hospitals.json", "data/reminders.json") if (ROOT / p).exists()]
        if add_targets:
            subprocess.run(
                ["git", "-C", str(ROOT), "add", *add_targets],
                capture_output=True,
                text=True,
                timeout=10,
            )
        diff_chk = subprocess.run(["git", "-C", str(ROOT), "diff", "--cached", "--quiet", "--", *add_targets], capture_output=True)
        if diff_chk.returncode != 0:
            c = subprocess.run(
                [
                    "git", "-C", str(ROOT),
                    "-c", "user.name=rad-tracker",
                    "-c", "user.email=rad-tracker@users.noreply.github.com",
                    "commit", "-m", "chore: sync tracker settings from Mac app", "--", *add_targets,
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if c.returncode != 0:
                return {"ok": False, "error": (c.stderr or c.stdout or "git commit 실패").strip()[:220]}

        if SCAN_STATE.get("running"):
            return {"ok": False, "error": "공고를 수집하는 중입니다. 끝난 뒤 다시 눌러 주세요."}
        for f in REGENERATED:
            subprocess.run(["git", "-C", str(ROOT), "checkout", "-q", "--", f], capture_output=True, timeout=10)

        # Pull remote GitHub Actions commits cleanly; in rebase, -X theirs preserves our local settings commits
        pull = subprocess.run(
            ["git", "-C", str(ROOT), "pull", "--rebase", "--autostash", "-X", "theirs", "origin", "main"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if pull.returncode != 0:
            subprocess.run(["git", "-C", str(ROOT), "rebase", "--abort"], capture_output=True)
            return {"ok": False, "error": (pull.stderr or pull.stdout or "git pull --rebase 실패").strip()[:220]}

        # autostash 를 되돌리다 충돌해도 pull 은 성공(0)으로 끝난다
        left = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-u"], capture_output=True, text=True, timeout=10)
        if left.stdout.strip():
            return {"ok": False, "error": "내가 고친 파일이 원격과 충돌했습니다. 고친 내용은 git stash 에 남아 있습니다."}

        p = subprocess.run(["git", "-C", str(ROOT), "push", "-u", "origin", "main"], capture_output=True, text=True, timeout=30)
        if p.returncode != 0:
            return {"ok": False, "error": (p.stderr or p.stdout or "git push 실패").strip()[:220]}
        return {"ok": True, "remote_url": get_git_status().get("remote_url", "")}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "GitHub 연결 시간이 초과되었습니다. 네트워크를 확인해 주세요."}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        if git_lock_file is not None:
            try:
                fcntl.flock(git_lock_file, fcntl.LOCK_UN)
                git_lock_file.close()
            except Exception:
                pass
        GIT_LOCK.release()
def build_job_ics(job: Dict[str, Any]) -> str:
    """Build an RFC 5545 .ics calendar event for a job posting's deadline (UTC timestamps, safe 24:00 handling)."""
    dl = str(job.get("deadline") or "")
    if not re.match(r"^20\d{2}-\d{2}-\d{2}$", dl) or dl >= "2090-01-01":
        raise ValueError("마감일이 확정된 공고만 캘린더에 추가할 수 있습니다.")
    ymd = dl.replace("-", "")
    note = str(job.get("note") or "")
    kst_tz = dt.timezone(dt.timedelta(hours=9))
    m_hm = re.search(r"(\d{2}):(\d{2})", note)
    dt_lines = []
    if m_hm:
        hh, mm = int(m_hm.group(1)), int(m_hm.group(2))
        if hh == 24 and mm == 0:
            hh, mm = 23, 59
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            end_kst = dt.datetime.strptime(f"{ymd}{hh:02d}{mm:02d}", "%Y%m%d%H%M").replace(tzinfo=kst_tz)
            start_kst = end_kst - dt.timedelta(hours=1)
            dt_lines = [
                f"DTSTART:{start_kst.astimezone(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
                f"DTEND:{end_kst.astimezone(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
            ]
    if not dt_lines:
        next_day = (dt.date.fromisoformat(dl) + dt.timedelta(days=1)).strftime("%Y%m%d")
        dt_lines = [f"DTSTART;VALUE=DATE:{ymd}", f"DTEND;VALUE=DATE:{next_day}"]

    def _esc(v: str) -> str:
        return v.replace("\r\n", "\n").replace("\r", "\n").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

    org = str(job.get("org") or "")
    field = str(job.get("field") or "")
    url = str(job.get("url") or job.get("site") or "")
    uid = re.sub(r"[^a-zA-Z0-9_-]", "", str(job.get("id") or "radjob"))
    summary = _esc(f"[마감] {org} — {field}")
    desc = _esc(f"병원: {org}\n공고: {field}\n링크: {url}" + (f"\n비고: {note}" if note else ""))
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//RadJobTracker//KR",
        "BEGIN:VEVENT",
        f"UID:radjob-{uid}@radtracker.local",
        f"DTSTAMP:{now_utc}",
        *dt_lines,
        f"SUMMARY:{summary}",
        f"DESCRIPTION:{desc}",
        f"URL:{url}" if url.startswith(("http://", "https://")) else "",
        "BEGIN:VALARM",
        "TRIGGER:-P1D",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{summary} 마감 1일 전",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(l for l in lines if l) + "\r\n"


def detect_telegram_chat_id(token: str) -> Dict[str, Any]:
    token = token.strip()
    if not token:
        return {"ok": False, "error": "먼저 봇 토큰(Bot Token)을 입력해 주세요."}
    url = f"https://api.telegram.org/bot{token}/getUpdates"
    resp = fetch(url, timeout=10, retries=0)
    data = json.loads(resp.text)
    if not data.get("ok"):
        return {"ok": False, "error": data.get("description", "토큰이 올바르지 않습니다.")}
    results = data.get("result") or []
    for upd in reversed(results):
        msg = upd.get("message") or upd.get("channel_post") or upd.get("my_chat_member") or {}
        chat = msg.get("chat") or {}
        if chat.get("id") is not None:
            name = chat.get("first_name") or chat.get("title") or chat.get("username") or ""
            return {"ok": True, "chat_id": str(chat["id"]), "name": name}
    return {
        "ok": False,
        "error": "최근 메시지가 없습니다. 텔레그램에서 본인 봇을 열고 '/start' 또는 아무 메시지 1개를 보낸 뒤 다시 눌러 주세요.",
    }


def load_app_intel() -> Dict[str, Any]:
    """맥 앱용 병원 정보. 겹치는 항목은 최신인 공개 파일(docs)을 쓰고, 이 컴퓨터에만 있는 중첩 항목(후기 등)은 보존한다."""
    local = load_intel()
    public = load_json(ROOT / "docs" / "hospital_intel.json", {})
    hospitals = dict(local.get("hospitals") or {})
    for name, info in (public.get("hospitals") or {}).items():
        base = dict(hospitals.get(name) or {})
        for k, v in info.items():
            if isinstance(v, dict) and isinstance(base.get(k), dict):
                base[k] = {**base[k], **v}
            else:
                base[k] = v
        hospitals[name] = base
    rest = {k: v for k, v in public.items() if k != "hospitals"}
    return {**local, **rest, "hospitals": hospitals}


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        # Quiet console logging
        pass

    def _accepts_gzip(self) -> bool:
        return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

    def _send_bytes(
        self,
        code: int,
        raw: bytes,
        content_type: str,
        cache_control: str = "no-store",
        gz: bytes = b"",
    ) -> None:
        use_gz = bool(gz) and self._accepts_gzip()
        body = gz if use_gz else raw
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache_control)
        if use_gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        gz = gzip.compress(raw, compresslevel=5) if (len(raw) >= 1024 and self._accepts_gzip()) else b""
        self._send_bytes(code, raw, "application/json; charset=utf-8", "no-store", gz=gz)

    def _read_json(self, max_bytes: int = 262144) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length > max_bytes:
            raise ValueError("Request payload too large")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def _is_safe_local_host(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        return not host or host in ("127.0.0.1", "localhost")

    def _is_safe_local_post(self) -> bool:
        """Guard localhost POST endpoints against cross-site simple POST (CSRF / DNS rebinding)."""
        if not AppHandler._is_safe_local_host(self):
            return False
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin and not re.match(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$", origin):
            return False
        ct = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ct and ct != "application/json":
            return False
        return True

    def do_GET(self) -> None:
        if not self._is_safe_local_host():
            self._send_json(403, {"ok": False, "error": "Forbidden host"})
            return
        path = self.path.split("?")[0]
        if path == "/api/health":
            self._send_json(200, {"ok": True, "app": "rad-job-tracker"})
            return
        if path in ("/", "/index.html"):
            raw, gz = _read_cached_file(APP_UI_PATH, compressible=True)
            self._send_bytes(200, raw, "text/html; charset=utf-8", "no-store", gz=gz)
            return

        photo = re.fullmatch(r"/photos/((?:m/)?[0-9a-f]{12}\.(webp|avif))", path)
        if photo:
            fpath = ROOT / "docs" / "photos" / photo.group(1)
            if fpath.is_file():
                raw = fpath.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", f"image/{photo.group(2)}")
                # 파일 이름이 원본 주소의 해시라 내용이 바뀌면 이름도 바뀐다
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

        logo = re.fullmatch(r"/logos/([0-9a-z_-]{3,40})\.(png|svg)", path)
        if logo:
            fpath = ROOT / "docs" / "logos" / f"{logo.group(1)}.{logo.group(2)}"
            if fpath.is_file():
                raw = fpath.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png" if logo.group(2) == "png" else "image/svg+xml")
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

        if path == "/jobs.json":
            dismissed = load_json(DISMISSED_PATH, {})
            if dismissed and DOCS_JOBS_PATH.is_file():
                self._send_json(200, apply_dismissed(load_json(DOCS_JOBS_PATH, {}), dismissed))
                return
            if DOCS_JOBS_PATH.is_file():
                raw, gz = _read_cached_file(DOCS_JOBS_PATH, compressible=True)
                self._send_bytes(200, raw, "application/json; charset=utf-8", "no-store", gz=gz)
            else:
                self._send_json(200, {"updated": "", "summary": {}, "jobs": [], "hospitals": []})
            return

        if path == "/alt_careers.json":
            ap = ROOT / "docs" / "alt_careers.json"
            if ap.is_file():
                raw, gz = _read_cached_file(ap, compressible=True)
                self._send_bytes(200, raw, "application/json; charset=utf-8", "no-store", gz=gz)
            else:
                self._send_json(200, {})
            return

        static_docs = {
            "/apps_template.xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "/sim_params.json": "application/json; charset=utf-8",
            "/scoring.json": "application/json; charset=utf-8",
            "/eligibility.json": "application/json; charset=utf-8",
            "/hospital_intel.json": "application/json; charset=utf-8",
            "/hospital_index.json": "application/json; charset=utf-8",
            "/equip_catalog.json": "application/json; charset=utf-8",
            "/logos.json": "application/json; charset=utf-8",
            "/manifest.json": "application/manifest+json; charset=utf-8",
            "/sw.js": "application/javascript; charset=utf-8",
            "/js/sync.js": "application/javascript; charset=utf-8",
            "/js/apps.js": "application/javascript; charset=utf-8",
            "/js/jobs.js": "application/javascript; charset=utf-8",
            "/js/intel.js": "application/javascript; charset=utf-8",
            "/js/sim.js": "application/javascript; charset=utf-8",
            "/js/prep.js": "application/javascript; charset=utf-8",
            "/js/alt.js": "application/javascript; charset=utf-8",
            "/geo.json": "application/json; charset=utf-8",
            "/kr_provinces.json": "application/json; charset=utf-8",
            "/kr_sigungu.json": "application/json; charset=utf-8",
            "/vendor/leaflet.js": "application/javascript; charset=utf-8",
            "/vendor/leaflet.css": "text/css; charset=utf-8",
            "/vendor/leaflet.markercluster.js": "application/javascript; charset=utf-8",
            "/vendor/MarkerCluster.css": "text/css; charset=utf-8",
            "/vendor/qrcode.min.js": "application/javascript; charset=utf-8",
            "/icon-192.png": "image/png",
            "/icon-512.png": "image/png",
            "/favicon.png": "image/png",
            "/apple-touch-icon.png": "image/png",
        }
        if path in static_docs:
            fpath = ROOT / "docs" / path.lstrip("/")
            if fpath.is_file():
                ctype = static_docs[path]
                compressible = ctype.startswith(("application/json", "application/javascript", "application/manifest", "text/"))
                raw, gz = _read_cached_file(fpath, compressible=compressible)
                self._send_bytes(200, raw, ctype, "no-store", gz=gz)
                return

        if path == "/api/intel":
            lp = ROOT / "data" / "hospital_intel.json"
            pp = ROOT / "docs" / "hospital_intel.json"
            key = (lp.stat().st_mtime_ns if lp.is_file() else 0, pp.stat().st_mtime_ns if pp.is_file() else 0)
            with CACHE_LOCK:
                if _INTEL_CACHE["key"] == key and _INTEL_CACHE["raw"]:
                    raw, gz = _INTEL_CACHE["raw"], _INTEL_CACHE["gz"]
                else:
                    raw = b""
                    gz = b""
            if not raw:
                raw = json.dumps(load_app_intel(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                gz = gzip.compress(raw, compresslevel=5) if len(raw) >= 1024 else b""
                with CACHE_LOCK:
                    _INTEL_CACHE["key"] = key
                    _INTEL_CACHE["raw"] = raw
                    _INTEL_CACHE["gz"] = gz
            self._send_bytes(200, raw, "application/json; charset=utf-8", "no-store", gz=gz)
            return

        if path == "/api/state":
            docs = load_json(DOCS_JOBS_PATH, {"updated": "", "summary": {}, "jobs": [], "hospitals": []})
            apply_dismissed(docs, load_json(DISMISSED_PATH, {}))
            hospitals_cfg = load_json(HOSPITALS_PATH, {"portals": []})
            all_hospitals = [
                {
                    "name": h["name"],
                    "tier": h["tier"],
                    "region": h["region"],
                    "place": h["place"],
                    "site": p["site_url"],
                }
                for p in hospitals_cfg.get("portals", [])
                for h in p.get("hospitals", [])
            ]
            secrets = load_secrets()
            tok = secrets.get("telegram_bot_token", "")
            masked = (tok[:8] + "…" + tok[-4:]) if len(tok) > 14 else ("설정됨" if tok else "")
            idx_path = ROOT / "docs" / "hospital_index.json"
            intel_light = load_json(idx_path, {}) if idx_path.is_file() else load_app_intel()
            self._send_json(
                200,
                {
                    "docs": docs,
                    "settings": load_settings(),
                    "bookmarks": load_bookmarks(),
                    "intel": intel_light,
                    "abroad_private": load_json(ROOT / "data" / "abroad_private.json", {}),
                    "alt_private": load_json(ROOT / "data" / "alt_private.json", {}),
                    "score_private": load_json(ROOT / "data" / "score_private.json", {}),
                    "telegram": {
                        "configured": bool(tok and secrets.get("telegram_chat_id")),
                        "token_masked": masked,
                        "has_token": bool(tok),
                        "chat_id": secrets.get("telegram_chat_id", ""),
                    },
                    "all_hospitals": all_hospitals,
                    "autostart": get_autostart_status(),
                    "git": get_git_status(),
                    "scan": dict(SCAN_STATE),
                    "project_path": str(ROOT),
                },
            )
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        path = self.path.split("?")[0]
        if not self._is_safe_local_post():
            self._send_json(403, {"ok": False, "error": "Forbidden cross-origin request"})
            return
        max_bytes = 4 * 1024 * 1024 if path == "/api/export-xlsx" else 262144
        try:
            body = self._read_json(max_bytes=max_bytes)
        except Exception as e:
            self._send_json(400, {"ok": False, "error": f"Invalid JSON: {e}"})
            return

        if path == "/api/export-xlsx":
            # 지원 현황 엑셀을 다운로드 폴더에 저장 (같은 이름이 있으면 덮어쓰지 않고 번호를 붙임)
            stem = os.path.basename(str(body.get("name") or "지원현황.xlsx")).replace("\x00", "")
            stem = stem[:-5] if stem.endswith(".xlsx") else stem
            stem = re.sub(r"^[.\s]+", "", stem).strip() or "지원현황"
            try:
                raw_xlsx = base64.b64decode(body.get("data") or "", validate=True)
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid base64 xlsx payload"})
                return
            folder = os.path.expanduser("~/Downloads")
            name, n = f"{stem}.xlsx", 2
            while os.path.exists(os.path.join(folder, name)):
                name, n = f"{stem} {n}.xlsx", n + 1
            with open(os.path.join(folder, name), "wb") as f:
                f.write(raw_xlsx)
            self._send_json(200, {"ok": True, "name": name})
            return

        if path == "/api/settings":
            with DATA_LOCK:
                prev = load_settings()
                saved = save_settings(body)
            # If LaunchAgent is active and interval changed, refresh LaunchAgent
            auto = get_autostart_status()
            if auto["enabled"] and saved.get("interval_minutes") != prev.get("interval_minutes"):
                auto = set_autostart(True, int(saved.get("interval_minutes", 15)))
            self._send_json(200, {"ok": True, "settings": saved, "autostart": auto})
            return

        if path == "/api/secrets":
            with DATA_LOCK:
                cur = load_secrets()
                new_tok = (body.get("telegram_bot_token") or "").strip()
                new_cid = (body.get("telegram_chat_id") or "").strip()
                if not new_tok and body.get("keep_existing_token"):
                    new_tok = cur.get("telegram_bot_token", "")
                save_secrets(new_tok, new_cid)
            self._send_json(200, {"ok": True, "configured": bool(new_tok and new_cid)})
            return

        if path == "/api/telegram/detect-chat-id":
            tok = (body.get("telegram_bot_token") or "").strip() or load_secrets().get("telegram_bot_token", "")
            try:
                res = detect_telegram_chat_id(tok)
                self._send_json(200, res)
            except Exception as e:
                self._send_json(200, {"ok": False, "error": str(e)})
            return

        if path == "/api/telegram/test":
            sec = load_secrets()
            tok = (body.get("telegram_bot_token") or "").strip() or sec.get("telegram_bot_token", "")
            cid = (body.get("telegram_chat_id") or "").strip() or sec.get("telegram_chat_id", "")
            if not tok or not cid:
                self._send_json(200, {"ok": False, "error": "Bot Token과 Chat ID를 모두 입력하고 저장해 주세요."})
                return
            try:
                notifier = TelegramNotifier(token=tok, chat_id=cid)
                notifier.send_message(
                    "<b>[연동 확인] 방사선사 채용 트래커</b>\n"
                    "텔레그램 알림이 정상 연결되었습니다.\n\n"
                    "<code>상급종합 · 2차대학</code>  |  소리 알림 ON\n"
                    "<code>공공 · 일반종합</code>  |  무음 요약\n"
                    "<i>4건 이상 동시 감지 시 1통으로 묶어 전송됩니다.</i>"
                )
                self._send_json(200, {"ok": True})
            except Exception as e:
                self._send_json(200, {"ok": False, "error": str(e)})
            return

        if path == "/api/scan":
            mode = str(body.get("mode") or "fast").strip()
            if mode not in ("fast", "clinics_only", "full"):
                mode = "fast"
            if "send_alerts" in body:
                send_alerts = bool(body.get("send_alerts"))
            else:
                send_alerts = bool(load_settings().get("local_scan_send_alerts", False))
            if mode == "clinics_only":
                send_alerts = False
            started = trigger_scan_async(send_alerts=send_alerts, mode=mode)
            self._send_json(200, {"ok": True, "started": started, "mode": mode, "send_alerts": send_alerts, "scan": SCAN_STATE})
            return

        if path == "/api/autostart":
            enabled = bool(body.get("enabled", False))
            with DATA_LOCK:
                interval = int(body.get("interval_minutes") or load_settings().get("interval_minutes") or 15)
                save_settings({"interval_minutes": interval})
            status = set_autostart(enabled, interval)
            self._send_json(200, {"ok": "error" not in status, "autostart": status})
            return

        if path == "/api/git/sync":
            res = sync_settings_to_github(str(body.get("remote_url") or ""))
            self._send_json(200, res)
            return

        if path == "/api/bookmarks":
            jid = str(body.get("id") or "").strip()
            if not jid:
                self._send_json(400, {"ok": False, "error": "Missing job id"})
                return
            with DATA_LOCK:
                bms = load_bookmarks()
                cur = dict(bms.get(jid) or {})
                if "starred" in body:
                    cur["starred"] = bool(body["starred"])
                if "stage" in body:
                    cur["stage"] = str(body["stage"] or "").strip()
                if "memo" in body:
                    cur["memo"] = str(body["memo"] or "").strip()[:300]
                if not cur.get("starred") and not cur.get("stage") and not cur.get("memo"):
                    bms.pop(jid, None)
                else:
                    cur["updated"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")
                    bms[jid] = cur
                save_bookmarks(bms)
            self._send_json(200, {"ok": True, "bookmarks": bms})
            return

        if path == "/api/jobs/dismiss":
            jid = str(body.get("id") or "").strip()
            if not jid:
                self._send_json(400, {"ok": False, "error": "Missing job id"})
                return
            now_kst = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")
            with DATA_LOCK:
                keep_from = (dt.date.today() - dt.timedelta(days=60)).isoformat()
                dismissed = {k: v for k, v in load_json(DISMISSED_PATH, {}).items() if str(v)[:10] >= keep_from}
                dismissed[jid] = now_kst
                save_json(DISMISSED_PATH, dismissed)
            self._send_json(200, {"ok": True})
            return

        if path == "/api/calendar/open":
            try:
                ics_text = build_job_ics(body)
                safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(body.get("id") or "job"))[:32] or "job"
                ics_path = Path(tempfile.gettempdir()) / f"rad_job_{safe_id}.ics"
                ics_path.write_text(ics_text, encoding="utf-8")
                subprocess.Popen(["open", "-a", "Calendar", str(ics_path)])
                self._send_json(200, {"ok": True})
            except Exception as e:
                self._send_json(200, {"ok": False, "error": str(e)})
            return

        self._send_json(404, {"error": "Not found"})


def is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((HOST, port)) == 0


def _code_version() -> tuple:
    """서버가 쓰는 파이썬 코드의 (경로, 수정 시각, 크기). 달라지면 코드가 바뀐 것."""
    out = []
    for f in sorted((ROOT / "src").rglob("*.py")):
        try:
            st = f.stat()
        except OSError:
            continue
        out.append((str(f), st.st_mtime_ns, st.st_size))
    return tuple(out)


def _new_code_loads() -> bool:
    """고치는 중이거나 깨진 코드로 다시 뜨다 죽지 않게, 따로 띄워 열리는지 먼저 본다."""
    try:
        r = subprocess.run([sys.executable, "-c", "import src.app_server"], cwd=str(ROOT), capture_output=True, timeout=30)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _watch_code(server: ThreadingHTTPServer, restart: threading.Event, started: tuple, every: float = 5.0) -> None:
    """앱을 꺼도 서버는 남을 수 있어서, 코드가 바뀌면 서버가 스스로 새로 뜬다."""
    last, rejected = started, None
    while True:
        time.sleep(every)
        now = _code_version()
        settled, last = now == last, now
        if now == started or now == rejected or not settled:
            continue
        if not _new_code_loads():
            print("[restart] 새 코드가 열리지 않아 지금 서버를 그대로 쓴다", flush=True)
            rejected = now
            continue
        # 수집·업로드·저장 중이면 다음에 다시 본다. 잡은 잠금은 새로 뜰 때까지 놓지 않는다
        held = []
        for lock in (SCAN_LOCK, GIT_LOCK, DATA_LOCK):
            if not lock.acquire(blocking=False):
                break
            held.append(lock)
        if len(held) < 3:
            for lock in held:
                lock.release()
            continue
        restart.set()
        server.shutdown()
        return


def main() -> int:
    code_at_start = _code_version()
    port = int(os.environ.get("RAD_APP_PORT", str(DEFAULT_PORT)))
    no_browser = "--no-browser" in sys.argv
    url = f"http://{HOST}:{port}/"

    # If already running, just open the browser window and exit cleanly!
    if is_port_in_use(port):
        if not no_browser:
            webbrowser.open(url)
        print(f"Already running at {url}")
        return 0

    server = ThreadingHTTPServer((HOST, port), AppHandler)
    server.daemon_threads = True
    restart = threading.Event()
    threading.Thread(target=_watch_code, args=(server, restart, code_at_start), daemon=True).start()

    def _handle_sigterm(signum: int, frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _handle_sigterm)
    print(f"Radiographer Job Tracker App running at {url}")
    if not no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    if restart.is_set():
        print("[restart] 코드가 바뀌어 서버를 새로 띄운다", flush=True)
        os.execv(sys.executable, [sys.executable, "-u", str(Path(__file__).resolve()), "--no-browser"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
