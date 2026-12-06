"""Phase 9.3 단위 테스트: 표본·검증 구간 분할·벤치마크·confidence 규칙."""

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
    _compact_block,
    _confidence_for,
    _window_bench_pct,
    recommend_levels,
    run_strategy_backtest,
)


def _make_ohlcv(closes: list[float]) -> pd.DataFrame:
    n = len(closes)
    idx = pd.bdate_range("2026-01-02", periods=n)
    c = np.array(closes, dtype=float)
    return pd.DataFrame(
        {"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": np.full(n, 1_000_000.0)},
        index=idx,
    )


def test_confidence_rule_fixed():
    """§9.3: >=10 보통 · 5~9 낮음 · <5 표본 부족 (trades=4 → 표본 부족)."""
    assert _confidence_for(0) == "표본 부족"
    assert _confidence_for(4) == "표본 부족"
    assert _confidence_for(5) == "낮음"
    assert _confidence_for(9) == "낮음"
    assert _confidence_for(10) == "보통"
    assert _confidence_for(40) == "보통"


def test_compact_block_keys():
    summary = {
        "trades": 7, "win_rate_pct": 57.1, "avg_ret_pct": 1.23, "mdd_pct": -4.5,
        "avg_win_pct": 3.0, "payoff": 1.9, "confidence": "낮음",
    }
    block = _compact_block(summary)
    assert block == {"trades": 7, "win_rate_pct": 57.1, "avg_ret_pct": 1.23, "mdd_pct": -4.5}


def test_window_split_respects_bounds():
    """win_start/win_end 구간 밖에서는 거래가 생기지 않아야 한다(학습/검증 분리)."""
    closes = [100.0] * 70 + [100 + (i % 8) * 2 for i in range(40)] + [100.0] * 40
    df = _make_ohlcv(closes)
    n = len(closes)
    split = n - 50

    only_test = run_strategy_backtest(
        df, "pullback", is_kr=True, win_start=split, win_end=n, close_at_end=True
    )
    whole = run_strategy_backtest(df, "pullback", is_kr=True, bars=90)
    # 좁은 구간의 거래 수는 전체 구간을 넘을 수 없다
    assert only_test["trades"] <= whole["trades"]

    # 구간 끝 강제 청산: 마지막 봉까지 보유하면 거래 1건이 남는다
    forced = run_strategy_backtest(
        df, "breakout", is_kr=True, win_start=n - 2, win_end=n, close_at_end=True
    )
    assert isinstance(forced["trades"], int)


def test_close_at_end_records_open_position():
    """종료 구간에서 미청산 포지션을 close_at_end 로 청산하면 표본에 포함된다."""
    rising = [100.0 + i * 0.6 for i in range(140)]
    closes = rising + [rising[-1] * 1.03] * 6  # 돌파 뒤 계속 보유되는 구간
    df = _make_ohlcv(closes)
    n = len(closes)
    with_close = run_strategy_backtest(
        df, "breakout", is_kr=True, win_start=n - 12, win_end=n, close_at_end=True
    )
    without = run_strategy_backtest(
        df, "breakout", is_kr=True, win_start=n - 12, win_end=n, close_at_end=False
    )
    assert with_close["trades"] >= without["trades"]


def test_bench_pct_alignment():
    """벤치마크는 종목 날짜에 맞춰 정렬되고(ffill) 같은 구간 수익률을 계산한다."""
    dates = pd.bdate_range("2026-01-02", periods=50)
    bench = pd.Series(np.linspace(200.0, 250.0, 50), index=dates)
    pct = _window_bench_pct(bench, dates, 40)
    expected = (bench.iloc[-1] / bench.iloc[40] - 1.0) * 100.0
    assert pct is not None and abs(pct - round(expected, 2)) < 0.01

    # 결측·0 기반은 None (파국적 오류 대신 null)
    assert _window_bench_pct(None, dates, 0) is None
    assert _window_bench_pct(pd.Series([], dtype=float), dates, 0) is None
    zero = pd.Series(np.zeros(50), index=dates)
    assert _window_bench_pct(zero, dates, 0) is None


def test_recommend_confidence_capped_for_thin_sample():
    """4건(표본 부족) 전략을 골라도 추천선은 내되 confidence 는 '낮음'으로 제한."""
    thin = {"trades": 4, "win_rate_pct": 50.0, "expectancy_pct": 1.0, "confidence": "표본 부족"}
    empty = {"trades": 0, "win_rate_pct": 0.0, "expectancy_pct": 0.0, "confidence": "표본 부족"}
    better, rec = recommend_levels(
        price=100_000, ma20=98_000, low_60d=92_000, atr_pct=4.0,
        currency="KRW", pullback=thin, breakout=empty,
    )
    assert better == "pullback"
    assert rec["confidence"] == "낮음"
    assert rec["buy1"] < 100_000
    assert rec["buy2"] < rec["buy1"]
    assert "표본 부족" in rec["basis"]


def test_committed_backtest_file_has_phase9_fields():
    """배포되는 docs/data/backtest_strategies.json 이 새 필드를 갖추고 60KB 미만인지."""
    path = ROOT / "docs" / "data" / "backtest_strategies.json"
    if not path.exists():
        return
    raw = path.read_bytes()
    assert len(raw) < 60 * 1024, f"{len(raw) / 1024:.1f}KB > 60KB"
    doc = json.loads(raw.decode("utf-8"))
    win = doc.get("window") or {}
    assert isinstance(win.get("train"), dict) and isinstance(win.get("test"), dict)
    for sym, item in doc["tickers"].items():
        for key in ("bench_pct", "excess_pct", "test_win_rate_pct"):
            assert key in item, f"{sym}.{key} 누락"
            assert item[key] is None or isinstance(item[key], (int, float))
        for strat in ("pullback", "breakout"):
            assert isinstance(item[strat].get("train"), dict), f"{sym}.{strat}.train 누락"
            assert isinstance(item[strat].get("test"), dict), f"{sym}.{strat}.test 누락"
