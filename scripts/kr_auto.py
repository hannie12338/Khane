"""맥에서 15분마다 실행(launchd). 해외 서버에서 막히는 병원까지 여기서 수집해 GitHub 에 올린다.

- 내 작업 폴더의 설정과 섞이지 않게 origin/main 의 임시 복사본에서 수집한다.
- 텔레그램은 직접 보내지 않는다. tracker 의 --dry-run 이 새 공고에 unalerted 표시를 남기면 GitHub Actions 가 보낸다.
- data/kr_ping.json 을 올리면 GitHub Actions 가 바로 실행된다(예약 실행은 1시간씩 밀려서).
- rebase 하지 않는다. 올리기가 밀리면 최신 상태에서 처음부터 다시 한다.
"""
from __future__ import annotations
import datetime as dt
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from src.reminders import build_reminders  # noqa: E402
GENERATED = ["docs/jobs.json", "docs/eligibility.json", "data/history.json", "data/clinic_cache.json"]
PING = "data/kr_ping.json"
PING_AFTER_SEC = 10 * 60      # 마지막 자동 수집이 이보다 오래됐으면 Actions 를 깨운다
REFRESH_AFTER_SEC = 6 * 3600  # 변화가 없어도 이 간격으로는 수집 결과를 올린다
DEEP_EVERY_SEC = 12 * 3600   # 의원·채용사이트(메디잡·고용24 등, 알바 포함)는 하루 2번. 해외 서버에선 막혀 여기서만 된다
KST = dt.timezone(dt.timedelta(hours=9))
GIT_LOCK_PATH = REPO / "data" / ".git.lock"


def log(msg):
    print(f"[kr {dt.datetime.now(KST):%m-%d %H:%M:%S}] {msg}", flush=True)


