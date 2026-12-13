"""
core/rsi2.py — 래리 코너스 200·2·10·5 (RSI-2) 눌림목 신호 엔진 (Phase 17-C-1).

- 순수 함수 · 신규 네트워크 호출 0 · Streamlit 의존 0.
- 대상: 국내(KR) 종목만. 미국 종목은 계산·items·summary에 포함하지 않는다.
- RSI(2)는 utils.indicators.calculate_rsi(pd.Series(closes), period=2)를 그대로 import해 사용한다.
- 유효 종가 201개 미만이면 추정하지 않고 state="insufficient", rsi2/ma200/ma5=None을 반환한다.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import numpy as np
import pandas as pd

from utils.indicators import calculate_rsi

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1

RSI2_PERIOD = 2
RSI2_ENTRY_MAX = 10.0     # RSI(2) ≤ 10 = 단기 과매도
RSI2_TREND_MA = 200       # 200일선 위 = 장기 상승 추세
RSI2_EXIT_MA = 5          # 5일선 위로 마감하면 청산(신호 설명·백테스트 공통)
RSI2_MAX_HOLD = 10        # 보조: 최대 보유 10거래일
RSI2_STOP_PCT = -7.0      # 보조: 진입가 -7% 손절
RSI2_NEAR_MAX = 20.0      # 배지 보조: 10 < RSI2 ≤ 20 = "눌림 임박"(신호 아님)
RSI2_MAX_ITEMS = 60

RSI2_SOURCE = "charts/<코드>.json 일간 종가(최대 252봉)"
RSI2_DISCLAIMER = "과거 가격 규칙 신호 · 미래 수익 보장·투자 조언 아님"
VALID_RSI2_STATES = frozenset({"signal", "near", "in_trend", "below_ma200", "insufficient"})


def _opt_num(val: Any) -> Optional[float]:
    if isinstance(val, bool) or val is None:
        return None
    try:
        v = float(val)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _sanitize_json(obj: Any) -> Any:
    """NaN/Inf·numpy 스칼라를 JSON 호환 타입으로 정규화한다."""
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        v = float(obj)
        return v if math.isfinite(v) else None
    return obj


def _format_now(now: Any) -> str:
    if isinstance(now, datetime):
        dt = now if now.tzinfo else now.replace(tzinfo=KST)
        return dt.astimezone(KST).replace(microsecond=0).isoformat()
    if isinstance(now, str) and now.strip():
        return now.strip()
    return datetime.now(KST).replace(microsecond=0).isoformat()


def _clean_closes(closes: Any) -> list[float]:
    if not isinstance(closes, (list, tuple, np.ndarray, pd.Series)):
        return []
    out: list[float] = []
    for x in closes:
        v = _opt_num(x)
        if v is not None and v > 0:
            out.append(v)
    return out


def evaluate_signal(
    closes: list[float],
    *,
    trend_ma: int = RSI2_TREND_MA,
    rsi_period: int = RSI2_PERIOD,
    rsi_max: float = RSI2_ENTRY_MAX,
    exit_ma: int = RSI2_EXIT_MA,
    near_max: float = RSI2_NEAR_MAX,
) -> dict[str, Any]:
    """
    일간 종가 배열(오래된 → 최신)으로 RSI-2 눌림목 신호를 판정한다.

    유효 종가가 trend_ma + 1 (기본 201)개 미만이면 추정하지 않고
    state="insufficient", rsi2/ma200/ma5=None을 반환한다.
    """
    valid = _clean_closes(closes)
    min_bars = int(trend_ma) + 1
    if len(valid) < min_bars:
        last_p = int(round(valid[-1])) if valid else None
        if last_p is not None and last_p <= 0:
            last_p = None
        return _sanitize_json({
            "state": "insufficient",
            "price": last_p,
            "rsi2": None,
            "ma200": None,
            "ma5": None,
            "gap_ma200_pct": None,
            "gap_ma5_pct": None,
        })

    arr = np.asarray(valid, dtype=np.float64)
    close_val = float(arr[-1])
    ma200_val = float(np.mean(arr[-int(trend_ma):]))
    ma5_val = float(np.mean(arr[-int(exit_ma):]))

    rsi_series = calculate_rsi(pd.Series(arr), period=int(rsi_period))
    rsi2_val = _opt_num(rsi_series.iloc[-1])
    if rsi2_val is None or not math.isfinite(ma200_val) or ma200_val <= 0 or not math.isfinite(ma5_val) or ma5_val <= 0:
        return _sanitize_json({
            "state": "insufficient",
            "price": int(round(close_val)) if close_val > 0 else None,
            "rsi2": None,
            "ma200": None,
            "ma5": None,
            "gap_ma200_pct": None,
            "gap_ma5_pct": None,
        })

    # 판정 순서: insufficient → below_ma200 → signal → near → in_trend
    if close_val <= ma200_val:
        state = "below_ma200"
    elif rsi2_val <= float(rsi_max):
        state = "signal"
    elif rsi2_val <= float(near_max):
        state = "near"
    else:
        state = "in_trend"

    gap_ma200_pct = round((close_val / ma200_val - 1.0) * 100.0, 2)
    gap_ma5_pct = round((close_val / ma5_val - 1.0) * 100.0, 2)

    return _sanitize_json({
        "state": state,
        "price": int(round(close_val)),
        "rsi2": round(rsi2_val, 1),
        "ma200": int(round(ma200_val)),
        "ma5": int(round(ma5_val)),
        "gap_ma200_pct": gap_ma200_pct,
        "gap_ma5_pct": gap_ma5_pct,
    })


def build_rsi2_signals(
    entries: list[dict[str, Any]],
    *,
    series: dict[str, list[float]],
    now: Any = None,
    max_items: int = RSI2_MAX_ITEMS,
    as_of: Optional[str] = None,
) -> dict[str, Any]:
    """
    국내(KR) 유니버스 종목의 RSI-2 눌림목 신호 스냅샷(rsi2_signals.json)을 생성한다.

    entries 항목:
      {"ticker", "code", "name", "market", "currency", "price", "in_watchlist", "is_holding", ("date")}
    """
    generated_at = _format_now(now)
    series_map = series if isinstance(series, dict) else {}

    scanned = 0
    with_history = 0
    insufficient_cnt = 0
    signal_count = 0
    near_count = 0
    below_ma200_count = 0
    in_trend_count = 0

    all_evaluated: list[dict[str, Any]] = []
    nulls: list[str] = []
    dates_seen: list[str] = []

    seen: set[str] = set()
    for raw in entries or []:
        if not isinstance(raw, dict):
            continue
        market = str(raw.get("market") or "").strip().upper()
        if market != "KR":
            continue
        ticker = str(raw.get("ticker") or "").strip()
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)
        scanned += 1

        code = str(raw.get("code") or ticker.split(".")[0]).strip()
        name = str(raw.get("name") or ticker).strip()
        currency = str(raw.get("currency") or "KRW").strip()
        in_watchlist = bool(raw.get("in_watchlist"))
        is_holding = bool(raw.get("is_holding"))
        entry_date = str(raw.get("date") or "").strip() or None
        if entry_date:
            dates_seen.append(entry_date)

        closes = series_map.get(ticker)
        try:
            ev = evaluate_signal(closes if closes is not None else [])
        except Exception:
            ev = {
                "state": "insufficient",
                "price": None,
                "rsi2": None,
                "ma200": None,
                "ma5": None,
                "gap_ma200_pct": None,
                "gap_ma5_pct": None,
            }

        state = ev["state"]
        if state == "insufficient":
            insufficient_cnt += 1
            nulls.append(ticker)
        else:
            with_history += 1
            if state == "signal":
                signal_count += 1
            elif state == "near":
                near_count += 1
            elif state == "below_ma200":
                below_ma200_count += 1
            else:
                in_trend_count += 1

        price_val = ev.get("price")
        if price_val is None:
            raw_p = _opt_num(raw.get("price"))
            if raw_p is not None and raw_p > 0:
                price_val = int(round(raw_p))

        all_evaluated.append({
            "ticker": ticker,
            "code": code,
            "name": name,
            "market": "KR",
            "currency": currency,
            "price": price_val,
            "date": entry_date,
            "state": state,
            "rsi2": ev.get("rsi2"),
            "ma200": ev.get("ma200"),
            "ma5": ev.get("ma5"),
            "gap_ma200_pct": ev.get("gap_ma200_pct"),
            "gap_ma5_pct": ev.get("gap_ma5_pct"),
            "in_watchlist": in_watchlist,
            "is_holding": is_holding,
        })

    as_of_str = (as_of or "").strip() or (max(dates_seen) if dates_seen else generated_at[:10])
    for row in all_evaluated:
        if not row["date"]:
            row["date"] = as_of_str

    # items 포함 우선순위: ① state=="signal" 전부 ② in_watchlist 전부 ③ is_holding 전부
    selected: list[dict[str, Any]] = []
    selected_tickers: set[str] = set()

    for pred in (
        lambda r: r["state"] == "signal",
        lambda r: r["in_watchlist"],
        lambda r: r["is_holding"],
    ):
        for row in all_evaluated:
            if pred(row) and row["ticker"] not in selected_tickers:
                selected_tickers.add(row["ticker"])
                selected.append(row)

    cap = max(1, int(max_items))
    truncated = len(selected) > cap
    trimmed = selected[:cap]
    items: dict[str, dict[str, Any]] = {row["ticker"]: row for row in trimmed}

    # signals: items에 포함된 state=="signal" ticker 목록 (summary.signal_count와 정합성 유지)
    signals_out = [row["ticker"] for row in trimmed if row["state"] == "signal"]

    return _sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "as_of": as_of_str,
        "params": {
            "trend_ma": RSI2_TREND_MA,
            "rsi_period": RSI2_PERIOD,
            "rsi_entry_max": RSI2_ENTRY_MAX,
            "exit_ma": RSI2_EXIT_MA,
            "max_hold_days": RSI2_MAX_HOLD,
            "stop_pct": RSI2_STOP_PCT,
        },
        "universe": {
            "market": "KR",
            "scanned": scanned,
            "with_history": with_history,
            "insufficient": insufficient_cnt,
        },
        "source": RSI2_SOURCE,
        "disclaimer": RSI2_DISCLAIMER,
        "summary": {
            "signal_count": signal_count,
            "near_count": near_count,
            "below_ma200_count": below_ma200_count,
            "in_trend_count": in_trend_count,
        },
        "items": items,
        "signals": signals_out,
        "nulls": nulls,
        "truncated": truncated,
    })
