# 🗺️ stock-platform 웹앱 · NAS 통합 로드맵

> **문서 목적** — `stock-platform`을 ① 인터넷에서 폰으로 열리는 웹페이지로 만들고, ② 기술적 지표·모의/실제 포트폴리오를 시놀로지 NAS `n8n` 실시간 알림과 정확히 맞물리게 하고, ③ `SweetHome`(부동산)과 `stock-platform`(주식·현금)을 NAS 중심 허브로 합쳐 **총자산·내집마련 준비도**를 한 화면에서 관리하는 장기 계획.
>
> **작성 기준** — 2026-12-04 01:30 KST, 저장소 `hyosungkwon/stock-platform`(커밋 `5b78899`) 실제 코드와 2026-12-04 새벽 NAS `n8n` 설치 결과 기준.
> **읽는 사람** — ① PC에서 Antigravity(Gemini)로 구현하는 작업자, ② 방향을 판단하는 효성님.

---

## 0. 결론부터 — "중심은 NAS가 맞나?"

**맞습니다. 다만 NAS가 '전부'가 아니라 '24시간 엔진'이고, 창구 역할은 GitHub가 합니다.**

| 계층 | 무엇을 맡나 | 왜 여기인가 |
|---|---|---|
| 🖥️ **시놀로지 DS920+ (NAS)** | **24시간 중심 엔진** — 1~2분 단위 실시간 시세 감시, 지표 조건 판정, 텔레그램 발송, 개인 자산 데이터 보관, 하루 정산 | 집 전원이 켜져 있는 한 계속 돈다. GitHub Actions는 최소 5분·스케줄 지연이 있고 무료 한도·장애가 있다. **실시간성이 필요한 것만 여기서** |
| 🌐 **GitHub (stock-platform · sweethome)** | **창구 + 기록** — 정적 웹페이지(GitHub Pages), 하루 2~3회 스냅샷 JSON 생성(Actions), 코드·설정의 단일 원본 | 공개 HTTPS 주소를 무료로 24시간 제공. 밖에서 폰으로 볼 때 NAS 포트포워딩·보안 걱정이 없다 |
| 💻 **개인 PC (Antigravity/Gemini)** | **개발실** — 기능 구현, 백테스트, Streamlit 전체 앱 | 무거운 연산(Ollama·EasyOCR·전 종목 스캔)은 여기서만 |

한 줄로: **"센서와 판단은 NAS, 화면과 기록은 GitHub, 실험은 PC."**
알림(텔레그램)은 어디에 있든 도착하므로, 효성님이 체감하는 중심은 NAS가 됩니다.

---

## 1. 현재 상태 진단 (실제 코드 기준)

### 1.1 지금 돌아가는 것

| 구성 | 상태 | 근거 |
|---|---|---|
| `stock-platform` Streamlit 앱 | 7개 탭 완성 (`main.py`의 `TABS`) — 시장 분석 / 주가 분석 / 즐겨찾기 / 포트폴리오 / 자산관리 / 전략 테스트 / AI 자율 매매 | `main.py` |
| 기술적 지표 엔진 | `utils/indicators.py` — RSI·MACD·볼린저·OBV·정배열·ATR·스토캐스틱·거래량급등·52주 신고가 + 일봉/주봉 교차검증 + 시장필터 | `get_trading_signals()` |
| AI 자율매매 데몬 | `ai_trader_daemon.py` — 30분 주기 스캔, Ollama 판단, 텔레그램 체결 리포트 | `SCAN_INTERVAL_SEC = 1800` |
| NAS `n8n` | 3.4.3 실행 중, `http://172.30.1.14:5678` (**집 안 LAN 전용**), `--restart always` | 2026-12-04 00:23 설치 완료 |
| NAS 주식 알림 | v3: `raw.githubusercontent.com/.../watchlist.json`을 2분마다 읽어 네이버 실시간 시세 → 1·2차 매수선/급등·급락 텔레그램 | `watchlist.json`, n8n v3 |
| NAS 부동산 알림 | `SweethomeK` — 07:15 기흥역 실거래·급매 감시 (테스트 성공) | 2026-12-04 01:23 |
| `watchlist.json` | 감시 2종목(HD현대일렉트릭·삼성전자) + 매수선·익절·손절 기준. **피클의 아침 브리핑·장중 감시 자동화가 갱신** | 커밋 `5b78899` |

### 1.2 목표와 현재의 차이 (= 이 로드맵이 메우는 것)

| 원하는 것 | 지금 | 막는 원인 |
|---|---|---|
| 인터넷에서 웹페이지로 보기 | PC에서 `streamlit run main.py`만 가능 | Streamlit은 **서버가 있어야** 그린다 → GitHub Pages에 그대로 못 올림 |
| 지표·신호를 알림과 공유 | n8n v4가 네이버 일봉을 받아 JS로 RSI·볼린저를 **따로 재계산** | 계산이 두 곳(파이썬 `indicators.py` / n8n JS)에 존재 → 값이 어긋날 수 있음 |
| 총자산·내집마련 준비도 | `SweetHome`과 `stock-platform`이 **완전히 분리** | 두 앱 사이에 데이터 계약이 없음 |
| NAS에서 AI 분석 | Ollama 로컬 LLM 필요 | DS920+ 4GB RAM에서 llama3.1은 사실상 불가 |

### 1.3 반드시 알아야 할 제약 (설계에 직접 영향)

1. **GitHub Pages = 정적 파일만.** 파이썬 실행 불가. 그러므로 "계산은 Actions(파이썬) → 결과를 JSON → 화면은 HTML/JS"로 나눠야 한다. (`sweethome`이 이미 쓰는 방식)
2. **저장소가 Public이다.** `hyosungkwon/stock-platform`은 공개 저장소 → 여기에 Pages를 켜면 **올린 JSON은 인터넷 누구나 본다.** 실제 보유 수량·평가액·현금은 절대 공개 JSON에 넣지 않는다(§2.4 공개 등급 규칙).
3. **`.gitignore`가 `*.json`을 전부 무시한다.** 자동 생성 JSON을 커밋하려면 예외 규칙(`!docs/data/*.json`)을 반드시 추가해야 한다. 안 하면 Actions가 만든 파일이 조용히 누락된다.
4. **Streamlit 결합 지점 3곳.** `utils/indicators.py`는 pandas/numpy만 써서 **그대로 재사용 가능**하지만, `utils/stock.py`(`@st.cache_data`), `utils/file_io.py`(오류 표시에 `st.error`), `data/*.py`(→ file_io 경유)는 Streamlit 없이 import하면 깨진다. → Actions 스크립트는 이들을 **거치지 않는 새 경로**를 써야 한다.
5. **NAS 사양:** DS920+ / DSM 6.2.4-25556 Update 8 / **Docker 20.10.3** / RAM 4GB(실사용 여유 ~3GB) / `/volume1` 936GB 여유.
   - Docker 23 미만은 **zstd 레이어를 못 푼다** → 새 이미지는 `skopeo`로 gzip 재압축 후 `docker load` (n8n 설치 때 쓴 방법 그대로).
   - n8n이 이미 **약 680MB** 상주. 여기에 얹는 서비스는 **합계 1.5GB 이내**로 제한.
