"""Phase 7.3 단위 테스트: 호가 반올림, 추천 매수선 불변식, 눌림목/돌파 진입·청산 규칙, 지표 산식, 크기 상한."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.backtest_strategies import (  # noqa: E402
    _summarize_trades,
    floor_tick_price,
    recommend_levels,
    run_strategy_backtest,
)
from scripts.validate_snapshot import _validate_backtest_strategies  # noqa: E402


def _make_ohlcv(closes: list[float], highs=None, lows=None, vols=None) -> pd.DataFrame:
    n = len(closes)
    idx = pd.bdate_range("2026-01-02", periods=n)
    c = np.array(closes, dtype=float)
    h = np.array(highs, dtype=float) if highs is not None else c * 1.01
    lo = np.array(lows, dtype=float) if lows is not None else c * 0.99
    v = np.array(vols, dtype=float) if vols is not None else np.full(n, 1_000_000.0)
    return pd.DataFrame({"Open": c, "High": h, "Low": lo, "Close": c, "Volume": v}, index=idx)


def test_tick_size_rounding():
    """1) KRX 2023 호가 단위 내림 검증 + 미국 소수 2자리 내림."""
    assert floor_tick_price(1_999.9, "KRW") == 1_999
    assert floor_tick_price(2_103, "KRW") == 2_100
    assert floor_tick_price(12_345, "KRW") == 12_340
    assert floor_tick_price(45_678, "KRW") == 45_650
    assert floor_tick_price(123_456, "KRW") == 123_400
    assert floor_tick_price(456_789, "KRW") == 456_500
    assert floor_tick_price(1_234_567, "KRW") == 1_234_000
    assert floor_tick_price(123.459, "USD") == 123.45


def test_recommend_levels_invariants():
    """2) 30종목 임의 데이터에서 buy1 < price · buy2 < buy1 · buy1/price >= 0.90 항상 성립."""
    rng = np.random.default_rng(42)
    dummy = {"trades": 4, "win_rate_pct": 75.0, "expectancy_pct": 1.2, "confidence": "보통"}
    for i in range(30):
        is_kr = i % 3 != 0
        currency = "KRW" if is_kr else "USD"
        price = float(rng.integers(2_500, 2_500_000)) if is_kr else round(float(rng.uniform(15.0, 900.0)), 2)
        ma20 = price * float(rng.uniform(0.75, 1.25))  # 극단 역배열/급등 모두 테스트
        low60 = price * float(rng.uniform(0.60, 0.99))
        atr_pct = float(rng.uniform(1.0, 12.0))
        _, rec = recommend_levels(
            price=price, ma20=ma20, low_60d=low60, atr_pct=atr_pct,
            currency=currency, pullback=dummy, breakout=dummy,
        )
        assert rec["buy1"] < price, f"buy1 >= price: {rec} vs {price}"
        assert rec["buy2"] < rec["buy1"], f"buy2 >= buy1: {rec}"
        assert rec["buy1"] / price >= 0.90 - 1e-6, f"buy1 too far: {rec['buy1']/price}"
        assert 3.0 <= rec["tp_pct"] <= 15.0
        assert -7.0 <= rec["sl_pct"] <= -2.0


def test_pullback_entry_rules():
    """3) 합성 OHLCV에서 눌림목 매수 진입 + 익절(+15%) 체결 검증."""
    # 75봉 완만한 상승(MA20 > MA60) 후 눌림목 터치(low <= MA20*1.01, close >= MA20, RSI 35~60) 후 급등
    closes = [100.0 + i * 0.4 for i in range(70)]
    # 소폭 횡보/조정으로 RSI를 45~55로 내리면서 MA20 > MA60 유지
    closes += [127.0, 126.0, 125.0, 124.5, 124.0, 123.8, 123.5, 124.0, 124.5, 125.5]
    # 80번 봉 이후 급등하여 +15% 익절 도달
    closes += [128.0, 132.0, 138.0, 146.0, 150.0, 152.0]
    lows = [c * 0.995 for c in closes]
    highs = [c * 1.005 for c in closes]
    # 조정 마지막 봉(idx 79)에서 저가가 MA20 부근까지 눌렸다가 종가는 MA20 위로 반등
    lows[79] = 120.0
    df = _make_ohlcv(closes, highs=highs, lows=lows)

    res = run_strategy_backtest(df, "pullback", bars=30, is_kr=True)
    assert res["trades"] >= 1
    assert res["win_rate_pct"] == 100.0
    assert res["best_pct"] > 10.0


def test_breakout_entry_rules():
    """4) 추세 돌파: 20일 신고가·거래량·정배열 조건 각각 하나씩 빼면 진입 안 함."""
    # 기본: 완만 상승(MA5 > MA20 > MA60) + 현실적 등락 횡보(RSI ~60) 후 돌파 봉(idx 80)에서 거래량 2.5배
    closes = [100.0 + i * 0.25 for i in range(65)]
    closes += [116.0, 114.5, 116.2, 114.8, 116.3, 115.0, 116.4, 115.2, 116.5, 115.4,
               116.5, 115.5, 116.6, 115.8, 116.5]
    # 돌파 봉(idx 80) + 이후 익절(+15%)
    closes += [118.5, 122.0, 130.0, 138.0, 140.0]
    highs = [c * 1.002 for c in closes]
    lows = [c * 0.998 for c in closes]
    vols = [1_000_000.0] * len(closes)
    vols[80] = 2_500_000.0  # 거래량 2.5배

    df_ok = _make_ohlcv(closes, highs=highs, lows=lows, vols=vols)
    res_ok = run_strategy_backtest(df_ok, "breakout", bars=20, is_kr=False)
    assert res_ok["trades"] == 1

    # (a) 거래량 조건 제거 → 진입 0건
    vols_low = [1_000_000.0] * len(closes)
    df_no_vol = _make_ohlcv(closes, highs=highs, lows=lows, vols=vols_low)
    assert run_strategy_backtest(df_no_vol, "breakout", bars=20, is_kr=False)["trades"] == 0

    # (b) 20일 신고가 조건 제거(이전 고점을 125로 올려둠) → 진입 0건
    highs_cap = list(highs)
    highs_cap[75] = 125.0
    df_no_bo = _make_ohlcv(closes, highs=highs_cap, lows=lows, vols=vols)
    assert run_strategy_backtest(df_no_bo, "breakout", bars=20, is_kr=False)["trades"] == 0

    # (c) 정배열 조건 제거(초기 가격을 높여 MA60 > MA20 역배열 유도) → 진입 0건
    closes_bear = [200.0] * 45 + closes[45:]
    highs_bear = [c * 1.002 for c in closes_bear]
    lows_bear = [c * 0.998 for c in closes_bear]
    df_no_align = _make_ohlcv(closes_bear, highs=highs_bear, lows=lows_bear, vols=vols)
    assert run_strategy_backtest(df_no_align, "breakout", bars=20, is_kr=False)["trades"] == 0


def test_exit_stop_target_priority():
    """5) 같은 봉에서 손절(-7%)과 목표가(+15%) 동시 터치 → 손절 우선(보수적)."""
    closes = [100.0 + i * 0.25 for i in range(65)]
    closes += [116.0, 114.5, 116.2, 114.8, 116.3, 115.0, 116.4, 115.2, 116.5, 115.4,
               116.5, 115.5, 116.6, 115.8, 116.5]
    closes += [118.5, 120.0, 120.0]
    highs = [c * 1.002 for c in closes]
    lows = [c * 0.998 for c in closes]
    vols = [1_000_000.0] * len(closes)
    vols[80] = 2_500_000.0
    # 진입 다음 봉(idx 81)에서 고가 +20% · 저가 -10% 동시 터치
    highs[81] = 118.5 * 1.20
    lows[81] = 118.5 * 0.90

    df = _make_ohlcv(closes, highs=highs, lows=lows, vols=vols)
    res = run_strategy_backtest(df, "breakout", bars=10, is_kr=False)
    assert res["trades"] == 1
    assert res["avg_ret_pct"] < -6.5  # 손절(-7% - 수수료) 체결


def test_metrics_math():
    """6) payoff · profit_factor · expectancy_pct · mdd_pct 산식 검증."""
    # +10%, +10%, -5% → win_rate=66.7%, avg_win=10%, avg_loss=-5%, payoff=2.0, pf=4.0, exp=+5.0%
    m = _summarize_trades([0.10, 0.10, -0.05], [5, 7, 3], max_dd=-0.062)
    assert m["trades"] == 3
    assert m["win_rate_pct"] == 66.7
    assert m["payoff"] == 2.0
    assert m["profit_factor"] == 4.0
    assert m["expectancy_pct"] == 5.0
    assert m["mdd_pct"] == -6.2
    assert m["avg_hold_days"] == 5.0
    # Phase 9.3 고정 규칙: 5건 미만은 '표본 부족'
    assert m["confidence"] == "표본 부족"


def test_insufficient_sample_confidence():
    """7) 거래 2건 미만/이하 → confidence='낮음', better='none'."""
    m2 = _summarize_trades([0.05, -0.02], [4, 6], max_dd=-0.03)
    assert m2["confidence"] == "표본 부족"
    better, rec = recommend_levels(
        price=100_000, ma20=99_000, low_60d=92_000, atr_pct=4.0,
        currency="KRW", pullback=m2, breakout=m2,
    )
    assert better == "none"
    assert rec["confidence"] == "낮음"


def test_backtest_file_under_size_cap():
    """8) 35종목 백테스트 스키마 크기 < 60KB 및 검증기 통과."""
    sample_item = {
        "code": "000660", "name": "SK하이닉스", "currency": "KRW", "price": 1_253_000, "atr_pct": 4.6,
        "pullback": _summarize_trades([0.05, 0.04, -0.02, 0.03], [5, 6, 4, 8], -0.05),
        "breakout": _summarize_trades([0.02, -0.01], [7, 9], -0.08),
        "better": "pullback",
        "recommended": {"buy1": 1_227_000, "buy2": 1_165_000, "tp_pct": 6.9, "sl_pct": -4.6, "basis": "20일선·ATR", "confidence": "보통"},
    }
    doc = {
        "schema": 1,
        "generated_at": "2026-12-05T12:00:00+09:00",
        "window": {"bars": 90, "from": "2026-07-25", "to": "2026-12-04"},
        "fees": {"buy_bps": 1.5, "sell_bps": 1.5, "tax_bps_kr": 20.0, "tax_bps_us": 0.0},
        "strategy_defs": {"pullback": {"label": "눌림목"}, "breakout": {"label": "돌파"}},
        "tickers": {f"{i:06d}.KS": sample_item for i in range(35)},
        "warnings": [],
    }
    raw = json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")
    assert len(raw) < 60 * 1024

    errs: list[str] = []
    _validate_backtest_strategies(doc, errs)
    assert errs == []
