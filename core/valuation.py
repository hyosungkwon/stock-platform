"""
core/valuation.py — Streamlit 의존 없는 보유 평가액·수익률·환율 환산 모듈.
Phase 1 모의투자 정산 및 Phase 3 NAS 자산 허브에서 공용으로 사용합니다.
"""

from __future__ import annotations

import math
from typing import Any


def safe_number(val: Any, default: float = 0.0) -> float:
    """None/NaN/Inf 방어 숫자 변환."""
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def to_krw(amount: float, currency: str, usdkrw: float) -> float:
    """통화(KRW/USD) 금액을 KRW로 환산."""
    rate = 1.0 if currency.upper() == "KRW" else safe_number(usdkrw, 1400.0)
    return safe_number(amount) * rate


def evaluate_position(
    shares: float,
    avg_price: float,
    current_price: float,
    currency: str,
    usdkrw: float,
) -> dict:
    """단일 포지션의 원화 평가액·투자원금·수익률 계산."""
    qty = max(0.0, safe_number(shares))
    avg = max(0.0, safe_number(avg_price))
    cur = max(0.0, safe_number(current_price, avg))

    eval_native = qty * cur
    basis_native = qty * avg
    eval_krw = to_krw(eval_native, currency, usdkrw)
    basis_krw = to_krw(basis_native, currency, usdkrw)
    pnl_krw = eval_krw - basis_krw
    return_pct = ((cur / avg) - 1.0) * 100.0 if avg > 0 else 0.0

    return {
        "shares": int(qty) if float(qty).is_integer() else round(qty, 4),
        "avg_price": round(avg, 2 if currency.upper() != "KRW" else 0),
        "current_price": round(cur, 2 if currency.upper() != "KRW" else 0),
        "eval_krw": round(eval_krw),
        "basis_krw": round(basis_krw),
        "sim_pnl_krw": round(pnl_krw),
        "return_pct": round(return_pct, 2),
    }


def evaluate_virtual_portfolio(
    positions: list[dict],
    sim_cash_krw: float,
    initial_capital_krw: float,
    price_map: dict[str, float],
    usdkrw: float,
) -> dict:
    """
    공개 모의투자(가상 1,000만 원) 포트폴리오 전체 정산.
    L2 금지 키(value_krw, quantity, cost_krw 등)를 사용하지 않습니다.
    """
    cash = max(0.0, safe_number(sim_cash_krw))
    initial = max(1.0, safe_number(initial_capital_krw, 10_000_000.0))

    evaluated_positions: list[dict] = []
    stock_total_krw = 0.0

    for pos in positions:
        ticker = pos["ticker"]
        currency = pos.get("currency", "KRW")
        cur_price = safe_number(price_map.get(ticker), safe_number(pos.get("current_price"), pos.get("avg_price", 0)))
        ev = evaluate_position(
            shares=pos.get("shares", 0),
            avg_price=pos.get("avg_price", cur_price),
            current_price=cur_price,
            currency=currency,
            usdkrw=usdkrw,
        )
        stock_total_krw += ev["eval_krw"]
        evaluated_positions.append({
            "ticker": ticker,
            "code": pos.get("code", ticker.replace(".KS", "").replace(".KQ", "")),
            "name": pos.get("name", ticker),
            "market": pos.get("market", "KR" if currency == "KRW" else "US"),
            "currency": currency,
            "shares": ev["shares"],
            "avg_price": ev["avg_price"],
            "current_price": ev["current_price"],
            "eval_krw": ev["eval_krw"],
            "sim_pnl_krw": ev["sim_pnl_krw"],
            "return_pct": ev["return_pct"],
            "entry_date": pos.get("entry_date", ""),
            "weight_pct": 0.0,
        })

    sim_total_krw = round(cash + stock_total_krw)
    for item in evaluated_positions:
        item["weight_pct"] = round(item["eval_krw"] / sim_total_krw * 100.0, 1) if sim_total_krw > 0 else 0.0

    evaluated_positions.sort(key=lambda x: x["eval_krw"], reverse=True)
    sim_pnl_krw = sim_total_krw - round(initial)
    total_return_pct = round(((sim_total_krw / initial) - 1.0) * 100.0, 2)

    return {
        "initial_capital_krw": round(initial),
        "sim_total_krw": sim_total_krw,
        "sim_cash_krw": round(cash),
        "sim_stock_krw": round(stock_total_krw),
        "sim_pnl_krw": sim_pnl_krw,
        "return_pct": total_return_pct,
        "cash_weight_pct": round(cash / sim_total_krw * 100.0, 1) if sim_total_krw > 0 else 100.0,
        "positions": evaluated_positions,
    }