6. **GitHub App 권한:** 이 환경에서는 `.github/workflows/*.yml` 푸시가 거부되고(`workflows` 권한 없음, `actions/permissions`도 403), `gh secret list`도 막힌다. → **워크플로 파일·시크릿은 PC(Gemini)나 GitHub 웹에서** 만든다.
7. **n8n은 외부에서 안 열린다.** QuickConnect는 5678을 중계하지 않음. 밖에서 n8n 화면을 봐야 하면 공유기 포트포워딩 또는 리버스 프록시(HTTPS)가 별도로 필요하다. **알림 자체는 텔레그램으로 나가므로 외부 노출이 필수는 아니다.**

### 1.4 코드에서 발견한 정리 대상 (Phase별로 처리)

| 발견 | 영향 | 처리 |
|---|---|---|
| `check_tickers.py`가 지표 로직을 **내장 복사본**으로 갖고 있음(임계값 7/3, 주봉 0.7배 — 본체는 8/5, 1.0배) | 같은 종목인데 점수가 다르게 나올 수 있음 | Phase 2에서 삭제하고 `utils/indicators.py` import로 통일 |
| `utils/indicators.py` 모듈 docstring은 "임계값 7→5 완화"라고 적혀 있으나 실제 코드는 **8/5** | 문서를 믿고 튜닝하면 오판 | Phase 1에서 docstring 수정 |
| `views/portfolio_page.py`, `views/asset_page.py`가 **모듈 최상단에서 `import ollama`** | NAS/Docker에서 ollama 패키지 없으면 앱이 아예 안 뜸 | Phase 4에서 지연 import(`try/except`)로 변경 |
| `data/portfolio.py`의 `get_total_stock_value()`가 종목마다 `yf.Ticker().info` 호출 | 종목 20개면 20회 네트워크 → 느리고 잘 깨짐 | Phase 3에서 배치 조회(1회 다운로드)로 교체 |
| `config.py`의 런타임 파일 경로가 전부 **상대경로**(`"portfolio.json"`) | 실행 위치에 따라 데이터가 사라짐 | Phase 3에서 `DATA_DIR` 환경변수 기반으로 |

---

## 2. 목표 아키텍처

### 2.1 전체 그림

```text
                        ┌───────────────────────────────┐
                        │  💻 개인 PC (Antigravity/Gemini) │
                        │  · 기능 구현 / 백테스트 / 전체 앱  │
                        └───────────────┬───────────────┘
                                        │ git push (워크플로 파일도 여기서)
                                        ▼
┌───────────────────────── GitHub (hyosungkwon, Public) ──────────────────────────┐
│                                                                                 │
│  stock-platform                                          sweethome              │
│  ├─ core/            지표·평가 (Streamlit 의존 0)          ├─ backend/  (FastAPI) │
│  ├─ scripts/         build_snapshot.py 등 배치             ├─ frontend/public/data│
│  ├─ docs/            ★ 정적 웹 (Pages 소스)               │   *.json             │
│  │   ├─ index.html  app.js  style.css  .nojekyll          └─ .github/workflows/  │
│  │   └─ data/  market.json signals.json sim.json meta.json                       │
│  ├─ watchlist.json   ← 알림 자동화가 갱신 / n8n·웹은 읽기만                        │
│  ├─ views/ utils/ data/ main.py  (기존 Streamlit 유지)                            │
│  └─ .github/workflows/snapshot.yml  (07:30 · 09:05 · 15:45 KST)                  │
│                                                                                 │
│  Pages:  https://hyosungkwon.github.io/stock-platform/   (공개)                   │
│          https://hyosungkwon.github.io/sweethome/        (공개, 기존)             │
└──────────▲──────────────────────────────▲───────────────────────────▲──────────┘
           │ raw.githubusercontent 읽기     │ (선택) 정산 결과 커밋        │ 배포
           │ (watchlist/signals/sweethome JSON)                          │
┌──────────┴─────────── 시놀로지 DS920+ (집 · 24시간) ───────────────────┴──────────┐
│                                                                                 │
│  n8n 3.4.3  (172.30.1.14:5678, LAN 전용)                                         │
│   ├─ [주식] 2분 주기: watchlist.json → 네이버 실시간 → 1·2차 매수선·급등/급락       │
│   ├─ [주식] 10분 주기: fchart 일봉 → RSI/볼린저 → 과매도·과매수 (10분 캐시)         │
│   ├─ [부동산] 07:15: sweethome 실거래·급매 → SweethomeK                          │
│   └─ [자산] 07:30: signals + 보유 → 총자산·준비도 → 텔레그램                        │
│                                                                                 │
│  hub (경량 컨테이너, 선택)  FastAPI read-only                                     │
│   ├─ GET /health   /signals   /networth                                          │
│   └─ 토큰 1개(x-api-key)로만 접근                                                  │
│                                                                                 │
│  /volume1/docker/hub/data/   ★ 개인 데이터(보유·현금·예적금) — 절대 GitHub 아님     │
│   ├─ holdings.json (수량·평단)   assets.json   networth_history.db(SQLite)         │
│   └─ .env (GEMINI_API_KEY, TELEGRAM_*, HUB_TOKEN)                                │
└───────────────────────────────┬─────────────────────────────────────────────────┘
                                │ Telegram (어디서나 수신)
                                ▼
                         📱 폰 알림 / 채팅
```

### 2.2 데이터 흐름 (하루)

```text
07:30 KST  Actions  → 전일 미국장 마감 반영 스냅샷 → docs/data/*.json → Pages 갱신
07:15 KST  n8n      → SweetHome 실거래·급매 감시 → SweethomeK
07:30 KST  n8n      → signals.json + 보유 → 총자산/준비도 → @Stock_Kwonbot
09:05 KST  Actions  → 시초가 스냅샷(docs 갱신)
09:00~15:30 n8n     → 2분: 가격 기준선 / 10분: RSI·볼린저 (10분 캐시)
15:45 KST  Actions  → 한국장 마감 스냅샷 + 모의투자 정산
수시       n8n      → 1·2차 매수선·급등·급락·과매도·52주 신고가 → 텔레그램
```

### 2.3 역할 분담 규칙 (중복 계산 금지)

| 판정 대상 | 주 계산자 | 주기 | 비고 |
|---|---|---|---|
| 1·2차 매수선, 급등·급락 | **n8n** (네이버 실시간) | 2분 | 초 단위 체감. 현재 v3 그대로 |
| RSI·볼린저 과매도(장중) | **n8n** (fchart 일봉) | 10분, **종목별 10분 캐시** | v4를 캐시 방식으로 보강 |
| 종합 점수·정배열·OBV·52주 돌파·시장필터 | **Actions의 파이썬** `utils/indicators.py` | 하루 3회 | 파이썬이 유일한 기준(single source of truth) |
| 총자산·준비도 | **NAS hub** | 하루 1회 + 요청 시 | 개인 데이터는 NAS 밖으로 안 나감 |
| AI 서술형 분석 | **Gemini API** | 요청 시/하루 1회 | Ollama 대체(Phase 4) |

