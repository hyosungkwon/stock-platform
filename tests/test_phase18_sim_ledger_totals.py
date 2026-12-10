"""전체 원장 기준 누적 실현손익 필드(P1) 회귀 테스트.

배경
----
`sim.json` 의 `trades[]` 는 스냅샷 크기 때문에 **최근 60건만** 남는다. 그래서
`sim.stats` 역시 최근 60건 창(window) 기준으로 계산되고, 청산이 60건을 넘으면
누적 실현손익이 실제 원장 합계보다 작아진다. 화면의 "누적 실현손익"이 어긋나지 않도록
`stats.realized_pnl_krw_total`(전체 원장 누적)과 `stats.closed_trades_total` 을 따로
남기고, `sim_history` 의 실현손익도 그 값을 쓴다.

검증
----
1. stats.window 는 창(최근 60건) 값이고 totals 는 이전 누적 + 이번 틱 신규 청산이다.
2. 창 밖 거래 손익이 totals 에 남아 창 값보다 크다(60건 초과 상황 재현).
3. sim_history 항등식: 실현(누적) + 평가 + 기타 = 총자산 - 초기자본.
4. reset_token 이 바뀌면 누적을 0 에서 다시 시작한다.
"""
from __future__ import annotations

from core.snapshot import _build_sim_history, _update_virtual_sim


def _sig(ticker: str, name: str, price: float, score: int, market: str = "KR") -> dict:
    currency = "KRW" if market == "KR" else "USD"
    return {
        "ticker": ticker,
        "code": ticker.split(".")[0],
        "name": name,
        "market": market,
        "currency": currency,
        "price": price,
        "price_pct_1d": 0.0,
        "final_score": score,
        "rsi": 50.0,
        "status": "관망 (중립)",
    }


def _position(ticker: str, avg_price: float, shares: int = 20, entry_fee: int = 262) -> dict:
    return {
        "ticker": ticker,
        "code": ticker.split(".")[0],
        "name": ticker,
        "market": "KR",
        "currency": "KRW",
        "shares": shares,
        "avg_price": avg_price,
        "current_price": avg_price,
        "peak_price": avg_price,
        "entry_fee_krw": entry_fee,
        "entry_date": "2026-11-01",
    }


def _old_sells(n: int, pnl: int = 1000) -> list[dict]:
    """창에 남아 있는 옛 매도 거래 n건(누적 기준선 검증용)."""
    return [
        {
            "date": "2026-11-20",
            "at": "2026-11-20T09:00:00+09:00",
            "action": "SELL",
            "ticker": f"{i:06d}.KS",
            "name": f"옛종목{i}",
            "currency": "KRW",
            "shares": 1,
            "price": 1000,
            "amount_krw": 1000,
            "return_pct": 1.0,
            "reason_code": "EXIT_SCORE",
            "reason": "매도 신호",
            "fee_krw": 0,
            "tax_krw": 0,
            "net_pnl_krw": pnl,
            "hold_days": 3,
        }
        for i in range(n)
    ]


def _prev_sim(trades: list[dict]) -> dict:
    return {
        "schema": 1,
        "sim_version": 2,
        "virtual": True,
        "initial_capital_krw": 10_000_000,
        "sim_cash_krw": 8_249_738,
        "positions": [_position("055550.KS", 87_500)],
        "trades": trades,
        "equity_curve": [],
    }


def test_totals_carry_outside_window_sells():
    """창(60건) 밖에서 이미 청산된 손익도 totals 에 남아 창 값보다 크다."""
    # 창에는 옛 매도 5건만 남아 있고(창 합계 +5,000), 그 이전 누적은 +1,000,000 이었다고 가정.
    prev = _prev_sim(_old_sells(5, 1_000))
    prev["stats"] = {
        "closed_trades": 5,
        "closed_trades_total": 42,
        "realized_pnl_krw": 5_000,
        "realized_pnl_krw_total": 1_000_000,
        "win_rate_pct": 60.0,
        "window": {"trades_max": 60, "closed_trades": 5, "truncated": True},
    }
    # 손절(-7% 이하)로 청산되는 포지션 → 이번 틱 신규 매도 1건
    sim = _update_virtual_sim(
        signals_list=[_sig("055550.KS", "신한지주", 70_000, 0)],
        prev_sim=prev,
        usdkrw=1400.0,
        generated_at="2026-12-11T09:05:00+09:00",
    )
    new_sell = [t for t in sim["trades"] if t["action"] == "SELL" and t["date"] == "2026-12-11"][0]
    stats = sim["stats"]

    # 누적 = 이전 누적 + 이번 틱 청산 손익(창 밖 거래 손익 유지)
    assert stats["closed_trades_total"] == 43
    assert stats["realized_pnl_krw_total"] == 1_000_000 + int(new_sell["net_pnl_krw"])
    # 창 값은 창(최근 60건) 안의 매도만 센다 — 누적과 다르다는 사실이 필드로 드러난다.
    assert stats["realized_pnl_krw"] == 5_000 + int(new_sell["net_pnl_krw"])
    assert stats["realized_pnl_krw_total"] > stats["realized_pnl_krw"]
    assert stats["window"]["closed_trades"] == stats["closed_trades"]
    assert stats["window"]["trades_max"] == 60