def git(*args, cwd=REPO, check=True):
    cmd = ["git", "-C", str(cwd), "-c", "maintenance.auto=false", "-c", "gc.auto=0", *args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {args[0]}: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write(path, data):
    tmp = Path(f"{path}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def commit_age(grep):
    out = git("log", "-1", "--format=%ct", f"--grep={grep}", "origin/main").stdout.strip()
    return time.time() - int(out) if out else float("inf")


def sync_reminders(work):
    """내 맥의 별표가 바뀌었으면 표식 파일을 갱신한다. 바뀌었으면 True."""
    token = str(read(REPO / "data/secrets.json").get("telegram_bot_token") or "").strip()
    bookmarks = read(REPO / "data/bookmarks.json")
    if not token or not (REPO / "data/bookmarks.json").exists():
        return False
    new = build_reminders(bookmarks, token)
    if new == (read(work / "data/reminders.json") or {"v": 1, "keys": []}):
        return False
    write(work / "data/reminders.json", new)
    return True


def cycle(work):
    """수집해서 올린다. 그 사이 원격이 바뀌어 올리기가 거절되면 False."""
    git("fetch", "-q", "origin", "main")
    git("worktree", "add", "-q", "--detach", str(work), "origin/main")
    base = read(work / "docs/jobs.json")
    image_deadlines = lambda: {i: (e.get("deadline"), e.get("sdl"), e.get("site_closed"), e.get("time"))
                               for i, e in (read(work / "docs/eligibility.json").get("jobs") or {}).items()
                               if e.get("deadline") or e.get("sdl") or e.get("site_closed") or e.get("time")}
    before_images = image_deadlines()
    grads = lambda: {i: e.get("grad") for i, e in (read(work / "docs/eligibility.json").get("jobs") or {}).items() if "gv" in e}
    before_grads = grads()
    weekends = lambda: set(read(work / "docs/eligibility.json").get("wk") or {})
    before_weekends = weekends()

    def unread():
        """안 열리거나 그림을 못 읽은 기록. 올려 두지 않으면 15분마다 같은 공고를 다시 읽는다."""
        d = read(work / "docs/eligibility.json")
        return {(u, day) for u, day in (d.get("dead") or {}).items()} | \
               {(i, e["dl_day"]) for i, e in (d.get("jobs") or {}).items() if e.get("dl_day")}
    before_unread = unread()

    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "TELEGRAM_"))}
    cache_ts = float(read(work / "data/clinic_cache.json").get("kr_synced_ts") or 0)  # 서버(해외 IP)의 반쪽 수집은 치지 않는다
    deep = (time.time() - cache_ts) > DEEP_EVERY_SEC
    cmd = [sys.executable, "src/tracker.py", "--dry-run", "--write-docs"] + (["--deep-clinics"] if deep else [])
    subprocess.run(cmd, cwd=work, env=env, check=True, timeout=1500 if deep else 900)
    new = read(work / "docs/jobs.json")

    open_count = lambda d: sum(not j.get("closed") for j in d.get("jobs") or [])
    hosp_count = lambda d: sum(not j.get("closed") and j.get("tier") != "의원·로컬" for j in d.get("jobs") or [])
    for name, cnt in (("전체", open_count), ("병원", hosp_count)):  # 의원이 훨씬 많아서 병원만 사라진 것을 따로 본다
        if cnt(new) * 10 < cnt(base) * 7:
            log(f"중단: {name} 공고가 {cnt(base)} -> {cnt(new)} 건으로 크게 줄었어요")
            return True

    all_kr_portals = [p for p in read(work / "data/hospitals.json").get("portals") or [] if p.get("geo_restricted_kr")]
    portals = [p for p in all_kr_portals if not p.get("is_aggregator")]
    sites = {p.get("site_url") for p in portals}
    base_kr_ids = {h.get("portal_id") for h in base.get("hospitals") or [] if h.get("status") == "kr_only" and h.get("portal_id")}
    ids = {p.get("id") for p in all_kr_portals} | base_kr_ids

    def geo(d):
        return {j["id"]: j for j in d.get("jobs") or []
                if j.get("site") in sites and j.get("tier") != "의원·로컬" and not j.get("closed")}

    before, after = geo(base), geo(new)

    key = lambda jobs: {i: j.get("deadline") for i, j in jobs.items()}
    jobs_changed = key(before) != key(after)
    elig_changed = before_images != image_deadlines() or before_grads != grads() or bool(weekends() - before_weekends) or bool(unread() - before_unread)
    send_data = deep or jobs_changed or commit_age("국내 IP 수집") > REFRESH_AFTER_SEC
    starred_changed = sync_reminders(work)
    if starred_changed:
        git("add", "data/reminders.json", cwd=work)
    idle = not 7 <= dt.datetime.now(KST).hour < 23  # 밤에는 Actions 예약 실행에 맡긴다
    if not send_data and not elig_changed and not starred_changed and (idle or commit_age("update radiographer jobs") < PING_AFTER_SEC):
        log("변화 없음")
        return True

    ok = {h["portal_id"]: h.get("last_ok", "") for h in new.get("hospitals") or []
          if h.get("portal_id") in ids and h.get("status") == "ok"}

    if send_data:
        write(work / PING, {"at": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "ok": ok})
        git("add", *[f for f in GENERATED if (work / f).exists()], PING, cwd=work)
        message = "chore: 국내 IP 수집 반영"
    elif elig_changed:
        # eligibility.json(이미지 마감일·졸예·주말알바)만 바뀐 경우 jobs.json을 건드리지 않아 ok↔kr_only 핑퐁 커밋을 막는다
        git("add", "docs/eligibility.json", cwd=work)
        if not idle and commit_age("update radiographer jobs") >= PING_AFTER_SEC:
            # 자격 보강만 이어져도 신호가 끊기지 않게 한다(끊기면 '맥 멈춤' 오경보가 가고 서버도 안 깨어난다)
            write(work / PING, {"at": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "ok": ok})
            git("add", PING, cwd=work)
        message = "chore: 국내 IP 자격·마감 보강"
    else:
        write(work / PING, {"at": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "ok": ok})
        git("add", PING, cwd=work)
        message = "chore: 국내 IP 확인 신호"
    git("-c", "user.name=rad-tracker-mac", "-c", "user.email=rad-tracker@users.noreply.github.com",
        "commit", "-q", "-m", message, cwd=work)
    pushed = git("push", "-q", "origin", "HEAD:main", cwd=work, check=False)
    if pushed.returncode != 0:
        log(f"올리기 실패: {pushed.stderr.strip()[:200]}")
        return False
    waiting = sum(bool(j.get("unalerted")) for j in new.get("jobs") or [])
    log(f"{message} (국내 전용 {len(after)}건, 알림 대기 {waiting}건)")
    return True