> **원칙:** 점수(`final_score`)를 내는 곳은 파이썬 한 곳. n8n은 그 점수를 **읽어서 알림 조건으로만** 쓴다. n8n JS에서 점수를 다시 만들지 않는다.

### 2.4 🔒 공개 등급 규칙 (Public 저장소에 Pages를 켜기 전 필수)

| 등급 | 내용 | 어디에 |
|---|---|---|
| **L1 공개** | 지수·환율·섹터, 종목별 지표·신호 점수, 감시 종목 코드와 기준가(`watchlist.json` 그대로 — 이미 공개), **모의투자(가상 1,000만 원) 결과** | `docs/data/*.json` → GitHub Pages ✅ |
| **L2 개인** | 실제 보유 종목·수량·평단·평가액, 현금·예적금, 부동산 자기자본 시나리오, 준비도 금액 | **NAS `/volume1/docker/hub/data`만.** GitHub 커밋 ❌ |
| **L2' 마스킹 공개(선택)** | 준비도 **퍼센트**만, 금액은 1,000만 원 단위 반올림 + "7억 원대" 같은 구간 표기 | 공개 페이지에 넣어도 무방(효성님이 원할 때만) |

**기본값은 "L2는 공개하지 않음"입니다.** 실제 자산 화면은 ①집 안 LAN의 NAS 페이지 또는 ②토큰을 넣어야 열리는 페이지로만 본다.

---

## 3. Phase 1 — GitHub Pages 정적 웹앱 + Actions 스냅샷 분리

**목표:** `https://hyosungkwon.github.io/stock-platform/` 에서 폰으로 시장·종목·신호·모의투자를 본다. Streamlit 앱은 PC에 그대로 남긴다(삭제하지 않음).

### 3.1 목표 파일 구조

```text
stock-platform/
├── core/                        # ★ NEW — Streamlit 의존 없는 계산 계층
│   ├── __init__.py
│   ├── market.py                #   지수·환율·OHLCV 조회(yfinance 래퍼, 파일 캐시)
│   ├── valuation.py             #   보유 평가액·수익률·USD/KRW 환산
│   └── snapshot.py              #   signals/market/sim 페이로드 조립
├── scripts/
│   ├── build_snapshot.py        #   실행 → docs/data/*.json 생성
│   └── validate_snapshot.py     #   스키마 검증(키 누락·NaN·크기 상한)
├── docs/                        # ★ NEW — Pages 루트 (branch: main /docs)
│   ├── index.html
│   ├── app.js
│   ├── style.css
│   ├── .nojekyll
│   └── data/
│       ├── meta.json            #   {"schema":1,"generated_at":...,"git_sha":...}
│       ├── market.json          #   지수·환율·섹터 (공개)
│       ├── signals.json         #   종목별 신호 (공개, §4.2 스키마)
│       └── sim.json             #   모의투자 현황 (가상 자금만)
├── .github/workflows/snapshot.yml   # ★ PC에서 커밋(App 권한 없음)
├── watchlist.json               #   건드리지 않음 — 읽기 전용
├── views/ utils/ data/ main.py  #   기존 Streamlit 그대로 유지
└── .gitignore                   #   ★ 예외 규칙 추가
```

### 3.2 화면 설계 (Streamlit 7탭 → 정적 3+1탭)

| 기존 Streamlit | 정적 웹 | 공개 |
|---|---|---|
| 🌐 시장 분석 (`macro_dashboard_page`·`screener_page`·`market_recommendation_page`) | **시장** 탭 — 지수 카드, USD/KRW, 섹터 히트맵(정적 이미지 대신 색상 그리드), 관심 후보 상위 10 | L1 ✅ |
| 📊 주가 분석 (`stock_analysis_page`) | **종목** 탭 — 1년 일봉 차트 + RSI/MACD/볼린저 오버레이(Chart.js), 신호 카드·점수·근거 문장 | L1 ✅ |
| ⭐ 즐겨찾기 | 종목 탭 내 "내 즐겨찾기" — **브라우저 localStorage에만** 저장(서버 없음) | L1 ✅ |
| 💼 포트폴리오 (모의 `simulation.py`) | **모의투자** 탭 — 가상 1,000만 원, 보유·수익률·거래 내역 | L1 ✅ |
| 💼 포트폴리오 (실계좌 `portfolio.json`) | 넣지 않음 | L2 ❌ |
| 💰 자산관리 (`asset_page`) | 넣지 않음 (Phase 3에서 NAS 페이지) | L2 ❌ |
| 🎮 전략 테스트 (`simulation_page`·`backtest_page`) | 종목 탭에 "간이 몬테카를로"만 JS로(선택). 본 백테스트는 PC | L1 △ |
| 🤖 AI 자율 매매 (`ai_trading_page`) | 넣지 않음. 데몬 결과 요약만 Phase 2에서 `ai_brief`로 | L2 ❌ |

**디자인 원칙:** `sweethome`과 같은 톤(모바일 우선, 하단 탭 3~4개, 다크 카드). 프레임워크 없이 **HTML + 바닐라 JS + Chart.js(CDN)**. 빌드 스텝 없음 → PC 없이도 GitHub만으로 유지.

### 3.3 `docs/data/signals.json` 스키마 (Phase 2·3의 공통 계약)

`utils/indicators.get_trading_signals()`의 실제 반환 키를 그대로 옮긴다(이름 바꾸지 않음 — 호환성).

```json
{
  "schema": 1,
  "generated_at": "2026-12-04T15:45:12+09:00",
  "market": {
    "usdkrw": 1372.4,
    "KOSPI":  {"trend": "neutral", "index_rsi": 52.3, "index_ma_above": true, "description": "KOSPI 중립 (RSI 52, 주간 0.4%)"},
    "KOSDAQ": {"trend": "bearish", "index_rsi": 44.1, "index_ma_above": false, "description": "..."},
    "SPY":    {"trend": "bullish", "index_rsi": 63.8, "index_ma_above": true, "description": "..."}
  },
  "signals": [
    {
      "ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR",
      "currency": "KRW", "price": 198000, "price_pct_1d": -0.8,
      "status": "관망 (중립)", "color": "gray", "final_score": 3,
      "tf_agreement": "불일치 (신호 상충)",
      "rsi": 46.2, "macd": -120.5, "bb_upper": 205000, "bb_lower": 189000,
      "daily": {
        "score": 4, "valid": true,
        "snapshot": {
          "rsi": 46.2, "stoch_k": 31.0, "stoch_d": 33.5,
          "macd": -120.5, "macd_signal": -90.2, "macd_hist": -30.3,
          "bb_upper": 205000, "bb_lower": 189000, "bb_sma": 197000, "bb_width": 0.081,
          "price": 198000, "price_pct_1d": -0.8,
          "bullish_align": false, "obv": 123456789, "obv_ma20": 130000000,
          "vol_surge": false, "vol_ratio": 0.87,
          "breakout_52w": false, "atr": 4100, "atr_ratio": 0.0207,
          "high_volatility": false
        }
      },
      "weekly": {"valid": true, "score": 1},
      "signals": [
        "[일봉] OBV 상승 추세 (독립 세력 유입 확인) | 이동평균 정배열 (5>20>60일 상승세)",
        "[주봉] MACD 골든크로스",
        "[시장] KOSPI 중립 (RSI 52, 주간 0.4%)",
        "[타임프레임] 불일치 (신호 상충)"
      ]
    }
  ],
  "watchlist": [
    {"code": "267260", "name": "HD현대일렉트릭", "buy1": 493000, "buy2": 481000,
     "tp_pct": 2.5, "sl_pct": -2.0, "surgePct": 3.0, "dropPct": -2.5,
     "final_score": -2, "rsi": 41.2, "bb_lower": 476000}
  ]
}
```

