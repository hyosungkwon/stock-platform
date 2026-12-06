#!/usr/bin/env python3
"""
scripts/backtest_strategies.py — 종목별 2전략(눌림목 vs 돌파) 백테스트 & 추천 매수선 생성기.

사용 예시:
    python scripts/backtest_strategies.py --out docs/data/backtest_strategies.json \
        --bars 180 --split 0.6 --warmup 120 --max-tickers 35 --cache-dir cache

Phase 9.3: 전체 구간(bars)을 앞 60%(train)/뒤 40%(test)로 나눠 두 블록 승률을 함께 내고,
같은 검증 구간의 시장 지수(KOSPI·S&P 500) 수익률 `bench_pct` 와
초과수익 `excess_pct = 검증 구간 평균수익률 - bench_pct` 를 붙인다.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.market import fetch_ohlcv, fetch_ohlcv_batch, is_korean_ticker  # noqa: E402
from core.snapshot import (  # noqa: E402
    SIM_DEFAULTS,
    load_sim_config,
    load_universe,
    load_watchlist,
    now_kst_iso,
    sanitize_json,
    select_universe,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("backtest_strategies")

STRATEGY_DEFS = {
    "pullback": {
        "label": "눌림목 매수",
        "rules": "MA20>MA60 · 20일선 눌림 후 반등 · RSI 35~60",
    },
    "breakout": {
        "label": "추세 돌파",
        "rules": "20일 신고가 + 거래량 1.2배 + 정배열",
    },
}


def krx_tick_size(price: float) -> int:
    """KRX 2023 개정 호가 단위."""
    if price < 2_000:
        return 1
    if price < 5_000:
        return 5
    if price < 20_000:
        return 10
    if price < 50_000:
        return 50
    if price < 200_000:
        return 100
    if price < 500_000:
        return 500
    return 1_000


def floor_tick_price(val: float, currency: str = "KRW") -> float | int:
    """KRX 호가 단위 내림(KRW) / 소수 2자리 내림(USD)."""
    if not math.isfinite(val) or val <= 0:
        return 0
    if str(currency).upper() == "KRW":
        tick = krx_tick_size(val)
        return int(math.floor(val / tick) * tick)
    return round(math.floor(val * 100.0 + 1e-9) / 100.0, 2)


def _step_down_one_tick(val: float, currency: str = "KRW") -> float | int:
    if str(currency).upper() == "KRW":
        tick = krx_tick_size(max(1.0, val - 1.0))
        return max(1, int(val) - tick)
    return round(max(0.01, val - 0.01), 2)


def _calc_rsi14(close: pd.Series) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.rolling(14, min_periods=14).mean()
    avg_loss = loss.rolling(14, min_periods=14).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi = rsi.where(avg_loss > 0, np.where(avg_gain > 0, 100.0, 50.0))
    return rsi


def _calc_atr14(df: pd.DataFrame) -> pd.Series:
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    close = df["Close"].astype(float)
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.rolling(14, min_periods=14).mean()


def _prepare_indicators(df: pd.DataFrame) -> pd.DataFrame:
    work = df.copy()
    work["Close"] = work["Close"].astype(float)
    work["High"] = work["High"].astype(float) if "High" in work.columns else work["Close"]
    work["Low"] = work["Low"].astype(float) if "Low" in work.columns else work["Close"]
    work["Volume"] = work["Volume"].astype(float) if "Volume" in work.columns else 0.0

    work["ma5"] = work["Close"].rolling(5).mean()
    work["ma20"] = work["Close"].rolling(20).mean()
    work["ma60"] = work["Close"].rolling(60).mean()
    work["vol_ma20"] = work["Volume"].rolling(20).mean()
    work["high20_prev"] = work["High"].shift(1).rolling(20).max()
    work["rsi14"] = _calc_rsi14(work["Close"])
    work["atr14"] = _calc_atr14(work)
    return work


def run_strategy_backtest(
    df: pd.DataFrame,
    strategy: str,
    *,
    bars: int = 90,
    is_kr: bool = True,
    fee_policy: Optional[dict[str, Any]] = None,
    win_start: Optional[int] = None,
    win_end: Optional[int] = None,
    close_at_end: bool = False,
) -> dict[str, Any]:
    """
    단일 종목 · 단일 전략('pullback' 또는 'breakout') 백테스트.
    - 1회 1포지션(자본 100%)
    - 손절(-7%)·목표(+15%)는 당일 저가/고가 터치 기준 (동시 터치 시 손절 우선)
    - 종가 2봉 연속 MA20 하회 또는 보유 20거래일 초과 시 종가 청산
    - `win_start`/`win_end` 를 주면 그 구간(인덱스, end 미포함)만 평가한다(학습/검증 분할용).
      `close_at_end=True` 이면 구간 마지막 봉 종가로 미청산 포지션을 강제 청산해 표본에서 빼지 않는다.
    """
    fp = fee_policy or SIM_DEFAULTS["fee_policy"]
    buy_bps = float(fp.get("buy_bps", 1.5))
    sell_bps = float(fp.get("sell_bps", 1.5))
    tax_bps = float(fp.get("tax_bps_kr", 20.0)) if is_kr else float(fp.get("tax_bps_us", 0.0))

    work = _prepare_indicators(df)
    n = len(work)
    start_idx = max(60, n - max(1, bars)) if win_start is None else max(0, int(win_start))
    end_idx = n if win_end is None else max(start_idx + 1, min(n, int(win_end)))

    closes = work["Close"].to_numpy()
    highs = work["High"].to_numpy()
    lows = work["Low"].to_numpy()
    vols = work["Volume"].to_numpy()
    ma5 = work["ma5"].to_numpy()
    ma20 = work["ma20"].to_numpy()
    ma60 = work["ma60"].to_numpy()
    vol_ma20 = work["vol_ma20"].to_numpy()
    high20_prev = work["high20_prev"].to_numpy()
    rsi14 = work["rsi14"].to_numpy()

    in_pos = False
    entry_idx = -1
    entry_price = 0.0
    below_ma20_streak = 0

    trade_rets: list[float] = []
    hold_days_list: list[int] = []
    equity = 1.0
    peak_eq = 1.0
    max_dd = 0.0

    for i in range(start_idx, end_idx):
        c = closes[i]
        h = highs[i]
        lo = lows[i]
        m20 = ma20[i]

        if in_pos:
            held = i - entry_idx
            stop_px = entry_price * 0.93
            target_px = entry_price * 1.15

            exit_px: Optional[float] = None
            # 보수적 우선순위: 같은 봉에서 손절·목표가 동시 터치 → 손절 우선
            if lo <= stop_px:
                exit_px = stop_px
            elif h >= target_px:
                exit_px = target_px
            else:
                if math.isfinite(m20) and c < m20:
                    below_ma20_streak += 1
                else:
                    below_ma20_streak = 0
                if below_ma20_streak >= 2 or held > 20:
                    exit_px = c

            # 포지션 평가 기준 일간 MDD 반영
            mtm_px = exit_px if exit_px is not None else c
            cur_eq = equity * (mtm_px / entry_price)
            if cur_eq > peak_eq:
                peak_eq = cur_eq
            dd = (cur_eq / peak_eq) - 1.0 if peak_eq > 0 else 0.0
            if dd < max_dd:
                max_dd = dd

            if exit_px is not None:
                net_ret = (exit_px * (1.0 - (sell_bps + tax_bps) / 10000.0)) / (
                    entry_price * (1.0 + buy_bps / 10000.0)
                ) - 1.0
                trade_rets.append(net_ret)
                hold_days_list.append(held)
                equity *= (1.0 + net_ret)
                if equity > peak_eq:
                    peak_eq = equity
                dd_after = (equity / peak_eq) - 1.0 if peak_eq > 0 else 0.0
                if dd_after < max_dd:
                    max_dd = dd_after
                in_pos = False
                entry_idx = -1
                entry_price = 0.0
                below_ma20_streak = 0
            continue

        # 미보유: 진입 조건 점검
        m5 = ma5[i]
        m60 = ma60[i]
        r = rsi14[i]
        if not (math.isfinite(c) and math.isfinite(m20) and math.isfinite(m60) and math.isfinite(r)):
            continue

        should_enter = False
        if strategy == "pullback":
            recent_touch = False
            for j in range(max(0, i - 2), i + 1):
                if math.isfinite(ma20[j]) and lows[j] <= ma20[j] * 1.01:
                    recent_touch = True
                    break
            if (m20 > m60) and recent_touch and (c >= m20) and (35.0 <= r <= 60.0):
                should_enter = True
        elif strategy == "breakout":
            h20 = high20_prev[i]
            vm20 = vol_ma20[i]
            if (
                math.isfinite(m5)
                and math.isfinite(h20)
                and math.isfinite(vm20)
                and vm20 > 0
                and (c > h20)
                and (vols[i] > 1.2 * vm20)
                and (m5 > m20 > m60)
                and (r < 78.0)
            ):
                should_enter = True

        if should_enter and c > 0:
            in_pos = True
            entry_idx = i
            entry_price = c
            below_ma20_streak = 0

    # 검증 구간 끝: 보유 중이면 마지막 봉 종가로 청산(표본 누락 방지)
    if in_pos and close_at_end and end_idx - 1 >= 0:
        exit_px = float(closes[end_idx - 1])
        if math.isfinite(exit_px) and exit_px > 0 and entry_price > 0:
            net_ret = (exit_px * (1.0 - (sell_bps + tax_bps) / 10000.0)) / (
                entry_price * (1.0 + buy_bps / 10000.0)
            ) - 1.0
            trade_rets.append(net_ret)
            hold_days_list.append(max(1, (end_idx - 1) - entry_idx))
            equity *= (1.0 + net_ret)
            if equity > peak_eq:
                peak_eq = equity
            dd_after = (equity / peak_eq) - 1.0 if peak_eq > 0 else 0.0
            if dd_after < max_dd:
                max_dd = dd_after

    return _summarize_trades(trade_rets, hold_days_list, max_dd)


def _confidence_for(trades: int) -> str:
    """Phase 9.3 고정 규칙: >=10 보통 · 5~9 낮음 · <5 표본 부족."""
    cnt = int(trades)
    if cnt >= 10:
        return "보통"
    if cnt >= 5:
        return "낮음"
    return "표본 부족"


def _compact_block(summary: dict[str, Any]) -> dict[str, Any]:
    """train/test 블록용 축약 요약(파일 크기 < 60KB 유지)."""
    return {
        "trades": int(summary.get("trades", 0) or 0),
        "win_rate_pct": summary.get("win_rate_pct"),
        "avg_ret_pct": summary.get("avg_ret_pct"),
        "mdd_pct": summary.get("mdd_pct"),
    }


def _summarize_trades(trade_rets: list[float], hold_days: list[int], max_dd: float) -> dict[str, Any]:
    cnt = len(trade_rets)
    if cnt == 0:
        return {
            "trades": 0,
            "win_rate_pct": 0.0,
            "avg_ret_pct": 0.0,
            "avg_win_pct": 0.0,
            "avg_loss_pct": 0.0,
            "payoff": 0.0,
            "profit_factor": 0.0,
            "expectancy_pct": 0.0,
            "mdd_pct": round(max_dd * 100.0, 2),
            "best_pct": 0.0,
            "worst_pct": 0.0,
            "avg_hold_days": 0.0,
            "confidence": "표본 부족",
        }

    wins = [r for r in trade_rets if r > 0]
    losses = [r for r in trade_rets if r <= 0]
    win_rate = len(wins) / cnt
    avg_ret = sum(trade_rets) / cnt
    avg_win = (sum(wins) / len(wins)) if wins else 0.0
    avg_loss = (sum(losses) / len(losses)) if losses else 0.0
    sum_win = sum(wins)
    sum_loss = abs(sum(losses))

    payoff = (avg_win / abs(avg_loss)) if avg_loss < 0 else (avg_win * 100.0 if avg_win > 0 else 0.0)
    profit_factor = (sum_win / sum_loss) if sum_loss > 0 else (99.0 if sum_win > 0 else 0.0)
    expectancy = win_rate * avg_win + (1.0 - win_rate) * avg_loss
    confidence = _confidence_for(cnt)

    return {
        "trades": cnt,
        "win_rate_pct": round(win_rate * 100.0, 1),
        "avg_ret_pct": round(avg_ret * 100.0, 2),
        "avg_win_pct": round(avg_win * 100.0, 2),
        "avg_loss_pct": round(avg_loss * 100.0, 2),
        "payoff": round(payoff, 2),
        "profit_factor": round(min(99.0, profit_factor), 2),
        "expectancy_pct": round(expectancy * 100.0, 2),
        "mdd_pct": round(max_dd * 100.0, 2),
        "best_pct": round(max(trade_rets) * 100.0, 2),
        "worst_pct": round(min(trade_rets) * 100.0, 2),
        "avg_hold_days": round(sum(hold_days) / len(hold_days), 1) if hold_days else 0.0,
        "confidence": confidence,
    }


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def recommend_levels(
    *,
    price: float,
    ma20: Optional[float],
    low_60d: Optional[float],
    atr_pct: Optional[float],
    currency: str,
    pullback: dict[str, Any],
    breakout: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """
    §7.3.3 추천 매수선 산출 & 불변식 강제:
      - buy1 < price, buy2 < buy1, buy1/price >= 0.90
      - KRX 호가 단위 내림 (미국은 소수 2자리 내림)
    """
    atr_p = float(atr_pct) if (atr_pct is not None and math.isfinite(float(atr_pct)) and float(atr_pct) > 0) else 4.0

    # 1) buy1_raw: MA20 <= price이면 min(price*0.98, MA20), 역배열(MA20 > price)이면 price*0.98
    if ma20 is not None and math.isfinite(ma20) and 0 < ma20 <= price:
        buy1_raw = min(price * 0.98, ma20)
    else:
        buy1_raw = price * 0.98

    buy1 = floor_tick_price(buy1_raw, currency)
    # 불변식: buy1/price >= 0.90 → 위반 시 price*0.99 하한으로 보정
    if price > 0 and (buy1 / price) < 0.90:
        buy1 = floor_tick_price(price * 0.99, currency)
    # 불변식: buy1 < price
    if buy1 >= price:
        buy1 = _step_down_one_tick(price, currency)
    if price > 0 and (buy1 / price) < 0.90:
        # 극저가 예외 보호
        buy1 = floor_tick_price(price * 0.99, currency)
        if buy1 >= price:
            buy1 = _step_down_one_tick(price, currency)

    # 2) buy2_raw: min(buy1*0.97, max(low_60d, price*0.93))
    floor_60 = max(float(low_60d), price * 0.93) if (low_60d is not None and math.isfinite(float(low_60d)) and float(low_60d) > 0) else (price * 0.93)
    buy2_raw = min(buy1 * 0.97, floor_60)
    buy2 = floor_tick_price(buy2_raw, currency)
    if buy2 >= buy1 or buy2 <= 0:
        buy2 = floor_tick_price(buy1 * 0.97, currency)
        if buy2 >= buy1:
            buy2 = _step_down_one_tick(buy1, currency)

    tp_pct = round(_clamp(atr_p * 1.5, 3.0, 15.0), 1)
    sl_pct = round(-_clamp(atr_p * 1.0, 2.0, 7.0), 1)

    # 전략 선택 게이트는 기존과 동일(3건 이상). 5건 미만은 confidence 로만 '표본 부족'을 표시하고
    # 추천선 계산에는 그대로 쓴다(§9.3 규칙).
    pb_ok = int(pullback.get("trades", 0)) >= 3
    bo_ok = int(breakout.get("trades", 0)) >= 3
    if not pb_ok and not bo_ok:
        better = "none"
        confidence = "낮음"
        strat_note = f"표본 부족(눌림목 {pullback.get('trades', 0)}건·돌파 {breakout.get('trades', 0)}건)"
    else:
        if pb_ok and bo_ok:
            better = "pullback" if pullback.get("expectancy_pct", 0) >= breakout.get("expectancy_pct", 0) else "breakout"
        elif pb_ok:
            better = "pullback"
        else:
            better = "breakout"
        chosen = pullback if better == "pullback" else breakout
        # 추천선 신뢰도는 '보통' 아니면 '낮음' 두 단계만 노출한다(표본 부족 표기는 전략 블록에서).
        confidence = "보통" if str(chosen.get("confidence")) == "보통" else "낮음"
        lbl = STRATEGY_DEFS[better]["label"]
        strategy_conf = str(chosen.get("confidence") or "낮음")
        strat_note = f"{lbl} 승률 {chosen.get('win_rate_pct', 0):.0f}%({chosen.get('trades', 0)}건)"
        if strategy_conf == "표본 부족":
            strat_note += " · 표본 부족"

    ma_txt = f"20일선({round(ma20):,})" if (ma20 is not None and math.isfinite(ma20) and currency == "KRW") else (
        f"20일선(${ma20:,.2f})" if (ma20 is not None and math.isfinite(ma20)) else "현재가 기준"
    )
    basis = f"{ma_txt} · ATR {atr_p:.1f}% · {strat_note}"

    return better, {
        "buy1": buy1,
        "buy2": buy2,
        "tp_pct": tp_pct,
        "sl_pct": sl_pct,
        "basis": basis,
        "confidence": confidence,
    }


BENCHMARKS: dict[str, dict[str, str]] = {
    "KR": {"symbol": "^KS11", "label": "KOSPI"},
    "US": {"symbol": "^GSPC", "label": "S&P 500"},
}


def _fetch_bench_close(market: str, cache_dir: Optional[str], ttl_sec: int) -> Optional[pd.Series]:
    """시장 벤치마크 종가 시리즈(없으면 None — bench_pct 는 null 로 남는다)."""
    meta = BENCHMARKS.get(market)
    if not meta:
        return None
    try:
        df = fetch_ohlcv(meta["symbol"], period="1y", cache_dir=cache_dir, ttl_sec=ttl_sec)
        if df is None or df.empty or "Close" not in df.columns:
            return None
        return df["Close"].astype(float).dropna()
    except Exception as e:  # noqa: BLE001
        logger.warning("벤치마크 수집 실패 (%s): %s", meta["symbol"], e)
        return None


def _window_bench_pct(bench: Optional[pd.Series], dates: pd.Index, start_pos: int) -> Optional[float]:
    """검증 구간(start_pos ~ 마지막 봉) 같은 날짜 기준 지수 수익률(% )."""
    if bench is None or len(bench) == 0 or len(dates) == 0:
        return None
    try:
        aligned = bench.reindex(dates).ffill()
        b0 = float(aligned.iloc[start_pos])
        b1 = float(aligned.iloc[-1])
    except Exception:  # noqa: BLE001
        return None
    if not (math.isfinite(b0) and math.isfinite(b1)) or b0 <= 0:
        return None
    return round((b1 / b0 - 1.0) * 100.0, 2)


def build_backtest_strategies(
    *,
    watchlist_path: Path = Path("watchlist.json"),
    sim_config_path: Path = Path("sim_config.json"),
    bars: int = 180,
    warmup: int = 120,
    max_tickers: int = 35,
    cache_dir: Optional[str] = "cache",
    ttl_sec: int = 3600,
    split: float = 0.6,
    universe_path: Path = Path("universe.json"),
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Phase 9.3: `bars` 전체 구간을 `split` 비율로 앞(학습)/뒤(검증)로 나눠
    두 블록의 승률을 함께 내고, 같은 검증 구간의 시장 지수 수익률(bench_pct)과
    초과수익(excess_pct)을 붙인다.
    """
    wl_doc = load_watchlist(watchlist_path)
    uni = load_universe(universe_path)
    if uni and uni.get("max_tickers"):
        if int(max_tickers) != int(uni["max_tickers"]):
            logger.info(
                "유니버스 상한: universe.json(%d종목) 우선 — 레거시 --max-tickers=%s 무시",
                uni["max_tickers"], max_tickers,
            )
        max_tickers = int(uni["max_tickers"])
    universe = select_universe(
        wl_doc["watchlist"], max_tickers=max_tickers, universe_items=(uni or {}).get("tickers")
    )
    batch_dfs = fetch_ohlcv_batch(
        [item["ticker"] for item in universe], period="1y", cache_dir=cache_dir, ttl_sec=ttl_sec
    )
    sim_cfg = load_sim_config(sim_config_path)
    fee_policy = sim_cfg.get("fee_policy") or SIM_DEFAULTS["fee_policy"]
    split = min(0.9, max(0.3, float(split)))

    tickers_out: dict[str, Any] = {}
    extra_files: dict[str, Any] = {}
    warnings: list[str] = []
    win_from = ""
    win_to = ""
    train_from = train_to = test_from = test_to = ""
    train_bars = test_bars = 0
    bench_cache: dict[str, Optional[pd.Series]] = {}

    for item in universe:
        t = item["ticker"]
        is_kr = is_korean_ticker(t)
        currency = item["currency"]
        try:
            df = batch_dfs.get(t)
            if df is None or df.empty:
                df = fetch_ohlcv(t, period="1y", cache_dir=cache_dir, ttl_sec=ttl_sec)
            if df is None or df.empty or len(df) < 65:
                warnings.append(f"{t}: 데이터 부족({0 if df is None else len(df)}봉)")
                continue

            # warmup + bars 기준 최소 길이 확보
            work = _prepare_indicators(df)
            n_work = len(work)
            tail_bars = min(bars, max(1, n_work - 60))
            win_start_pos = n_work - tail_bars
            split_pos = win_start_pos + max(5, int(round(tail_bars * split)))
            split_pos = min(split_pos, n_work - 1)
            if not win_from:
                win_from = work.index[win_start_pos].strftime("%Y-%m-%d")
                win_to = work.index[-1].strftime("%Y-%m-%d")
                train_from = work.index[win_start_pos].strftime("%Y-%m-%d")
                train_to = work.index[split_pos - 1].strftime("%Y-%m-%d")
                test_from = work.index[split_pos].strftime("%Y-%m-%d")
                test_to = win_to
                train_bars = split_pos - win_start_pos
                test_bars = n_work - split_pos

            pb = run_strategy_backtest(df, "pullback", bars=bars, is_kr=is_kr, fee_policy=fee_policy)
            bo = run_strategy_backtest(df, "breakout", bars=bars, is_kr=is_kr, fee_policy=fee_policy)
            pb_train = run_strategy_backtest(
                df, "pullback", is_kr=is_kr, fee_policy=fee_policy,
                win_start=win_start_pos, win_end=split_pos, close_at_end=True,
            )
            pb_test = run_strategy_backtest(
                df, "pullback", is_kr=is_kr, fee_policy=fee_policy,
                win_start=split_pos, win_end=n_work, close_at_end=True,
            )
            bo_train = run_strategy_backtest(
                df, "breakout", is_kr=is_kr, fee_policy=fee_policy,
                win_start=win_start_pos, win_end=split_pos, close_at_end=True,
            )
            bo_test = run_strategy_backtest(
                df, "breakout", is_kr=is_kr, fee_policy=fee_policy,
                win_start=split_pos, win_end=n_work, close_at_end=True,
            )

            last_price = float(work["Close"].iloc[-1])
            ma20_val = float(work["ma20"].iloc[-1]) if pd.notna(work["ma20"].iloc[-1]) else None
            low60_val = float(work["Low"].tail(60).min()) if len(work) >= 1 else None
            atr_val = float(work["atr14"].iloc[-1]) if pd.notna(work["atr14"].iloc[-1]) else None
            atr_pct = round((atr_val / last_price) * 100.0, 2) if (atr_val and last_price > 0) else 4.0

            better, recommended = recommend_levels(
                price=last_price,
                ma20=ma20_val,
                low_60d=low60_val,
                atr_pct=atr_pct,
                currency=currency,
                pullback=pb,
                breakout=bo,
            )

            # 검증 구간 지표: 추천 전략의 test 블록(없 으면 거래가 많은 쪽)
            if better == "pullback":
                test_pick = pb_test
            elif better == "breakout":
                test_pick = bo_test
            else:
                test_pick = pb_test if pb_test["trades"] >= bo_test["trades"] else bo_test
            test_trades = int(test_pick.get("trades", 0) or 0)
            test_win = test_pick.get("win_rate_pct") if test_trades > 0 else None
            test_avg = test_pick.get("avg_ret_pct") if test_trades > 0 else None

            market = "KR" if is_kr else "US"
            if market not in bench_cache:
                bench_cache[market] = _fetch_bench_close(market, cache_dir, ttl_sec)
                if bench_cache[market] is None:
                    warnings.append(f"benchmark: {BENCHMARKS[market]['symbol']} 수집 실패 (bench_pct null)")
            bench_pct = _window_bench_pct(bench_cache[market], work.index, split_pos)
            excess_pct = (
                round(float(test_avg) - float(bench_pct), 2)
                if (test_avg is not None and bench_pct is not None)
                else None
            )

            tickers_out[t] = {
                "code": item["code"],
                "name": item["name"],
                "currency": currency,
                "price": round(last_price) if is_kr else round(last_price, 2),
                "atr_pct": atr_pct,
                "bench_pct": bench_pct,
                "excess_pct": excess_pct,
                "test_win_rate_pct": test_win,
                "pullback": {**pb, "train": _compact_block(pb_train), "test": _compact_block(pb_test)},
                "breakout": {**bo, "train": _compact_block(bo_train), "test": _compact_block(bo_test)},
                "better": better,
                "recommended": recommended,
            }
            extra_files[f"bt/{item['code']}.json"] = tickers_out[t]
        except Exception as e:
            logger.warning("백테스트 실패 (%s): %s", t, e)
            warnings.append(f"{t}: {e}")

    if not tickers_out:
        raise RuntimeError("모든 종목 백테스트에 실패했습니다.")

    payload: dict[str, Any] = {
        "schema": 1,
        "generated_at": now_kst_iso(),
        "window": {
            "bars": train_bars + test_bars,
            "from": win_from,
            "to": win_to,
            "split": round(split, 2),
            "train": {"bars": train_bars, "from": train_from, "to": train_to},
            "test": {"bars": test_bars, "from": test_from, "to": test_to},
        },
        "benchmarks": {k: v["label"] for k, v in BENCHMARKS.items()},
        "fees": {
            "buy_bps": float(fee_policy.get("buy_bps", 1.5)),
            "sell_bps": float(fee_policy.get("sell_bps", 1.5)),
            "tax_bps_kr": float(fee_policy.get("tax_bps_kr", 20.0)),
            "tax_bps_us": float(fee_policy.get("tax_bps_us", 0.0)),
        },
        "strategy_defs": STRATEGY_DEFS,
        "tickers": tickers_out,
        "warnings": warnings,
    }

    # 크기 상한(60KB) 보호: 초과 시 select_universe 순서 상위만 남기고 truncated=True
    size_cap = 60 * 1024
    sanitized = sanitize_json(payload)
    encoded = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > size_cap:
        keys = list(sanitized["tickers"].keys())
        while len(keys) > 1 and len(encoded) > size_cap:
            keys.pop()
            sanitized["tickers"] = {k: sanitized["tickers"][k] for k in keys}
            sanitized["truncated"] = True
            encoded = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    return sanitized, extra_files


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build per-stock pullback vs breakout backtest & recommended buy levels.")
    parser.add_argument("--out", default="docs/data/backtest_strategies.json", help="출력 파일 경로")
    parser.add_argument("--bars", type=int, default=180, help="성과 산출 거래일 수 (기본: 180)")
    parser.add_argument("--split", type=float, default=0.6, help="학습/검증 분할 비율 (기본: 0.6 = 앞 60%% 학습 · 뒤 40%% 검증)")
    parser.add_argument("--warmup", type=int, default=120, help="지표 예열 봉 수 (기본: 120)")
    parser.add_argument("--max-tickers", type=int, default=35, help="최대 종목 수 (기본: 35)")
    parser.add_argument("--watchlist", default="watchlist.json", help="watchlist.json 경로")
    parser.add_argument("--sim-config", default="sim_config.json", help="sim_config.json 경로")
    parser.add_argument("--cache-dir", default="cache", help="OHLCV 캐시 디렉터리")
    parser.add_argument("--universe", default="universe.json", help="universe.json 경로 (있으면 종목 수·목록 우선)")
    parser.add_argument("--no-cache", action="store_true", help="캐시 비활성화")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out_path = Path(args.out)
    cache_dir = None if args.no_cache else str(ROOT_DIR / args.cache_dir)
    try:
        doc, extra_files = build_backtest_strategies(
            watchlist_path=Path(args.watchlist),
            sim_config_path=Path(args.sim_config),
            bars=max(10, args.bars),
            warmup=max(60, args.warmup),
            max_tickers=max(1, args.max_tickers),
            cache_dir=cache_dir,
            split=args.split,
            universe_path=Path(args.universe),
        )
    except Exception as e:
        logger.error("전략 백테스트 중단 (직전 파일 보존): %s", e)
        return 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".json.tmp")
    text = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if len(text.encode("utf-8")) > 58 * 1024:
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(out_path)
    # 종목별 상세 카드용 파일(bt/<code>.json) — 상위 종목은 backtest_strategies.json에, 나머지는 지연 로딩
    if extra_files:
        for rel_path, payload in extra_files.items():
            target = out_path.parent / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_item = target.with_suffix(".json.tmp")
            tmp_item.write_text(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
                encoding="utf-8",
            )
            tmp_item.replace(target)
        logger.info("종목별 백테스트 파일 %d개 갱신 (bt/*.json)", len(extra_files))
    logger.info(
        "backtest_strategies.json 생성 완료 (지수 %d종목, 전체 %d종목, %.1f KB, warnings=%d)",
        len(doc.get("tickers", {})),
        len(extra_files) or len(doc.get("tickers", {})),
        out_path.stat().st_size / 1024.0,
        len(doc.get("warnings", [])),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
