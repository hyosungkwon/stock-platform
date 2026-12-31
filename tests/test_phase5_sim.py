"""Phase 5.2 단위 테스트: 모의투자 sim v2 스키마, 수수료/세금, 청산 사유, 설정 오버라이드, 초기화."""

from __future__ import annotations

import json
from pathlib import Path

from core.snapshot import _update_virtual_sim, load_sim_config
from scripts.reset_sim import update_reset_token
from scripts.validate_snapshot import _validate_sim


def _sig(ticker: str, name: str, price: float, score: int, rsi: float = 45.0, market: str = "KR") -> dict:
    currency = "KRW" if market == "KR" else "USD"
    return {
        "ticker": ticker,
        "code": ticker.split(".")[0],
        "name": name,
        "market": market,
        "currency": currency,
        "price": price,
        "price_pct_1d": 1.0,
        "final_score": score,
        "rsi": rsi,
        # 3A(2026-12-31): 기본 전략이 min_rr 1.0 · RSI<70 · 갭<+2% 로 강화됐다.
        "risk_reward": {"rr": 2.0},
        "entry_plan": {"rr": 2.0},
        "gap_open_pct": 0.5,
        "status": "매수 검토" if score >= 5 else ("매도 검토" if score <= -5 else "관망 (중립)"),
    }


def test_buy_fee_truncation():
    """1,750,000원 매수 시 수수료(1.5 bps) 원 미만 절사: 262.5 -> 262원."""
    signals = [_sig("055550.KS", "신한지주", 87500, 6)]
    sim = _update_virtual_sim(
        signals_list=signals,
        prev_sim=None,
        usdkrw=1400.0,
        generated_at="2026-12-04T12:12:00+09:00",
    )
    assert sim["sim_version"] == 2
    assert len(sim["trades"]) == 1
    tr = sim["trades"][0]
    assert tr["action"] == "BUY"
    assert tr["shares"] == 20
    assert tr["amount_krw"] == 1_750_000
    assert tr["fee_krw"] == 262
    assert tr["tax_krw"] == 0
    assert tr["reason_code"] == "ENTRY_RR"
    assert sim["sim_cash_krw"] == 10_000_000 - 1_750_000 - 262
    assert sim["positions"][0]["entry_fee_krw"] == 262


def test_sell_after_tax_and_net_pnl():
    """1,780,000원 매도·평단 1,750,000·매수수수료 262 -> 세금 3,560, 매도수수료 267, 세후손익 정확 일치."""
    prev_sim = {
        "schema": 1,
        "sim_version": 2,
        "virtual": True,
        "initial_capital_krw": 10_000_000,
        "sim_cash_krw": 8_249_738,
        "positions": [{
            "ticker": "055550.KS",
            "code": "055550",
            "name": "신한지주",
            "market": "KR",
            "currency": "KRW",
            "shares": 20,
            "avg_price": 87500,
            "current_price": 87500,
            "peak_price": 87500,
            "entry_fee_krw": 262,
            "entry_date": "2026-12-01",
        }],
        "trades": [],
        "equity_curve": [],
    }
    signals = [_sig("055550.KS", "신한지주", 89000, -6)]
    sim = _update_virtual_sim(
        signals_list=signals,
        prev_sim=prev_sim,
        usdkrw=1400.0,
        generated_at="2026-12-04T12:12:00+09:00",
    )
    assert len(sim["positions"]) == 0
    tr = sim["trades"][0]
    assert tr["action"] == "SELL"
    assert tr["reason_code"] == "EXIT_SCORE"
    assert tr["amount_krw"] == 1_780_000
    assert tr["fee_krw"] == 267
    assert tr["tax_krw"] == 3560
    assert tr["net_pnl_krw"] == 1_780_000 - 1_750_000 - 262 - 267 - 3560
    assert tr["hold_days"] == 3


