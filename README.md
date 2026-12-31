# 📈 Stock Platform (주식 스냅샷 · 기술적 신호 · 모의투자 웹앱)

한국(KOSPI·KOSDAQ)·미국(NYSE·NASDAQ) **221종목**(국내 101 + 미국 120)의 기술적 지표·다중 팩터 점수·수급·공시를 GitHub Actions가 평일 장중 30분마다 JSON 스냅샷으로 만들고, **GitHub Pages 정적 웹앱**(`docs/`)과 NAS `n8n` 알림이 함께 읽는 통합 주식 분석 플랫폼입니다.

- 웹: <https://hyosungkwon.github.io/stock-platform/> — 탭 4개(요약·관심·종목·모의투자) + 내 관심종목/내 모의투자/텔레그램 봇 개인화(localStorage)
- 파이프라인: `scripts/build_snapshot.py` → `docs/data/*.json` → GitHub Actions 커밋 → Pages 자동 배포
- 2026-12-31 P1 정리에서 쓰지 않던 레거시 Streamlit 앱(`main.py`·`views/`·`data/`·`ai_trader_daemon.py` 등)을 삭제했습니다. 지금 운영 코드는 `core/`·`scripts/`·`hub/`·`utils/indicators.py`·`utils/llm.py`·`docs/`뿐입니다.

## 🗺️ 로드맵 — 인터넷 웹앱 · NAS 통합

이 앱을 ① 폰에서 열리는 인터넷 웹페이지(**GitHub Pages 정적 웹 + JSON 스냅샷**)로 넓히고, ② 시놀로지 NAS `n8n` 실시간 알림과 기술적 지표를 하나로 맞추고, ③ `SweetHome`(부동산)과 합쳐 **총자산·내집마련 준비도**를 관리하는 4단계 계획은 **[`archive/ROADMAP_NAS_WEB.md`](archive/ROADMAP_NAS_WEB.md)** 에 정리되어 있습니다(완료 기록 · 참고용).

