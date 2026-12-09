"""tests/test_phase13_signal_perf.py — Phase 13-2 신호·매수선 사후 적중률 엔진 테스트."""

import json
from pathlib import Path

from core.signal_perf import _build_calibration, build_signal_performance
from scripts.validate_snapshot import (
    FORBIDDEN_L2_KEYS,
    _check_recursive,
    _validate_signal_performance,
)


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


# ── Phase 16-B: 신호 점수 캘리브레이션 · 종목 신뢰 등급 테스트 ───────────


def _rec(code: str, score: int, ret_5d, *, ret_10d=None, ret_20d=None, excess_5d=None, market: str = "KR"):
    return {
        "date": "2026-11-10",
        "ticker": f"{code}.KS" if market == "KR" else code,
        "code": code,
        "name": f"종목{code}",
        "market": market,
        "source": "buy_signal",
        "entry_price": 10000.0,
        "score": score,
        "ret_5d": ret_5d,
        "ret_10d": ret_10d,
        "ret_20d": ret_20d,
        "excess_5d": excess_5d if excess_5d is not None else ret_5d,
        "origin": "live",
    }


def test_calibration_buckets_split_and_count_sum():
    """4버킷(5·6·7·8+) 분리 · score>=8은 '8' · score<5 제외 · count 합 = 채점 대상 수."""
    records = [
        *[_rec("005930", 5, 1.0, ret_10d=2.0, ret_20d=3.0) for _ in range(5)],
        *[_rec("000660", 6, 2.0, ret_10d=3.0) for _ in range(6)],
        *[_rec("035420", 7, 3.0) for _ in range(5)],
        *[_rec("NVDA", 8, 4.0, market="US") for _ in range(3)],
        *[_rec("AAPL", 9, 5.0, market="US") for _ in range(2)],
        *[_rec("MSFT", 10, 6.0, market="US") for _ in range(1)],
        # score < 5는 by_score 4버킷에 섞이지 않는다
        _rec("005380", 4, 1.5),
        _rec("000270", -1, -2.0),
    ]
    by_score, _, meta = _build_calibration(records, mode="live")

    assert tuple(by_score.keys()) == ("5", "6", "7", "8")
    assert by_score["5"]["count"] == 5
    assert by_score["6"]["count"] == 6
    assert by_score["7"]["count"] == 5
    assert by_score["8"]["count"] == 6  # score 8(3) + 9(2) + 10(1)
    eligible_count = sum(1 for r in records if r["score"] >= 5)
    assert sum(b["count"] for b in by_score.values()) == eligible_count
    assert by_score["5"]["evaluated_5d"] == 5
    assert by_score["5"]["evaluated_10d"] == 5
    assert by_score["5"]["evaluated_20d"] == 5
    assert by_score["5"]["hit_rate_5d_pct"] == 100.0
    assert by_score["5"]["avg_ret_5d_pct"] == 1.0
    assert by_score["6"]["evaluated_10d"] == 6
    assert by_score["6"]["evaluated_20d"] == 0
    assert by_score["6"]["hit_rate_20d_pct"] is None
    assert meta["min_n"] == 5


def test_calibration_under_min_samples_returns_null():
    """표본 5건 미만은 비율·평균수익·grade 모두 null (0% 금지)."""
    records = [
        _rec("005930", 5, 2.0, ret_10d=3.0),
        _rec("005930", 5, -1.0, ret_10d=-0.5),
        _rec("005930", 5, 1.5),
        _rec("005930", 5, 0.5),  # 4건 (< 5)
        _rec("000660", 6, None),  # count=1, evaluated_5d=0
    ]
    by_score, by_ticker, _ = _build_calibration(records, mode="live")

    b5 = by_score["5"]
    assert b5["count"] == 4
    assert b5["evaluated_5d"] == 4
    assert b5["hit_rate_5d_pct"] is None
    assert b5["avg_ret_5d_pct"] is None
    assert b5["avg_excess_5d_pct"] is None
    assert b5["hit_rate_10d_pct"] is None
    assert b5["avg_ret_10d_pct"] is None

    b6 = by_score["6"]
    assert b6["count"] == 1
    assert b6["evaluated_5d"] == 0
    assert b6["hit_rate_5d_pct"] is None
    assert b6["avg_ret_5d_pct"] is None

    t_s = by_ticker["005930"]
    assert t_s["count"] == 4
    assert t_s["evaluated_5d"] == 4
    assert t_s["hit_rate_5d_pct"] is None
    assert t_s["avg_ret_5d_pct"] is None
    assert t_s["grade"] is None


