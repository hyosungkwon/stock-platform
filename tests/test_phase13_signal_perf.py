"""tests/test_phase13_signal_perf.py — Phase 13-2 신호·매수선 사후 적중률 엔진 테스트."""

import json
from pathlib import Path

from core.signal_perf import build_signal_performance
from scripts.validate_snapshot import FORBIDDEN_L2_KEYS, _check_recursive


def _make_series(start_price: float, daily_ret: float, n: int = 90):
    dates = []
    closes = []
    p = start_price
    # 평일 근사 날짜 생성
    day_num = 1
    month = 8
    for _ in range(n):
        dates.append(f"26{month:02d}{day_num:02d}")
        closes.append(round(p, 2))
        p *= 1.0 + daily_ret
        day_num += 1
        if day_num > 28:
            day_num = 1
            month += 1
    return {"d": dates, "c": closes}


def test_live_journal_evaluates_5d_10d_20d_and_benchmark_excess():
    # 종목은 +1%/일 상승, 벤치마크 SPY는 +0.2%/일 상승
    charts = {
        "NVDA": _make_series(100.0, 0.01, n=40),
        "SPY": _make_series(500.0, 0.002, n=40),
    }
    entry_date = "2026-08-05"  # index 4 -> +5, +10, +20 모두 존재
    prev_doc = {
        "schema": 1,
        "journal": [
            {
                "date": entry_date,
                "ticker": "NVDA",
                "code": "NVDA",
                "name": "NVIDIA",
                "market": "US",
                "source": "buy_signal",
                "entry_price": charts["NVDA"]["c"][4],
                "score": 7,
                "origin": "live",
            }
        ],
    }

    doc = build_signal_performance(
        signals_list=[{"ticker": "NVDA", "code": "NVDA", "name": "NVIDIA", "market": "US", "price": 140.0, "final_score": 6}],
        watchlist=[],
        charts_map=charts,
        generated_at="2026-09-12T10:00:00+09:00",
        prev_doc=prev_doc,
    )

    assert doc["schema"] == 1
    assert doc["live_summary"]["evaluated_5d"] == 1
    old = next(r for r in doc["journal"] if r["date"] == entry_date)
    # (1.01^5 - 1) * 100 ~= 5.10%, SPY ~= 1.00% -> excess ~= 4.10%
    assert abs(old["ret_5d"] - 5.10) < 0.15
    assert abs(old["bench_5d"] - 1.00) < 0.15
    assert abs(old["excess_5d"] - 4.10) < 0.2
    assert old["ret_10d"] is not None
    assert old["ret_20d"] is not None


def test_journal_dedup_and_buyline_hit_recording():
    charts = {"005930.KS": _make_series(70000.0, 0.003, n=30)}
    signals = [{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR", "price": 75000, "final_score": 6}]
    watchlist = [{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "price": 75000, "buy1": 76000, "final_score": 6}]

    doc1 = build_signal_performance(
        signals_list=signals,
        watchlist=watchlist,
        charts_map=charts,
        generated_at="2026-12-08T09:30:00+09:00",
        prev_doc=None,
    )
    assert len(doc1["journal"]) == 2  # buy_signal + buyline_hit

    # 같은 날 재실행 시 중복 증가 없어야 함
    doc2 = build_signal_performance(
        signals_list=signals,
        watchlist=watchlist,
        charts_map=charts,
        generated_at="2026-12-08T14:30:00+09:00",
        prev_doc=doc1,
    )
    assert len(doc2["journal"]) == 2


def test_signal_performance_no_l2_keys_and_compact_size():
    # 실제 생성 가능한 구조에서 L2 금지 키 0건 & 200KB 미만
    charts = {
        "SPY": _make_series(500.0, 0.001, n=90),
        "005930.KS": _make_series(70000.0, 0.002, n=90),
    }
    doc = build_signal_performance(
        signals_list=[{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR", "price": 80000, "final_score": 6}],
        watchlist=[{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "price": 80000, "buy1": 81000, "final_score": 6}],
        charts_map=charts,
        generated_at="2026-12-08T15:30:00+09:00",
    )
    errors: list[str] = []
    _check_recursive(doc, "signal_performance.json", "", errors)
    assert errors == []
    serialized = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    assert len(serialized) < 200 * 1024
    for key in FORBIDDEN_L2_KEYS:
        assert f'"{key}"' not in serialized.decode("utf-8")
