import os
from datetime import datetime

# .env 파일이 있으면 자동 로드 (python-dotenv 설치 시)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# --- 파일 경로 설정 (DATA_DIR 환경변수 기반) ---
DATA_DIR = os.getenv("DATA_DIR", ".")

FAVORITES_FILE      = os.path.join(DATA_DIR, "favorites.json")
PORTFOLIO_FILE      = os.path.join(DATA_DIR, "portfolio.json")
ASSETS_FILE         = os.path.join(DATA_DIR, "assets.json")
ASSET_HISTORY_FILE  = os.path.join(DATA_DIR, "asset_history.json")
ASSET_GOAL_FILE     = os.path.join(DATA_DIR, "asset_goal.json")
INCOME_FILE         = os.path.join(DATA_DIR, "income.json")
SIMULATION_FILE     = os.path.join(DATA_DIR, "simulation.json")
SIM_HISTORY_FILE    = os.path.join(DATA_DIR, "sim_history.json")
CANDIDATE_POOL_FILE = os.path.join(DATA_DIR, "candidate_pool.json")
AI_HISTORY_FILE     = os.path.join(DATA_DIR, "ai_history.json")

# --- 주식 관련 상수 ---
DEFAULT_CANDIDATES = [
    # [빅테크 & 반도체]
    'NVDA', 'AAPL', 'MSFT', 'GOOGL', 'AMZN', 'META', 'TSLA', 'AVGO', 'TSM', 'ASML',
    'AMD', 'QCOM', 'TXN', 'INTC', 'MU', 'AMAT', 'LRCX', 'KLAC', 'TER', 'MCHP', 'BLOCK',
    # [AI 전력 & 에너지 & 원자력]
    'VST', 'CEG', 'GEV', 'OKLO', 'SMR', 'NEE', 'DUK', 'SO', 'XOM', 'CVX',
    '015760.KS', '034020.KS', '011780.KS', '011790.KS',
    # [우주항공 & 국방]
    'LMT', 'RTX', 'NOC', 'BA', 'RKLB', 'SPCE', 'HWM', 'LHX', 'GD', 'TDG',
    '047050.KS', '012450.KS', '064350.KS', '073190.KS', '035720.KS',
    # [바이오 & 헬스케어]
    'LLY', 'NVO', 'VKTX', 'AMGN', 'REGN', 'VRTX', 'JNJ', 'PFE', 'UNH', 'ABBV',
    '000100.KS', '207940.KS', '068270.KS', '302440.KS', '102460.KQ',
    # [금융 & 결제 & 핀테크]
    'JPM', 'V', 'MA', 'GS', 'MS', 'BAC', 'PYPL', 'SQ', 'COIN', 'MSTR',
    '105560.KS', '055550.KS', '005940.KS', '000030.KS', '032830.KS',
    # [소비재 & 산업재 & 커머스]
    'COST', 'WMT', 'NFLX', 'ORCL', 'ADBE', 'CRM', 'CAT', 'DE', 'NKE', 'SBUX',
    '005930.KS', '000660.KS', '005380.KS', '000270.KS', '035420.KS', '012330.KS',
    '000810.KS', '028260.KS', '010140.KS', '005935.KS', '247540.KQ', '086520.KQ',
    '293490.KQ', '112040.KQ', '263750.KQ', '058470.KQ'
]

