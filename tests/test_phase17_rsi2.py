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
from scripts.backtest_rsi2 import run_rsi2_backtest_single, summarize_trades
from scripts.validate_snapshot import (
    _validate_rsi2_backtest,
    _validate_rsi2_signals,
    validate_directory,
)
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


def test_8_ui_contract_strings():
    root = Path(__file__).resolve().parents[1]
    html = (root / "docs" / "index.html").read_text(encoding="utf-8")
    assert 'id="rsi2-backtest-section"' in html
    assert 'id="rsi2-note"' in html
    assert 'id="detail-rsi2-card"' in html
    assert 'data-filter="rsi2"' in html
    rsi2_js = (root / "docs" / "js" / "rsi2.js").read_text(encoding="utf-8")
    assert '"data/rsi2_signals.json"' in rsi2_js
    assert '"data/rsi2_backtest.json"' in rsi2_js


def _make_ohlcv_df(rows: list[tuple[float, float, float]]) -> pd.DataFrame:
    """(Open, Low, Close) 튜플 리스트로 DatetimeIndex DataFrame 생성."""
    idx = pd.bdate_range("2025-01-02", periods=len(rows))
    return pd.DataFrame(
        {
            "Open": [r[0] for r in rows],
            "High": [max(r[0], r[2]) for r in rows],
            "Low": [r[1] for r in rows],
            "Close": [r[2] for r in rows],
            "Volume": [100000] * len(rows),
        },
        index=idx,
    )


def test_9_backtest_hand_calc_single_trade():
    # 앞 199봉 상승 추세 (10000 .. 19900), 200~201봉 연속 하락 → 신호일=200(인덱스 200, 201번째 봉)
    base = [(10000.0 + i * 50.0, 10000.0 + i * 50.0, 10000.0 + i * 50.0) for i in range(199)]
    # idx 199: 19500, idx 200: 19000 (MA200 ~ 15000, close 19000 > MA200, RSI2 == 0.0 -> signal!)
    # idx 201 (진입일): Open=19100 (<= 19000*1.05), Low=18900 (> 19100*0.93), Close=19000 (< MA5 ~ 19460)
    # idx 202 (청산일): Open=19200, Low=19100, Close=20000 (> MA5 ~ 19300) -> 종가 청산!
    rows = base + [
        (19500.0, 19400.0, 19500.0),  # idx 199
        (19100.0, 18900.0, 19000.0),  # idx 200 (signal)
        (19100.0, 18900.0, 19000.0),  # idx 201 (entry at open 19100, hold day 1)
        (19200.0, 19100.0, 20000.0),  # idx 202 (close 20000 > MA5 -> exit)
    ]
    df = _make_ohlcv_df(rows)
    res = run_rsi2_backtest_single(df, entry_mode="open_next")
    assert len(res["trades"]) == 1
    t = res["trades"][0]
    assert t["exit_reason"] == "ma5"
    assert t["entry_price"] == 19100.0
    assert t["exit_price"] == 20000.0
    expected_ret = (20000.0 / 19100.0 - 1.0) * 100.0 - 0.23
    assert abs(t["ret_pct"] - expected_ret) < 1e-6


def test_10_backtest_same_day_stop_and_ma5_prefers_stop():
    base = [(10000.0 + i * 50.0, 10000.0 + i * 50.0, 10000.0 + i * 50.0) for i in range(199)]
    # idx 200: signal (close 19000)
    # idx 201: Open=19000, Low=17500 (<= 19000*0.93 = 17670 -> 손절!), Close=20500 (> MA5)
    rows = base + [
        (19500.0, 19400.0, 19500.0),  # idx 199
        (19100.0, 18900.0, 19000.0),  # idx 200 (signal)
        (19000.0, 17500.0, 20500.0),  # idx 201 (both stop and close>MA5 -> stop wins!)
    ]
    df = _make_ohlcv_df(rows)
    res = run_rsi2_backtest_single(df, entry_mode="open_next")
    assert len(res["trades"]) == 1
    t = res["trades"][0]
    assert t["exit_reason"] == "stop"
    expected_stop = 19000.0 * 0.93
    assert abs(t["exit_price"] - expected_stop) < 1e-6