- **`watchlist` 항목은 `watchlist.json`을 그대로 복사**하고 신호만 덧붙인다. 웹 빌드는 `watchlist.json`을 **절대 쓰지 않는다**(알림 자동화 소유).
- 종목 수 상한: 감시 5 + 즐겨찾기 20 + 후보 10 = **최대 35종목**. `signals.json` ≈ 40~60KB 유지.

### 3.4 Actions 워크플로 (`snapshot.yml`) — PC에서 커밋

```yaml
name: Snapshot for Pages
on:
  schedule:
    - cron: "30 22 * * *"   # 07:30 KST
    - cron: "5 0 * * *"     # 09:05 KST
    - cron: "45 6 * * *"    # 15:45 KST
  workflow_dispatch:

permissions:
  contents: write

jobs:
  snapshot:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12", cache: pip }
      - run: pip install -r requirements-snapshot.txt
      - run: python scripts/build_snapshot.py --out docs/data --max-tickers 35
      - run: python scripts/validate_snapshot.py --dir docs/data
      - name: Commit if changed
        run: |
          git config user.name  "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add docs/data
          git diff --quiet --cached || git commit -m "chore(snapshot): $(date -u +%FT%TZ)"
          git push
```

- `requirements-snapshot.txt` = `yfinance pandas numpy requests` 만 (streamlit·plotly·ollama·easyocr 제외). 설치 10초.
- **공개 저장소는 Actions 사용 분이 무료·무제한**(표준 러너). 비용 걱정 없음.
- `.gitignore`에 반드시:
  ```gitignore
  !docs/data/*.json
  !docs/data/.nojekyll
  ```
  (기존 `*.json` 규칙 아래에 두면 예외로 동작)
- 스케줄 cron은 **UTC**다. 위 주석의 KST와 9시간 차이를 헷갈리지 말 것.
- **Phase 12-1 운영 갱신(2026-12-08)**: GitHub 무료 티어 `schedule` 크론의 지연·누락 때문에 실제 `.github/workflows/snapshot.yml`은 2줄 크론(`7,37 22 * * 0-4`, `7,37 0-6 * * 1-5`) + KST 장전/장중 `gate` job(장외 지연 실행 스킵)으로 운영하며, 장중 정각 신뢰성 정본은 **NAS n8n의 30분 `workflow_dispatch` 호출**(`POST .../actions/workflows/snapshot.yml/dispatches`, `{"ref":"main"}`, 204 확인 — 상세 규격은 `GEMINI_NEXT_TASKS.md` §7.4.2·§12-1 및 `docs/n8n/README.md` §2)로 둡니다.

### 3.5 Pages 켜는 방법 (한 번만, 5분)

1. GitHub 저장소 → **Settings → Pages**
2. *Source*: **Deploy from a branch** → Branch: **main** / Folder: **/docs** → Save
3. 1~2분 뒤 `https://hyosungkwon.github.io/stock-platform/` 열림 (첫 배포는 비어 있어도 정상)
4. 이후 `snapshot.yml`이 `docs/data`를 커밋하면 Pages가 자동 재배포

> Pages 소스를 "GitHub Actions"로 하면 `pages.yml` 워크플로가 필요하고 권한 문제가 생긴다. **branch /docs 방식이 가장 단순하고 App 권한도 필요 없다.**

### 3.6 Phase 1 완료 조건 (Definition of Done)

- [ ] `python scripts/build_snapshot.py --out docs/data` 로컬 실행 성공 (Streamlit 설치 없이)
- [ ] `docs/data/signals.json`에 감시 2종목이 `status`·`final_score`·`daily.snapshot`와 함께 들어 있음
- [ ] `https://hyosungkwon.github.io/stock-platform/` 에서 폰으로 3개 탭이 열리고, 종목 차트가 그려짐
- [ ] Actions가 3회 스케줄로 커밋하고, 커밋 메시지가 `chore(snapshot): …`
- [ ] JSON 어디에도 **수량·평가액·현금**이 없음 (§2.4 L1만)
- [ ] `watchlist.json`이 변경되지 않음 (`git log --oneline -- watchlist.json`에 새 커밋 없음)
- [ ] 기존 Streamlit 앱이 여전히 `streamlit run main.py`로 뜸

---

## 4. Phase 2 — 지표 신호 JSON · 경량 API · NAS n8n 연동

**목표:** 지표 판정을 **한 곳(파이썬)** 으로 모으고, NAS `n8n`이 그 결과를 읽어 알림을 정확하게 낸다. 지금의 v4(JS로 RSI 재계산)를 대체하되, **실시간 가격 알림은 그대로 유지**한다.

### 4.1 지금 v3/v4의 문제

| 문제 | 결과 | 개선 |
|---|---|---|
| RSI·볼린저를 n8n JS로 재계산 | 파이썬 점수와 어긋남, 로직 2중 관리 | `signals.json`을 읽어 조건만 판정 |
| 종목별로 2분마다 fchart 호출 | 네이버 과호출·차단 위험 | **10분 캐시** + 호출 1회/10분/종목 |
| v4가 종목별 분리(`map`) 후 개별 호출 | 종목 늘면 요청 수 선형 증가 | 실시간은 **codes 일괄 1회**(v3 방식), 지표만 종목별 캐시 |
| 알림 문구가 노드 안에 하드코딩 | 문구 바꾸려면 워크플로 재임포트 | 문구는 `signals.json`의 `signals[]`를 그대로 인용 |

### 4.2 개선된 n8n 구성 (v5)

