#!/bin/bash
# 해외 서버에서 막히는 병원(울산대·영남대·동아대 등)까지 이 맥에서 수집해서 사이트에 올린다.
# 내 로컬 설정과 섞이지 않게 임시 복사본에서 돌린다. 텔레그램 알림은 보내지 않는다.
set -e
cd "$(dirname "$0")/.."
if [ ! -f "data/collector.flag" ] && [ ! -f "data/collector_backup.flag" ] && [ "${1:-}" != "--force" ]; then
  echo "중단: 수집 전용 맥(data/collector.flag)이 아닙니다. 맥북에서는 코드 수정만 해 주세요. (강제 실행: bash scripts/kr_sync.sh --force)"
  exit 1
fi
git pull --rebase --autostash
git push

repo="$PWD"
work="$(mktemp -d)/scan"
git worktree add --quiet --detach "$work" HEAD
trap 'cd "$repo"; git worktree remove --force "$work"' EXIT
cd "$work"

count() { python3 -c "import json;print(sum(not j.get('closed') for j in json.load(open('docs/jobs.json',encoding='utf-8'))['jobs']))"; }
before=$(count)
python3 src/tracker.py --dry-run --write-docs --deep-clinics
after=$(count)
if [ $((after * 10)) -lt $((before * 7)) ]; then
  echo "중단: 공고가 $before -> $after 건으로 크게 줄었어요. 인터넷 연결을 확인하고 다시 실행해 주세요."
  exit 1
fi
python3 -c "
import json
from src.eligibility import update_eligibility, update_weekend
jobs = json.load(open('docs/jobs.json', encoding='utf-8'))['jobs']
print('응시 조건·마감 시각 확인', update_eligibility(jobs, limit=200, budget_sec=600), '건')
print('알바 근무 요일 확인', update_weekend(jobs, limit=200, budget_sec=300), '건')
"
for f in docs/jobs.json docs/eligibility.json data/history.json data/clinic_cache.json; do
  [ -f "$f" ] && git add "$f"
done
git diff --cached --quiet || git commit --quiet -m "chore: 국내 IP 수집 반영"
git pull --rebase -X theirs origin main
git push origin HEAD:main

cd "$repo"
git pull --rebase --autostash
echo "완료: 1~2분 뒤 사이트에 반영됩니다."
