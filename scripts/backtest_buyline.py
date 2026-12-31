#!/usr/bin/env python3
"""
scripts/backtest_buyline.py — 매수선(buy1/buy2) 규칙 워크포워드 백테스트 (Phase 15-1).

look-ahead 0 원칙:
  - 매 거래일 i(워밍업 이후)마다 df.iloc[:i+1] 만으로 지표(ma20/ma60/atr14/low_60d)·종합점수·추천 매수선을 계산한다.
  - recommend_levels() 는 scripts/backtest_strategies.py 에서 직접 import 해 단일 소스를 유지한다.
  - 진입은 다음 봉 i+1 부터 low <= buy1(또는 buy2) 일 때 지정가 체결(시가가 더 낮으면 시가 체결).
  - 청산은 손절 우선(동시 터치 시) · 목표가 도달 · 20거래일 시간청산(종가) 중 먼저 오는 것.
  - 워크포워드: 앞 60%(train)에서만 12조합 중 최고 파라미터를 선택해 뒤 40%(test)에 그대로 적용한다.

사용 예시:
    python scripts/backtest_buyline.py --out docs/data/buyline_backtest.json \
        --bars 360 --split 0.6 --max-tickers 60 --cache-dir cache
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

from core.factors import evaluate_multifactor, load_score_model  # noqa: E402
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
from scripts.backtest_strategies import (  # noqa: E402
    BENCHMARKS,
    _prepare_indicators,
    recommend_levels,
)
from utils.indicators import calculate_atr_series, calculate_bollinger_bands, calculate_macd  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("backtest_buyline")

MA_WINDOWS = (20, 60)
ATR_MULTS = (1.0, 1.5, 2.0)
MIN_SCORES = (5, 6)
DEFAULT_COMBO = (20, 1.5, 5)
MAX_HOLD_DAYS = 20
ORDER_TTL_DAYS = 10
SIZE_CAP_BYTES = 120 * 1024


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _confidence_buyline(entries: int) -> str:
    """entries < 5(및 10 미만)는 '낮음', 10 이상은 '보통'."""
    return "보통" if int(entries) >= 10 else "낮음"


def _fetch_bench_close_2y(market: str, cache_dir: Optional[str], ttl_sec: int) -> Optional[pd.Series]:
    meta = BENCHMARKS.get(market)
    if not meta:
        return None
    try:
        df = fetch_ohlcv(meta["symbol"], period="2y", cache_dir=cache_dir, ttl_sec=ttl_sec)
        if df is None or df.empty or "Close" not in df.columns:
            return None
        return df["Close"].astype(float).dropna().sort_index()
    except Exception as e:  # noqa: BLE001
        logger.warning("벤치마크 수집 실패 (%s): %s", meta["symbol"], e)
        return None


def _trade_bench_return(
    bench: Optional[pd.Series],
    entry_dt: pd.Timestamp,
    exit_dt: pd.Timestamp,
) -> Optional[float]:
    """진입일~청산일 같은 구간의 벤치마크 수익률(소수, 예: 0.02 = +2%)."""
    if bench is None or len(bench) < 2:
        return None
    try:
        s_entry = bench.loc[:entry_dt]
        s_exit = bench.loc[:exit_dt]
        if s_entry.empty or s_exit.empty:
            return None
        b0 = float(s_entry.iloc[-1])
        b1 = float(s_exit.iloc[-1])
        if not (math.isfinite(b0) and math.isfinite(b1)) or b0 <= 0:
            return None
        return (b1 / b0) - 1.0
    except Exception:  # noqa: BLE001
        return None


def compute_day_snapshot(
    df_up_to_i: pd.DataFrame,
    *,
    currency: str,
    is_kr: bool,
    bench_up_to_i: Optional[pd.Series] = None,
    score_model: Optional[dict[str, Any]] = None,
    ma_window: int = 20,
    atr_mult: float = 1.5,
) -> Optional[dict[str, Any]]:
    """
    단일 거래일 i 의 관측치(df_up_to_i = df.iloc[:i+1])만으로
    종합점수(final_score)와 매수선(buy1/buy2/tp_pct/sl_pct)을 계산한다.

    미래 봉이 인자 자체에 전달되지 않으므로 구조적으로 look-ahead 0 를 보장한다.
    """
    if df_up_to_i is None or len(df_up_to_i) < 60:
        return None
    work = _prepare_indicators(df_up_to_i)
    last = work.iloc[-1]
    close_i = float(last["Close"])
    if not math.isfinite(close_i) or close_i <= 0:
        return None

    ma20_val = float(last["ma20"]) if pd.notna(last["ma20"]) else None
    ma60_val = float(last["ma60"]) if pd.notna(last["ma60"]) else None
    atr_val = float(last["atr14"]) if pd.notna(last["atr14"]) else None
    atr_pct = round((atr_val / close_i) * 100.0, 2) if (atr_val is not None and math.isfinite(atr_val) and atr_val > 0) else 4.0
    low_60d = float(work["Low"].tail(60).min())

    prices = work["Close"]
    volumes = work["Volume"]
    highs = work["High"]
    lows = work["Low"]

    macd_s, macd_sig_s, macd_hist_s = calculate_macd(prices)
    bb_up, bb_sma, bb_lo = calculate_bollinger_bands(prices)

    curr_macd = float(macd_s.iloc[-1]) if pd.notna(macd_s.iloc[-1]) else 0.0
    prev_macd = float(macd_s.iloc[-2]) if len(macd_s) >= 2 and pd.notna(macd_s.iloc[-2]) else 0.0
    curr_sig = float(macd_sig_s.iloc[-1]) if pd.notna(macd_sig_s.iloc[-1]) else 0.0
    prev_sig = float(macd_sig_s.iloc[-2]) if len(macd_sig_s) >= 2 and pd.notna(macd_sig_s.iloc[-2]) else 0.0
    curr_hist = float(macd_hist_s.iloc[-1]) if pd.notna(macd_hist_s.iloc[-1]) else 0.0
    prev_hist = float(macd_hist_s.iloc[-2]) if len(macd_hist_s) >= 2 and pd.notna(macd_hist_s.iloc[-2]) else 0.0
    macd_golden = bool(prev_macd < prev_sig and curr_macd > curr_sig)

    cur_bb_up = float(bb_up.iloc[-1]) if pd.notna(bb_up.iloc[-1]) else 0.0
    cur_bb_lo = float(bb_lo.iloc[-1]) if pd.notna(bb_lo.iloc[-1]) else 0.0
    cur_bb_sma = float(bb_sma.iloc[-1]) if pd.notna(bb_sma.iloc[-1]) else 0.0
    bb_width = ((cur_bb_up - cur_bb_lo) / cur_bb_sma) if cur_bb_sma > 0 else 0.0
    rsi_i = float(last["rsi14"]) if pd.notna(last["rsi14"]) else 50.0
    # P2: 라이브 스냅샷(utils.indicators.calculate_atr: 2일 종가 레인지 14일 평균)과 같은 정의로 atr_ratio 를 만든다.
    #     (예전에는 TR14 인 atr_val 을 그대로 써서 백테스트 risk 점수·high_volatility 가 실운영과 다른 척도였다)
    snap_atr_val = float(calculate_atr_series(prices).iloc[-1]) if len(prices) >= 15 else None
    atr_ratio = (
        (snap_atr_val / close_i)
        if (snap_atr_val is not None and math.isfinite(snap_atr_val) and close_i > 0)
        else 0.0
    )
    breakout_52w = bool(len(prices) >= 252 and close_i > float(prices.iloc[-252:-1].max()))

    idx_name = "KOSPI" if is_kr else "S&P 500"
    mf = evaluate_multifactor(
        prices=prices,
        volumes=volumes,
        highs=highs,
        lows=lows,
        index_prices=bench_up_to_i,
        index_name=idx_name,
        daily_snapshot={
            "rsi": rsi_i,
            "macd_hist": curr_hist,
            "bb_lower": cur_bb_lo,
            "bb_sma": cur_bb_sma,
            "bb_width": bb_width,
            "atr_ratio": atr_ratio,
            "high_volatility": atr_ratio > 0.05,
            "breakout_52w": breakout_52w,
        },
        macd_golden=macd_golden,
        prev_macd_hist=prev_hist,
        is_kr=is_kr,
        model=score_model,
    )

    ma_ref = ma20_val if ma_window == 20 else ma60_val
    _, rec = recommend_levels(
        price=close_i,
        ma20=ma_ref,
        low_60d=low_60d,
        atr_pct=atr_pct,
        currency=currency,
        pullback={},
        breakout={},
    )
    tp_pct = round(_clamp(atr_pct * float(atr_mult), 3.0, 15.0), 1)
    sl_pct = float(rec["sl_pct"])

    return {
        "score": int(mf["final_score"]),
        "price": close_i,
        "atr_pct": atr_pct,
        "buy1": float(rec["buy1"]),
        "buy2": float(rec["buy2"]),
        "tp_pct": tp_pct,
        "sl_pct": sl_pct,
    }


def _precompute_daily_contexts(
    df: pd.DataFrame,
    *,
    warmup: int,
    currency: str,
    is_kr: bool,
    bench_series: Optional[pd.Series] = None,
    score_model: Optional[dict[str, Any]] = None,
) -> list[Optional[dict[str, Any]]]:
    """
    워밍업 이후 매 거래일 i 에 대해 df.iloc[:i+1] 만으로 지표·점수·MA20/MA60 기준 매수선을 계산한다.
    (동일 종목에 대해 12조합 민감도를 빠르게 재사용하면서도 look-ahead 0 을 엄격히 지킨다.)
    """
    n = len(df)
    ctxs: list[Optional[dict[str, Any]]] = [None] * n
    if n <= warmup:
        return ctxs

    # _prepare_indicators 및 MACD/BB는 모두 과거 봉만 참조하는 순수 인과(causal) 롤링/EWM 연산이다.
    # 매 봉 i 마다 iloc[:i+1] 로 슬라이싱해 미래 봉 접근을 구조적으로 차단한다.
    work_all = _prepare_indicators(df)
    macd_s, macd_sig_s, macd_hist_s = calculate_macd(work_all["Close"])
    bb_up_s, bb_sma_s, bb_lo_s = calculate_bollinger_bands(work_all["Close"])
    idx_name = "KOSPI" if is_kr else "S&P 500"

    for i in range(warmup, n):
        hist = work_all.iloc[: i + 1]
        last = hist.iloc[-1]
        close_i = float(last["Close"])
        if not math.isfinite(close_i) or close_i <= 0:
            continue

        ma20_val = float(last["ma20"]) if pd.notna(last["ma20"]) else None
        ma60_val = float(last["ma60"]) if pd.notna(last["ma60"]) else None
        atr_val = float(last["atr14"]) if pd.notna(last["atr14"]) else None
        atr_pct = round((atr_val / close_i) * 100.0, 2) if (atr_val is not None and math.isfinite(atr_val) and atr_val > 0) else 4.0
        low_60d = float(hist["Low"].tail(60).min())

        prices_i = hist["Close"]
        vols_i = hist["Volume"]
        highs_i = hist["High"]
        lows_i = hist["Low"]

        curr_macd = float(macd_s.iloc[i]) if pd.notna(macd_s.iloc[i]) else 0.0
        prev_macd = float(macd_s.iloc[i - 1]) if i >= 1 and pd.notna(macd_s.iloc[i - 1]) else 0.0
        curr_sig = float(macd_sig_s.iloc[i]) if pd.notna(macd_sig_s.iloc[i]) else 0.0
        prev_sig = float(macd_sig_s.iloc[i - 1]) if i >= 1 and pd.notna(macd_sig_s.iloc[i - 1]) else 0.0
        curr_hist = float(macd_hist_s.iloc[i]) if pd.notna(macd_hist_s.iloc[i]) else 0.0
        prev_hist = float(macd_hist_s.iloc[i - 1]) if i >= 1 and pd.notna(macd_hist_s.iloc[i - 1]) else 0.0
        macd_golden = bool(prev_macd < prev_sig and curr_macd > curr_sig)

        cur_bb_up = float(bb_up_s.iloc[i]) if pd.notna(bb_up_s.iloc[i]) else 0.0
        cur_bb_lo = float(bb_lo_s.iloc[i]) if pd.notna(bb_lo_s.iloc[i]) else 0.0
        cur_bb_sma = float(bb_sma_s.iloc[i]) if pd.notna(bb_sma_s.iloc[i]) else 0.0
        bb_width = ((cur_bb_up - cur_bb_lo) / cur_bb_sma) if cur_bb_sma > 0 else 0.0
        rsi_i = float(last["rsi14"]) if pd.notna(last["rsi14"]) else 50.0
        # P2: 라이브 스냅샷(utils.indicators.calculate_atr: 2일 종가 레인지 14일 평균)과 같은 정의로 atr_ratio 를 만든다.
        snap_atr_val = float(calculate_atr_series(prices_i).iloc[-1]) if len(prices_i) >= 15 else None
        atr_ratio = (
            (snap_atr_val / close_i)
            if (snap_atr_val is not None and math.isfinite(snap_atr_val) and close_i > 0)
            else 0.0
        )
        breakout_52w = bool(len(prices_i) >= 252 and close_i > float(prices_i.iloc[-252:-1].max()))

        bench_i = bench_series.loc[: hist.index[-1]] if bench_series is not None else None

        mf = evaluate_multifactor(
            prices=prices_i,
            volumes=vols_i,
            highs=highs_i,
            lows=lows_i,
            index_prices=bench_i,
            index_name=idx_name,
            daily_snapshot={
                "rsi": rsi_i,
                "macd_hist": curr_hist,
                "bb_lower": cur_bb_lo,
                "bb_sma": cur_bb_sma,
                "bb_width": bb_width,
                "atr_ratio": atr_ratio,
                "high_volatility": atr_ratio > 0.05,
                "breakout_52w": breakout_52w,
            },
            macd_golden=macd_golden,
            prev_macd_hist=prev_hist,
            is_kr=is_kr,
            model=score_model,
        )

        # recommend_levels() 를 scripts/backtest_strategies.py 에서 import 해 그대로 사용
        _, rec20 = recommend_levels(
            price=close_i,
            ma20=ma20_val,
            low_60d=low_60d,
            atr_pct=atr_pct,
            currency=currency,
            pullback={},
            breakout={},
        )
        _, rec60 = recommend_levels(
            price=close_i,
            ma20=ma60_val,
            low_60d=low_60d,
            atr_pct=atr_pct,
            currency=currency,
            pullback={},
            breakout={},
        )

        ctxs[i] = {
            "score": int(mf["final_score"]),
            "atr_pct": atr_pct,
            "sl_pct": float(rec20["sl_pct"]),
            "levels": {
                20: {"buy1": float(rec20["buy1"]), "buy2": float(rec20["buy2"])},
                60: {"buy1": float(rec60["buy1"]), "buy2": float(rec60["buy2"])},
            },
        }
    return ctxs


def simulate_buyline_trades(
    df: pd.DataFrame,
    day_ctxs: list[Optional[dict[str, Any]]],
    *,
    level_key: str,
    ma_window: int,
    atr_mult: float,
    min_score: int,
    win_start: int,
    win_end: int,
    is_kr: bool,
    fee_policy: Optional[dict[str, Any]] = None,
    bench_series: Optional[pd.Series] = None,
    max_hold_days: int = MAX_HOLD_DAYS,
    order_ttl: int = ORDER_TTL_DAYS,
    close_at_end: bool = True,
) -> tuple[list[dict[str, Any]], float]:
    """
    단일 종목 · 단일 매수선('buy1'|'buy2') · 단일 파라미터 조합에 대한 시뮬레이션.
    반환: (trades_list, max_dd_decimal)
    """
    fp = fee_policy or SIM_DEFAULTS["fee_policy"]
    buy_bps = float(fp.get("buy_bps", 1.5))
    sell_bps = float(fp.get("sell_bps", 1.5))
    tax_bps = float(fp.get("tax_bps_kr", 20.0)) if is_kr else float(fp.get("tax_bps_us", 0.0))

    opens = df["Open"].astype(float).to_numpy() if "Open" in df.columns else df["Close"].astype(float).to_numpy()
    highs = df["High"].astype(float).to_numpy() if "High" in df.columns else df["Close"].astype(float).to_numpy()
    lows = df["Low"].astype(float).to_numpy() if "Low" in df.columns else df["Close"].astype(float).to_numpy()
    closes = df["Close"].astype(float).to_numpy()
    dates = df.index

    n = len(df)
    start_i = max(0, int(win_start))
    end_i = min(n, int(win_end))
    if end_i - start_i < 2:
        return [], 0.0

    in_pos = False
    entry_idx = -1
    entry_px = 0.0
    tp_pct_fixed = 6.0
    sl_pct_fixed = -4.0
    pending: Optional[dict[str, Any]] = None

    equity = 1.0
    peak_eq = 1.0
    max_dd = 0.0
    trades: list[dict[str, Any]] = []

    def _calc_net_ret(ep: float, xp: float) -> float:
        return (xp * (1.0 - (sell_bps + tax_bps) / 10000.0)) / (ep * (1.0 + buy_bps / 10000.0)) - 1.0

    def _record_exit(exit_i: int, xp: float, reason: str) -> None:
        nonlocal equity, peak_eq, max_dd, in_pos, entry_idx, entry_px
        net_ret = _calc_net_ret(entry_px, xp)
        held = max(1, exit_i - entry_idx)
        b_ret = _trade_bench_return(bench_series, dates[entry_idx], dates[exit_i])
        trades.append({
            "entry_date": dates[entry_idx].strftime("%Y-%m-%d"),
            "exit_date": dates[exit_i].strftime("%Y-%m-%d"),
            "entry_px": entry_px,
            "exit_px": xp,
            "net_ret": net_ret,
            "hold_days": held,
            "exit_reason": reason,
            "bench_ret": b_ret,
        })
        equity *= (1.0 + net_ret)
        if equity > peak_eq:
            peak_eq = equity
        dd = (equity / peak_eq) - 1.0 if peak_eq > 0 else 0.0
        if dd < max_dd:
            max_dd = dd
        in_pos = False
        entry_idx = -1
        entry_px = 0.0

    def _refresh_pending(bar_i: int) -> Optional[dict[str, Any]]:
        ctx = day_ctxs[bar_i] if bar_i < len(day_ctxs) else None
        if not ctx or ctx["score"] < min_score:
            return None
        buy_px = float(ctx["levels"][ma_window][level_key])
        if not math.isfinite(buy_px) or buy_px <= 0:
            return None
        tp_p = round(_clamp(float(ctx["atr_pct"]) * float(atr_mult), 3.0, 15.0), 1)
        sl_p = float(ctx["sl_pct"])
        return {
            "buy_px": buy_px,
            "tp_pct": tp_p,
            "sl_pct": sl_p,
            "created_idx": bar_i,
        }

    for k in range(start_i, end_i):
        c = closes[k]
        h = highs[k]
        lo = lows[k]
        o = opens[k]

        if in_pos:
            held = k - entry_idx
            sl_px = entry_px * (1.0 + sl_pct_fixed / 100.0)
            tp_px = entry_px * (1.0 + tp_pct_fixed / 100.0)

            exit_px: Optional[float] = None
            exit_reason = ""
            # 보수적 우선순위: 같은 봉에서 손절·목표가 동시 터치 → 손절 우선
            if lo <= sl_px:
                exit_px = o if (math.isfinite(o) and 0 < o < sl_px) else sl_px
                exit_reason = "SL"
            elif h >= tp_px:
                exit_px = tp_px
                exit_reason = "TP"
            elif held >= max_hold_days:
                exit_px = c
                exit_reason = "TIME"

            mtm_px = exit_px if exit_px is not None else c
            if math.isfinite(mtm_px) and entry_px > 0:
                cur_eq = equity * (mtm_px / entry_px)
                if cur_eq > peak_eq:
                    peak_eq = cur_eq
                dd = (cur_eq / peak_eq) - 1.0 if peak_eq > 0 else 0.0
                if dd < max_dd:
                    max_dd = dd

            if exit_px is not None:
                _record_exit(k, exit_px, exit_reason)
                pending = _refresh_pending(k)
            continue

        # 미보유 상태: 직전까지 유효한 지정가 주문 체결 여부 확인 (진입은 다음 봉부터)
        if pending is not None:
            if (k - pending["created_idx"]) > order_ttl:
                pending = None
            elif math.isfinite(lo) and lo <= pending["buy_px"]:
                buy_px = pending["buy_px"]
                fill_px = o if (math.isfinite(o) and 0 < o < buy_px) else buy_px
                if fill_px > 0:
                    in_pos = True
                    entry_idx = k
                    entry_px = fill_px
                    # 진입 직후 tp/sl 은 진입일의 recommended.tp_pct·sl_pct 를 고정
                    ctx_k = day_ctxs[k] if k < len(day_ctxs) else None
                    if ctx_k is not None:
                        tp_pct_fixed = round(_clamp(float(ctx_k["atr_pct"]) * float(atr_mult), 3.0, 15.0), 1)
                        sl_pct_fixed = float(ctx_k["sl_pct"])
                    else:
                        tp_pct_fixed = float(pending["tp_pct"])
                        sl_pct_fixed = float(pending["sl_pct"])
                    pending = None
                    continue

        # 장 마감 시점(k)의 데이터로 다음 봉(k+1)부터 유효한 지정가 주문 갱신
        nxt = _refresh_pending(k)
        if nxt is not None:
            pending = nxt

    if in_pos and close_at_end and end_i - 1 >= start_i:
        last_c = float(closes[end_i - 1])
        if math.isfinite(last_c) and last_c > 0 and entry_px > 0:
            _record_exit(end_i - 1, last_c, "END")

    return trades, max_dd


def summarize_trades(
    trades: list[dict[str, Any]],
    *,
    mdd_override: Optional[float] = None,
) -> dict[str, Any]:
    """거래 리스트로부터 성과 지표를 집계한다."""
    cnt = len(trades)
    if cnt == 0:
        return {
            "entries": 0,
            "win_rate_pct": None,
            "avg_ret_pct": None,
            "avg_win_pct": None,
            "avg_loss_pct": None,
            "payoff": None,
            "profit_factor": None,
            "expectancy_pct": None,
            "mdd_pct": round(float(mdd_override) * 100.0, 2) if mdd_override is not None else 0.0,
            "avg_hold_days": None,
            "bench_pct": None,
            "excess_pct": None,
            "confidence": _confidence_buyline(0),
        }

    rets = [float(t["net_ret"]) for t in trades]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    win_rate = len(wins) / cnt
    avg_ret = sum(rets) / cnt
    avg_win = (sum(wins) / len(wins)) if wins else 0.0
    avg_loss = (sum(losses) / len(losses)) if losses else 0.0
    sum_win = sum(wins)
    sum_loss = abs(sum(losses))

    payoff = round(avg_win / abs(avg_loss), 2) if avg_loss < 0 else None
    profit_factor = round(min(99.0, sum_win / sum_loss), 2) if sum_loss > 0 else (99.0 if sum_win > 0 else 0.0)
    expectancy = win_rate * avg_win + (1.0 - win_rate) * avg_loss

    if mdd_override is not None:
        mdd_pct = round(float(mdd_override) * 100.0, 2)
    else:
        ordered = sorted(trades, key=lambda x: (x.get("exit_date", ""), x.get("entry_date", "")))
        eq = 1.0
        peak = 1.0
        mdd = 0.0
        for t in ordered:
            eq *= (1.0 + float(t["net_ret"]))
            if eq > peak:
                peak = eq
            dd = (eq / peak) - 1.0 if peak > 0 else 0.0
            if dd < mdd:
                mdd = dd
        mdd_pct = round(mdd * 100.0, 2)

    hold_days = [int(t.get("hold_days") or 0) for t in trades]
    benches = [float(t["bench_ret"]) for t in trades if t.get("bench_ret") is not None and math.isfinite(float(t["bench_ret"]))]
    bench_pct = round((sum(benches) / len(benches)) * 100.0, 2) if benches else None
    excess_pct = round(avg_ret * 100.0 - bench_pct, 2) if bench_pct is not None else None

    return {
        "entries": cnt,
        "win_rate_pct": round(win_rate * 100.0, 1),
        "avg_ret_pct": round(avg_ret * 100.0, 2),
        "avg_win_pct": round(avg_win * 100.0, 2),
        "avg_loss_pct": round(avg_loss * 100.0, 2),
        "payoff": payoff,
        "profit_factor": profit_factor,
        "expectancy_pct": round(expectancy * 100.0, 2),
        "mdd_pct": mdd_pct,
        "avg_hold_days": round(sum(hold_days) / len(hold_days), 1),
        "bench_pct": bench_pct,
        "excess_pct": excess_pct,
        "confidence": _confidence_buyline(cnt),
    }


def _compact_ticker_block(summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "entries": int(summary["entries"]),
        "win_rate_pct": summary["win_rate_pct"],
        "avg_ret_pct": summary["avg_ret_pct"],
        "expectancy_pct": summary["expectancy_pct"],
        "mdd_pct": summary["mdd_pct"],
        "avg_hold_days": summary["avg_hold_days"],
        "bench_pct": summary["bench_pct"],
        "excess_pct": summary["excess_pct"],
        "confidence": summary["confidence"],
    }


def choose_best_combo(sensitivity_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """
    워크포워드 선택 규칙:
      - 오직 train 결과만 본다 (test 결과는 절대 참조하지 않는다).
      - train.entries >= 5 인 행을 우선(없으면 > 0)하고, train.expectancy_pct 최고 · 동률이면 entries 많은 쪽.
      - 모두 0건이면 기본 조합(20, 1.5, 5).
    """
    reliable = [r for r in sensitivity_rows if int((r.get("train") or {}).get("entries") or 0) >= 5]
    candidates = reliable or [r for r in sensitivity_rows if int((r.get("train") or {}).get("entries") or 0) > 0]
    if not candidates:
        ma_w, atr_m, min_s = DEFAULT_COMBO
        return {
            "ma_window": ma_w,
            "atr_mult": atr_m,
            "min_score": min_s,
            "basis": "train 표본 부족 — 기본 조합(MA20·ATR1.5·점수5) 유지",
        }

    def _rank_key(row: dict[str, Any]) -> tuple[float, int, int]:
        tr = row["train"]
        exp = float(tr["expectancy_pct"]) if tr.get("expectancy_pct") is not None else -1e9
        ent = int(tr.get("entries") or 0)
        is_default = 1 if (row["ma_window"], row["atr_mult"], row["min_score"]) == DEFAULT_COMBO else 0
        return (exp, ent, is_default)

    best = max(candidates, key=_rank_key)
    return {
        "ma_window": int(best["ma_window"]),
        "atr_mult": float(best["atr_mult"]),
        "min_score": int(best["min_score"]),
        "basis": "train 기대수익 최고 · 동률이면 entries 많은 쪽",
    }


def build_buyline_backtest_from_dfs(
    universe: list[dict[str, Any]],
    dfs_by_ticker: dict[str, pd.DataFrame],
    *,
    bench_map: Optional[dict[str, Optional[pd.Series]]] = None,
    fee_policy: Optional[dict[str, Any]] = None,
    bars: int = 360,
    warmup: int = 120,
    split: float = 0.6,
    score_model: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """미리 수집된 OHLCV DataFrame 맵으로 매수선 워크포워드 백테스트 페이로드를 생성한다."""
    fp = fee_policy or SIM_DEFAULTS["fee_policy"]
    split = min(0.85, max(0.35, float(split)))
    model = score_model or load_score_model()
    benches = bench_map or {}

    warnings: list[str] = []
    prepared: list[dict[str, Any]] = []
    win_from = ""
    win_to = ""
    effective_bars = 0
    effective_eval_bars = 0

    for item in universe:
        t = item["ticker"]
        code = str(item.get("code") or t.split(".")[0])
        is_kr = is_korean_ticker(t)
        currency = item.get("currency") or ("KRW" if is_kr else "USD")
        market = "KR" if is_kr else "US"
        df = dfs_by_ticker.get(t)
        if df is None or df.empty:
            warnings.append(f"{t}: OHLCV 수집 실패")
            continue
        work_df = df.tail(bars).copy() if len(df) > bars else df.copy()
        if len(work_df) < warmup + 20:
            warnings.append(f"{t}: 봉 수 부족 ({len(work_df)} < {warmup + 20})")
            continue

        n = len(work_df)
        eval_n = n - warmup
        split_idx = warmup + max(5, int(round(eval_n * split)))
        split_idx = min(split_idx, n - 5)

        if not win_from:
            win_from = work_df.index[warmup].strftime("%Y-%m-%d")
            win_to = work_df.index[-1].strftime("%Y-%m-%d")
            effective_bars = n
            effective_eval_bars = eval_n
        else:
            effective_bars = max(effective_bars, n)
            effective_eval_bars = max(effective_eval_bars, eval_n)

        bench_s = benches.get(market)
        ctxs = _precompute_daily_contexts(
            work_df,
            warmup=warmup,
            currency=currency,
            is_kr=is_kr,
            bench_series=bench_s,
            score_model=model,
        )
        prepared.append({
            "item": item,
            "ticker": t,
            "code": code,
            "is_kr": is_kr,
            "market": market,
            "df": work_df,
            "ctxs": ctxs,
            "bench": bench_s,
            "n": n,
            "split_idx": split_idx,
        })

    if not prepared:
        raise RuntimeError("매수선 백테스트 대상 종목 OHLCV가 모두 비어 있습니다.")

    # 12조합 민감도 평가 (buy1 기준 집계)
    sensitivity: list[dict[str, Any]] = []
    for ma_w in MA_WINDOWS:
        for atr_m in ATR_MULTS:
            for min_s in MIN_SCORES:
                tr_trades: list[dict[str, Any]] = []
                te_trades: list[dict[str, Any]] = []
                for p in prepared:
                    t_tr, _ = simulate_buyline_trades(
                        p["df"],
                        p["ctxs"],
                        level_key="buy1",
                        ma_window=ma_w,
                        atr_mult=atr_m,
                        min_score=min_s,
                        win_start=warmup,
                        win_end=p["split_idx"],
                        is_kr=p["is_kr"],
                        fee_policy=fp,
                        bench_series=p["bench"],
                        close_at_end=True,
                    )
                    t_te, _ = simulate_buyline_trades(
                        p["df"],
                        p["ctxs"],
                        level_key="buy1",
                        ma_window=ma_w,
                        atr_mult=atr_m,
                        min_score=min_s,
                        win_start=p["split_idx"],
                        win_end=p["n"],
                        is_kr=p["is_kr"],
                        fee_policy=fp,
                        bench_series=p["bench"],
                        close_at_end=True,
                    )
                    tr_trades.extend(t_tr)
                    te_trades.extend(t_te)
                tr_sum = summarize_trades(tr_trades)
                te_sum = summarize_trades(te_trades)
                sensitivity.append({
                    "ma_window": ma_w,
                    "atr_mult": atr_m,
                    "min_score": min_s,
                    "train": {
                        "entries": tr_sum["entries"],
                        "expectancy_pct": tr_sum["expectancy_pct"],
                    },
                    "test": {
                        "entries": te_sum["entries"],
                        "expectancy_pct": te_sum["expectancy_pct"],
                    },
                })

    # train 기준으로만 최적 조합 1개 선택
    chosen = choose_best_combo(sensitivity)
    ch_ma = int(chosen["ma_window"])
    ch_atr = float(chosen["atr_mult"])
    ch_score = int(chosen["min_score"])

    # 선택된 조합으로 buy1 / buy2 전체·학습·검증 및 종목별 집계
    agg: dict[str, dict[str, list[dict[str, Any]]]] = {
        "buy1": {"all": [], "train": [], "test": []},
        "buy2": {"all": [], "train": [], "test": []},
    }
    tickers_out: dict[str, Any] = {}

    for p in prepared:
        code = p["code"]
        t_warns: list[str] = []
        ticker_blocks: dict[str, Any] = {}
        for lvl in ("buy1", "buy2"):
            all_tr, mdd_all = simulate_buyline_trades(
                p["df"],
                p["ctxs"],
                level_key=lvl,
                ma_window=ch_ma,
                atr_mult=ch_atr,
                min_score=ch_score,
                win_start=warmup,
                win_end=p["n"],
                is_kr=p["is_kr"],
                fee_policy=fp,
                bench_series=p["bench"],
                close_at_end=True,
            )
            tr_tr, _ = simulate_buyline_trades(
                p["df"],
                p["ctxs"],
                level_key=lvl,
                ma_window=ch_ma,
                atr_mult=ch_atr,
                min_score=ch_score,
                win_start=warmup,
                win_end=p["split_idx"],
                is_kr=p["is_kr"],
                fee_policy=fp,
                bench_series=p["bench"],
                close_at_end=True,
            )
            te_tr, _ = simulate_buyline_trades(
                p["df"],
                p["ctxs"],
                level_key=lvl,
                ma_window=ch_ma,
                atr_mult=ch_atr,
                min_score=ch_score,
                win_start=p["split_idx"],
                win_end=p["n"],
                is_kr=p["is_kr"],
                fee_policy=fp,
                bench_series=p["bench"],
                close_at_end=True,
            )
            agg[lvl]["all"].extend(all_tr)
            agg[lvl]["train"].extend(tr_tr)
            agg[lvl]["test"].extend(te_tr)
            s_all = summarize_trades(all_tr, mdd_override=mdd_all)
            ticker_blocks[lvl] = _compact_ticker_block(s_all)
            if s_all["entries"] == 0:
                t_warns.append(f"{lvl}: 진입 0건")

        tickers_out[code] = {
            "name": p["item"]["name"],
            "ticker": p["ticker"],
            "market": p["market"],
            "buy1": ticker_blocks["buy1"],
            "buy2": ticker_blocks["buy2"],
            "warnings": t_warns,
        }

    summary = {
        lvl: {
            block: summarize_trades(agg[lvl][block])
            for block in ("all", "train", "test")
        }
        for lvl in ("buy1", "buy2")
    }

    if summary["buy1"]["test"]["entries"] == 0:
        warnings.append("summary.buy1.test: 검증 구간 진입 0건")
    if summary["buy2"]["test"]["entries"] == 0:
        warnings.append("summary.buy2.test: 검증 구간 진입 0건")

    payload: dict[str, Any] = {
        "schema": 1,
        "generated_at": now_kst_iso(),
        "window": {
            "bars": effective_bars,
            "warmup": warmup,
            "eval_bars": effective_eval_bars,
            "split": round(split, 2),
            "from": win_from,
            "to": win_to,
        },
        "fees": {
            "buy_bps": float(fp.get("buy_bps", 1.5)),
            "sell_bps": float(fp.get("sell_bps", 1.5)),
            "tax_bps_kr": float(fp.get("tax_bps_kr", 20.0)),
            "tax_bps_us": float(fp.get("tax_bps_us", 0.0)),
        },
        "method": {
            "entry": "다음 봉 low <= buy1 → buy1 체결(시가가 더 낮으면 시가)",
            "exit": "tp/sl 동시 터치 시 손절 우선 · 20거래일 시간청산",
            "size": "1회 1포지션 100%",
        },
        "summary": summary,
        "sensitivity": sensitivity,
        "chosen": chosen,
        "tickers": tickers_out,
        "truncated": False,
        "warnings": warnings,
    }

    sanitized = sanitize_json(payload)
    encoded = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > SIZE_CAP_BYTES:
        keys = list(sanitized["tickers"].keys())[:40]
        sanitized["tickers"] = {k: sanitized["tickers"][k] for k in keys}
        sanitized["truncated"] = True
        encoded = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        while len(keys) > 1 and len(encoded) > SIZE_CAP_BYTES:
            keys.pop()
            sanitized["tickers"] = {k: sanitized["tickers"][k] for k in keys}
            encoded = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    return sanitized


def build_buyline_backtest(
    *,
    watchlist_path: Path = Path("watchlist.json"),
    sim_config_path: Path = Path("sim_config.json"),
    universe_path: Path = Path("universe.json"),
    bars: int = 360,
    warmup: int = 120,
    split: float = 0.6,
    max_tickers: int = 60,
    cache_dir: Optional[str] = "cache",
    ttl_sec: int = 3600,
) -> dict[str, Any]:
    wl_doc = load_watchlist(watchlist_path)
    uni = load_universe(universe_path)
    universe = select_universe(
        wl_doc["watchlist"],
        max_tickers=max_tickers,
        universe_items=(uni or {}).get("tickers"),
    )
    dfs_by_ticker = fetch_ohlcv_batch(
        [item["ticker"] for item in universe],
        period="2y",
        cache_dir=cache_dir,
        ttl_sec=ttl_sec,
    )
    bench_map: dict[str, Optional[pd.Series]] = {
        "KR": _fetch_bench_close_2y("KR", cache_dir, ttl_sec),
        "US": _fetch_bench_close_2y("US", cache_dir, ttl_sec),
    }
    sim_cfg = load_sim_config(sim_config_path)
    fee_policy = sim_cfg.get("fee_policy") or SIM_DEFAULTS["fee_policy"]

    return build_buyline_backtest_from_dfs(
        universe=universe,
        dfs_by_ticker=dfs_by_ticker,
        bench_map=bench_map,
        fee_policy=fee_policy,
        bars=bars,
        warmup=warmup,
        split=split,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Walk-forward backtest for recommended buy1/buy2 rules.")
    parser.add_argument("--out", default="docs/data/buyline_backtest.json", help="출력 파일 경로")
    parser.add_argument("--bars", type=int, default=360, help="총 구간 거래일 수 (기본: 360)")
    parser.add_argument("--warmup", type=int, default=120, help="지표 워밍업 봉 수 (기본: 120)")
    parser.add_argument("--split", type=float, default=0.6, help="학습/검증 분할 비율 (기본: 0.6)")
    parser.add_argument("--max-tickers", type=int, default=60, help="최대 대상 종목 수 (기본: 60)")
    parser.add_argument("--watchlist", default="watchlist.json", help="watchlist.json 경로")
    parser.add_argument("--sim-config", default="sim_config.json", help="sim_config.json 경로")
    parser.add_argument("--universe", default="universe.json", help="universe.json 경로")
    parser.add_argument("--cache-dir", default="cache", help="OHLCV 캐시 디렉터리")
    parser.add_argument("--no-cache", action="store_true", help="캐시 비활성화")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out_path = Path(args.out)
    cache_dir = None if args.no_cache else str(ROOT_DIR / args.cache_dir)
    try:
        doc = build_buyline_backtest(
            watchlist_path=Path(args.watchlist),
            sim_config_path=Path(args.sim_config),
            universe_path=Path(args.universe),
            bars=max(140, args.bars),
            warmup=max(60, args.warmup),
            split=args.split,
            max_tickers=max(1, args.max_tickers),
            cache_dir=cache_dir,
        )
    except Exception as e:
        logger.error("매수선 백테스트 중단 (직전 파일 보존): %s", e)
        return 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".json.tmp")
    text = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if len(text.encode("utf-8")) > SIZE_CAP_BYTES - 2048:
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(out_path)

    s1 = doc["summary"]["buy1"]["all"]
    s1_te = doc["summary"]["buy1"]["test"]
    logger.info(
        "buyline_backtest.json 생성 완료 (%d종목, %.1f KB, buy1=%d건 기대=%s%% / test=%d건 기대=%s%%, chosen=MA%s/ATR%s/sc%s)",
        len(doc.get("tickers", {})),
        out_path.stat().st_size / 1024.0,
        s1.get("entries", 0),
        s1.get("expectancy_pct"),
        s1_te.get("entries", 0),
        s1_te.get("expectancy_pct"),
        doc["chosen"]["ma_window"],
        doc["chosen"]["atr_mult"],
        doc["chosen"]["min_score"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