def test_history_uses_cumulative_realized_and_keeps_identity():
    """sim_history 실현손익은 누적 기준이고, 실현+평가+기타 = 총자산-초기자본 을 유지한다."""
    prev = _prev_sim(_old_sells(5, 1_000))
    prev["stats"] = {
        "closed_trades": 5,
        "closed_trades_total": 42,
        "realized_pnl_krw": 5_000,
        "realized_pnl_krw_total": 1_234_567,
        "window": {"trades_max": 60, "closed_trades": 5, "truncated": True},
    }
    sim = _update_virtual_sim(
        signals_list=[_sig("055550.KS", "신한지주", 70_000, 0)],
        prev_sim=prev,
        usdkrw=1400.0,
        generated_at="2026-12-11T09:05:00+09:00",
    )
    hist = _build_sim_history(sim, None, 1400.0, "2026-12-11T09:05:00+09:00")
    last = hist["points"][-1]
    assert last["closed_trades"] == sim["stats"]["closed_trades_total"]
    assert last["realized_pnl_krw"] == sim["stats"]["realized_pnl_krw_total"]
    assert (
        last["realized_pnl_krw"] + last["unrealized_pnl_krw"] + last["other_pnl_krw"]
        == last["sim_total_krw"] - hist["initial_capital_krw"]
    )
    # 창 밖 누적이 실현손익에 들어갔으므로, 창 합계와는 다른 값이다(창만 보면 작아진다).
    window_sum = round(sum(float(t.get("net_pnl_krw") or 0) for t in sim["trades"] if t["action"] == "SELL"))
    assert last["realized_pnl_krw"] != window_sum
    assert last["realized_pnl_krw"] - window_sum == 1_234_567 - 5_000


def test_reset_restarts_cumulative_totals():
    """reset_token 이 바뀌면 누적 실현손익·청산 건수를 0 부터 다시 센다."""
    prev = _prev_sim(_old_sells(3, 1_000))
    prev["stats"] = {
        "closed_trades": 3,
        "closed_trades_total": 90,
        "realized_pnl_krw": 3_000,
        "realized_pnl_krw_total": 9_999_999,
    }
    signals = [_sig("055550.KS", "신한지주", 87_500, 0)]
    sim = _update_virtual_sim(
        signals_list=signals,
        prev_sim=prev,
        usdkrw=1400.0,
        generated_at="2026-12-11T09:05:00+09:00",
        sim_config={"reset_token": "reset-2026-12-11"},
    )
    assert sim["trades"] == []
    assert sim["stats"]["closed_trades_total"] == 0
    assert sim["stats"]["realized_pnl_krw_total"] == 0
    assert sim["stats"]["window"]["truncated"] is False


def test_window_truncated_flag_when_trades_over_cap():
    """거래가 60건을 넘으면 window.truncated 가 True 다(창·누적 구분의 근거)."""
    prev = _prev_sim(_old_sells(60, 500))
    prev["stats"] = {"closed_trades": 60, "realized_pnl_krw": 30_000}
    sim = _update_virtual_sim(
        signals_list=[_sig("055550.KS", "신한지주", 70_000, 0)],
        prev_sim=prev,
        usdkrw=1400.0,
        generated_at="2026-12-11T09:05:00+09:00",
    )
    assert len(sim["trades"]) == 60  # 스냅샷은 60건으로 잘린다
    assert sim["stats"]["window"]["truncated"] is True
    # 옛 스냅샷(누적 필드 없음)에서는 창 통계를 기준선으로 이어받는다(값이 줄지 않는다).
    assert sim["stats"]["closed_trades_total"] == 61
    assert sim["stats"]["realized_pnl_krw_total"] == 30_000 + int(
        [t for t in sim["trades"] if t["action"] == "SELL" and t["date"] == "2026-12-11"][0]["net_pnl_krw"]
    )
