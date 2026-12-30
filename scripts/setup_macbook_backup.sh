#!/bin/bash
# 맥북(보조 수집기) 설치·활성화 스크립트
# 맥미니 신호(data/kr_ping.json)가 2시간 넘게 끊길 때만 자동으로 국내 전용 수집을 이어받고,
# 맥미니가 돌아오면 자동으로 대기 상태로 전환합니다.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_DIR"

if [ -f "data/collector.flag" ]; then
  echo "오류: 이 맥은 이미 본진 수집기(data/collector.flag)로 설정돼 있습니다."
  echo "맥북에서 실행해 주세요."
  exit 1
fi

mkdir -p data
printf "backup collector enabled on %s (%s)\n" "$(hostname)" "$(date '+%Y-%m-%d %H:%M')" > data/collector_backup.flag

python3 - <<'PY'
import sys
sys.path.insert(0, ".")
from src.app_server import set_autostart

st = set_autostart(True, 15)
if "error" in st:
    print("자동 수집 등록 실패:", st["error"])
    sys.exit(1)
print("보조 수집기 등록 완료:", st)
PY

echo ""
echo "완료! 이제 맥북이 켜져 있을 때 15분마다 맥미니 생존 신호를 확인합니다."
echo "- 맥미니 정상(2시간 이내 신호): 자동 대기(수집 안 함)"
echo "- 맥미니 중단(2시간 이상 신호 없음): 자동 수집·GitHub 반영"
echo "- 로그 확인: tail -f ~/Library/Logs/rad-tracker.log"
echo "- 끄기: rm -f data/collector_backup.flag && launchctl unload ~/Library/LaunchAgents/com.radtracker.agent.plist"