def collect_logos():
    """해외 서버에서 안 열리는 병원 홈페이지의 로고 원본을 맥에서 한 번씩 받아 올린다."""
    def show(path):
        r = subprocess.run(["git", "-C", str(REPO), "show", f"origin/main:{path}"], capture_output=True, timeout=60)
        return json.loads(r.stdout.decode("utf-8")) if r.returncode == 0 else {}
    sources, tried = show("scripts/logo_sources.json"), show("scripts/logo_raw/index.json")
    pending = [n for n in show("docs/logos.json").get("failed", {}) if n in sources
               and tried.get(n, {}).get("from") != (sources[n].get("src") or sources[n]["home"])]
    if not pending:
        return
    tmp = Path(tempfile.mkdtemp(prefix="rad-logo-"))
    work = tmp / "repo"
    try:
        git("worktree", "add", "-q", "--detach", str(work), "origin/main")
        subprocess.run([sys.executable, "scripts/fetch_logos.py", "--raw"], cwd=work, check=True, timeout=900)
        git("add", "scripts/logo_raw", cwd=work)
        git("-c", "user.name=rad-tracker-mac", "-c", "user.email=rad-tracker@users.noreply.github.com",
            "commit", "-q", "-m", "chore: 병원 로고 원본 받기", cwd=work)
        git("push", "-q", "origin", "HEAD:main", cwd=work)
        log(f"로고 원본 {len(pending)}곳 올림")
    finally:
        git("worktree", "remove", "--force", str(work), check=False)
        shutil.rmtree(tmp, ignore_errors=True)


def run_once(script, source, result, label):
    """한 번만 하는 작업. 입력 파일(source)이 결과 파일(result)보다 새로울 때만 돈다."""
    git("fetch", "-q", "origin", "main")
    rev = lambda p: git("log", "-1", "--format=%ct", "origin/main", "--", p).stdout.strip() or "0"
    if int(rev(source)) <= int(rev(result)):
        return
    tmp = Path(tempfile.mkdtemp(prefix="rad-find-"))
    work = tmp / "repo"
    try:
        git("worktree", "add", "-q", "--detach", str(work), "origin/main")
        subprocess.run([sys.executable, script], cwd=work, check=True, timeout=900,
                       env={**os.environ, "RAD_MAIN": str(REPO)})
        git("add", result, cwd=work)
        git("-c", "user.name=rad-tracker-mac", "-c", "user.email=rad-tracker@users.noreply.github.com",
            "commit", "-q", "-m", f"chore: {label}", cwd=work)
        git("fetch", "-q", "origin", "main", cwd=work)
        git("-c", "user.name=rad-tracker-mac", "-c", "user.email=rad-tracker@users.noreply.github.com",
            "rebase", "-q", "origin/main", cwd=work)  # 새 파일 하나뿐이라 겹치지 않는다
        git("push", "-q", "origin", "HEAD:main", cwd=work)
        log(f"{label} 결과 올림")
    finally:
        git("worktree", "remove", "--force", str(work), check=False)
        shutil.rmtree(tmp, ignore_errors=True)


