"""
data/portfolio.py — 보유 포트폴리오 I/O 및 배치 시세 기반 평가액 조회.
Phase 3 개선: 종목별 yf.Ticker().info 루프 → core.market.fetch_batch_prices 단일 배치 조회 + 캐시.
"""

from __future__ import annotations

from config import PORTFOLIO_FILE
from core.market import fetch_batch_prices
from utils.file_io import load_json, save_json
from utils.stock import get_cached_exchange_rate


def load_portfolio():
    return load_json(PORTFOLIO_FILE)


def save_portfolio(port):
    save_json(PORTFOLIO_FILE, port)


def get_total_stock_value() -> float:
    """보유 포트폴리오 총 평가액(KRW)을 배치 시세 조회로 빠르게 계산합니다."""
    portfolio = load_portfolio()
    if not portfolio:
        return 0.0

    tickers = list(portfolio.keys())
    usd_rate = get_cached_exchange_rate()
    prices = fetch_batch_prices(tickers)

    total_val = 0.0
    for t, info in portfolio.items():
        try:
            qty = float(info.get("quantity", 0) or 0)
            if qty <= 0:
                continue
            cur_p = prices.get(t)
            if cur_p is None:
                cur_p = float(info.get("buy_price", 0) or info.get("avg_price", 0) or 0)
            is_kr = t.endswith(".KS") or t.endswith(".KQ")
            rate = 1.0 if is_kr else usd_rate
            total_val += cur_p * qty * rate
        except Exception:
            continue

    return total_val
