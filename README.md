# 전국 상급종합·대학병원 방사선사 채용 실시간 트래커

전국 제5기 **상급종합병원 47개소 전체**와 **주요 2차 대학병원 24개소(총 71개 병원)**의 공식 채용 페이지를 자동 모니터링하는 **Mac 데스크톱 앱 + 무료 텔레그램 알림 트래커**입니다.

## 0. Mac 앱 바로 실행하기 (가장 쉬운 방법 ⭐)

1. 폴더 안의 **`방사선사 채용 트래커.app`** 을 더블클릭해 실행합니다.
   *(원하시면 `/Applications`(응용 프로그램) 폴더로 복사하거나 Dock에 고정해 두고 일반 앱처럼 쓰실 수 있습니다.)*
2. 앱 안에서 바로 가능한 기능:
   * **📢 채용 공고**: 현재 내 설정 범위에 맞는 접수 중 공고 확인 & 즉시 스캔
   * **🏥 병원 현황판**: 71개 병원별 정상/오류/미공고 확인 + 개별 병원 ON/OFF
   * **⚙️ 범위 · 알림 설정**: "3차 상급종합만 보기", 지역/고용형태/부서/제외 키워드, 텔레그램 `Chat ID` 자동 찾기 & 테스트 알림, **Mac 백그라운드 자동 실행(5분~1시간 간격) 원클릭 ON/OFF**
   * **📖 사용 가이드라인**: 텔레그램 무료 봇 생성부터 알림 활용 팁까지 앱 내 내장 가이드

---

## 1. 텔레그램 봇 만들기 (1분 · 평생 0원)

1. 텔레그램에서 **`@BotFather`** 검색 후 `/newbot` 입력
2. 봇 이름과 아이디(`..._bot`)를 정하면 **Bot Token** 발급 (예: `123456789:ABCdef...`)
3. 방금 만든 봇을 검색해서 **`/start`** 또는 아무 메시지 1개 전송
4. 브라우저에서 아래 주소 열기 (`<TOKEN>`을 본인 토큰으로 교체):
   ```
   https://api.telegram.org/bot<TOKEN>/getUpdates
   ```
5. 응답 JSON에서 `"chat":{"id": 123456789}` 의 숫자(`Chat ID`) 복사

---

## 2. 로컬에서 텔레그램 테스트하기

```bash
# 드라이런 (텔레그램 안 보내고 수집 결과만 확인 + docs/jobs.json 생성)
python3 src/tracker.py --dry-run --write-docs

# 실제 텔레그램 연동 테스트 (최초 실행 시 기준선 요약 메시지 1건 발송)
TELEGRAM_BOT_TOKEN="여기에_토큰" \
TELEGRAM_CHAT_ID="여기에_챗ID" \
python3 src/tracker.py
```

---

## 3. GitHub에 올려서 24시간 무료 자동 실행 + 현황판 배포하기

1. GitHub에서 새 저장소 생성 (예: `rad-job-tracker`)
   * **Public 저장소**: GitHub Actions 실행 시간 **무제한 무료** + GitHub Pages 무료 (토큰은 Secrets에 안전하게 숨겨짐)
   * **Private 저장소**: 월 2,000분 무료 (이 트래커는 1회 ~20초라 월 ~700분 정도로 무료 한도 내 충분!)
2. 이 프로젝트 폴더를 푸시:
   ```bash
   git init
   git add .
   git commit -m "feat: initial radiographer job tracker"
   git branch -M main
   git remote add origin https://github.com/<본인아이디>/rad-job-tracker.git
   git push -u origin main
   ```
3. GitHub 저장소 **Settings → Secrets and variables → Actions** 에서 등록:
   * **Repository secrets**:
     * `TELEGRAM_BOT_TOKEN`: BotFather에서 받은 토큰
     * `TELEGRAM_CHAT_ID`: 본인 Chat ID 숫자
   * **Repository variables** (선택):
     * `DASHBOARD_URL`: `https://<본인아이디>.github.io/rad-job-tracker/` (알림 하단에 현황판 버튼 추가됨)
4. **Settings → Pages**:
   * Source: `Deploy from a branch`
   * Branch: `main`, Folder: `/docs` 선택 후 Save → 1~2분 뒤 나만의 현황판 웹페이지 오픈!
5. **Actions** 탭에서 `Track Radiographer Jobs` → `Run workflow`로 즉시 첫 실행 테스트!

---

## 4. 병원 추가/수정 방법

`data/hospitals.json` 파일에 병원과 URL만 추가하면 자동으로 모니터링 및 현황판에 반영됩니다.
* `recruiter.co.kr`를 쓰는 병원은 `"adapter": "recruiter"` 와 `"host": "xxx.recruiter.co.kr"` 만 넣으면 끝납니다.
* 일반 채용 게시판은 `"adapter": "generic_html"` 과 `"list_url"` 을 넣으면 자동 파싱합니다.
