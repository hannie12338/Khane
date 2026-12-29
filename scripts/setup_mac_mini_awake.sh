#!/bin/bash
# 맥미니(본진 수집기) 잠자기 방지 + 매일 아침 자동 기상 설정 스크립트
# 관리자 암호(sudo)가 필요하므로 맥미니 터미널에서 사용자가 직접 한 번 실행하세요.
set -euo pipefail

echo "=== 방사선사 채용 트래커: 맥미니 수집 서버 전원 설정 ==="
echo "1) 전원 연결 시 시스템 잠자기 끄기 + 정전 후 자동 재시작 + 네트워크 깨우기"
sudo pmset -c sleep 0 disksleep 0 displaysleep 10 autorestart 1 womp 1

echo "2) 매일 오전 07:30 자동 켜기/깨우기 예약"
sudo pmset repeat wakeorpoweron MTWRFSU 07:30:00

echo "3) 현재 적용된 전원 설정 확인:"
pmset -g custom
pmset -g sched

echo ""
echo "완료! (보조 수집기인 맥북에는 'touch data/collector_backup.flag' 를 두면"
echo "맥미니 신호가 2시간 넘게 끊길 때만 자동으로 이어받고, 복구되면 다시 멈춥니다.)"
