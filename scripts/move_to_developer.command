#!/bin/bash
# 프로젝트를 Antigravity 임시 폴더에서 ~/Developer/rad-job-tracker 로 옮긴다 (한 번만).
# 같은 디스크 안의 이동이라 별표·비밀 파일까지 그대로 따라간다. 예전 위치에는 바로가기를 남긴다.
OLD="$HOME/.gemini/antigravity/scratch/rad-job-tracker"
NEW="$HOME/Developer/rad-job-tracker"
PLIST="$HOME/Library/LaunchAgents/com.radtracker.agent.plist"
APP="$HOME/Desktop/방사선사 채용 트래커.app"
LOG="$HOME/Desktop/트래커_폴더이동_기록.txt"
exec > >(tee "$LOG") 2>&1
stop() { echo "중단: $1"; exit 1; }

[ -d "$NEW" ] && stop "이미 $NEW 가 있어요"
[ -d "$OLD" ] && [ ! -L "$OLD" ] || stop "$OLD 를 찾지 못했어요"
pgrep -f "src/app_server.py" >/dev/null && stop "트래커 앱을 완전히 끄고(⌘Q) 다시 실행해 주세요"
for i in $(seq 1 60); do pgrep -f "scripts/kr_auto.py" >/dev/null || break; echo "자동 수집이 끝나길 기다리는 중…"; sleep 10; done
pgrep -f "scripts/kr_auto.py" >/dev/null && stop "자동 수집이 아직 돌고 있어요. 잠시 뒤 다시 실행해 주세요"

[ -f "$PLIST" ] && launchctl unload "$PLIST"
mkdir -p "$HOME/Developer"
mv "$OLD" "$NEW" || { [ -f "$PLIST" ] && launchctl load "$PLIST"; stop "옮기지 못했어요"; }
ln -s "$NEW" "$OLD"
echo "옮김: $NEW"

if [ -f "$PLIST" ]; then
  cp "$PLIST" "$PLIST.bak"
  /usr/bin/python3 - "$PLIST" "$OLD" "$NEW" <<'PY'
import plistlib, sys
path, old, new = sys.argv[1:]
data = plistlib.load(open(path, "rb"))
fix = lambda v: v.replace(old, new) if isinstance(v, str) else [fix(x) for x in v] if isinstance(v, list) else v
plistlib.dump({k: fix(v) for k, v in data.items()}, open(path, "wb"))
PY
  launchctl load "$PLIST" && echo "자동 수집 경로 바꿈"
else
  echo "자동 수집 설정 파일이 없어요"
fi

cd "$NEW"
git pull --ff-only || echo "최신 코드 받기 실패"
if bash scripts/build_app.sh "$APP"; then echo "맥 앱 다시 빌드함"; else echo "맥 앱 빌드 실패"; fi
echo "끝"
