"""
tests/test_phase17_montecarlo.py — Phase 17-A 몬테카를로 목표·손절 도달 확률 단위·검증기 테스트.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from core.montecarlo import (
    MC_DISCLAIMER,
    MC_HORIZON,
    MC_LOOKBACK,
    MC_PATHS,
    MC_SEED,
    build_montecarlo_report,
    simulate_target_stop,
)
from scripts.validate_snapshot import _validate_montecarlo, validate_directory


def _make_closes(n: int = 80, start: float = 100.0, daily_vol: float = 0.02, drift: float = 0.0005, seed: int = 42) -> list[float]:
    rng = np.random.default_rng(seed)
    rets = rng.normal(drift, daily_vol, size=n - 1)
    prices = [start]
    for r in rets:
        prices.append(prices[-1] * float(np.exp(r)))
    return [round(p, 4) for p in prices]


def test_1_prob_range_and_sum():
    closes = _make_closes(80, start=100.0, daily_vol=0.025)
    res = simulate_target_stop(closes, price=closes[-1], target=closes[-1] * 1.15, stop=closes[-1] * 0.90)
    assert res["reason"] is None
    for k in ("target_hit_prob", "stop_hit_prob", "neither_prob"):
        assert res[k] is not None
        assert 0.0 <= res[k] <= 100.0
    total = res["target_hit_prob"] + res["stop_hit_prob"] + res["neither_prob"]
    assert abs(total - 100.0) <= 0.1
    assert res["var_95_20d_pct"] <= 0.0
    assert res["p10_20d_pct"] <= res["median_20d_pct"] <= res["p90_20d_pct"]


def test_2_seed_reproducibility():
    closes = _make_closes(75, start=50000.0, daily_vol=0.03, seed=7)
    r1 = simulate_target_stop(closes, price=closes[-1], target=closes[-1] * 1.2, stop=closes[-1] * 0.88, seed=12345)
    r2 = simulate_target_stop(closes, price=closes[-1], target=closes[-1] * 1.2, stop=closes[-1] * 0.88, seed=12345)
    assert r1 == r2


def test_3_insufficient_sample():
    closes = _make_closes(20, start=100.0, daily_vol=0.02)
    res = simulate_target_stop(closes, price=closes[-1], target=closes[-1] * 1.1, stop=closes[-1] * 0.9)
    assert res["target_hit_prob"] is None
    assert res["stop_hit_prob"] is None
    assert res["neither_prob"] is None
    assert res["reason"] == "표본 부족"


def test_4_invalid_direction():
    closes = _make_closes(70, start=100.0, daily_vol=0.02)
    p = closes[-1]
    res_t = simulate_target_stop(closes, price=p, target=p * 0.95, stop=p * 0.85)
    assert res_t["target_hit_prob"] is None
    assert res_t["reason"] == "목표·손절 방향 오류"

    res_s = simulate_target_stop(closes, price=p, target=p * 1.15, stop=p * 1.05)
    assert res_s["stop_hit_prob"] is None
    assert res_s["reason"] == "목표·손절 방향 오류"


def test_5_zero_volatility():
    closes = [100.0] * 70
    res = simulate_target_stop(closes, price=100.0, target=110.0, stop=90.0)
    assert res["target_hit_prob"] is None
    assert res["reason"] == "변동성 0"


def test_6_monotonicity_closer_target_higher_prob():
    closes = _make_closes(80, start=100.0, daily_vol=0.025, seed=99)
    p = closes[-1]
    near = simulate_target_stop(closes, price=p, target=p * 1.05, stop=p * 0.90, seed=MC_SEED)
    far = simulate_target_stop(closes, price=p, target=p * 1.20, stop=p * 0.90, seed=MC_SEED)
    assert near["target_hit_prob"] > far["target_hit_prob"]


def test_7_higher_volatility_higher_stop_prob():
    low_vol = _make_closes(80, start=100.0, daily_vol=0.01, drift=0.0, seed=11)
    high_vol = _make_closes(80, start=100.0, daily_vol=0.045, drift=0.0, seed=11)
    r_low = simulate_target_stop(low_vol, price=low_vol[-1], target=low_vol[-1] * 1.15, stop=low_vol[-1] * 0.90, seed=MC_SEED)
    r_high = simulate_target_stop(high_vol, price=high_vol[-1], target=high_vol[-1] * 1.15, stop=high_vol[-1] * 0.90, seed=MC_SEED)
    assert r_high["stop_hit_prob"] > r_low["stop_hit_prob"]


def test_8_report_truncates_to_25_and_excludes_nulls_from_summary():
    valid_closes = _make_closes(70, start=100.0, daily_vol=0.02, seed=5)
    entries = []
    for i in range(30):
        tk = f"{100000 + i}.KS"
        p = valid_closes[-1]
        is_null_case = i in (0, 1)
        entries.append({
            "ticker": tk,
            "code": f"{100000 + i}",
            "name": f"종목{i}",
            "market": "KR",
            "currency": "KRW",
            "price": p,
            "target": None if is_null_case else p * 1.15,
            "stop": None if is_null_case else p * 0.90,
            "basis": None if is_null_case else "entry_plan",
            "is_holding": False,
            "closes": valid_closes,
        })
    report = build_montecarlo_report(entries, now="2026-12-11T20:10:00+09:00")
    assert len(report["items"]) == 25
    assert len(report["nulls"]) == 2
    assert report["summary"]["count"] == 23
    valid_targets = [v["target_hit_prob"] for v in report["items"].values() if v["target_hit_prob"] is not None]
    assert report["summary"]["avg_target_prob"] == round(sum(valid_targets) / len(valid_targets), 1)
    assert report["disclaimer"] == MC_DISCLAIMER


def test_9_validator_pass_and_fail(tmp_path: Path):
    closes = _make_closes(70, start=100.0, daily_vol=0.025, seed=3)
    p = closes[-1]
    report = build_montecarlo_report(
        [{
            "ticker": "005930.KS",
            "code": "005930",
            "name": "삼성전자",
            "market": "KR",
            "currency": "KRW",
            "price": p,
            "target": p * 1.15,
            "stop": p * 0.90,
            "basis": "entry_plan",
            "is_holding": False,
            "closes": closes,
        }],
        now="2026-12-11T20:10:00+09:00",
    )

    errs_ok: list[str] = []
    _validate_montecarlo(report, errs_ok)
    assert errs_ok == []

    # 확률 120 → FAIL
    bad1 = copy.deepcopy(report)
    bad1["items"]["005930.KS"]["target_hit_prob"] = 120.0
    errs1: list[str] = []
    _validate_montecarlo(bad1, errs1)
    assert any("target_hit_prob" in e for e in errs1)

    # 확률 합 != 100 → FAIL
    bad2 = copy.deepcopy(report)
    bad2["items"]["005930.KS"]["target_hit_prob"] = 50.0
    bad2["items"]["005930.KS"]["stop_hit_prob"] = 50.0
    bad2["items"]["005930.KS"]["neither_prob"] = 10.0
    errs2: list[str] = []
    _validate_montecarlo(bad2, errs2)
    assert any("확률 합 오류" in e for e in errs2)

    # meta.files 누락 → FAIL
    (tmp_path / "meta.json").write_text(json.dumps({
        "schema": 1, "generated_at": "2026-12-11T20:10:00+09:00",
        "counts": {}, "files": ["meta.json", "market.json", "signals.json", "charts.json", "sim.json"],
    }), encoding="utf-8")
    (tmp_path / "montecarlo.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    dir_errs = validate_directory(tmp_path, watchlist_path=tmp_path / "nonexistent_wl.json")
    assert any("files[]에 montecarlo.json 누락" in e for e in dir_errs)


def test_10_ui_contract_html_and_module():
    root = Path(__file__).resolve().parent.parent
    html = (root / "docs" / "index.html").read_text(encoding="utf-8")
    mc_js = (root / "docs" / "js" / "montecarlo.js").read_text(encoding="utf-8")

    assert 'id="mc-server-probs"' in html
    assert 'id="wl-mc-note"' in html
    assert "과거 변동성 기반 시뮬레이션 · 미래 예측·투자 조언 아님" in html
    assert "브라우저 간이 200경로(서버 확률과 계산이 다릅니다)" in html
    assert "과거 변동성 기반(투자 조언 아님)" in mc_js
    assert '"data/montecarlo.json"' in mc_js

