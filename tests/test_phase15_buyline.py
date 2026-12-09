"""tests/test_phase15_buyline.py — Phase 15-1 매수선 규칙 워크포워드 백테스트 검증."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from scripts import backtest_buyline as bb
from scripts import backtest_strategies as bs
from scripts.validate_snapshot import _validate_buyline_backtest

ROOT = Path(__file__).resolve().parent.parent


def _make_ohlcv(n: int = 360, base: float = 50000.0, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-07-01", periods=n, freq="B")
    # 추세 + 주기적 눌림목이 섞인 합성 가격
    t = np.arange(n, dtype=float)
    trend = 0.0008 * t
    wave = 0.045 * np.sin(2.0 * np.pi * t / 28.0)
    noise = rng.normal(0.0, 0.008, n).cumsum() * 0.15
    close = base * np.exp(trend + wave + noise)
    open_p = close * (1.0 + rng.uniform(-0.005, 0.005, n))
    high = np.maximum(open_p, close) * (1.0 + rng.uniform(0.004, 0.018, n))
    low = np.minimum(open_p, close) * (1.0 - rng.uniform(0.004, 0.018, n))
    vol = rng.uniform(500_000, 2_000_000, n)
    return pd.DataFrame(
        {"Open": open_p, "High": high, "Low": low, "Close": close, "Volume": vol},
        index=idx,
    )


def test_recommend_levels_is_imported_not_duplicated():
    """recommend_levels()는 scripts/backtest_strategies.py와 동일 객체여야 한다."""
    assert bb.recommend_levels is bs.recommend_levels


def test_look_ahead_zero_future_mutation_invariant():
    """i번째 날 계산에 i+1 이후 봉을 아무리 바꿔도 결과가 완전히 동일해야 한다."""
    df = _make_ohlcv(n=220, seed=11)
    target_i = 150

    ctxs_orig = bb._precompute_daily_contexts(df, warmup=120, currency="KRW", is_kr=True)
    snap_orig = bb.compute_day_snapshot(df.iloc[: target_i + 1], currency="KRW", is_kr=True)

    df_mut = df.copy()
    df_mut.iloc[target_i + 1 :, df_mut.columns.get_loc("Open")] *= 4.5
    df_mut.iloc[target_i + 1 :, df_mut.columns.get_loc("High")] *= 5.0
    df_mut.iloc[target_i + 1 :, df_mut.columns.get_loc("Low")] *= 0.2
    df_mut.iloc[target_i + 1 :, df_mut.columns.get_loc("Close")] *= 3.7
    df_mut.iloc[target_i + 1 :, df_mut.columns.get_loc("Volume")] *= 12.0

    ctxs_mut = bb._precompute_daily_contexts(df_mut, warmup=120, currency="KRW", is_kr=True)
    snap_mut = bb.compute_day_snapshot(df_mut.iloc[: target_i + 1], currency="KRW", is_kr=True)

    assert ctxs_orig[target_i] == ctxs_mut[target_i]
    assert snap_orig == snap_mut
    assert ctxs_orig[target_i]["score"] == snap_orig["score"]
    assert ctxs_orig[target_i]["levels"][20]["buy1"] == snap_orig["buy1"]
    assert ctxs_orig[target_i]["levels"][20]["buy2"] == snap_orig["buy2"]


def test_synthetic_time_exit_exact_fee_and_tax():
    """buy1 터치 → +5% 유지(tp 미달) → 20거래일 시간청산 수익률이 수수료·세금 차감 후 정확해야 한다."""
    n = 30
    idx = pd.date_range("2026-01-02", periods=n, freq="B")
    buy1_px = 10000.0
    target_close = buy1_px * 1.05  # +5%, tp_pct=10% 미달

    opens = np.full(n, target_close)
    highs = np.full(n, target_close * 1.01)
    lows = np.full(n, target_close * 0.99)
    closes = np.full(n, target_close)
    vols = np.full(n, 1_000_000.0)

    # bar 0: 신호 발생일
    opens[0] = highs[0] = lows[0] = closes[0] = 10300.0
    # bar 1: 시가는 buy1 위(10100), 저가는 buy1 터치(9950) → 지정가 buy1(10000) 체결
    opens[1] = 10100.0
    highs[1] = 10200.0
    lows[1] = 9950.0
    closes[1] = 10100.0

    df = pd.DataFrame({"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": vols}, index=idx)
    ctxs = [
        {
            "score": 6 if i == 0 else 0,
            "atr_pct": 6.67,  # tp = 6.67 * 1.5 = 10.0%, sl = -6.7%
            "sl_pct": -6.7,
            "levels": {20: {"buy1": buy1_px, "buy2": 9500.0}, 60: {"buy1": buy1_px, "buy2": 9500.0}},
        }
        for i in range(n)
    ]

    fee_policy = {"buy_bps": 1.5, "sell_bps": 1.5, "tax_bps_kr": 20.0, "tax_bps_us": 0.0}
    trades, _ = bb.simulate_buyline_trades(
        df,
        ctxs,
        level_key="buy1",
        ma_window=20,
        atr_mult=1.5,
        min_score=5,
        win_start=0,
        win_end=n,
        is_kr=True,
        fee_policy=fee_policy,
    )
    assert len(trades) == 1
    tr = trades[0]
    assert tr["entry_px"] == buy1_px
    assert tr["exit_px"] == target_close
    assert tr["exit_reason"] == "TIME"
    assert tr["hold_days"] == 20

    expected_ret = (target_close * (1.0 - (1.5 + 20.0) / 10000.0)) / (buy1_px * (1.0 + 1.5 / 10000.0)) - 1.0
    assert math.isclose(tr["net_ret"], expected_ret, rel_tol=1e-9, abs_tol=1e-9)


def test_gap_down_open_fill_and_sl_priority_on_same_bar():
    """시가가 buy1보다 낮으면 시가 체결, 같은 봉에서 TP/SL 동시 터치 시 손절 우선."""
    n = 10
    idx = pd.date_range("2026-02-02", periods=n, freq="B")
    df = pd.DataFrame(
        {
            "Open": [10300.0, 9800.0, 9800.0] + [9800.0] * 7,
            "High": [10400.0, 10000.0, 12000.0] + [9900.0] * 7,  # bar 2: TP 동시 터치
            "Low": [10200.0, 9700.0, 8500.0] + [9700.0] * 7,     # bar 2: SL 동시 터치
            "Close": [10300.0, 9850.0, 11000.0] + [9800.0] * 7,
            "Volume": [1_000_000.0] * n,
        },
        index=idx,
    )
    ctxs = [
        {
            "score": 6 if i == 0 else 0,
            "atr_pct": 4.0,
            "sl_pct": -4.0,
            "levels": {20: {"buy1": 10000.0, "buy2": 9500.0}, 60: {"buy1": 10000.0, "buy2": 9500.0}},
        }
        for i in range(n)
    ]
    trades, _ = bb.simulate_buyline_trades(
        df, ctxs, level_key="buy1", ma_window=20, atr_mult=1.5, min_score=5, win_start=0, win_end=n, is_kr=False
    )
    assert len(trades) == 1
    assert trades[0]["entry_px"] == 9800.0  # gap-down open fill
    assert trades[0]["exit_reason"] == "SL"  # same-bar TP/SL -> SL first
    assert trades[0]["net_ret"] < 0


def test_walk_forward_chosen_uses_train_only():
    """chosen은 오직 train 결과로만 선택되어야 하며, test 값을 바꿔도 불변이어야 한다."""
    rows_a = []
    for ma in bb.MA_WINDOWS:
        for am in bb.ATR_MULTS:
            for ms in bb.MIN_SCORES:
                is_winner = (ma == 60 and am == 1.5 and ms == 5)
                rows_a.append({
                    "ma_window": ma,
                    "atr_mult": am,
                    "min_score": ms,
                    "train": {"entries": 10, "expectancy_pct": 2.5 if is_winner else 0.5},
                    "test": {"entries": 8, "expectancy_pct": -3.0 if is_winner else 15.0},
                })
    chosen_a = bb.choose_best_combo(rows_a)
    assert (chosen_a["ma_window"], chosen_a["atr_mult"], chosen_a["min_score"]) == (60, 1.5, 5)

    # test 값을 정반대로 뒤집어도 chosen 은 동일해야 한다
    rows_b = [
        {**r, "test": {"entries": 100, "expectancy_pct": -99.0 if r["ma_window"] == 60 else 99.0}}
        for r in rows_a
    ]
    chosen_b = bb.choose_best_combo(rows_b)
    assert (chosen_b["ma_window"], chosen_b["atr_mult"], chosen_b["min_score"]) == (60, 1.5, 5)


def test_build_and_validate_buyline_backtest_schema():
    """합성 유니버스 빌드 결과의 12조합 민감도·스키마·검증기 통과/실패를 확인한다."""
    uni = [
        {"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "currency": "KRW"},
        {"ticker": "NVDA", "code": "NVDA", "name": "NVIDIA", "currency": "USD"},
    ]
    dfs = {
        "005930.KS": _make_ohlcv(n=360, base=60000.0, seed=1),
        "NVDA": _make_ohlcv(n=360, base=120.0, seed=2),
    }
    doc = bb.build_buyline_backtest_from_dfs(uni, dfs, bars=360, warmup=120, split=0.6)
    assert doc["schema"] == 1
    assert len(doc["sensitivity"]) == 12
    assert doc["window"]["bars"] == 360
    assert doc["window"]["eval_bars"] == 240
    assert "005930" in doc["tickers"]
    assert "NVDA" in doc["tickers"]

    errs: list[str] = []
    _validate_buyline_backtest(doc, errs)
    assert errs == []

    # sensitivity 12행 미만이면 검증 실패
    bad_doc = {**doc, "sensitivity": doc["sensitivity"][:5]}
    bad_errs: list[str] = []
    _validate_buyline_backtest(bad_doc, bad_errs)
    assert any("sensitivity" in e for e in bad_errs)

    # HTML 섹션·모달 ID 정합성 확인
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    for elem_id in ("buyline-backtest-section", "buyline-sens-modal", "detail-buyline-card"):
        assert f'id="{elem_id}"' in html
