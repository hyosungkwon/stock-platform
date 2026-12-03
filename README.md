# 📈 Stock Platform (통합 주식 분석 & AI 자율 매매 플랫폼)

한국(KOSPI·KOSDAQ)·미국(NYSE·NASDAQ) 증시 데이터 분석, 포트폴리오·자산 관리, 전략 백테스팅 및 로컬 LLM(Ollama) 기반 AI 자율 매매 데몬을 제공하는 Streamlit 기반 통합 투자 분석 플랫폼입니다.

## 🗺️ 로드맵 — 인터넷 웹앱 · NAS 통합

이 앱을 ① 폰에서 열리는 인터넷 웹페이지(**GitHub Pages 정적 웹 + JSON 스냅샷**)로 넓히고, ② 시놀로지 NAS `n8n` 실시간 알림과 기술적 지표를 하나로 맞추고, ③ `SweetHome`(부동산)과 합쳐 **총자산·내집마련 준비도**를 관리하는 4단계 계획은 **[`ROADMAP_NAS_WEB.md`](ROADMAP_NAS_WEB.md)** 에 정리되어 있습니다.

> 🌐 **웹 버전 (GitHub Pages)**: [https://hyosungkwon.github.io/stock-platform/](https://hyosungkwon.github.io/stock-platform/) — 하루 3회(07:30 · 09:05 · 15:45 KST) GitHub Actions가 갱신하며, 공개 페이지에는 지표·신호·가상 모의투자(L1)만 올리고 실제 보유·자산 금액(L2)은 공개하지 않습니다.

## 주요 기능

- **🌐 시장 분석**: 주요 거시 시장 지표 대시보드, 조건별 종목 스크리너, 테마·지표 기반 종목 추천
- **📊 주가 분석**: 국내(KRX 종목 검색 지원)·미국 주식 차트, 기술적 지표 분석 및 뉴스 감성 분석
- **⭐ 즐겨찾기**: 관심 종목 관리 및 빠른 조회
- **💼 포트폴리오**: 보유 종목 수익률 대시보드, 가격 알림 관리(텔레그램 연동), 주간 리포트, 엑셀/OCR 기반 데이터 입출력
- **💰 자산관리**: 총자산 현황, 목표 자산 트래킹 및 자산 추이 시각화
- **🎮 전략 테스트**: 모의 투자 시뮬레이션 및 과거 데이터 기반 전략 백테스팅
- **🤖 AI 자율 매매**: 기술적 지표 + 뉴스 감성 + Ollama 로컬 LLM 판단을 결합한 자율 매매 데몬(`ai_trader_daemon.py`) 및 대시보드

## 기술 스택

- **Frontend / App**: Streamlit, Plotly
- **Data & Finance**: yfinance, FinanceDataReader, Pandas, NumPy, OpenPyXL
- **AI / OCR**: Ollama (로컬 LLM), EasyOCR, Pillow
- **Notification & Utilities**: Telegram Bot API, python-dotenv, filelock

## 프로젝트 구조

```text
stock-platform/
├── main.py                      # Streamlit 메인 앱 엔트리포인트 (PC 전체 기능)
├── ROADMAP_NAS_WEB.md           # 웹앱·NAS(n8n) 통합 4단계 로드맵
├── config.py                    # 종목 후보군, 매핑, 환경변수 설정
├── watchlist.json               # n8n 실시간 감시 기준선 (읽기 전용 계약)
├── core/                        # Streamlit 의존 없는 계산·스냅샷 계층
├── hub/                         # 시놀로지 NAS 24시간 경량 FastAPI 허브 (SweetHome × 총자산)
├── scripts/                     # build_snapshot.py, build_ai_brief.py, validate_snapshot.py, check_tickers.py
├── docs/                        # GitHub Pages 정적 웹앱 + n8n 워크플로(docs/n8n/)
├── .github/workflows/           # Actions 정기 스냅샷 워크플로 (snapshot.yml)
├── ai_trader_daemon.py          # AI 자율 매매 백그라운드 엔진
├── data/                        # 포트폴리오·자산·알림·시뮬레이션 데이터 모듈
├── utils/                       # 주가·지표·LLM(Gemini/Ollama)·뉴스·OCR·엑셀·알림 유틸리티
├── views/                       # Streamlit 탭별 UI 페이지
├── .env.example                 # 환경변수 설정 템플릿
├── requirements.txt             # PC 전체 Python 의존성
├── requirements-snapshot.txt    # Actions 스냅샷 경량 의존성
└── requirements-nas.txt         # NAS 경량판 의존성 (ollama·easyocr 제외)
```

## 시작하기

### 1. 가상환경 생성 및 패키지 설치

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. 환경변수 설정

`.env.example`을 `.env`로 복사한 뒤 필요한 값을 입력합니다.

```env
TELEGRAM_TOKEN=여기에_봇_토큰_입력
TELEGRAM_CHAT_ID=여기에_chat_id_입력
AI_MODEL=llama3.1:latest
```

> AI 분석·자율 매매 기능을 사용하려면 [Ollama](https://ollama.com/)가 설치 및 실행 중이어야 합니다.

### 3. 실행

**웹 대시보드 실행**
```bash
streamlit run main.py
```

**AI 자율 매매 데몬 실행 (선택)**
```bash
python ai_trader_daemon.py
```

**정적 웹 스냅샷 생성 및 로컬 미리보기 (Streamlit 불필요)**
```bash
pip install -r requirements-snapshot.txt
python scripts/build_snapshot.py --out docs/data --max-tickers 35
python scripts/validate_snapshot.py --dir docs/data
python -m http.server -d docs 8000
```