def test_11_backtest_gap_up_over_5pct_skipped():
    base = [(10000.0 + i * 50.0, 10000.0 + i * 50.0, 10000.0 + i * 50.0) for i in range(199)]
    # idx 200: signal (close 19000)
    # idx 201: Open=20100 (> 19000*1.05 = 19950 -> skipped_gap_up!)
    rows = base + [
        (19500.0, 19400.0, 19500.0),  # idx 199
        (19100.0, 18900.0, 19000.0),  # idx 200 (signal)
        (20100.0, 20000.0, 20200.0),  # idx 201 (gap up > +5% -> skip)
        (20300.0, 20200.0, 20400.0),  # idx 202
    ]
    df = _make_ohlcv_df(rows)
    res = run_rsi2_backtest_single(df, entry_mode="open_next")
    assert res["skipped_gap_up"] == 1
    assert len(res["trades"]) == 0


def test_12_backtest_no_reentry_max_hold_and_exit_reasons_sum():
    base = [(10000.0 + i * 50.0, 10000.0 + i * 50.0, 10000.0 + i * 50.0) for i in range(199)]
    # idx 200: signal (close 19000)
    # idx 201..210 (10거래일): 서서히 하락하지만 손절(-7%, 17670)은 안 닿고 MA5 아래 유지 (보유 중 재신호 다수 발생)
    hold_bars = [
        (19000.0 - k * 100.0, 18950.0 - k * 100.0, 18980.0 - k * 100.0)
        for k in range(10)
    ]
    rows = base + [
        (19500.0, 19400.0, 19500.0),  # idx 199
        (19100.0, 18900.0, 19000.0),  # idx 200 (signal)
    ] + hold_bars
    df = _make_ohlcv_df(rows)
    res = run_rsi2_backtest_single(df, entry_mode="open_next")
    # 보유 중 재신호 무시 → 거래 정확히 1건, 10거래일째 max_hold 청산
    assert len(res["trades"]) == 1
    assert res["trades"][0]["exit_reason"] == "max_hold"
    assert res["trades"][0]["hold_days"] == 10

    summary = summarize_trades(res["trades"])
    er = summary["exit_reasons"]
    total = er["ma5_pct"] + er["stop_pct"] + er["max_hold_pct"]
    assert abs(total - 100.0) <= 0.5

    # _validate_rsi2_backtest 정상/실패 검증
    valid_bt = {
        "schema": 1,
        "generated_at": "2026-12-14T00:40:00+09:00",
        "window": {"from": "2016-12-14", "to": "2026-12-11", "years": 10, "bars_min": 500},
        "params": {"trend_ma": 200, "rsi_period": 2, "rsi_entry_max": 10.0, "exit_ma": 5, "max_hold_days": 10, "stop_pct": -7.0, "entry": "open_next", "gap_skip_pct": 5.0},
        "fees": {"buy_bps": 1.5, "sell_bps": 1.5, "tax_bps_kr": 20.0},
        "universe": {"market": "KR", "tickers": 101, "tested": 95, "skipped": 6},
        "result": summary,
        "by_year": {"2025": {"trades": 1, "win_rate_pct": 0.0, "avg_ret_pct": -5.0}},
        "variants": {"close_entry": {"trades": 1, "win_rate_pct": 0.0, "avg_ret_pct": -5.0}},
        "by_ticker": {"005930": {"name": "삼성전자", "trades": 1, "win_rate_pct": 0.0, "avg_ret_pct": -5.0}},
        "skipped_gap_up": 0,
        "caveats": ["생존편향: 상장 종목만", "배당·세금 변동 미반영", "유동성·호가 슬리피지 미반영"],
        "warnings": [],
        "truncated": False,
        "disclaimer": "과거 데이터 백테스트 · 미래 수익 보장 아님 · 투자 조언 아님",
    }
    errs: list[str] = []
    _validate_rsi2_backtest(valid_bt, errs)
    assert errs == []

    bad_bt = copy.deepcopy(valid_bt)
    bad_bt["caveats"] = ["일반 주의사항1", "일반 주의사항2"]
    errs = []
    _validate_rsi2_backtest(bad_bt, errs)
    assert errs