def test_calibration_ticker_grade_boundaries_and_top40_cap():
    """grade 경계값(A≥60 / B≥50 / C<50 / 표본<5 null) 3종 + by_ticker 상위 40종목 상한."""
    records = []
    # A: 3승 2패 = 60.0%
    for r in (1.0, 2.0, 3.0, -1.0, -2.0):
        records.append(_rec("A001", 6, r))
    # B: 3승 3패 = 50.0%
    for r in (1.0, 2.0, 3.0, -1.0, -2.0, -0.5):
        records.append(_rec("B001", 6, r))
    # C: 2승 3패 = 40.0%
    for r in (1.0, 2.0, -1.0, -2.0, -3.0):
        records.append(_rec("C001", 6, r))
    # 표본 부족(4건, 100% 승률이어도 null)
    for r in (1.0, 2.0, 3.0, 4.0):
        records.append(_rec("D001", 6, r))
    # 추가 45종목(각 1~2건) -> 총 49종목이지만 상위 40종목으로 잘려야 함
    for i in range(45):
        records.append(_rec(f"X{i:03d}", 5, 1.0))

    _, by_ticker, _ = _build_calibration(records, mode="live")

    assert len(by_ticker) == 40
    assert by_ticker["A001"]["hit_rate_5d_pct"] == 60.0
    assert by_ticker["A001"]["grade"] == "A"
    assert by_ticker["B001"]["hit_rate_5d_pct"] == 50.0
    assert by_ticker["B001"]["grade"] == "B"
    assert by_ticker["C001"]["hit_rate_5d_pct"] == 40.0
    assert by_ticker["C001"]["grade"] == "C"
    assert by_ticker["D001"]["grade"] is None
    assert by_ticker["D001"]["hit_rate_5d_pct"] is None


def test_calibration_monotonic_cases():
    """monotonic 판정 2케이스(비감소 True · 비단조 False)."""
    mono_records = [
        *[_rec("005930", 5, 0.5) for _ in range(5)],
        *[_rec("000660", 6, 1.2) for _ in range(5)],
        *[_rec("035420", 7, 1.2) for _ in range(5)],  # 동률도 비감소
        *[_rec("NVDA", 8, 2.8, market="US") for _ in range(5)],
    ]
    _, _, meta_mono = _build_calibration(mono_records, mode="live")
    assert meta_mono["monotonic"] is True

    non_mono_records = [
        *[_rec("005930", 5, 2.5) for _ in range(5)],
        *[_rec("000660", 6, 0.8) for _ in range(5)],
        *[_rec("035420", 7, 1.5) for _ in range(5)],
    ]
    _, _, meta_non = _build_calibration(non_mono_records, mode="live")
    assert meta_non["monotonic"] is False


def test_calibration_existing_keys_diff_zero_and_validator_compat():
    """기존 최상위 키 집합 불변(추가 3키만) + 검증기 신규/구버전(하위 호환) 모두 PASS."""
    charts = {
        "NVDA": _make_series(100.0, 0.01, n=50),
        "SPY": _make_series(500.0, 0.002, n=50),
    }
    prev_journal = [
        {
            "date": f"2026-08-{day:02d}",
            "ticker": "NVDA",
            "code": "NVDA",
            "name": "NVIDIA",
            "market": "US",
            "source": "buy_signal",
            "entry_price": charts["NVDA"]["c"][day - 1],
            "score": 5 if day <= 6 else 6,
            "origin": "live",
        }
        for day in range(1, 13)
    ]
    doc = build_signal_performance(
        signals_list=[{"ticker": "NVDA", "code": "NVDA", "name": "NVIDIA", "market": "US", "price": 160.0, "final_score": 6}],
        watchlist=[],
        charts_map=charts,
        generated_at="2026-09-20T10:00:00+09:00",
        prev_doc={"schema": 1, "journal": prev_journal},
    )

    legacy_keys = {
        "schema",
        "generated_at",
        "mode",
        "horizons",
        "benchmarks",
        "summary",
        "live_summary",
        "by_source",
        "recent",
        "journal",
    }
    added_keys = {"by_score", "by_ticker", "calibration_meta"}
    assert set(doc.keys()) - added_keys == legacy_keys
    assert added_keys.issubset(doc.keys())

    # 신규 스키마 검증기 PASS
    errs_new: list[str] = []
    _validate_signal_performance(doc, errs_new)
    assert errs_new == []

    # 구버전(by_score/by_ticker/calibration_meta 없음) 하위 호환 PASS
    legacy_doc = {k: v for k, v in doc.items() if k not in added_keys}
    errs_legacy: list[str] = []
    _validate_signal_performance(legacy_doc, errs_legacy)
    assert errs_legacy == []

    # 표본 부족인데 0.0을 채우면 검증기가 잡아야 함
    bad_doc = json.loads(json.dumps(doc))
    bad_doc["by_score"]["7"]["evaluated_5d"] = 2
    bad_doc["by_score"]["7"]["hit_rate_5d_pct"] = 0.0
    errs_bad: list[str] = []
    _validate_signal_performance(bad_doc, errs_bad)
    assert errs_bad != []