```text
[Schedule */2 9-15 * * 1-5] ─┬─ HTTP: raw .../watchlist.json (cache-buster)
                             │        └ Code: watchlist·codes 파싱
                             │        └ HTTP: 네이버 polling (codes 일괄)
                             │        └ Code: 1·2차 매수선 / 급등·급락 / 중복방지
                             │
                             ├─ HTTP: raw .../docs/data/signals.json   ← 10분 캐시 노드
                             │        └ Code: 과매도(rsi<30)·과매수(rsi>70)
                             │                볼린저 하단 이탈(price<bb_lower)
                             │                52주 신고가(breakout_52w)
                             │                점수 전환(final_score 5↑ / -5↓)
                             │
                             └─ Merge → IF(수동 테스트) → Telegram(@Stock_Kwonbot)
```

**n8n 안에서 지표를 계산하지 않는다.** `signals.json`은 하루 3회만 갱신되므로, 장중 급변 시 "10분 지연"이 생긴다 → 그건 **가격 기준선(2분)이 잡아준다.** 두 층이 서로를 보완하는 구조.

> v5로 바꾸기 전까지는 **v4가 그대로 유효**하다. v5는 `signals.json`이 실제로 안정적으로 갱신된 것을 확인한 뒤(Phase 1 DoD 통과 후) 교체한다. 교체 시점에 v4 JSON은 `docs/n8n/n8n-stock-alert-v5.json`으로 저장소에 남겨 이력을 보존한다.

### 4.3 경량 API (선택, Phase 3에서 본격 사용)

NAS에 FastAPI 컨테이너 1개. **읽기 전용**, 토큰 1개.

| 엔드포인트 | 용도 | 인증 |
|---|---|---|
| `GET /health` | 컨테이너 생존 | 없음 |
| `GET /signals?codes=005930,267260` | 최신 신호(캐시된 `signals.json` + NAS 실시간가) | `x-api-key` |
| `GET /networth` | 총자산·준비도(Phase 3) | `x-api-key` |
| `POST /refresh` | 스냅샷 즉시 재생성(수동) | `x-api-key` |

- 이미지: `python:3.11-slim` + `fastapi uvicorn yfinance pandas` (약 350MB). Docker 20.10.3이면 **skopeo gzip 재압축 경로**로 로드.
- 메모리: **80~150MB**. n8n(680MB)과 합쳐도 1GB 미만.
- **외부 노출 안 함.** n8n과 API 모두 LAN(`172.30.1.14`)에서만. 밖에서는 텔레그램과 GitHub Pages로 충분.

### 4.4 알림 카탈로그 (최종)

| 알림 | 조건 | 소스 | 빈도 |
|---|---|---|---|
| 1차 매수선 | `price <= buy1` | n8n 실시간 | 2분 |
| 2차 매수선 | `price <= buy2` | n8n 실시간 | 2분 |
| 급등 / 급락 | `ratio >= surgePct` / `<= dropPct` | n8n 실시간 | 2분 |
| 익절 / 손절 | `pnl >= tp_pct` / `<= sl_pct` (보유 시) | n8n + 보유(L2) | 2분 |
| RSI 과매도 | `rsi < 30` (스토캐스틱 <20이면 "강한") | signals/파이썬 | 하루 3회 |
| 볼린저 하단 이탈 | `price < bb_lower` | signals/파이썬 | 하루 3회 |
| 52주 신고가 돌파 | `breakout_52w == true` | signals/파이썬 | 하루 3회 |
| 점수 전환 | `final_score` ≥5 / ≤-5 로 새로 진입 | signals/파이썬 | 하루 3회 |
| 시장 경고 | `market.KOSPI.trend == "bearish"` | signals | 하루 1회 |
| 일일 정산 | 15:45 스냅샷 후 요약 1건 | n8n | 하루 1회 |

중복 방지: 기존 v3의 `$getWorkflowStaticData('global').sent[code_key]` 패턴을 그대로 쓰고, **날짜가 바뀌면 리셋**. 지표 알림은 "조건 진입 시 1회"(에지 트리거)로 제한.

### 4.5 Phase 2 완료 조건

- [ ] `signals.json`과 n8n v5의 `final_score`가 **같은 값**임을 3종목에서 육안 대조
- [ ] 같은 종목에 대해 2분 내 중복 알림이 오지 않음
- [ ] fchart 호출이 종목당 10분에 1회 이하 (n8n 실행 로그로 확인)
- [ ] `check_tickers.py`가 삭제되고, 필요하면 `python -m scripts.check_tickers TICKER`로 대체
- [ ] `utils/indicators.py` docstring의 임계값 설명이 코드(8/5)와 일치

---

## 5. Phase 3 — SweetHome × stock-platform 통합 자산 대시보드 · NAS 24시간 허브

**목표:** 매일 아침 "**내 총자산과 기흥역 집 살 준비도**"를 한 화면/한 메시지로 본다. 개인 데이터는 NAS에만 두고, 공개 페이지에는 마스킹된 준비도만.

### 5.1 두 앱의 데이터 계약

`SweetHome`이 이미 공개 중인 JSON을 **읽기만** 한다(수정 금지).

| 파일 | 쓰는 정보 |
|---|---|
| `frontend/public/data/meta.json` | 마지막 수집 시각·건수 |
| `frontend/public/data/complexes.json` | 단지 목록·세대수·좌표 (기흥역더퍼스트푸르지오 = 단지 id `1040`) |
| `frontend/public/data/latest.json` | 최근 실거래(매매) |
| `frontend/public/data/bargains.json` | 급매 목록 |
| `frontend/public/data/districts.json` | 구별 시세 통계 |
| `frontend/public/data/tx_41463.json` | 기흥구 전체 거래(3년) |

`stock-platform`은 자체 보유·현금 데이터(`/volume1/docker/hub/data`)를 더해 **`networth.json` 1개**를 만든다.

### 5.2 `networth.json` (L2 — NAS 내부 전용)

```json
{
  "schema": 1,
  "as_of": "2026-12-04T07:30:00+09:00",
  "assets": {
    "stock":   {"value_krw": 0, "cost_krw": 0, "pnl_krw": 0, "pnl_pct": 0.0, "usdkrw": 1372.4, "positions": 0},
    "cash":    {"value_krw": 0, "accounts": 0},
    "savings": {"value_krw": 0},
    "jeonse_deposit": {"value_krw": 100000000, "note": "월세 보증금(회수 가능)"}
  },
  "total_krw": 0,
  "liquid_krw": 0,
  "home": {
    "complex": "기흥역더퍼스트푸르지오", "area_m2": 84.92,
    "target_price_krw": 970000000, "target_date": "2026-12-31",
    "ltv_pct": 40, "max_loan_krw": 388000000,
    "down_payment_krw": 582000000, "acquisition_cost_krw": 34000000,
    "required_krw": 616000000,
    "have_krw": 0, "gap_krw": 0, "readiness_pct": 0.0,
    "monthly_interest_krw": 0,
    "source": {"latest_tx": "2026-11-20", "latest_tx_krw": 970000000, "bargain": true}
  },
  "public": {"readiness_pct": 0.0, "gap_band": "7억 원대", "show_amounts": false}
}
```