def test_exit_reason_codes_all_four():
    """매도 사유 4종(EXIT_SCORE, EXIT_STOP, EXIT_TAKE, EXIT_TRAILING) 각각 발생 검증."""
    base_pos = [
        {"ticker": "A.KS", "code": "A", "name": "A", "market": "KR", "currency": "KRW", "shares": 10, "avg_price": 10000, "current_price": 10000, "peak_price": 10000, "entry_fee_krw": 15, "entry_date": "2026-12-01"},
        {"ticker": "B.KS", "code": "B", "name": "B", "market": "KR", "currency": "KRW", "shares": 10, "avg_price": 10000, "current_price": 10000, "peak_price": 10000, "entry_fee_krw": 15, "entry_date": "2026-12-01"},
        {"ticker": "C.KS", "code": "C", "name": "C", "market": "KR", "currency": "KRW", "shares": 10, "avg_price": 10000, "current_price": 10000, "peak_price": 10000, "entry_fee_krw": 15, "entry_date": "2026-12-01"},
        {"ticker": "D.KS", "code": "D", "name": "D", "market": "KR", "currency": "KRW", "shares": 10, "avg_price": 10000, "current_price": 11000, "peak_price": 11000, "entry_fee_krw": 15, "entry_date": "2026-12-01"},
    ]
    prev_sim = {
        "schema": 1,
        "virtual": True,
        "initial_capital_krw": 10_000_000,
        "sim_cash_krw": 9_600_000,
        "positions": base_pos,
        "trades": [],
        "equity_curve": [],
    }
    signals = [
        _sig("A.KS", "A", 10100, -6),   # EXIT_SCORE
        _sig("B.KS", "B", 9200, 0),     # EXIT_STOP (-8%)
        _sig("C.KS", "C", 11600, 0),    # EXIT_TAKE (+16%)
        _sig("D.KS", "D", 10300, 0),    # EXIT_TRAILING (11000 -> 10300 = -6.36% <= -5%)
    ]
    sim = _update_virtual_sim(
        signals_list=signals,
        prev_sim=prev_sim,
        usdkrw=1400.0,
        generated_at="2026-12-04T12:12:00+09:00",
        sim_config={"trailing_stop_pct": 5.0},
    )
    by_ticker = {t["ticker"]: t["reason_code"] for t in sim["trades"] if t["action"] == "SELL"}
    assert by_ticker == {
        "A.KS": "EXIT_SCORE",
        "B.KS": "EXIT_STOP",
        "C.KS": "EXIT_TAKE",
        "D.KS": "EXIT_TRAILING",
    }


def test_sim_config_override_max_positions_and_weight(tmp_path: Path):
    """max_positions=3 -> 4번째 후보 미편입, position_weight_pct=25 -> 250만 예산."""
    cfg_path = tmp_path / "sim_config.json"
    cfg_path.write_text(json.dumps({"max_positions": 3, "position_weight_pct": 25.0}), encoding="utf-8")
    cfg = load_sim_config(cfg_path)
    assert cfg["max_positions"] == 3
    assert cfg["position_weight_pct"] == 25.0

    signals = [
        _sig("001.KS", "S1", 100_000, 9),
        _sig("002.KS", "S2", 100_000, 8),
        _sig("003.KS", "S3", 100_000, 7),
        _sig("004.KS", "S4", 100_000, 6),
    ]
    sim = _update_virtual_sim(
        signals_list=signals,
        prev_sim=None,
        usdkrw=1400.0,
        generated_at="2026-12-04T12:12:00+09:00",
        sim_config=cfg,
    )
    assert len(sim["positions"]) == 3
    assert all(p["ticker"] != "004.KS" for p in sim["positions"])
    # 25% of 10,000,000 = 2,500,000 -> 25 shares @ 100,000
    assert sim["positions"][0]["shares"] == 25


