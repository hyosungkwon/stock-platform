import yfinance as yf
import pandas as pd
import numpy as np
import streamlit as st
import urllib3
import json
import logging
from urllib.parse import quote
from config import KR_STOCK_MAP

logger = logging.getLogger(__name__)


def clean_val(val, default=0):
    """None이나 NaN 값을 처리하는 유틸리티"""
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return default
    return val


@st.cache_data(ttl=300)
def get_cached_exchange_rate() -> float:
    """USD/KRW 환율 조회 — 5분 캐시. 실패 시 1400.0 반환."""
    try:
        data = yf.Ticker("USDKRW=X").history(period="1d")
        if not data.empty:
            return float(data['Close'].iloc[-1])
    except Exception as e:
        logger.warning(f"환율 조회 실패: {e}, 기본값 1400.0 사용")
    return 1400.0

def is_korean_ticker(ticker: str) -> bool:
    return ticker.endswith('.KS') or ticker.endswith('.KQ')

def format_price(price: float, ticker: str) -> str:
    if is_korean_ticker(ticker):
        return f"{int(price):,}원"
    return f"${price:.2f}"

def _yahoo_search(query, lang="ko-KR", region="KR"):
    headers = {
        'User-Agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            'AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/91.0.4472.124 Safari/537.36'
        )
    }
    http = urllib3.PoolManager(cert_reqs='CERT_NONE')
    encoded_query = quote(query)
    url = (
        f"https://query2.finance.yahoo.com/v1/finance/search"
        f"?q={encoded_query}&lang={lang}&region={region}&quotesCount=15&newsCount=0"
    )
    r = http.request('GET', url, headers=headers, timeout=5.0)
    if r.status == 200:
        data = json.loads(r.data.decode('utf-8'))
        results = []
        for item in data.get('quotes', []):
            symbol = item.get('symbol')
            name = (
                item.get('longname')
                or item.get('shortname')
                or item.get('dispname')
                or symbol
            )
            if symbol:
                results.append((symbol, name))
        return results
    return []

def search_tickers(query: str):
    query_stripped = query.strip()
    query_lower = query_stripped.lower()
    seen_symbols = set()
    results = []

    def add(symbol, name):
        if symbol and symbol not in seen_symbols:
            seen_symbols.add(symbol)
            results.append(f"{name} ({symbol})")

    for keyword, (symbol, name) in KR_STOCK_MAP.items():
        if query_lower in keyword or keyword in query_lower:
            add(symbol, name)

    try:
        for symbol, name in _yahoo_search(query_stripped, lang="ko-KR", region="KR"):
            add(symbol, name)
    except Exception:
        pass

    try:
        for symbol, name in _yahoo_search(query_stripped, lang="en-US", region="US"):
            add(symbol, name)
    except Exception:
        pass

    return results[:15]

def perform_stock_load(ticker, period="1y"):
    try:
        tk = yf.Ticker(ticker)
        info = tk.info
        st.session_state.company_name = (
            info.get('longName') or info.get('shortName') or ticker
        )
        st.session_state.analyst_info = {
            'target_mean': info.get('targetMeanPrice'),
            'recommendation': info.get('recommendationKey', 'N/A').upper(),
            'current_price': info.get('currentPrice') or info.get('regularMarketPrice'),
        }
        data = yf.download(ticker, period=period, progress=False)
        if not data.empty:
            prices = (
                data['Close'][ticker]
                if isinstance(data.columns, pd.MultiIndex)
                else data['Close']
            )
            prices = prices.dropna()
            st.session_state.hist_data = prices
            st.session_state.s0 = float(prices.iloc[-1])
            log_ret = np.log(prices / prices.shift(1)).dropna()
            st.session_state.mu = float(log_ret.mean() * 252)
            st.session_state.sigma = float(log_ret.std() * np.sqrt(252))
            st.session_state.ticker_name = ticker
            st.session_state.sim_results = None
            return True
    except Exception as e:
        logger.error(f"주식 데이터 로드 실패 ({ticker}): {e}", exc_info=True)
        err = str(e).lower()
        if "no data found" in err or "delisted" in err:
            st.error(f"'{ticker}'에 대한 데이터가 없습니다. 티커를 확인해 주세요.")
        elif "connection" in err or "timeout" in err:
            st.error("네트워크 연결 오류. 인터넷 연결을 확인해 주세요.")
        else:
            st.error(f"'{ticker}' 데이터 로드 오류. 티커가 올바른지 확인해 주세요.")
    return False