계산 규칙(2026-12-03 아침 브리핑 수치 그대로):
- `max_loan_krw` = `target_price_krw × ltv_pct` → 9.7억 × 40% = **3억 8,800만 원**
- `down_payment_krw` = 목표가 − 최대 대출 = **5억 8,200만 원**
- `required_krw` = 자기자본 + 부대비용 **약 3,400만 원** = **6억 1,600만 원**
- `have_krw` = 현금 + 예적금 (+ 보증금은 `liquid`에 넣지 않음, 별도 표기)
- `gap_krw` = `required_krw` − `have_krw`, `readiness_pct` = `have_krw / required_krw`
- `monthly_interest_krw` = 실제 대출액 × 금리 / 12 (브리핑의 5.1% 기준을 설정값으로)
- 목표가·LTV·부대비용은 **설정 파일**(`hub/config/home.json`)에 두고 브리핑·SweetHome 계산기와 같은 값을 쓰게 한다.

### 5.3 NAS 허브 작업 (하루 1회)

```text
07:20  fetch: sweethome latest/bargains/meta + yfinance 시세 + USD/KRW
07:25  calc : 보유 평가 → 총자산 / 목표가 대비 필요자본 / 준비도
07:30  write: networth.json + SQLite(networth_history.db, 일별 1행)
07:31  notify: @Stock_Kwonbot  "총자산 X · 준비도 Y% · 부족 Z만 원 · 월 이자 W원"
07:32  (선택) commit: docs/data/networth_public.json  ← 금액 제외, 준비도 %만
```

- SQLite는 n8n과 **파일 분리**(`hub/data/networth_history.db`). n8n은 SQLite 노드로 읽기만.
- 추세 그래프: 최근 90일 준비도·총자산. 공개 페이지에는 **준비도 %와 목표가 선**만.
- 12-26 10:00 `🏠 집주인 월세 연장 연락 알림`과 같은 날짜에 허브가 `gap_krw`를 계산해 함께 보낸다(중복 알림 방지: 알림은 1건으로 합침).

### 5.4 4GB RAM 예산 (이 단계가 마지막으로 무거워지는 지점)

| 프로세스 | 상주 RAM | 비고 |
|---|---|---|
| DSM + 기본 패키지 | ~600MB | |
| n8n 3.4.3 | ~680MB | 실측(2026-12-04) |
| hub (FastAPI) | 80~150MB | |
| (선택) Streamlit 경량판 | 250~350MB | OCR·Ollama 제외 필수 |
| **합계** | **~1.8GB** | 4GB 중 여유 1.5GB 이상 유지 |
| ❌ 금지 | Ollama, EasyOCR, 전 종목(2,700) 스캔, 백테스트 반복 | |

### 5.5 Phase 3 완료 조건

- [ ] `networth.json`의 `max_loan_krw`·`required_krw`가 브리핑 수치(3.88억 / 6.16억)와 일치
- [ ] 07:31 텔레그램 1건에 총자산·준비도·부족액·월 이자가 모두 들어 있음
- [ ] 공개 페이지 `networth_public.json`에 **금액이 없음**(준비도 %만)
- [ ] NAS RAM 사용률이 작업 후에도 70% 미만
- [ ] `networth_history.db`에 일별 행이 쌓이고, 7일 뒤 그래프가 그려짐

---

## 6. Phase 4 — Ollama → Gemini API 경량 전환

**목표:** NAS/웹에서도 AI 서술형 분석이 돌게 한다. 4GB 램에서 llama3.1을 포기하고 Gemini API로 바꾼다.

### 6.1 교체 지점은 사실상 두 함수뿐

`utils/ai_logic.py`의 12개 함수는 전부 `_check_ollama()` + `_generate()`만 호출한다. → **provider 추상화 1개 파일**이면 전체가 바뀐다.

```python
# utils/llm.py  (NEW)
import os, time, requests, logging
logger = logging.getLogger(__name__)

PROVIDER = os.getenv("LLM_PROVIDER", "ollama")          # "gemini" | "ollama"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
GEMINI_KEY   = os.getenv("GEMINI_API_KEY", "")
TIMEOUT      = 25

def available(model: str = "") -> bool:
    if PROVIDER == "gemini":
        return bool(GEMINI_KEY)
    try:
        import ollama
        return model in [m.model for m in ollama.list().models]
    except Exception:
        return False

def generate(prompt: str, model: str = "", temperature: float = 0.1) -> str:
    if PROVIDER == "gemini":
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{GEMINI_MODEL}:generateContent?key={GEMINI_KEY}")
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature}}
        r = requests.post(url, json=body, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    import ollama
    return ollama.generate(model=model or GEMINI_MODEL, prompt=prompt,
                           options={"temperature": temperature}).get("response", "").strip()
```

- `ai_logic.py`에서 `_check_ollama`/`_generate` 본문만 `llm.available`/`llm.generate` 위임으로 교체한다. 호출부 인자 순서가 다르므로 **어댑터 본문은 아래 두 줄 그대로**:

  ```python
  def _check_ollama(model: str) -> bool:
      return llm.available(model)

  def _generate(model: str, prompt: str) -> str:
      return llm.generate(prompt, model=model, temperature=INFERENCE_TEMPERATURE)
  ```

  **12개 함수 시그니처·반환형은 그대로** → `ai_trader_daemon.py`, `views/*` 호출부 수정 불필요.
- REST(`requests`)를 쓰면 **SDK 설치 불필요** → NAS 이미지 크기 그대로.
- 5분 TTL 캐시(`_CACHE_TTL_SEC = 300`)는 유지 → 무료 등급 호출 수 절감.
- 실패 시 폴백: Gemini 응답 없음 → 기존 룰 기반 문구(`"{action} 신호 감지"` 등) 반환. **알림이 AI 때문에 멈추지 않게.**

### 6.2 무거운 의존성 정리

| 패키지 | 처리 |
|---|---|
| `ollama` | `requirements.txt`(PC)에만. NAS·snapshot에는 없음 |
| `easyocr`, `pillow` | PC 전용. `views/data_io_page.py`의 OCR import를 **지연 import**로 변경 |
| `openpyxl` | 엑셀 입출력용 — NAS에서는 선택 |
| `streamlit`, `plotly` | PC + (선택) NAS 경량판만. snapshot·hub에는 불필요 |

의존성 파일 3분할:

```text
requirements.txt            # PC 전체 (streamlit, plotly, ollama, easyocr, openpyxl …)
requirements-snapshot.txt   # yfinance pandas numpy requests  ← Actions
requirements-nas.txt        # streamlit pandas numpy plotly yfinance requests fastapi uvicorn
```

`views/portfolio_page.py`·`views/asset_page.py`의 최상단 `import ollama`를 함수 내부로 옮기거나 `try/except`로 감싸 **NAS에서 앱이 뜨지 않는 문제**를 먼저 해결한다(Phase 1에서 해도 좋음).

### 6.3 비용·한도 관리