def test_reset_token_triggers_cold_start(tmp_path: Path):
    """reset_token 변경 -> 포지션 0·거래 0·equity_curve 1점."""
    cfg_path = tmp_path / "sim_config.json"
    cfg = update_reset_token(cfg_path, "2026-12-04T13:00:00+09:00")
    prev_sim = {
        "schema": 1,
        "sim_version": 2,
        "virtual": True,
        "reset_token": "",
        "initial_capital_krw": 10_000_000,
        "sim_cash_krw": 5_000_000,
        "positions": [
            {"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR", "currency": "KRW", "shares": 10, "avg_price": 200_000, "current_price": 200_000, "entry_date": "2026-12-01"}
        ],
        "trades": [{"date": "2026-12-01", "action": "BUY", "ticker": "005930.KS"}],
        "equity_curve": [
            {"date": "2026-12-01", "sim_total_krw": 10_000_000, "return_pct": 0.0},
            {"date": "2026-12-02", "sim_total_krw": 10_100_000, "return_pct": 1.0},
        ],
    }
    signals = [_sig("005930.KS", "삼성전자", 210_000, 8)]
    sim = _update_virtual_sim(
        signals_list=signals,
        prev_sim=prev_sim,
        usdkrw=1400.0,
        generated_at="2026-12-04T13:05:00+09:00",
        sim_config=cfg,
    )
    assert sim["positions"] == []
    assert sim["trades"] == []
    assert len(sim["equity_curve"]) == 1
    assert sim["sim_cash_krw"] == 10_000_000
    assert sim["reset_token"] == "2026-12-04T13:00:00+09:00"


def test_stats_win_rate_and_validator_v1_v2():
    """2승 1패 -> 승률 66.7%, v1/v2 모두 스키마 검증기 통과."""
    prev_sim = {
        "schema": 1,
        "virtual": True,
        "initial_capital_krw": 10_000_000,
        "sim_cash_krw": 10_000_000,
        "positions": [],
        "trades": [
            {"date": "2026-12-01", "action": "SELL", "ticker": "A.KS", "return_pct": 5.0, "net_pnl_krw": 50000, "hold_days": 4, "reason_code": "EXIT_TAKE"},
            {"date": "2026-12-02", "action": "SELL", "ticker": "B.KS", "return_pct": 3.0, "net_pnl_krw": 30000, "hold_days": 2, "reason_code": "EXIT_SCORE"},
            {"date": "2026-12-03", "action": "SELL", "ticker": "C.KS", "return_pct": -7.5, "net_pnl_krw": -75000, "hold_days": 6, "reason_code": "EXIT_STOP"},
        ],
        "equity_curve": [
            {"date": "2026-12-01", "sim_total_krw": 10_200_000, "return_pct": 2.0},
            {"date": "2026-12-02", "sim_total_krw": 9_690_000, "return_pct": -3.1},
        ],
    }
    sim = _update_virtual_sim(
        signals_list=[_sig("X.KS", "X", 10_000, 0)],
        prev_sim=prev_sim,
        usdkrw=1400.0,
        generated_at="2026-12-04T13:05:00+09:00",
    )
    assert sim["stats"]["closed_trades"] == 3
    assert sim["stats"]["win_rate_pct"] == 66.7
    assert sim["stats"]["avg_hold_days"] == 4.0
    assert sim["stats"]["realized_pnl_krw"] == 5000
    assert sim["stats"]["best_pct"] == 5.0
    assert sim["stats"]["worst_pct"] == -7.5
    assert sim["stats"]["mdd_pct"] == -5.0

    errs_v2: list[str] = []
    _validate_sim(sim, errs_v2)
    assert errs_v2 == []

    # v1 구버전 호환 확인
    v1_doc = {
        "schema": 1,
        "virtual": True,
        "initial_capital_krw": 10_000_000,
        "sim_total_krw": 10_000_000,
        "sim_cash_krw": 10_000_000,
        "sim_stock_krw": 0,
        "return_pct": 0.0,
        "positions": [],
        "trades": [],
        "equity_curve": [],
    }
    errs_v1: list[str] = []
    _validate_sim(v1_doc, errs_v1)
    assert errs_v1 == []
