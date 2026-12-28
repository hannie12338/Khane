# 전국 방사선사 채용 실시간 트래커

전국 **제5기 상급종합병원 47개소 전체**, 주요 **2차 대학병원**, **공공·지방의료원·보훈병원**, 그리고 **전국 일반 종합병원**(60개 포털 / **87개 모니터링 대상**)의 방사선사 채용 공고를 자동 수집하는 **macOS 네이티브 앱 + 무료 텔레그램 실시간 알림 + GitHub Actions 24시간 원격 트래커**입니다.

---

## 주요 기능

- **4등급 병원 전수 수집 (87/87곳 직접 수집 · 외부 Python 패키지 0개)**
  - `상급종합(47)` → `2차대학` → `공공·의료원` → `일반종합` 순 정렬, 등급 내 확정 마감일 우선.
  - 순천향대의료원(4곳)·울산대학교병원·분당/강남차병원 등 SPA 포털까지 내부 API 직접 수집.
- **스마트 텔레그램 알림 (중복 방지 · 등급별 소리/무음 · 묶음 발송)**
  - URL + `(병원명·제목)` 이중 지문(`seen_fingerprints`)으로 재알림 차단.
  - `상급종합·2차대학`은 소리 알림, `공공·일반종합`은 무음, 다건 동시 감지 시 1통 요약 브리핑 자동 전환.
  - **마감일 변경 감지**: 기존 공고의 마감 연장·단축·조기마감 알림.
- **취준 실전 관리 기능**
  - **관심 공고(★) & 지원 단계/메모** (`관심 → 지원예정 → 지원완료 → 서류합격 → 면접`) 및 **마감 D-1 / 당일 아침 텔레그램 리마인드**.
  - **Apple 캘린더(.ics) 원클릭 추가** (마감일·마감 시각·1일 전 알림·공고 링크 포함).
  - **모달리티·조건 자동 배지** (`MR`, `CT`, `초음파`, `혈관조영`, `핵의학`, `방사선종양`, `신입`, `경력`, `전환형`, `야간·당직`).
  - **병원별 채용 이력 아카이브** (`data/history.json`)로 최근 채용 패턴 확인.

---

## 프로젝트 구조

```text
├── docs/
│   ├── index.html            # Mac 앱 & GitHub Pages 단일 통합 UI (자동 모드 감지)
│   └── jobs.json             # 최신 스캔 결과 데이터
├── src/
│   ├── adapters/             # 수집 어댑터 (platforms / hospitals / aggregators)
│   ├── native/AppMain.swift  # macOS 네이티브 WKWebView 데스크톱 앱
│   ├── classifier.py         # 방사선사 필터 · 부서/고용형태/스펙 배지 · 날짜 파싱
│   ├── config.py             # 사용자 설정 및 로컬 시크릿
│   ├── http_client.py        # 표준 라이브러리 기반 HTTP 클라이언트 (재시도·인코딩)
│   ├── notifier.py           # 텔레그램 알림 엔진 (초슬림 카드 · 묶음 · 리마인드)
│   ├── storage.py            # 원자적 JSON 저장/로드 공용 유틸
│   ├── tracker.py            # 병렬 수집 · 마감 보강 · 중복 제거 · 이력 아카이브
│   └── app_server.py         # 로컬 제어센터 HTTP API (북마크·캘린더·GitHub 동기화)
├── data/
│   ├── hospitals.json        # 60개 포털 / 87개 병원 정의
│   ├── general_hospitals.json# 일반 종합병원 분류 규칙
│   ├── settings.json         # 수집·알림 범위 설정
│   ├── bookmarks.json        # 관심 공고(★) · 지원 단계 · 메모
│   ├── history.json          # 병원별 채용 이력 아카이브
│   └── state.json            # 중복 방지 상태 및 포털 헬스
├── scripts/build_app.sh      # macOS 네이티브 .app 빌드/서명 스크립트
└── .github/workflows/track.yml # GitHub Actions 24시간 무료 자동 실행
```

---

## 빠른 실행

```bash
# 1) 드라이런 (텔레그램 미발송, docs/jobs.json + history.json 갱신)
python3 src/tracker.py --dry-run --write-docs

# 2) 로컬 Mac 제어센터 서버 직접 실행
python3 src/app_server.py

# 3) 바탕화면 Mac 네이티브 앱 재빌드 (맥북 배포: --zip 또는 --to user@macbook.local)
bash scripts/build_app.sh
bash scripts/build_app.sh --zip
bash scripts/build_app.sh --to user@macbook.local
```

## GitHub Actions 24시간 무료 알림 설정

1. GitHub 저장소 **Settings → Secrets and variables → Actions**에 등록:
   - `TELEGRAM_BOT_TOKEN`: `@BotFather`에서 발급받은 무료 봇 토큰
   - `TELEGRAM_CHAT_ID`: 본인 텔레그램 Chat ID
2. *(선택)* **Settings → Pages**에서 `main` 브랜치 `/docs` 폴더를 연결하면 웹 현황판도 자동 배포됩니다.

## 맥 두 대로 개발하기

- 프로젝트 위치는 두 맥 모두 `~/Developer/rad-job-tracker`. 아이클라우드 폴더에는 두지 않는다.
- 자동 수집·알림(`scripts/kr_auto.py`, `scripts/kr_sync.sh`, 설정의 자동 수집 켜기)은 `data/collector.flag` 파일이 있는 맥(맥미니)에서만 돈다. 맥북에는 만들지 않는다.
- 맥북 처음 받기: `git clone --depth 1 https://github.com/hannie12338/Khane.git ~/Developer/rad-job-tracker`
- 고치기 전에 `git pull`, 끝나면 `git push`. 한 번에 한 맥에서만 고친다.

## 화면 코드 위치

- `docs/index.html` : 레이아웃·스타일·공통 유틸·부팅
- `docs/js/sync.js` : 맥·폰 동기화 (비공개 Gist)
- `docs/js/apps.js` : 지원 현황 (`initApps()`)
- `docs/js/jobs.js` : 공고 목록·지도·필터·별표 (`initJobs()`)
- `docs/js/intel.js` : 병원 정보·상세 시트·조감도·사진/로고 캐시 (`initIntel()`)
- `docs/js/sim.js` : 서류 통과 추정 시뮬레이터 (`initSim()`)
- `docs/js/prep.js` : 취준 가이드·중복지원 충돌 검사 (`initPrep()`)
- `docs/js/alt.js` : 공공·타직종·해외 이민·자격 진단 (`initAlt()`)

각 기능을 고칠 때는 `index.html`에 다시 만들지 말고 해당 `docs/js/` 파일을 고친다.