- Gemini API 키는 **NAS `.env`와 GitHub Secrets에만**. 공개 저장소 코드/JSON에 절대 금지.
- 호출 예산: 하루 ① 시장 브리핑 1회 ② 종목 분석 최대 5회 ③ 자율매매 판단은 룰 기반 우선, AI는 확인용. → 하루 10회 이내로 설계.
- 응답은 `docs/data/ai_brief.json`(L1, 공개)로 저장해 **같은 질문을 반복 호출하지 않는다**(하루 1회 생성, 모두가 같은 파일을 봄).
- 모델명은 시점에 따라 바뀐다 → 코드에 박지 말고 `GEMINI_MODEL` 환경변수. (기본값은 예시일 뿐)

### 6.4 Phase 4 완료 조건

- [ ] `LLM_PROVIDER=gemini`로 `generate_market_briefing()`이 한국어 3문장 반환
- [ ] 키가 없거나 실패해도 앱·알림이 죽지 않고 폴백 문구 반환
- [ ] `ollama`·`easyocr` 미설치 환경(NAS 컨테이너)에서 Streamlit 경량판이 **정상 기동**
- [ ] NAS RAM 사용률 70% 미만 유지
- [ ] `ai_brief.json`이 하루 1회만 갱신됨(Actions 로그로 확인)

---

## 7. Phase별 PC Gemini 작업 체크리스트

> 순서대로 하나씩. 각 단계 끝에 `git pull && pytest -q && git push`를 습관으로.
> 워크플로 파일은 App 권한 때문에 **PC에서만** 푸시된다.

### Phase 1 (예상 1~2회 작업)

1. `git pull origin main` (최신 `watchlist.json`·이 문서 포함)
2. `core/__init__.py`, `core/market.py`(yfinance 래퍼 + `cache/` 파일 캐시), `core/valuation.py`, `core/snapshot.py` 작성 — **streamlit import 금지**
3. `scripts/build_snapshot.py` — 인자 `--out`, `--max-tickers`, `--codes`
   - `watchlist.json` 읽기 전용 파싱
   - 종목별 `yf.download(period="2y")` → `utils.indicators.get_trading_signals(prices, volumes, spy_prices, ticker)`
   - `market.json`(지수·환율·섹터), `signals.json`(§3.3), `sim.json`(모의투자), `meta.json` 생성
   - NaN/Inf → `None` 정규화(JSON 직렬화 실패 방지)
4. `scripts/validate_snapshot.py` — 필수 키·타입·크기(<200KB/파일) 검사, 실패 시 exit 1
5. `.gitignore` 예외 2줄 추가
6. `docs/index.html`, `app.js`, `style.css`, `.nojekyll` — 3탭(시장·종목·모의투자), 모바일 우선, 차트는 Chart.js CDN
7. `requirements-snapshot.txt` 작성
8. `.github/workflows/snapshot.yml` 작성(§3.4) → 커밋·푸시
9. GitHub 웹에서 Settings → Pages → main /docs 설정
10. `README.md`에 이 문서 링크 + "웹 버전" 주소 추가
11. 로컬 검증: `python scripts/build_snapshot.py --out docs/data && python -m http.server -d docs 8000`

### Phase 2 (예상 1회)

1. `docs/n8n/n8n-stock-alert-v5.json` 작성 — v3의 실시간 블록 유지 + `signals.json` 판정 블록 추가(§4.2)
2. `docs/n8n/README.md`에 "어떤 노드가 어떤 조건을 보는지" 표로 정리
3. `check_tickers.py` 삭제, 필요 시 `scripts/check_tickers.py`로 이관(`utils.indicators` import)
4. `utils/indicators.py` docstring 임계값 정정
5. n8n에서 v5 임포트·수동 테스트 1회 → 실제 텔레그램 수신 확인 후 Publish

### Phase 3 (예상 2회)

1. `hub/` 신규 — `main.py`(FastAPI), `Dockerfile`, `config/home.json`, `calc/networth.py`
2. `data/portfolio.py`의 `get_total_stock_value()`를 배치 조회·캐시로 교체(Streamlit에서도 빨라짐)
3. `config.py`에 `DATA_DIR = os.getenv("DATA_DIR", ".")` 도입, 파일 경로 `os.path.join(DATA_DIR, ...)`
4. NAS: `skopeo`로 `python:3.11-slim` 기반 hub 이미지 로드 → `docker run`(포트 8000, LAN)
5. n8n에 07:20~07:32 허브 호출 워크플로 추가(HTTP Request → Telegram)
6. `docs/data/networth_public.json` 생성기(금액 제거) + 웹에 준비도 게이지 추가

### Phase 4 (예상 1회)

1. `utils/llm.py` 추가(§6.1), `ai_logic.py`의 두 함수 위임 교체
2. `views/*`의 `import ollama` 지연화
3. `requirements*.txt` 3분할, `utils/ocr_parser` 지연 import
4. NAS `.env`에 `LLM_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL` 추가 (n8n과 별도 파일)
5. `docs/data/ai_brief.json` 생성 + 웹 상단 카드

### Phase 5~16 확장 이력 (체크리스트 요약)

| Phase | 상태 | 핵심 구현 |
|---|---|---|
| Phase 5~11 | ✅ 완료 | `mf_v1` 6요인 · 4탭 UI · 수동 주문 큐(`sim_orders.json`) · 전략 백테스트 · ES 모듈화 · 200종목 지연 로딩 · 방문자 개인화(`localStorage`) |
| Phase 12~14 | ✅ 완료 | `snapshot.yml` 2줄 크론+KST `gate` · Impeccable UI 0위반 · NAS 정각 디스패처 · 신호 적중률 성적표 · 종목 비교/진단 · 액션 피드/뉴스 · PWA · 섹터 편중 실데이터 · 주간 성과 리포트 |
| **Phase 15** | ✅ 완료 (2026-12-09) | ① 매수선 규칙 워크포워드 백테스트(`scripts/backtest_buyline.py` → `buyline_backtest.json`, look-ahead 0 · 12조합 민감도 · `snapshot.yml` 배선) ② 모의투자 FIFO 매매일지/월별 리포트(`core/journal.py` → `sim_journal.json` · `docs/js/journal.js` · CSV) ③ 월간 손익 텔레그램(`docs/n8n/n8n-sim-monthly-report.json`, NAS Import·Active는 사용자 몫) |
| **Phase 16-A** | ✅ 완료 (2026-12-10) | 포트폴리오 리스크·리밸런싱 대시보드(`core/risk.py` → `docs/data/risk.json` 2.7KB · `_validate_risk` · `docs/js/risk.js` `#risk-section`, 노출/HHI·경고 5건·변동성/상관 추정 금지·손절 이격/리스크 예산·리밸런싱 3건 제안 전용) |
| **Phase 16-B** | ✅ 완료 (2026-12-10) | 신호 점수 캘리브레이션·종목 신뢰 등급(`core/signal_perf.py` `by_score` 4버킷·`by_ticker` ≤40·`calibration_meta`, 표본<5 `null` · `_validate_signal_performance` 하위 호환 검사 · `docs/js/calibration.js` `#calibration-section`/`#detail-reliability-badge` · `docs/n8n/n8n-weekly-performance-report.json` 6 vs 5 1줄) |
| **Phase 17-A** | ✅ 완료 (2026-12-14) | 몬테카를로 목표·손절 도달 확률(`core/montecarlo.py` → `docs/data/montecarlo.json` 14.7KB · `_validate_montecarlo` · `docs/js/montecarlo.js`, 10,000경로×20일 first-touch · 관심 카드 1줄(+15.4px) · 종목 상세 2칸 지표 · 신규 네트워크 0 · `tests/test_phase17_montecarlo.py` 10건) |
| **Phase 17-B** | ✅ 완료 (2026-12-14) | 핵심 종목 3관점 AI 토론(`scripts/build_ai_debate.py` → `docs/data/ai_debate.json` 3.1KB · `_validate_ai_debate` · `docs/js/ai.js` `#ai-debate-section`/`#detail-debate-card` · `.github/workflows/snapshot.yml` 배선 · 하루 최대 3콜 + 캐시·규칙 폴백 · `tests/test_phase17_ai_debate.py` 8건) |
| **Phase 17-C** | ✅ 완료 (2026-12-14) | 래리 코너스 RSI-2 눌림목 신호·한국장 10년 백테스트(`core/rsi2.py` → `docs/data/rsi2_signals.json` 10.8KB · `scripts/backtest_rsi2.py` → `docs/data/rsi2_backtest.json` 8.0KB · 101종목 14,070건 승률 60.2% · `_validate_rsi2_signals`/`_validate_rsi2_backtest` · `docs/js/rsi2.js` 관심/스크리너/상세/백테스트 카드 · `tests/test_phase17_rsi2.py` 12건) |

