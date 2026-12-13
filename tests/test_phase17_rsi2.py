"""
tests/test_phase17_rsi2.py — Phase 17-C RSI-2 눌림목 신호 엔진 · 검증기 · 백테스트 · UI 계약 테스트.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pandas as pd
import pytest

from core.rsi2 import (
    RSI2_DISCLAIMER,
    RSI2_ENTRY_MAX,
    RSI2_EXIT_MA,
    RSI2_MAX_HOLD,
    RSI2_NEAR_MAX,
    RSI2_PERIOD,
    RSI2_STOP_PCT,
    RSI2_TREND_MA,
    build_rsi2_signals,
    evaluate_signal,
)
from scripts.validate_snapshot import _validate_rsi2_signals, validate_directory
from utils.indicators import calculate_rsi


def _make_signal_closes() -> list[float]:
    """200일선 위에서 최근 2일 연속 하락 → close > ma200, rsi2 == 0.0 (signal)."""
    base = [10000.0 + i * 50.0 for i in range(199)]  # 10000 .. 19900
    return base + [19500.0, 19000.0]


def _make_near_closes() -> list[float]:
    """200일선 위에서 10 < rsi2 <= 20 (near).
    delta[-2] = +100, delta[-1] = -700 → gain=50, loss=350, rs=1/7, rsi=12.5.
    """
    base = [10000.0 + i * 50.0 for i in range(199)]  # ends at 19900
    return base + [20000.0, 19300.0]


def _make_in_trend_closes() -> list[float]:
    """200일선 위에서 최근 2일 강세 → in_trend."""
    base = [10000.0 + i * 50.0 for i in range(199)]
    return base + [19800.0, 20500.0]


def _make_below_ma200_closes() -> list[float]:
    """200일선 아래에서 최근 2일 연속 하락 → rsi2 == 0.0 이지만 below_ma200."""
    base = [20000.0] * 199
    return base + [18000.0, 17000.0]


def test_1_rsi2_matches_calculate_rsi():
    # 연속 하락 → 0.0
    fall = [50000.0 - i * 10.0 for i in range(210)]
    ev_fall = evaluate_signal(fall)
    expected_fall = round(float(calculate_rsi(pd.Series(fall), period=2).iloc[-1]), 1)
    assert ev_fall["rsi2"] == expected_fall == 0.0

    # 강한 상승 + 극미세 조정 → ~100.0 (calculate_rsi 일치)
    rise_near100 = [10000.0 + i * 100.0 for i in range(209)] + [10000.0 + 208 * 100.0 - 0.01]
    ev_rise100 = evaluate_signal(rise_near100)
    expected_rise100 = round(float(calculate_rsi(pd.Series(rise_near100), period=2).iloc[-1]), 1)
    assert ev_rise100["rsi2"] == expected_rise100 == 100.0

    # 순수 연속 상승도 utils.indicators.calculate_rsi 마지막 값과 정확히 일치
    pure_rise = [10000.0 + i * 50.0 for i in range(210)]
    ev_pure = evaluate_signal(pure_rise)
    expected_pure = round(float(calculate_rsi(pd.Series(pure_rise), period=2).iloc[-1]), 1)
    assert ev_pure["rsi2"] == expected_pure


def test_2_state_classification():
    ev_sig = evaluate_signal(_make_signal_closes())
    assert ev_sig["state"] == "signal"
    assert ev_sig["rsi2"] is not None and ev_sig["rsi2"] <= RSI2_ENTRY_MAX
    assert ev_sig["price"] > ev_sig["ma200"]

    ev_below = evaluate_signal(_make_below_ma200_closes())
    assert ev_below["state"] == "below_ma200"
    assert ev_below["rsi2"] == 0.0

    ev_near = evaluate_signal(_make_near_closes())
    assert ev_near["state"] == "near"
    assert RSI2_ENTRY_MAX < ev_near["rsi2"] <= RSI2_NEAR_MAX

    ev_trend = evaluate_signal(_make_in_trend_closes())
    assert ev_trend["state"] == "in_trend"


def test_3_insufficient_bars():
    closes_200 = [10000.0 + i * 10.0 for i in range(200)]
    ev = evaluate_signal(closes_200)
    assert ev["state"] == "insufficient"
    assert ev["rsi2"] is None
    assert ev["ma200"] is None
    assert ev["ma5"] is None

    entries = [{
        "ticker": "005930.KS", "code": "005930", "name": "삼성전자",
        "market": "KR", "currency": "KRW", "price": 12000,
        "in_watchlist": True, "is_holding": False,
    }]
    doc = build_rsi2_signals(entries, series={"005930.KS": closes_200}, now="2026-12-12T07:40:00+09:00")
    assert doc["signals"] == []
    assert doc["nulls"] == ["005930.KS"]
    assert doc["items"]["005930.KS"]["state"] == "insufficient"
    assert doc["items"]["005930.KS"]["rsi2"] is None


def test_4_build_truncates_to_60_and_summary_uses_all():
    sig_c = _make_signal_closes()
    near_c = _make_near_closes()
    trend_c = _make_in_trend_closes()
    below_c = _make_below_ma200_closes()

    entries = []
    series = {}
    # 5 signals (not in watchlist), 40 watchlist (in_trend), 30 holding (20 near, 10 below_ma200)
    for i in range(75):
        code = f"{100000 + i:06d}"
        tk = f"{code}.KS"
        if i < 5:
            c = sig_c
            in_wl, is_hold = False, False
        elif i < 45:
            c = trend_c
            in_wl, is_hold = True, False
        elif i < 65:
            c = near_c
            in_wl, is_hold = False, True
        else:
            c = below_c
            in_wl, is_hold = False, True
        entries.append({
            "ticker": tk, "code": code, "name": f"종목{i}",
            "market": "KR", "currency": "KRW", "price": 19000,
            "in_watchlist": in_wl, "is_holding": is_hold,
        })
        series[tk] = c

    doc = build_rsi2_signals(entries, series=series, now="2026-12-12T07:40:00+09:00")
    assert len(doc["items"]) == 60
    assert doc["truncated"] is True
    assert len(doc["signals"]) == 5
    for tk in doc["signals"]:
        assert tk in doc["items"]
        assert doc["items"][tk]["state"] == "signal"

    # summary는 75종목 전체 기준
    assert doc["universe"]["scanned"] == 75
    assert doc["summary"]["signal_count"] == 5
    assert doc["summary"]["in_trend_count"] == 40
    assert doc["summary"]["near_count"] == 20
    assert doc["summary"]["below_ma200_count"] == 10


def test_5_validator_pass_and_fail(tmp_path: Path):
    entries = [
        {"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR", "currency": "KRW", "price": 19000, "in_watchlist": True, "is_holding": False},
        {"ticker": "000660.KS", "code": "000660", "name": "SK하이닉스", "market": "KR", "currency": "KRW", "price": 19300, "in_watchlist": True, "is_holding": False},
    ]
    doc = build_rsi2_signals(
        entries,
        series={"005930.KS": _make_signal_closes(), "000660.KS": _make_near_closes()},
        now="2026-12-12T07:40:00+09:00",
    )

    errs: list[str] = []
    _validate_rsi2_signals(doc, errs)
    assert errs == []

    # 1) rsi2: 150 → FAIL
    bad_rsi = copy.deepcopy(doc)
    bad_rsi["items"]["005930.KS"]["rsi2"] = 150.0
    errs = []
    _validate_rsi2_signals(bad_rsi, errs)
    assert any("rsi2" in e for e in errs)

    # 2) signals에 near ticker 포함 → FAIL
    bad_sig = copy.deepcopy(doc)
    bad_sig["signals"].append("000660.KS")
    bad_sig["summary"]["signal_count"] = len(bad_sig["signals"])
    errs = []
    _validate_rsi2_signals(bad_sig, errs)
    assert any("state가 signal이 아닙니다" in e for e in errs)

    # 3) meta.json files[] 누락 → FAIL (validate_directory)
    (tmp_path / "rsi2_signals.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "meta.json").write_text(
        json.dumps({"schema": 1, "generated_at": "2026-12-12T07:40:00+09:00", "counts": {}, "files": ["meta.json"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    dir_errs = validate_directory(tmp_path)
    assert any("files[]에 rsi2_signals.json 누락" in e for e in dir_errs)


def test_6_missing_series_is_insufficient():
    entries = [{
        "ticker": "035900.KQ", "code": "035900", "name": "JYP Ent.",
        "market": "KR", "currency": "KRW", "price": 72000,
        "in_watchlist": True, "is_holding": False,
    }]
    doc = build_rsi2_signals(entries, series={}, now="2026-12-12T07:40:00+09:00")
    row = doc["items"]["035900.KQ"]
    assert row["state"] == "insufficient"
    assert row["rsi2"] is None
    assert row["ma200"] is None
    assert row["ma5"] is None
    assert doc["nulls"] == ["035900.KQ"]
    assert doc["universe"]["insufficient"] == 1
    assert doc["universe"]["with_history"] == 0


def test_7_us_tickers_excluded():
    entries = [
        {"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR", "currency": "KRW", "price": 19000, "in_watchlist": True, "is_holding": False},
        {"ticker": "NVDA", "code": "NVDA", "name": "NVIDIA", "market": "US", "currency": "USD", "price": 140, "in_watchlist": True, "is_holding": True},
        {"ticker": "AAPL", "code": "AAPL", "name": "Apple", "market": "US", "currency": "USD", "price": 230, "in_watchlist": False, "is_holding": False},
    ]
    doc = build_rsi2_signals(
        entries,
        series={
            "005930.KS": _make_signal_closes(),
            "NVDA": _make_signal_closes(),
            "AAPL": _make_signal_closes(),
        },
        now="2026-12-12T07:40:00+09:00",
    )
    assert doc["universe"]["scanned"] == 1
    assert doc["summary"]["signal_count"] == 1
    assert list(doc["items"].keys()) == ["005930.KS"]
    assert doc["signals"] == ["005930.KS"]
    assert "NVDA" not in doc["items"]
    assert "AAPL" not in doc["items"]
