#!/usr/bin/env python3
"""
scripts/check_tickers.py — 단일/복수 종목 기술적 신호 CLI 점검 도구.

utils/indicators.py의 get_trading_signals()를 유일한 기준으로 사용합니다
(임계값: 적극 매수 >= 8, 매수 검토 >= 5, 매도 검토 <= -5, 적극 매도 <= -8).

사용 예시:
    python -m scripts.check_tickers 005930.KS 267260.KS
    python -m scripts.check_tickers 005930 NVDA PLTR
    python -m scripts.check_tickers            # watchlist.json 종목 자동 점검
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.market import fetch_ohlcv, get_stock_name, is_korean_ticker, resolve_ticker  # noqa: E402
from core.snapshot import load_watchlist  # noqa: E402
from utils.indicators import get_trading_signals  # noqa: E402

BUY_STRONG_THRESHOLD = 8
BUY_REVIEW_THRESHOLD = 5


def format_price(price: float, ticker: str) -> str:
    if is_korean_ticker(ticker):
        return f"{int(round(price)):,}원"
    return f"${price:,.2f}"


def check_ticker(ticker: str, spy_prices=None, cache_dir: Optional[str] = None) -> dict:
    resolved = resolve_ticker(ticker)
    df = fetch_ohlcv(resolved, period="2y", cache_dir=cache_dir, ttl_sec=300)
    if df.empty or len(df) < 60:
        return {"ticker": resolved, "error": f"데이터 부족 ({len(df)}일)"}

    prices = df["Close"]
    volumes = df["Volume"] if "Volume" in df.columns else None
    sig = get_trading_signals(prices, volumes=volumes, spy_prices=spy_prices, ticker=resolved)
    return {
        "ticker": resolved,
        "name": get_stock_name(resolved),
        "signal": sig,
    }


def print_report(result: dict) -> None:
    ticker = result["ticker"]
    print("=" * 60)
    if "error" in result:
        print(f"  [{ticker}] 분석 실패: {result['error']}")
        return

    sig = result["signal"]
    name = result["name"]
    snap = sig.get("daily", {}).get("snapshot", {})
    mkt = sig.get("market_filter", {})
    score = sig.get("final_score", 0)
    status = sig.get("status", "관망 (중립)")
    gap_review = score - BUY_REVIEW_THRESHOLD
    gap_strong = score - BUY_STRONG_THRESHOLD

    print(f"  {name} ({ticker})")
    print(f"  상태   : {status} | 종합 점수: {score:+d}점 (검토 {gap_review:+d} / 적극 {gap_strong:+d})")
    print(f"  TF합의 : {sig.get('tf_agreement', 'N/A')} (일봉 {sig.get('daily', {}).get('score', 0):+d} / 주봉 {sig.get('weekly', {}).get('score', 0):+d})")
    print(f"  시장   : {mkt.get('description', 'N/A')}")
    print("-" * 60)

    price = snap.get("price", 0.0)
    rsi = snap.get("rsi", 50.0)
    stk = snap.get("stoch_k", 50.0)
    bb_u, bb_l = snap.get("bb_upper", 0.0), snap.get("bb_lower", 0.0)
    bb_pos = "하단 이탈" if price < bb_l else ("상단 이탈" if price > bb_u else "밴드 내")

    print(f"  현재가 : {format_price(price, ticker)} ({snap.get('price_pct_1d', 0.0):+.2f}%)")
    print(f"  RSI/Stoch : {rsi:.1f} / %K {stk:.1f} | 볼린저: {bb_pos}")
    print(
        f"  정배열 : {'예' if snap.get('bullish_align') else '아니오'} | "
        f"거래량 : {snap.get('vol_ratio', 1.0):.2f}x | "
        f"52주 돌파 : {'예' if snap.get('breakout_52w') else '아니오'}"
    )
    print("  근거   :")
    for line in sig.get("signals", []):
        print(f"    • {line}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check trading signals using utils/indicators.py.")
    parser.add_argument("tickers", nargs="*", help="분석할 티커 또는 6자리 코드 (생략 시 watchlist.json 사용)")
    parser.add_argument("--no-cache", action="store_true", help="로컬 시세 캐시 미사용")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    tickers = list(args.tickers)
    if not tickers:
        wl = load_watchlist(ROOT_DIR / "watchlist.json")
        tickers = [str(item["code"]) for item in wl.get("watchlist", []) if item.get("code")]
    if not tickers:
        tickers = ["005930.KS", "267260.KS"]

    cache_dir = None if args.no_cache else str(ROOT_DIR / "cache")
    spy_df = fetch_ohlcv("SPY", period="2y", cache_dir=cache_dir, ttl_sec=600)
    spy_prices = spy_df["Close"] if not spy_df.empty else None

    for raw in tickers:
        res = check_ticker(raw, spy_prices=spy_prices, cache_dir=cache_dir)
        print_report(res)

    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