---

## 8. 위험과 대응

| 위험 | 징후 | 대응 |
|---|---|---|
| 공개 페이지에 개인 금액 노출 | `signals.json`/`networth_public.json`에 숫자가 큼 | `validate_snapshot.py`에 **L2 금지 키 검사**(`value_krw`, `quantity`, `cost_krw`) 넣고 CI에서 차단 |
| Actions 커밋 폭주 | `docs/data` 커밋이 매번 발생 | `git diff --quiet --cached` 조건 유지, `meta.json`의 `git_sha` 제외 |
| yfinance 차단/빈 응답 | 신호가 전부 "데이터 부족" | 종목별 `try/except` + **직전 성공 스냅샷 유지**(파일 덮어쓰지 않음) |
| 네이버 과호출 | n8n 알림 누락 | 지표 10분 캐시, 실시간은 codes 일괄 1회 |
| DS920+ 메모리 부족 | n8n 재시작·OOM | Streamlit 경량판은 선택, OCR/Ollama 금지, RAM 70% 경보 |
| 워크플로 푸시 거부 | `refusing to allow … workflow` | PC에서 커밋(이미 검증된 경로) |
| Docker zstd 오류 | `invalid tar header` | `skopeo copy --dest-compress-format gzip` → `docker load` |
| n8n 외부 노출 사고 | 5678 포트포워딩 | 기본은 LAN만. 필요 시 HTTPS 리버스 프록시 + Basic Auth |
| Gemini 키 유출 | 공개 저장소 검색 | `.env`는 `.gitignore`(이미), 키는 NAS·Secrets만. 유출 시 즉시 재발급 |

---

## 9. 지금 당장의 우선순위

| 순위 | 할 일 | 이유 |
|---|---|---|
| 1 | **Phase 1** (정적 웹 + 스냅샷) | 요청의 핵심. 폰에서 보는 창구가 생김 |
| 2 | **Phase 2 v5** (신호 공유) | v4의 중복 계산 제거 → 알림이 틀리지 않게 |
| 3 | **Phase 3 허브** | 총자산·준비도. 12-26 월세 연장 판단에 직접 쓰임 |
| 4 | **Phase 4 Gemini** | NAS에서 AI 분석 가능. 없어도 1~3은 완결 |

**오늘 밤 이미 진행 중인 것:** n8n v4(RSI·볼린저 과매도 알림)는 Phase 2의 임시 버전으로 그대로 쓸 수 있다. Phase 1 DoD가 통과되면 v5로 교체하면 된다.

---

## 10. 참고 — 실제 함수·상수 색인 (구현자가 바로 찾을 수 있게)

| 위치 | 이름 | 용도 |
|---|---|---|
| `utils/indicators.py` | `get_trading_signals(prices, volumes, spy_prices, ticker)` | 종합 신호(일봉+주봉+시장필터). 반환: `status/color/final_score/signals/daily/weekly/market_filter/tf_agreement` |
| | `_analyze_timeframe()` | 타임프레임별 점수·스냅샷 |
| | `get_market_filter(spy_prices, ticker)` | 지수 필터(국내 `.KS/.KQ` 자동 분기) |
| | `calculate_rsi/macd/bollinger_bands/obv/atr/stochastic` | 개별 지표 |
| | `is_bullish_alignment`, `is_volume_surge`, `is_52week_breakout` | 조건 판정 |
| | `evaluate_past_signal(record, prices)` | 7/30일 후 수익률 검증 |
| | 임계값 | 매수 검토 ≥5, 적극 매수 ≥8, 매도 ≤-5, 적극 매도 ≤-8 |
| `data/portfolio.py` | `load_portfolio`, `get_total_stock_value` | 보유·평가액(→ Phase 3에서 배치화) |
| `data/assets.py` | `load_assets`, `record_asset_snapshot`, `load_asset_goal` | 현금·예적금·자산 이력 |
| `data/simulation.py` | `load_simulation`(기본 1,000만 원), `simulate_gbm/linear_regression/monte_carlo_historical` | 모의투자·예측 |
| `data/price_alerts.py` | `add_alert`, `toggle_alert` | 조건부 가격 알림 |
| `utils/alert_engine.py` | `send_telegram_alert`, `save_alert`(1시간 중복 방지) | 텔레그램 |
| `ai_trader_daemon.py` | `SCAN_INTERVAL_SEC=1800`, `MIN_BUY_SCORE=8`, `BUDGET_PER_TICKER=1,000,000`, `TRAILING_ATR_MULT=2.5` | 자율매매 |
| `utils/ai_logic.py` | `_check_ollama`, `_generate` (→ Phase 4에서 `utils/llm.py`로) | AI 호출 |
| `config.py` | `DEFAULT_CANDIDATES`(약 90종목), `KR_STOCK_MAP`, `TELEGRAM_TOKEN`, `AI_MODEL` | 설정 |
| `main.py` | `TABS`(7개) | Streamlit 라우팅 |
| `watchlist.json` | `watchlist[].{code,name,buy1,buy2,tp_pct,sl_pct,surgePct,dropPct}` | n8n 감시 계약(읽기 전용) |

---

*이 문서는 `hyosungkwon/stock-platform`의 PC Gemini 작업 지시서입니다. 각 Phase의 DoD를 통과한 뒤 다음 Phase로 넘어갑니다.*