def update_app_folder():
    """맥 앱이 최신 목록을 보여 주도록 작업 폴더를 앞으로만 당긴다. 내가 고친 파일과 겹치면 건드리지 않는다."""
    GIT_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(GIT_LOCK_PATH, "w") as glk:
        try:
            fcntl.flock(glk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log("작업 폴더 갱신 건너뜀: 앱 Git 동기화 진행 중")
            return
        try:
            git("fetch", "-q", "origin", "main")
            if git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != "main":
                return
            if git("rev-list", "--count", "origin/main..HEAD").stdout.strip() != "0":
                return
            for f in GENERATED + ["data/state.json", "data/alt_body_cache.json"]:  # 앱에서 수동 스캔하면 생기는 결과물. 다시 만들 수 있다
                git("checkout", "-q", "--", f, check=False)
            mine = set(git("diff", "--name-only", "HEAD").stdout.split())
            incoming = set(git("diff", "--name-only", "HEAD", "origin/main").stdout.split())
            if mine & incoming:
                log(f"작업 폴더 갱신 건너뜀: {sorted(mine & incoming)}")
                return
            git("merge", "-q", "--ff-only", "origin/main", check=False)
        finally:
            fcntl.flock(glk, fcntl.LOCK_UN)


BACKUP_FAILOVER_HOURS = 2.0  # 맥미니 신호(kr_ping.at)가 이 시간 넘게 멈추면 보조 수집기(맥북)가 이어받는다


def should_run_collector(repo: Path, ping_at: str, now: dt.datetime) -> tuple[bool, str]:
    """수집 권한 판정: 본진(collector.flag) 우선, 보조(collector_backup.flag)는 본진 신호가 2시간 넘게 끊겼을 때만."""
    if (repo / "data/collector.flag").exists():
        return True, "primary"
    if (repo / "data/collector_backup.flag").exists():
        from src.tracker import mac_silent_hours
        hrs = mac_silent_hours(ping_at, now)
        if hrs >= BACKUP_FAILOVER_HOURS:
            return True, f"backup ({hrs:.1f}h silent)"
        return False, f"backup-standby ({hrs:.1f}h < {BACKUP_FAILOVER_HOURS:.0f}h)"
    return False, "disabled"


def main():
    # 수집·알림은 본진 맥(맥미니) 한 대만. 보조 맥(collector_backup.flag)은 본진 신호가 2시간 넘게 없을 때만 대신 수집한다.
    ping_at = ""
    if not (REPO / "data/collector.flag").exists() and (REPO / "data/collector_backup.flag").exists():
        try:
            git("fetch", "-q", "origin", "main")
            raw = git("show", "origin/main:data/kr_ping.json", check=False).stdout
            ping_at = str(json.loads(raw).get("at") or "") if raw else ""
        except Exception:
            ping_at = ""
    allowed, reason = should_run_collector(REPO, ping_at, dt.datetime.now(KST))
    if not allowed:
        log(f"수집 건너뜀 ({reason})")
        return
    if reason.startswith("backup"):
        log(f"보조 수집기 가동: {reason}")
    lock = open(Path(tempfile.gettempdir()) / "rad-tracker-kr.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    for _ in range(2):
        tmp = Path(tempfile.mkdtemp(prefix="rad-kr-"))
        try:
            done = cycle(tmp / "scan")
        finally:
            git("worktree", "remove", "--force", str(tmp / "scan"), check=False)
            shutil.rmtree(tmp, ignore_errors=True)
        if done:
            break
    try:
        collect_logos()
    except Exception as e:  # 로고는 부가 작업. 실패해도 수집에는 영향이 없어야 한다
        log(f"로고 받기 실패: {e}")
    for script, source, result, label in (
        ("scripts/discover_careers.py", "scripts/career_targets.json", "scripts/career_found.json", "병원 채용 게시판 찾기"),
        ("scripts/test_portals.py", "scripts/portal_candidates.json", "scripts/portal_test.json", "채용 게시판 수집 시험"),
        ("scripts/photo_candidates.py", "scripts/photo_targets.json", "scripts/photo_found.json", "병원 사진 후보 모으기"),
    ):
        try:
            run_once(script, source, result, label)
        except Exception as e:  # 마찬가지로 부가 작업
            log(f"{label} 실패: {e}")
    update_app_folder()


if __name__ == "__main__":
    main()