> 🌐 **웹 버전 (GitHub Pages)**: [https://hyosungkwon.github.io/stock-platform/](https://hyosungkwon.github.io/stock-platform/) — 평일 장중 30분마다(장전 07:37 · 장중 09:07~14:37 · 마감 15:47 KST) GitHub Actions가 갱신하며, 공개 페이지에는 지표·신호·가상 모의투자(L1)만 올리고 실제 보유·자산 금액(L2)은 공개하지 않습니다.

## 🔗 관련 앱 (상단 아이콘 · 푸터에서 이동)

| 앱 | 주소 | 역할 |
|---|---|---|
| 🧩 앱 모음(포털) | <https://hyosungkwon.github.io/> | 만든 페이지를 한곳에서 골라 들어가는 허브 |
| 🏠 SweetHome | <https://hyosungkwon.github.io/sweethome/> | 성남·용인 아파트 실거래 분석 · 예측 |
| 🎮 mind-arena | <https://hyosungkwon.github.io/mind-arena/> | 두뇌·심리전 게임 아케이드 |
| 🗺️ land-rpg | <https://hyosungkwon.github.io/land-rpg/> | 부동산 통합 방치형 RPG |

> 상단 링크는 `docs/index.html`의 `.app-links`(600px 이하에서는 아이콘만), 푸터는 `.footer-app-links`입니다. 모바일 하단 탭바는 **요약·관심·종목·모의투자 4개**입니다.

## 주요 기능

- **📋 요약 탭**: ⚡ 오늘 확인할 액션(보유 익절·손절 근접 최우선) → 지금 시장(지수·흐름·분포) → 지금 살 만한 후보(🇰🇷 국내 기본 / 🇺🇸 미국) → 오늘 이슈(관심 종목 공시·수급·왜 움직였나) → 섹터 히트맵·신호 상위 TOP 10 → 검증·통계(접힘) → AI 브리핑·3관점 요약(접힘)
- **🎯 관심 탭**: 감시 종목 카드(기본 6장 · 점수·RSI·ATR·수급 배지 · 1차 매수선 거리) + 필터/정렬 + 내 관심종목(localStorage)
- **📊 종목 탭**: 221종목(🇰🇷 101 · 🇺🇸 120) 검색·필터·정렬, 종목 상세(차트·다중 팩터 6요인·수급·공시·뉴스·검증·백테스트 아코디언)
- **🎮 모의투자 탭**: 🏆 공식 자동 모의투자(GitHub Actions 정산 · 매매일지·리스크 점검) + 🙋 내 모의투자(localStorage 가상 계좌)
- **🤖 AI 분석**: Gemini(기본 `gemini-3.6-flash`, `LLM_PROVIDER=gemini`) 시장 브리핑·종목 코멘트·3관점 토론(실패 시 규칙 기반 폴백)
- **📡 n8n 알림**: `watchlist.json` 실시간 매수선·익절·손절 알림, 모의투자 체결·주간·월간 리포트 (`docs/n8n/`)

## 기술 스택

- **Frontend**: 정적 HTML/CSS + 바닐라 JS ES 모듈(`docs/app.js` · `docs/js/*.js`) + Chart.js, PWA Service Worker
- **Pipeline**: Python 3.12 · yfinance · pandas · numpy · requests · GitHub Actions
- **AI**: Gemini REST API (`utils/llm.py`), 규칙 기반 폴백
- **NAS**: `hub/` FastAPI 경량 허브(DS920+ Docker), `n8n` 워크플로(텔레그램 `@Stock_Kwonbot`)

## 프로젝트 구조

```text
stock-platform/
├── config.py                    # 종목 후보군, 매핑, 환경변수 설정
├── universe.json                # 221종목 유니버스 SSOT (국내 101 · 미국 120)
├── watchlist.json               # 감시 종목 기준선 (22종목: 기존 17 + LG·CJ제일제당·오리온·위메이드·SK바이오팜 · 웹 PAT 직접 편집 지원)
├── sim_config.json              # 모의투자 전략·상한(max_order_krw)·초기화 토큰 설정 (웹 PAT 직접 저장 지원)
├── sim_orders.json              # 모의투자 수동 주문 큐 입력 (텔레그램·웹 적재 → Actions 정산, 선택)
├── config/krx_holidays.json     # KRX 휴장일 (2026~2027)
├── core/                        # 계산·스냅샷·다중팩터(mf_v1)·주문엔진·리스크·매매일지·성적표 계층
├── scripts/                     # build_snapshot.py · build_investor_flow.py · build_event_alerts.py · build_macro.py · backtest_*.py · validate_snapshot.py · reset_sim.py · update_watchlist_buyline.py 등
├── hub/                         # 시놀로지 NAS 24시간 경량 FastAPI 허브 (SweetHome × 총자산) — 유지
├── utils/                       # indicators.py(기술적 지표 SSOT) · llm.py(Gemini/Ollama) 만 남김
├── docs/                        # GitHub Pages 정적 웹앱(app.js + js/*.js ES 모듈)
│   ├── data/                    # 스냅샷 JSON (signals.json · sim.json · macro.json 등)
│   └── n8n/                     # n8n 워크플로 JSON·설명
├── archive/                     # 완료된 단계 일지 (구 GEMINI_NEXT_TASKS·ROADMAP_NAS_WEB · Pages 미공개)
├── tests/                       # pytest 단위·계약 테스트
├── .github/workflows/           # snapshot.yml · buyline-auto.yml · ci.yml
├── .env.example                 # 환경변수 설정 템플릿 (기본 LLM_PROVIDER=gemini)
├── requirements-snapshot.txt    # Actions 스냅샷 경량 의존성
└── requirements-nas.txt         # NAS 경량판 의존성
```

## 시작하기

### 1. 가상환경 생성 및 패키지 설치

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements-snapshot.txt
pip install pytest fastapi httpx   # 테스트·hub
```

### 2. 환경변수 설정

`.env.example`을 `.env`로 복사한 뒤 필요한 값을 입력합니다(운영 기본 LLM은 Gemini).

```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=여기에_GEMINI_API_KEY_입력
GEMINI_MODEL=gemini-3.6-flash
```

### 3. 실행

**정적 웹 스냅샷 생성 및 로컬 미리보기 (운영과 같은 방식)**
```bash
python scripts/build_snapshot.py --out docs/data
python scripts/validate_snapshot.py --dir docs/data
python -m http.server -d docs 8000
```

**테스트**
```bash
pytest -q tests
python scripts/check_es_modules.py
```

## 📈 매수선 자동 재세팅 — 평일 09:15 KST ATR 자동 갱신 (2026-12-23)

- **자동화 (`scripts/update_watchlist_buyline.py` · `.github/workflows/buyline-auto.yml` · `config/krx_holidays.json`)**: 평일 09:15 KST GitHub Actions가 `watchlist.json` 전 종목의 현재가(네이버 금융 실시간, 실패 시 yfinance 폴백)와 `docs/data/signals.json`의 `daily.snapshot.atr_ratio`(당일·90분 이내일 때만, 아니면 OHLCV ATR14 폴백)로 `buy1 = 현재가×(1−max(0.5×ATR, 1.2%))`·`buy2 = 현재가×(1−max(1.0×ATR, 2.5%))`를 KRX 2023 호가 단위로 내림해 갱신합니다. `tp_pct`·`sl_pct`·나머지 필드와 순서는 그대로 보존합니다.
- **가드·안전장치**: 시초가 전일 종가 대비 `+2%` 이상 갭상승(`GAP_GUARD_PCT` · `chase_guard`)이면 `buy1` 상향만 금지합니다. 휴장일(`config/krx_holidays.json`, 2026~2027 KRX 휴장일)은 exit 0 무쓰기, 조회·ATR 실패 종목은 기존 값 보존하고 실패가 30%를 넘으면 exit 1 무쓰기, `--dry-run`은 파일을 쓰지 않습니다.
- **로그·검증**: 변경 시 `logs/buyline_auto/YYYY-MM-DD.json`(종목별 price·atr_ratio·gap_open_pct·chase_guard·before/after·action·reason)과 Actions Job Summary 표를 남기며, `tests/test_phase20_buyline_auto.py`가 계산·불변식·가드·휴장일·30% 룰을 고정합니다.

## 🧭 Phase 17 — 몬테카를로 목표·손절 도달 확률 · 핵심 종목 3관점 AI 토론 · RSI-2 눌림목 신호 (17-A·17-B·17-C 완료 · 2026-12-14)

- **① 몬테카를로 목표·손절 도달 확률 (`core/montecarlo.py` · `docs/data/montecarlo.json` · `docs/js/montecarlo.js`)**: 관심 22종목 ∪ 모의보유(최대 25종목)의 최근 60거래일 로그수익률(종가 61개) 기반 GBM 10,000경로 × 20거래일 일 단위 first-touch 시뮬레이션(동시 도달 시 손절 보수 집계, `mu` ±0.2% 클립, `sigma<0.0005`·표본 부족·방향 오류 시 `null + reason`)을 신규 네트워크 호출 0으로 산출합니다(`14.7 KB < 40 KB`). 관심 카드 `wl-row-3` 아래 1줄 배지(390px 카드 높이 증가 `+15.4px ≤ 20px`)·관심 하단 면책 문구·종목 상세 `#mc-details` summary 배지("서버 10,000회") 및 `#mc-server-probs` 2칸 지표를 표시하며, 기존 브라우저 200경로 시뮬레이터와 라벨을 분리했습니다. 테스트 `tests/test_phase17_montecarlo.py` 10건.
- **② 핵심 종목 3관점 AI 토론 (`scripts/build_ai_debate.py` · `docs/data/ai_debate.json` · `docs/js/ai.js`)**: 관심 ∪ 모의보유 중 `final_score` 최대·최소·보유 비중 최대(중복 제거 후 `|final_score|` 차순위) 최대 3종목을 선정해 종목당 LLM 1회(하루 최대 3콜, `sha256` 캐시, 한도·오류·키 부재 시 규칙 기반 폴백 `source:"rule"`, 항상 `exit 0`)로 강세·약세(매도 논리)·리스크(손절선 타당성)·블라인드 점수를 생성합니다(`3.1 KB < 40 KB`). 요약 탭 `#ai-debate-section`과 종목 상세 접이식 `#detail-debate-card`(선정 종목만)에 표시하며 `.github/workflows/snapshot.yml`에 스텝 1개를 배선했습니다. 테스트 `tests/test_phase17_ai_debate.py` 8건.
- **③ 래리 코너스 RSI-2 눌림목 신호 · 한국장 10년 백테스트 (`core/rsi2.py` · `scripts/backtest_rsi2.py` · `docs/data/rsi2_signals.json` · `docs/data/rsi2_backtest.json` · `docs/js/rsi2.js`)**: 국내(KR) 101종목 대상 200일선 위 + `RSI(2) ≤ 10` 눌림목 신호를 기존 차트 종가(신규 네트워크 0)로 산출합니다(`10.8 KB < 20 KB`, 미국 종목 제외). 10년 일봉 백테스트(`101/101종목 · 14,070건 · 승률 60.2% · 평균 -0.08% · MDD -13.5% · 평균 보유 3.0일 · 8.0 KB < 40 KB`)를 실측해 요약 탭 `#rsi2-backtest-section`에 표시하고, 관심 카드 `.wl-rsi2-line`(390px 카드 높이 증가 `+17px ≤ 18px`)·종목 탭 `📉 RSI-2` 필터 칩 및 `RSI-2 낮은순` 정렬·종목 상세 `#detail-rsi2-card`를 추가했습니다. 테스트 `tests/test_phase17_rsi2.py` 12건.

## 🧮 최적화 · P1 보강 — 누적 실현손익 분리 · 서비스워커 캐시 자동 갱신 (2026-12-11)

- **① 전체 원장 기준 누적 실현손익 (`core/snapshot.py` · `core/journal.py` · `docs/js/sim.js`)**: 스냅샷 `trades[]`는 최근 60건만 남기므로 `sim.stats`(승률·평균·실현손익)도 창 기준이었고, 청산이 60건을 넘으면 누적 실현손익이 원장과 벌어질 수 있었습니다. 이제 `stats.closed_trades_total`(전체 청산 건수)·`stats.realized_pnl_krw_total`(전체 원장 실현손익)을 이전 스냅샷의 누적값 + 이번 틱 신규 매도(자동·수동 주문)로 이어 계산하고, `stats.window`(`trades_max`·`closed_trades`·`truncated`)로 창과 누적을 구분합니다. `sim_history`의 실현손익과 매매일지 요약(`closed_trades_total`·`realized_pnl_krw_total`·`window_truncated`)도 누적 기준이며, 화면은 누적값을 쓰고 승률·평균에는 "최근 60건 창 기준"을 병기합니다. 테스트 `tests/test_phase18_sim_ledger_totals.py` 4건.
- **② 서비스워커 캐시 자동 갱신 (`docs/sw.js` · `docs/app.js` · `scripts/bump_sw_cache.py`)**: `SW_VERSION`을 캐시 이름에 넣고(이번 배포에서 `2026-12-11a`), 셸 문서·코드(`index.html`·`app.js`·`style.css`)는 Network-First로 바꿔 온라인에서는 배포 즉시 새 코드를 받도록 했습니다. 등록은 `{ updateViaCache: 'none' }` + 새 워커 활성화 시 1회 새로고침. 코드 배포 시 `python scripts/bump_sw_cache.py`로 버전을 올립니다(`--check`로 현재 버전 확인). 테스트 `tests/test_phase13_pwa.py`에 캐시 버전·Network-First·등록 옵션 검증 추가.
- **③ P1/P2 UI 계약 고정 (`tests/test_phase19_ui_contracts.py`)**: `📍 가격선 근접` 배지(신호 등급과 별개)·`.chip-row` 가로 스크롤 페이드·차트 X축 연도 표기·실현손익 누적값 사용을 회귀 테스트로 고정했습니다.

## 🧭 Phase 16 — 포트폴리오 리스크·리밸런싱 · 신호 점수 캘리브레이션 (16-A·16-B 완료 · 2026-12-10)

- **① 리스크·리밸런싱 대시보드 (`core/risk.py` · `docs/data/risk.json` · `docs/js/risk.js`)**: `sim.json`·`signals.json`·`detail/*.json`·`charts/*.json`을 읽기 전용으로 소비해 현금/주식·시장(KR/US)·통화(KRW/USD 환산)·섹터 비중과 HHI 집중도, 집중 경고(최대 5건: `SINGLE`/`SECTOR`/`CURRENCY`/`CASH_LOW`), 최근 60종가 연율 변동성·공통 30거래일 공분산 기반 포트폴리오 변동성(`series` 없으면 `null`, 추정 금지), 60일 피어슨 고상관(`|ρ| ≥ 0.7`, 상위 3쌍), 손절 이격·1회 리스크 예산(허용 수량 `room`/`over`/`unknown`), 동일가중 리밸런싱 제안(현금 줄 포함, 3% 이상 괴리 최대 3건, 자동 주문 생성 금지)을 산출합니다.
- **② 신호 점수 캘리브레이션·종목 신뢰 등급 (`core/signal_perf.py` · `docs/js/calibration.js` · `docs/n8n/n8n-weekly-performance-report.json`)**: 이미 채점된 `signal_performance.json` 레코드를 replay 재실행 없이 접어 `by_score`(5/6/7/8+ 버킷 × 5/10/20일 적중률·평균수익·초과수익, 표본 5건 미만 `null`), `by_ticker`(count 상위 40종목·5일 신뢰 등급 `A`/`B`/`C`/`null`), `calibration_meta`(단조 증가 `monotonic` 판정)를 기존 키 불변으로 추가합니다. 요약 탭 `#buyline-backtest-section` 아래 `#calibration-section`(4버킷 카드 390px 1열·5/10/20일 로컬 토글·1줄 판정)과 종목 상세 `#detail-reliability-badge`에 표시하며, 주간 성과 리포트 n8n 본문에 점수 6 vs 5 비교 1줄을 추가했습니다(`by_score` 부재 시 생략).
- **배선·검증·웹 UI**: `core/snapshot.py`가 `sim_journal.json` 직후 신규 네트워크 호출 없이 `risk.json`(2.7 KB < 40 KB)을 생성하고 `meta.json` `files[]`에 등록하며, `scripts/validate_snapshot.py`의 `_validate_risk()`·`_validate_signal_performance()`(신규 키 선택 검사, 하위 호환)가 구조·비중 합·표본 부족 `null` 불변식을 검증합니다. 모의투자 요약 탭 `#risk-section`·요약 탭 `#calibration-section`·종목 상세 `#detail-reliability-badge` 모두 데이터 부재 시 콘솔 에러 0으로 숨깁니다.

## 🔬 Phase 15 — 매수선 규칙 워크포워드 백테스트 · 모의투자 FIFO 매매일지/월별 리포트 (2026-12-09)

- **① 매수선 규칙 워크포워드 백테스트 (`scripts/backtest_buyline.py` · `docs/data/buyline_backtest.json`)**: 상위 60종목 360봉(워밍업 120 · 검증 240 · 학습 60/검증 40)에서 매 거래일 `iloc[:i+1]`만으로 `recommend_levels()`(import 단일 원천)와 `mf_v1` 점수를 산출해 look-ahead 0으로 1·2차 매수선 지정가 진입·손절 우선·20거래일 시간청산·수수료/세금 성과를 측정합니다. 12조합(`MA 20/60 × ATR 1.0/1.5/2.0 × 최소점수 5/6`) 민감도 표에서 `train` 기준으로만 선택해 `test`에 적용하며, 요약 탭 `#buyline-backtest-section`(3열 카드형 민감도 모달 포함)과 종목 상세 `#detail-buyline-card`에 표시합니다.
- **② 모의투자 FIFO 매매일지 · 월별 손익/승률 리포트 (`core/journal.py` · `docs/data/sim_journal.json` · `docs/js/journal.js`)**: `sim.json` 체결 원장을 읽기 전용으로 FIFO 라운드트립 매칭(부분매도·세후 수익률·보유/청산 분리)해 월별 손익·승률·전월 대비 월 수익률(%p)·KOSPI 대비 초과수익을 생성하고, 모의투자 탭 `#sim-journal-section`에서 4 KPI·최근 6개월 칩·손익 필터/정렬·UTF-8 BOM CSV 내보내기를 제공합니다.
- **③ 월간 손익 텔레그램 리포트 (`docs/n8n/n8n-sim-monthly-report.json`)**: 매월 1일 08:30 KST(`30 8 1 * *`)에 `sim_journal.json`만 읽어 지난달 결산 요약을 발송하며, 청산 0건인 달은 발송을 생략합니다(NAS n8n Import·Active는 사용자 몫).

## 📊 Phase 14 — 섹터 편중 실데이터 연동 · 금요일 주간 성과 자동 리포트 (2026-12-09)

- **`signals.json` 섹터 필드 포함 (`core/snapshot.py`)**: `universe.json`·`get_ticker_sector()`의 실제 섹터명(`반도체`, `바이오`, `방산`, `빅테크` 등)을 각 종목에 경량 포함해 모의투자 포트폴리오 진단 카드에서 실제 섹터별 비중과 50% 초과 편중 경고가 동작합니다.
- **금요일 18:30 주간 성과 리포트 (`docs/n8n/n8n-weekly-performance-report.json`)**: 매주 금요일 `signal_performance.json`과 `sim.json`을 읽어 5·10·20거래일 신호 적중률·벤치마크 초과수익·모의투자 총자산/보유 현황을 `@Stock_Kwonbot`으로 자동 발송합니다.

## 🚀 Phase 13 — NAS 정각 디스패처 · 신호 적중률 성적표 · 종목 비교/진단 · 액션 피드/뉴스 · PWA (2026-12-09)

- **① NAS n8n 정각 스냅샷 트리거 (`docs/n8n/n8n-snapshot-dispatcher.json`)**: 평일 장전(07:07·07:37)·장중(09:07~15:37) 30분 주기로 `GET runs?per_page=1` 실행 중 여부를 확인한 뒤 `snapshot.yml` `workflow_dispatch`를 호출(정기 204는 무음, 실패/수동 테스트만 `@Stock_Kwonbot` 알림).
- **② 신호·추천 매수선 사후 적중률 성적표 (`core/signal_perf.py` · `docs/data/signal_performance.json`)**: 매 스냅샷마다 상위 매수신호(≥5점)·매수선 도달 종목을 누적 기록해 5·10·20거래일 사후 수익률과 벤치마크 대비 초과수익을 자동 채점하고 요약 탭 성적표 카드로 표시합니다(초기에는 최근 60거래일 리플레이 시드로 빈 화면 없이 시작).
- **③ 2~3종목 나란히 비교 & 포트폴리오 편중·상관관계 진단 (`docs/js/compare.js` · `compare_core.js`)**: 종목 상세 `[⚖ 비교]`로 최대 3종목을 담아 1년 정규화 수익률(0% 출발) 차트·핵심 지표 비교표를 확인하고, 공식/내 모의투자 탭에서 KR/US 비중·섹터 편중·보유 종목 1년 상관계수 상위를 진단합니다.
- **④ 오늘 확인할 액션 피드 & 종목별 최신 뉴스 (`core/news.py`)**: 요약 탭 상단에 매수선 도달/근접·보유 익절/손절 근접·강세 돌파를 최대 5건 자동 큐레이션하며, 우선 종목의 `detail/<코드>.json`에 6시간 TTL 캐시로 공개 뉴스 헤드라인 3건을 경량 첨부합니다.
- **⑤ PWA 홈 화면 앱 설치 & 오프라인 캐시 (`docs/manifest.json` · `docs/sw.js` · `docs/icons/`)**: 앱 셸은 Stale-While-Revalidate, `docs/data/*.json`은 Network-First + 오프라인 폴백, 외부 API(GitHub/Telegram/Gemini)는 Network-Only로 분리했습니다.

## 🔍 Phase 12 — 장중 크론 게이트 · `--bars 180` · Impeccable UI 다듬기 (2026-12-08)

- **장중 크론 2줄 축소 + KST `gate` job (`.github/workflows/snapshot.yml`)**: 평일 장전/장중 외 지연 실행을 10초 내 스킵하고, 백테스트 스텝을 `--bars 180 --split 0.6`으로 확대했습니다. 요약 탭·상단 바는 장중 40분 초과 시 `장중 갱신 지연 N분`, 마감 후에는 `마감 후 갱신`을 정직하게 표시합니다.
- **Impeccable UI 68→0 (`npx impeccable detect`)**: `--text-dim` WCAG AA 대비 상향(`#8598b0`), 기능 텍스트 11px·본문/힌트 12px 하한, AI 카드 보라 그라디언트·게이지 글로우·`side-tab`·중첩 카드·`transition: all` 제거, 404 콘솔 에러 0을 달성했습니다.

## 🙋 Phase 11 — 다중 사용자화: 내 관심종목 · 내 모의투자 · 내 텔레그램 봇 · n8n JSON 내보내기 (2026-12-08)

로그인·GitHub 토큰 없이 **방문자마다 자기 것**을 쓰는 방식(방식 A)입니다. 모든 개인 데이터는 그 사람 브라우저의 `localStorage`에만 저장되고 서버·공개 JSON으로 가지 않습니다.

- **① 내 관심종목 & 매수선 (`docs/js/personal.js` · `state.js`)**: 관심 탭 `＋ 내 종목`에서 221종목 유니버스를 검색해 추가하고 1차/2차 매수선·보유 표시를 행 안에서 바로 고칩니다(최대 50종목). 첫 방문은 저장소 `watchlist.json`(22종목)을 기본 시드로 쓰고, 수정하는 순간 `내 맞춤 목록 사용 중` 배지 + `기본 목록으로 초기화` 버튼이 나타납니다. 관심 탭 카드·종목 탭 `🎯 감시` 필터·상세의 감시 바가 모두 내 목록을 따릅니다.
- **② 내 모의투자 (localStorage 개인 계좌)**: 모의투자 탭 상단 토글 `🏆 공식 자동` / `🙋 내 모의투자`. 공식 `sim.json`(GitHub Actions 정기 정산)은 **벤치마크로 그대로** 두고, 내 계좌는 시드(기본 1,000만 원, 자유 설정) · 221종목 현재가 기준 가상 매수/매도 · 평가손익·수익률·보유내역·거래이력을 브라우저에 기록하며 공식 수익률과 나란히 비교(`내 계좌 +x.xx%p`)합니다. 비용은 공식과 같은 토스증권 기준(수수료 0.015% · 국내 매도 거래세 0.20%)이고, 미국 종목은 `sim.json`의 `usdkrw`로 원화 환산합니다.
- **③ 내 텔레그램 봇 + 맞춤 n8n JSON**: `내 설정` 모달에서 내 봇 토큰·Chat ID를 저장하고 `테스트 알림 발송`으로 `api.telegram.org` 직접 호출(401·chat not found·403 차단 등 원인별 한국어 안내)을 확인합니다. `n8n 워크플로 JSON`은 **내 관심종목·매수선 + 토큰/Chat ID가 주입된** 파일을 원클릭 다운로드/클립보드 복사로 만들고(토큰 미입력 시 자리표시자), 국내 종목을 10분마다 네이버 현재가로 확인해 매수선 도달 시 텔레그램으로 보냅니다. 예시는 [`docs/n8n/n8n-personal-buyline-sample.json`](docs/n8n/n8n-personal-buyline-sample.json).
- **④ 백업·복원·초기화**: 관심종목 + 내 모의투자 + 봇 설정을 JSON 한 장으로 내보내고 불러오며, `전체 초기화`로 이 브라우저의 개인 데이터를 지웁니다(서버 `watchlist.json`·`sim.json`은 건드리지 않음).
- **검증**: 순수 로직을 `docs/js/personal_core.js`로 분리해 node로 직접 실행하는 단위 테스트(`tests/test_phase11_personal.py`, 7건 — 매수/매도·수수료·거래세·환율·평가손익·상한·검색·봇 검증·n8n JSON·백업 라운드트립)와 `index.html` id 정합성 검사를 추가했습니다. 기존 관리자용 `watchlist.json` 커밋(PAT) 모달은 `고급: 서버`로 분리해 그대로 유지합니다.

## 🧠 P2 — 추천 엔진 v2 · 수급/DART 결합 · 감시 22종목 · 모의투자 규칙 (2026-12-31)

- **스코어 모델 v2(`docs/data/score_model.json` version 2, model id `mf_v1` 유지)**: 가중치 risk 10→15%·volume 20→15%(합 100%). 종합점수(0~100) 보정 — `RSI ≥ 70 → −6`, `RSI ≥ 75 → −10`, `ATR(스냅샷) 1.2~2.2% → +8`, `ATR ≥ 3.5% → −10`, `vol_ratio < 0.6 → −4`, `KOSPI 20일선 하회(KR) → −5`, 수급(기관 streak ≥3 또는 기관·외인 5일 동반 순매수 `+4` / 둘 다 ≤ −2 `−5`), DART 공시 키워드(긍정 `+3`·부정 `−5`, 중복 캡). 모든 수치·키워드는 설정 파일과 `core/dart.py` 사전에 있습니다.
- **ATR 정의**: 스냅샷 신호·risk 요인·Buyline 자동 세팅은 `utils.indicators.calculate_atr`(2일 종가 레인지 14일 평균, "스냅샷 ATR(간이)")로 통일하고, `scripts/backtest_buyline.py` 의 점수용 `atr_ratio` 도 같은 정의(`calculate_atr_series`)를 쓰도록 맞췄습니다(예전에는 TR14 를 써서 백테스트와 실운영 점수 척도가 달랐음). 추천선(목표/손절)의 `ATR 14일(TR)` 표기와는 화면에서 이름으로 구분합니다.
- **오늘의 추천 TOP 3(`core/recommend.py` → `docs/data/market.json` 의 `top_picks`)**: `final_score ≥ 5 · RSI < 70 · vol_ratio ≥ 0.6 · ATR ≤ 3.5% · falling_knife/fake_rebound/overheated 제외 · 같은 섹터 1종목 캡 · 갭 +2% 이상은 '추천 대기'` → 보정 composite 순, 사유 한 줄 자동 생성. 국내 기본/미국 별도(`kr`/`us`). 약세장 문턱 상향은 `score_model.json` `weak_market_min_composite` 옵션(기본 75 = final 5 그대로).
- **시초 갭 가드**: `signals.json` 에 `gap_open_pct`(전일 종가 대비 시초 갭 %, 결측 시 null) · `chase_gap_guard`(≥ +2%) · `as_of` 추가. 모의투자는 `max_gap_open_pct 2.0` 으로 신규 진입을 보류합니다.
- **수급 수집 확장(`scripts/build_investor_flow.py`)**: 감시 22종 ∪ 국내 점수 상위 30종(최대 ~52콜/일, 0.3초 간격, 하루 1회 멱등).
- **감시 22종목(1B)**: 기존 17종 유지 + `LG(003550)` `CJ제일제당(097950)` `오리온(271560)` `위메이드(112040)` `SK바이오팜(326030)`.
- **모의투자 규칙 3A(`sim_config.json`)**: `min_rr 1.0` · `max_rsi 70`(과열 진입 보류) · `max_gap_open_pct 2.0` · `trailing_stop_pct 6.0`(고점 대비 −6%, 고점 수익 +6% 이상일 때 가동해 최소 본전 보호).
- **성적표(`core/signal_perf.py`)**: KRX 휴장일(`config/krx_holidays.json`)에는 journal 을 새로 기록하지 않고, 기존 휴장일(12-25·12-31) 중복 항목은 불러올 때 정리합니다. 하루 1종목 추천(국내 1순위)은 `source="daily_pick"` 으로 별도 채점해 `by_source` 에 나란히 표시합니다.
- **3관점 토론 LLM 수정**: `build_ai_debate.py` 가 `llm.generate(max_tokens=450)` 을 넘기는데 `utils/llm.py` 에 인자가 없어 TypeError → 규칙 폴백으로 떨어지던 원인을 고치고(`max_tokens` 추가), 파싱 실패 로그를 남기게 했습니다.

## 🌍 Phase 10 — 유니버스 확장(국내 101 + 미국 99 = 221종목) · 지연 로딩 데이터 분리 (2026-12-07)

- **유니버스 SSOT `universe.json`**: 국내 101 + 미국 99 = **221종목**(대형주·2차전지·바이오·방산·조선·반도체장비·엔터 + 미국 빅테크/반도체/AI/헬스케어/금융/배당/ETF)을 파일 하나로 관리합니다. `universe.json.max_tickers`가 종목 수의 단일 기준이고, `.github/workflows/snapshot.yml`의 레거시 `--max-tickers 35`는 이 값이 있으면 무시됩니다(로그에 남김).
- **배치 시세 조회 `fetch_ohlcv_batch`**: 종목당 1회씩 `yf.download` 하던 방식을 40종목 청크 배치로 바꿔 **221종목 OHLCV를 약 12초**에 받습니다(실패 종목은 단건 1회 폴백). 전체 파이프라인 실측: 백테스트 **23.6초** + 스냅샷 **26초**(네트워크 포함) — 30분 주기 스케줄과 월 2,000분 한도에 여유가 있습니다.
- **초기 로딩 절감(지연 로딩 3분할)**: 목록용 `signals.json`은 221종목 **175KB**(이전 35종목 132KB), `charts.json`은 매니페스트 10KB로 줄이고 무거운 필드는 종목을 열 때만 받습니다 — `detail/<코드>.json`(요인·근거·전체 스냅샷) · `charts/<코드>.json`(1년 일봉) · `bt/<코드>.json`(전략 백테스트). 첫 화면 데이터가 오히려 가벼워졌습니다.
- **웹 UI**: 종목 탭 상단에 **시장 구분(전체/🇰🇷 국내/🇺🇸 미국)** 세그먼트와 종목 수, 목록 **40개 단위 더 보기**(200행 렌더 부담 제거), 요약 탭에 **국내·미국 장 상태 시계**(`🟢 🇰🇷 장중 · 09:00~15:30 | ⚫ 🇺🇸 개장 전 · 23:30~06:00 KST`, 서머타임 자동 반영), 원화(₩)/달러($) 표기는 기존 `fmtPrice` 그대로 종목별 통화로 표시합니다.
- **n8n 호환**: `signals.json` 목록에는 NAS 알림·챗봇이 읽는 `final_score`·`composite`·`factors(점수·가중치)`·`daily.snapshot(rsi·stoch_k·bb_lower·price·vol_ratio·breakout_52w)`·`risk_reward.rr`·`signals[0]`을 유지했습니다(근거 문장 전체·요인 notes는 `detail/`로 이동).

## 🧪 Phase 9 — 실사용 안정화 · 백테스트 검증 구간 · 주문 안전장치 · 콜드 스타트 UI (2026-12-07)

- **ES 모듈 회귀 방지 (`scripts/check_es_modules.py`)**: `docs/app.js` + `docs/js/*.js` 12개 모듈을 ① `node --check`(ESM으로 임시 복사) ② import 그래프 **순환 참조 0** ③ 다른 모듈이 import한 이름의 **export 존재** ④ `index.html` 로컬 자산 존재로 자동 점검합니다. 커밋 전 필수: `python scripts/check_es_modules.py` → `ES MODULE CHECK PASSED`.
- **전략 백테스트 검증 구간·벤치마크 (`--split 0.6` · `bench_pct` · `excess_pct` · `test_win_rate_pct`)**: 전체 구간을 앞 60%(학습)/뒤 40%(검증)로 나눠 두 블록 승률을 함께 내고(과최적화 가시화), 같은 검증 구간의 KOSPI·S&P 500 수익률과 초과수익을 붙였습니다. `confidence` 규칙은 **10건↑ 보통 · 5~9 낮음 · 5건 미만 표본 부족**(추천선은 그대로 계산하되 `recommended.confidence`는 `낮음`)으로 고정했고, 종목 상세 백테스트 카드에 `🧪 검증 승률·지수 대비` 1줄을 추가했습니다.
- **주문 안전장치 마감 (§9.5)**: 웹 주문 모달이 예상 금액이 1회 상한(`sim.json`의 `strategy.max_order_krw`, 하드코딩 없음)을 넘으면 `⚠️ 1회 주문 상한 초과`를 미리 띄우고 `[가상 주문 접수]`를 비활성화하며, API로 우회해도 `core/orders.py`가 `ORDER_EXCEEDS_MAX`로 거절합니다. 거절 5종(`INSUFFICIENT_CASH`·`QTY_EXCEEDS_POSITION`·`PRICE_OUT_OF_RANGE`·`ORDER_EXCEEDS_MAX`·`EXPIRED`)은 원문 코드 + 한국어 1줄로 통일해 화면·주문 로그에 표시합니다.
- **콜드 스타트·신선도 UI**: 보유 0종목일 때 자산 구성 도넛을 150px로 줄이고 가운데에 `현금 100%`를 표시하며(거대한 빈 링 제거), 자산 곡선은 `자산 곡선 대기 중 · 다음 정산 12.07 07:37 KST`처럼 다음 슬롯을 안내합니다. **"다음 갱신"을 생성시각+30분으로 계산하던 버그를 고쳤습니다** — 이제 `snapshot.yml`의 실제 KST 슬롯(07:37 · 09:07~14:37 30분 · 15:07/15:47) 중 다음 시각을 쓰고, 상단 표시는 `장 시작 전 / 장중(다음 HH:MM) / 장 마감 / 주말 휴장`으로 구분합니다.
- **일일 AI 브리핑 1회 제한 가시화**: `scripts/build_ai_brief.py`가 Actions 로그에 `ai_brief: skipped(already today)` / `ai_brief: generated`를 한 줄로 남겨 30분 스냅샷에도 브리프는 하루 1회임을 확인할 수 있게 했습니다.

## 🧩 Phase 8 — 프론트엔드 ES 모듈화 · 웹 `sim_config.json` 저장 · 주문 상한 가드

- **프론트엔드 ES 모듈 분리 (`docs/app.js` + `docs/js/*.js`)**: ~4,900줄 단일 IIFE를 빌드 도구 없이 11개 순수 ES 모듈(`constants`, `state`, `utils`, `nav`, `charts`, `ai`, `watchlist`, `orders`, `market`, `stocks`, `sim`)로 분리해 유지보수성과 모듈 경계를 확보했습니다(순환 참조 0건).
- **1회 수동 매수 상한 가드 (`max_order_krw`)**: `SIM_DEFAULTS`·`sim_config.json`·`core/orders.py`에 1회 매수 금액 상한(기본 3,000,000원, `0` = 무제한)을 추가해 초과 시 `ORDER_EXCEEDS_MAX`로 거절하고, 웹 주문 모달 예상 금액 미리보기에 초과 경고를 표시합니다.
- **웹 → `sim_config.json` 직접 저장 & 콜드 스타트 초기화**: 모의투자 `전략·설정` 탭에서 PAT(`localStorage`)로 전략 설정과 `max_order_krw`를 `sim_config.json`에 직접 저장(기존 `reset_token` 보존 · 409 충돌 재시도 · 자동 스냅샷 트리거)하거나, 2단계 확인으로 웹에서 즉시 초기화 토큰을 발급할 수 있습니다.
- **감시 기준선 갱신 & 모의투자 v2 초기화**: 현재가 위에 머물던 14종목의 `buy1`/`buy2`를 추천 매수선으로 갱신하고, `sim_config.json`의 `reset_token`으로 가상 장부를 v2 포맷으로 콜드 스타트했습니다.

## 🚀 Phase 7 — 주문 큐(텔레그램·웹) · 자산 곡선 · 종목별 전략 백테스트 · 추천 매수선

- **수동 주문 큐 SSOT (`core/orders.py` · `sim_orders.json` · `scripts/validate_orders.py`)**: 텔레그램(`/매수`·`/매도`)과 웹(`[모의 매수]`·보유 행 `⋯`)에서 루트 `sim_orders.json`에 주문을 적재하면, `build_snapshot.py --orders sim_orders.json`이 자동 매도 → 수동 주문 정산(±15% 지정가 가드·24시간 만료·`processed_ids` 이중체결 방지·세금/수수료 반영) → 자동 매수 순서로 정산하고 `docs/data/sim_orders_log.json`에 결과를 기록합니다.
- **일별 자산 곡선 & 손익 시각화 (`docs/data/sim_history.json`)**: 최대 250거래일 일별 총자산과 항등식 기반 실현/평가손익 분해를 저장하며, 웹 모의투자 요약 탭에 기간 칩(`1M/3M/6M/전체`)·수익률 토글·실현/평가/합계 3분할 카드·보유/상세 목표·손절 게이지·예상 손익 시뮬레이터 슬라이더를 제공합니다.
- **종목별 2전략 백테스트 & 추천 매수선 (`scripts/backtest_strategies.py` · `docs/data/backtest_strategies.json`)**: 35종목 최근 90거래일 눌림목 vs 돌파 백테스트와 KRX 2023 호가 단위 내림·불변식(`buy1 < price`, `buy2 < buy1`, `buy1/price ≥ 0.90`) 기반 추천 매수선을 산출하고, 웹에서 전/후 diff 확인 후 단건 또는 일괄 1클릭으로 `watchlist.json`에 반영할 수 있습니다.
- **운영 안정화**: 주말·장 마감 시간대 상단 신선도 오탐을 수정했고, `utils/llm.py`에 404 시 `gemini-3.6-flash` 1회 폴백 재시도와 `snapshot.yml` push 재시도 루프를 적용했습니다.

## ✨ Phase 6 — 웹 UI 전면 정돈 · 웹 종목관리 · 종목별 실시간 AI 분석

- **4탭 정보 구조(`요약 / 관심 / 종목 / 모의투자`)**: 기존 시장 탭을 `요약`(AI 브리핑 2줄·핵심 4지표+전체 시트·시장 흐름 3칩·신호 분포 1줄·매수 후보 3행)과 `관심`(감시 종목·섹터 히트맵·TOP 10)으로 분리해 390px 첫 화면을 779px(≤ 1,000px)로 다이어트했습니다.
- **카드 밀도·7단계 폰트·가로 넘침 제거**: 감시 카드는 89px·핵심 6지표+라벨 없는 게이지·1줄 AI 코멘트로 정리하고, 폰트는 7단계(`10/11/12/13/15/18/24px`)로 통일했으며, `minmax(0, 1fr)`·`chip-row` 수정으로 390/360/320px 전 탭 가로 넘침 0을 달성했습니다.
- **관심종목 웹 직접 편집**: 관심 탭 `＋ 종목 관리` 모달에서 사용자 본인 Fine-grained PAT(`localStorage` 전용)로 GitHub Contents API(`GET`/`PUT`)를 호출해 `watchlist.json`을 추가·수정·삭제하고(35개 상한·diff 확인·409 충돌 복구·반영 폴링), PAT 미설정 시 텔레그램 요청 문장 복사를 제공합니다.
- **종목별 AI 분석 (사전 생성 + 브라우저 실시간)**: `scripts/build_stock_ai_briefs.py`가 캐시 기반으로 `docs/data/stock_ai_briefs.json`(`gemini-3.6-flash` · 폴백 `rule`)을 생성하고, 종목 상세 `#detail-ai-card`에서 사용자 Gemini API 키(`x-goog-api-key` 헤더 전용·세션 캐시·30초 타임아웃)로 온디맨드 정밀 분석을 실행할 수 있습니다.
- **모의투자 요약 다이어트 & 사용성**: `equity_curve < 2` 시 빈 추이 카드를 숨기고 1줄 안내로 대체했으며, 보유 행에 최근 매수 진입 사유 1줄을 추가하고 즐겨찾기·보유 상단 고정(`⭐·💼 고정`), 추가 필터 시트, 44px 터치 영역을 적용했습니다.

## 🧠 Phase 5 — 다중 팩터(mf_v1) · 모의투자 v2 · 모바일 UI 개편

- **모바일 마스터-디테일**: 768px 미만 종목 탭이 목록 ↔ 상세 화면 전환으로 동작하며, `← 목록` 및 브라우저/안드로이드 뒤로가기 시 목록 스크롤 위치를 복원합니다.
- **모의투자 v2 (`docs/data/sim.json`)**: 매수·매도 전략 규칙(`strategy`), 엔진 메타(`engine`), 토스증권 기준 수수료(0.015%)·국내 거래세(0.20%) 반영 세후손익, 체결 사유(`reason_code`/`signal`), 통계(`stats`)를 포함하며 `scripts/reset_sim.py --token now --commit`으로 콜드 스타트 초기화할 수 있습니다.
- **로컬 백테스트 & n8n 체결 알림**: 모의투자 `전략·설정` 탭에서 1년 종가 기반 즉시 백테스트와 `sim_config.json` 복사를 지원하며, `docs/n8n/n8n-sim-trade-alert.json`으로 신규 체결을 `@Stock_Kwonbot` 텔레그램으로 받을 수 있습니다.
- **전문가형 6요인 다중 팩터(`mf_v1`)**: `core/factors.py`가 추세·눌림목(0.25), 거래량·수급(0.20), 상대강도(0.20), 손익비(0.15), 모멘텀(0.10), 변동성 리스크(0.10)를 `0~100` 종합점수로 산출하고 기존 `-10~+10` 계약으로 호환 매핑합니다. 단일 기준 가중치표는 `docs/data/score_model.json`이며 웹 스코어보드·모의투자·NAS `Stock_K 챗봇 v9`(`docs/n8n/n8n-stock-chatbot-v9.json` 예시본)이 공통으로 읽습니다.

## 🏠 NAS 허브 — SweetHome 3년 실거래 연동 (Phase 3)

`hub/calc/networth.py`는 두 경로로 대상 단지 시세를 읽습니다.

| 소스 | 용도 | 실패 시 |
|---|---|---|
| `latest.json` · `bargains.json` | 최신 1건 실거래·급매 여부 (`home.source`, `home.source.bargain`) | 해당 없음 |
| `tx_41463.json` (기흥구 3년, 약 789KB) | 3개월 중위·전분기 대비·연도별 중위·최근 3건·52주 최저 (`home.market`) | 직전 캐시 → 캐시도 없으면 `latest.json` 값 유지 |

- 캐시: `HUB_DATA_DIR/cache/tx_41463.json` (NAS 기본 `/volume1/docker/hub/data/cache`), **24시간 TTL**. 다운로드는 `POST /refresh` 때 하루 1회만 발생합니다.
- 계산 규칙(LTV 40% · 최대 대출 3.88억 · 필요자본 6.16억)은 `archive/ROADMAP_NAS_WEB.md` §5.2 그대로이며, tx 연동은 **필드 추가만** 합니다.
- 금액은 L2(`networth.json`, NAS 내부)에만 두고 `networth_public.json`에는 넣지 않습니다(준비도 %·구간 표기만).

```bash
# 단위 테스트 (네트워크 없이 파싱·캐시 폴백 검증)
python -m pytest tests/test_phase3.py -q
```