KR_STOCK_MAP = {
    "삼성전자": ("005930.KS", "Samsung Electronics Co., Ltd."),
    "sk하이닉스": ("000660.KS", "SK hynix Inc."),
    "lg에너지솔루션": ("373220.KS", "LG Energy Solution, Ltd."),
    "삼성바이오로직스": ("207940.KS", "Samsung Biologics Co.,Ltd."),
    "현대차": ("005380.KS", "Hyundai Motor Company"),
    "현대자동차": ("005380.KS", "Hyundai Motor Company"),
    "기아": ("000270.KS", "Kia Corporation"),
    "셀트리온": ("068270.KS", "Celltrion, Inc."),
    "포스코홀딩스": ("005490.KS", "POSCO Holdings Inc."),
    "네이버": ("035420.KS", "NAVER Corporation"),
    "카카오": ("035720.KS", "Kakao Corp."),
    "삼성sdi": ("006400.KS", "Samsung SDI Co., Ltd."),
    "lg화학": ("051910.KS", "LG Chem, Ltd."),
    "현대모비스": ("012330.KS", "Hyundai Mobis Co., Ltd."),
    "kb금융": ("105560.KS", "KB Financial Group Inc."),
    "신한지주": ("055550.KS", "Shinhan Financial Group Co., Ltd."),
    "하나금융지주": ("086790.KS", "Hana Financial Group Inc."),
    "우리금융지주": ("316140.KS", "Woori Financial Group Inc."),
    "삼성물산": ("028260.KS", "Samsung C&T Corporation"),
    "lg전자": ("066570.KS", "LG Electronics Inc."),
    "sk텔레콤": ("017670.KS", "SK Telecom Co.,Ltd"),
    "kt": ("030200.KS", "KT Corporation"),
    "lgu+": ("032640.KS", "LG Uplus Corp."),
    "에코프로비엠": ("247540.KQ", "EcoPro BM Co., Ltd."),
    "에코프로": ("086520.KQ", "EcoPro Co., Ltd."),
    "카카오뱅크": ("323410.KS", "Kakao Bank Corp."),
    "크래프톤": ("259960.KS", "KRAFTON, Inc."),
    "엔씨소프트": ("036570.KS", "NCSOFT Corporation"),
    "넷마블": ("251270.KS", "Netmarble Corp."),
    "두산에너빌리티": ("034020.KS", "Doosan Enerbility Co., Ltd."),
    "한국전력": ("015760.KS", "Korea Electric Power Corporation"),
    "하이브": ("352820.KS", "HYBE Co., Ltd."),
    "sm엔터테인먼트": ("041510.KS", "SM Entertainment Co., Ltd."),
    "jyp엔터테인먼트": ("035900.KQ", "JYP Entertainment Corporation"),
    "카카오게임즈": ("293490.KQ", "Kakao Games Corp."),
}

RECOMMENDED_TICKERS = {
    "🌎 NYSE (뉴욕증시)": ['BRK-B', 'LLY', 'V', 'UNH', 'JPM', 'XOM', 'MA', 'WMT', 'PG', 'ORCL'],
    "🚀 NASDAQ (나스닥)": ['AAPL', 'MSFT', 'NVDA', 'AMZN', 'GOOGL', 'META', 'TSLA', 'AVGO', 'COST', 'NFLX'],
    "🇰🇷 KOSPI (코스피)": ['005930.KS', '000660.KS', '373220.KS', '207940.KS', '005380.KS',
                        '000270.KS', '068270.KS', '005490.KS', '035420.KS', '051910.KS'],
    "🌿 KOSDAQ (코스닥)": ['247540.KQ', '086520.KQ', '091990.KQ', '196170.KQ', '066970.KQ',
                        '028300.KQ', '293490.KQ', '112040.KQ', '058470.KQ', '263750.KQ']
}

AI_STRATEGY_PICKS = [
    'PLTR', 'ARM', 'KO', 'MCD', 'SMCI', 'TSM', 'ASML',
    '005935.KS', '010140.KS', '105560.KS', '068270.KS', '000100.KS'
]

# --- AI 설정 ---
DEFAULT_FEWSHOT = """[예시 1]
뉴스: 삼성전자, 반도체 수요 감소로 영업이익 30% 급감
분석 과정: 반도체는 삼성의 주력 수익원임. 30% 급감은 시장 예상보다 크며 향후 주가에 부정적 영향 예상.
결과: 긍정 10% / 부정 80% / 최종 판단: 부정
근거: 주력 사업부의 실적 악화는 투자 심리에 즉각적인 타격을 줌.

[예시 2]
뉴스: 미국 연준, 금리 동결 결정하며 시장 안정세
분석 과정: 금리 인상 중단은 기업의 이자 부담 완화와 자산 시장의 불확실성 제거를 의미함.
결과: 긍정 60% / 부정 10% / 최종 판단: 긍정
근거: 금리 동결은 시장에 안도감을 주며 유동성 확보에 유리함."""

# --- 텔레그램 알림 설정 ---
# .env 파일 또는 환경변수에 TELEGRAM_TOKEN, TELEGRAM_CHAT_ID를 설정하세요.
TELEGRAM_TOKEN   = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

import warnings as _warnings
if not TELEGRAM_TOKEN:
    _warnings.warn("TELEGRAM_TOKEN이 설정되지 않았습니다. 텔레그램 알림이 전송되지 않습니다.", stacklevel=2)
if not TELEGRAM_CHAT_ID:
    _warnings.warn("TELEGRAM_CHAT_ID가 설정되지 않았습니다. 텔레그램 알림이 전송되지 않습니다.", stacklevel=2)

# --- AI 모델 설정 ---
# Ollama에 설치된 모델명을 입력하세요.
AI_MODEL = os.environ.get("AI_MODEL", "llama3.1:latest")
