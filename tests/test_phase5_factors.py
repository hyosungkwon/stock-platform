"""Phase 5.6 단위 테스트: 전문가형 다중 팩터 엔진 mf_v1 6요인·캡·매핑·SSOT 검증."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core.factors import (
    DEFAULT_SCORE_MODEL,
    FACTOR_KEYS,
    compose_mf_score,
    composite_to_final_score,
    evaluate_multifactor,
    score_relative_strength,
    score_risk_reward,
    score_trend,
    score_volume,
)
from scripts.validate_snapshot import _validate_signals
from utils.indicators import get_trading_signals


def _make_series(vals: list[float]) -> pd.Series:
    idx = pd.date_range("2025-01-01", periods=len(vals), freq="B")
    return pd.Series(vals, index=idx, dtype=float)


def test_composite_to_final_score_mapping_11_points():
    """final_score = clamp(round((composite - 50) / 5), -10, 10) 11개 기준점 정확 일치."""
    expected = {
        0: -10,
        10: -8,
        20: -6,
        30: -4,
        40: -2,
        50: 0,
        60: 2,
        70: 4,
        80: 6,
        90: 8,
        100: 10,
    }
    for comp, score in expected.items():
        assert composite_to_final_score(comp) == score
    assert composite_to_final_score(-20) == -10
    assert composite_to_final_score(130) == 10


def test_trend_pullback_in_uptrend_vs_falling_knife():
    """정배열 눌림목 가점 vs 역배열 낙폭과대 감점 및 캡(<=45) 검증."""
    # 1) 정배열 눌림목: 100일 꾸준한 상승 후 최근 3일 소폭 조정 (MA5 > MA20 > MA60, 가격 > MA60)
    up_vals = list(np.linspace(100, 160, 97)) + [159.0, 158.0, 157.5]
    p_up = _make_series(up_vals)
    sc_up, notes_up, flags_up = score_trend(p_up, rsi=45.0)
    assert "pullback_in_uptrend" in flags_up
    assert sc_up >= 75.0
    assert any("눌림목" in n for n in notes_up)

    # 2) 역배열 낙폭과대: 100일 하락 + 최근 20일 -20% 급락, RSI 25여도 composite <= 45
    down_vals = list(np.linspace(200, 140, 80)) + list(np.linspace(138, 100, 20))
    p_down = _make_series(down_vals)
    v_down = _make_series([1000.0] * 100)
    sc_dn, _, flags_dn = score_trend(p_down, rsi=25.0)
    assert "falling_knife" in flags_dn
    assert sc_dn <= 30.0

    mf = evaluate_multifactor(
        prices=p_down,
        volumes=v_down,
        daily_snapshot={"rsi": 25.0, "macd_hist": 1.0, "bb_lower": 105.0, "bb_sma": 120.0, "bb_width": 0.15, "atr_ratio": 0.02, "high_volatility": False},
        tf_agreement="일치 (매수)",
    )
    assert "falling_knife" in mf["flags"]
    assert mf["composite"] <= 45.0
    assert mf["final_score"] <= -1


def test_volume_confirmed_breakout_vs_fake_rebound():
    """거래량 동반 돌파(+가점) vs 거래량 미동반 반등(fake_rebound 감점)."""
    p_brk = _make_series([100.0] * 24 + [104.0])
    v_brk = _make_series([1000.0] * 24 + [2200.0])
    sc_ok, _, flags_ok = score_volume(p_brk, v_brk, breakout_20d=True)
    assert "volume_confirmed" in flags_ok
    assert sc_ok >= 70.0

    p_fake = _make_series([100.0] * 24 + [102.0])
    v_fake = _make_series([1000.0] * 24 + [500.0])
    sc_fk, _, flags_fk = score_volume(p_fake, v_fake, breakout_20d=False)
    assert "fake_rebound" in flags_fk
    assert sc_fk <= 40.0


def test_risk_reward_good_vs_low_cap():
    """RR >= 2.0 고득점 vs RR < 1.0 저득점 + composite <= 60 캡."""
    # 지지 97, 현재가 100 (stop 3%), 저항 109 (target 9%) -> RR = 3.0
    p_good = _make_series([109.0] + [100.0] * 58 + [100.0])
    lows_good = _make_series([97.0] * 60)
    highs_good = _make_series([109.0] * 60)
    sc_g, _, rr_g, plan_g = score_risk_reward(p_good, highs=highs_good, lows=lows_good, bb_lower=97.0, ma20=97.0)
    assert rr_g["rr"] >= 2.0
    assert sc_g >= 78.0
    assert plan_g["rr"] == rr_g["rr"]

    # 지지 90, 현재가 100 (stop 10%), 저항 105 (target 5%) -> RR = 0.5 < 1.0 -> composite <= 60 캡
    p_bad = _make_series([105.0] + [99.0] * 58 + [100.0])
    lows_bad = _make_series([90.0] * 60)
    highs_bad = _make_series([105.0] * 60)
    sc_b, _, rr_b, _ = score_risk_reward(p_bad, highs=highs_bad, lows=lows_bad, bb_lower=90.0, ma20=90.0)
    assert rr_b["rr"] < 1.0
    assert sc_b < 50.0

    composed = compose_mf_score(
        factor_scores={k: {"score": 90.0, "notes": []} for k in FACTOR_KEYS},
        flags=[],
        rr_val=0.8,
        model=DEFAULT_SCORE_MODEL,
    )
    assert composed["composite"] <= 60.0


def test_relative_strength_and_ssot_weights():
    """상대강도 양수 가점 + score_model 가중치 변경이 composite에 그대로 반영(하드코딩 없음)."""
    stock = _make_series(list(np.linspace(100, 115, 70)))
    index = _make_series(list(np.linspace(100, 102, 70)))
    rs_sc, notes_rs, rs_meta = score_relative_strength(
        stock, index_prices=index, index_name="KOSPI", sector_ret_20=0.5, sector_name="반도체"
    )
    assert rs_meta["rel_20"] > 0
    assert rs_meta["sector"] == "반도체"
    assert rs_meta["sector_rel_20"] > 0
    assert any("반도체 섹터 대비" in n for n in notes_rs)
    assert rs_sc > 65.0

    # 가중치를 trend 100%로 바꾼 커스텀 모델이 그대로 적용되는지 검증
    custom_model = {
        **DEFAULT_SCORE_MODEL,
        "weights": {"trend": 1.0, "volume": 0.0, "rs": 0.0, "rr": 0.0, "momentum": 0.0, "risk": 0.0},
    }
    factors = {k: {"score": 90.0 if k == "trend" else 20.0, "notes": []} for k in FACTOR_KEYS}
    res = compose_mf_score(factors, flags=[], rr_val=2.0, model=custom_model)
    assert res["composite"] == 90.0
    assert res["final_score"] == 8


def test_get_trading_signals_returns_mf_v1_and_passes_validator():
    """utils.indicators.get_trading_signals가 mf_v1 전체 필드와 legacy 점수를 함께 반환."""
    vals = list(np.linspace(100, 135, 130))
    prices = _make_series(vals)
    volumes = _make_series([1000.0] * 129 + [2100.0])
    idx_prices = _make_series(list(np.linspace(100, 105, 130)))

    sig = get_trading_signals(
        prices,
        volumes=volumes,
        spy_prices=idx_prices,
        ticker="005930.KS",
        highs=prices * 1.02,
        lows=prices * 0.98,
        index_prices=idx_prices,
    )
    assert sig["score_model"] == "mf_v1"
    assert 0.0 <= sig["composite"] <= 100.0
    assert -10 <= sig["final_score"] <= 10
    assert isinstance(sig["final_score_legacy"], int)
    assert set(sig["factors"].keys()) == set(FACTOR_KEYS)
    assert "rr" in sig["risk_reward"]
    assert "buy_zone" in sig["entry_plan"]

    # validator 통과 확인
    doc = {
        "schema": 1,
        "generated_at": "2026-12-04T13:20:00+09:00",
        "market": {"usdkrw": 1400.0, "KOSPI": {}, "KOSDAQ": {}, "SPY": {}},
        "signals": [{
            "ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR",
            "currency": "KRW", "price": 135, "status": sig["status"], "color": sig["color"],
            "final_score": sig["final_score"], "tf_agreement": sig["tf_agreement"],
            "rsi": sig["rsi"], "macd": sig["macd"], "bb_upper": sig["bb_upper"], "bb_lower": sig["bb_lower"],
            "daily": sig["daily"], "weekly": sig["weekly"], "signals": sig["signals"],
            "score_model": sig["score_model"], "composite": sig["composite"],
            "factors": sig["factors"], "risk_reward": sig["risk_reward"], "entry_plan": sig["entry_plan"],
        }],
        "watchlist": [],
    }
    errs: list[str] = []
    _validate_signals(doc, Path_nonexistent := __import__("pathlib").Path("__no_wl__.json"), errs)
    assert errs == []
