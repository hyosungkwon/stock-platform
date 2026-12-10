"""Phase 7.1 단위 테스트: 주문 큐 엔진(core/orders.py) 및 validate_orders.py 12케이스."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.orders import apply_manual_orders, load_orders_doc  # noqa: E402
from core.snapshot import SIM_DEFAULTS, _build_sim_history, _update_virtual_sim  # noqa: E402
from scripts.validate_orders import validate_orders_doc  # noqa: E402
from scripts.validate_snapshot import _validate_sim_history  # noqa: E402

GEN_AT = "2026-12-05T12:00:00+09:00"
TS_NOW = "2026-12-05T11:55:00+09:00"


def _mk_order(**kw):
    base = {
        "id": "tg-1764902398123-a4f1",
        "ts": TS_NOW,
        "action": "BUY",
        "code": "005930",
        "name": "삼성전자",
        "qty": 10,
        "price": None,
        "source": "telegram",
        "note": "",
        "processed": False,
    }
    base.update(kw)
    return base


def test_market_buy_fee_and_cash():
    """1) 시장가 10주 · 현재 188,800 → amount 1,888,000, fee 283, cash 정확, MANUAL_BUY."""
    res = apply_manual_orders(
        orders=[_mk_order(qty=10, price=None)],
        processed_ids=set(),
        sim_cash=5_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 188_800},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert len(res["applied"]) == 1
    assert res["applied"][0]["amount_krw"] == 1_888_000
    assert res["applied"][0]["fee_krw"] == 283
    assert res["sim_cash_krw"] == 5_000_000 - 1_888_000 - 283
    assert res["trades"][0]["reason_code"] == "MANUAL_BUY"
    assert res["trades"][0]["order_id"] == "tg-1764902398123-a4f1"
    assert res["orders"][0]["processed"] is True
    assert res["orders"][0]["fill"]["fee_krw"] == 283


def test_buy_merges_position_weighted_avg():
    """2) 보유 10주@180,000 + 10주@190,000 → shares 20, avg 185,000, entry_fee 합산, entry_date 유지."""
    pos0 = {
        "ticker": "005930.KS", "code": "005930", "name": "삼성전자",
        "market": "KR", "currency": "KRW", "shares": 10, "avg_price": 180_000,
        "current_price": 190_000, "peak_price": 182_000, "entry_fee_krw": 270,
        "entry_date": "2026-12-01",
    }
    res = apply_manual_orders(
        orders=[_mk_order(qty=10, price=None)],
        processed_ids=set(),
        sim_cash=5_000_000,
        positions=[pos0],
        trades=[],
        price_map={"005930.KS": 190_000},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert len(res["positions"]) == 1
    p = res["positions"][0]
    assert p["shares"] == 20
    assert p["avg_price"] == 185_000
    assert p["entry_fee_krw"] == 270 + int(1_900_000 * 1.5 / 10000)
    assert p["entry_date"] == "2026-12-01"
    assert p["peak_price"] == 190_000


def test_sell_partial_and_all():
    """3) 20주 중 5주 매도 → 잔여 15주, 세금 20bps·수수료 1.5bps 반영 / qty=0 → 전량·포지션 제거."""
    pos0 = {
        "ticker": "005930.KS", "code": "005930", "name": "삼성전자",
        "market": "KR", "currency": "KRW", "shares": 20, "avg_price": 180_000,
        "current_price": 200_000, "peak_price": 200_000, "entry_fee_krw": 400,
        "entry_date": "2026-12-01",
    }
    # 부분 매도 5주
    r1 = apply_manual_orders(
        orders=[_mk_order(id="tg-sell-part-0001", action="SELL", qty=5, price=None)],
        processed_ids=set(),
        sim_cash=1_000_000,
        positions=[pos0],
        trades=[],
        price_map={"005930.KS": 200_000},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert len(r1["positions"]) == 1
    assert r1["positions"][0]["shares"] == 15
    assert r1["positions"][0]["entry_fee_krw"] == 300
    tr = r1["trades"][0]
    assert tr["reason_code"] == "MANUAL_SELL"
    assert tr["fee_krw"] == 150      # 1,000,000 * 1.5bps
    assert tr["tax_krw"] == 2_000    # 1,000,000 * 20bps
    assert tr["net_pnl_krw"] == 1_000_000 - 900_000 - 100 - 150 - 2_000
    assert tr["hold_days"] == 4

    # 전량 매도 qty=0
    r2 = apply_manual_orders(
        orders=[_mk_order(id="tg-sell-all-00002", action="SELL", qty=0, price=None)],
        processed_ids=set(),
        sim_cash=r1["sim_cash_krw"],
        positions=r1["positions"],
        trades=r1["trades"],
        price_map={"005930.KS": 200_000},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert r2["positions"] == []
    assert r2["applied"][0]["qty"] == 15


def test_insufficient_cash_rejected():
    """4) 현금 100만 · 주문 2,000만 → INSUFFICIENT_CASH, 장부 불변."""
    res = apply_manual_orders(
        orders=[_mk_order(qty=100, price=None)],
        processed_ids=set(),
        sim_cash=1_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 200_000},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert res["sim_cash_krw"] == 1_000_000
    assert res["positions"] == []
    assert res["rejected"][0]["reason_code"] == "INSUFFICIENT_CASH"
    assert res["orders"][0]["processed"] is True


def test_no_position_and_qty_exceeds():
    """5) NO_POSITION / QTY_EXCEEDS_POSITION 거절 검증."""
    r1 = apply_manual_orders(
        orders=[_mk_order(id="tg-nopos-0000001", action="SELL", qty=5)],
        processed_ids=set(),
        sim_cash=1_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 188_800},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert r1["rejected"][0]["reason_code"] == "NO_POSITION"

    pos0 = {
        "ticker": "005930.KS", "code": "005930", "name": "삼성전자",
        "market": "KR", "currency": "KRW", "shares": 20, "avg_price": 180_000,
        "current_price": 188_800, "peak_price": 188_800, "entry_fee_krw": 0,
        "entry_date": "2026-12-04",
    }
    r2 = apply_manual_orders(
        orders=[_mk_order(id="tg-exceed-000001", action="SELL", qty=30)],
        processed_ids=set(),
        sim_cash=1_000_000,
        positions=[pos0],
        trades=[],
        price_map={"005930.KS": 188_800},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert r2["rejected"][0]["reason_code"] == "QTY_EXCEEDS_POSITION"
    assert "20주" in r2["rejected"][0]["message"]


def test_price_out_of_range():
    """6) 현재가 +20% 지정가 → PRICE_OUT_OF_RANGE."""
    res = apply_manual_orders(
        orders=[_mk_order(id="tg-range-0000001", qty=5, price=228_000)],
        processed_ids=set(),
        sim_cash=5_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 190_000},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert res["rejected"][0]["reason_code"] == "PRICE_OUT_OF_RANGE"


def test_limit_waits_then_expires():
    """7) BUY 지정가가 현재가 아래 → 미체결·processed=False 유지, 24시간 뒤 EXPIRED."""
    order = _mk_order(id="tg-limit-wait-01", qty=5, price=180_000, ts="2026-12-05T10:00:00+09:00")
    r_wait = apply_manual_orders(
        orders=[order],
        processed_ids=set(),
        sim_cash=5_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 188_800},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at="2026-12-05T12:00:00+09:00",
    )
    assert r_wait["applied"] == [] and r_wait["rejected"] == []
    assert r_wait["orders"][0]["processed"] is False

    r_exp = apply_manual_orders(
        orders=r_wait["orders"],
        processed_ids=set(),
        sim_cash=5_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 188_800},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at="2026-12-06T11:00:00+09:00",
    )
    assert r_exp["rejected"][0]["reason_code"] == "EXPIRED"
    assert r_exp["orders"][0]["processed"] is True


def test_limit_fills_at_favorable_price():
    """8) BUY 지정가 200,000 · 현재 188,800 → 체결가 188,800 (유리한 가격)."""
    res = apply_manual_orders(
        orders=[_mk_order(id="tg-limit-fav-001", qty=5, price=200_000)],
        processed_ids=set(),
        sim_cash=5_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 188_800},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert len(res["applied"]) == 1
    assert res["applied"][0]["fill_price"] == 188_800
    assert res["positions"][0]["avg_price"] == 188_800


def test_processed_ids_guard_no_double_apply():
    """9) 같은 id를 두 번 넣어도 체결 1회, 두 번째는 processed만 정리."""
    o = _mk_order(id="tg-dup-guard-001", qty=5, price=None)
    r1 = apply_manual_orders(
        orders=[o],
        processed_ids=set(),
        sim_cash=5_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 188_800},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert len(r1["applied"]) == 1
    # 마킹 유실 시뮬레이션: 같은 주문을 processed=False로 다시 넣되 processed_ids에 존재
    r2 = apply_manual_orders(
        orders=[o],
        processed_ids=set(r1["ids_marked"]),
        sim_cash=r1["sim_cash_krw"],
        positions=r1["positions"],
        trades=r1["trades"],
        price_map={"005930.KS": 188_800},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert r2["applied"] == [] and r2["rejected"] == []
    assert r2["sim_cash_krw"] == r1["sim_cash_krw"]
    assert r2["positions"][0]["shares"] == 5
    assert r2["orders"][0]["processed"] is True


def test_us_stock_krw_conversion():
    """10) NVDA 2주@467.65 · usdkrw 1317.08 → amount_krw 반올림 · 미국 tax 0."""
    r_buy = apply_manual_orders(
        orders=[_mk_order(id="web-us-buy-00001", code="NVDA", name="NVIDIA", qty=2, source="web")],
        processed_ids=set(),
        sim_cash=5_000_000,
        positions=[],
        trades=[],
        price_map={"NVDA": 467.65},
        usdkrw=1317.08,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    expected_amt = round(2 * 467.65 * 1317.08)
    assert r_buy["applied"][0]["amount_krw"] == expected_amt
    assert r_buy["positions"][0]["currency"] == "USD"

    r_sell = apply_manual_orders(
        orders=[_mk_order(id="web-us-sell-0001", action="SELL", code="NVDA", name="NVIDIA", qty=0, source="web")],
        processed_ids=set(),
        sim_cash=r_buy["sim_cash_krw"],
        positions=r_buy["positions"],
        trades=r_buy["trades"],
        price_map={"NVDA": 480.00},
        usdkrw=1317.08,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert r_sell["trades"][0]["tax_krw"] == 0
    assert r_sell["positions"] == []


def test_max_orders_trim_keeps_unprocessed():
    """11) 205건 → 200건, 미처리(processed=False) 우선 보존."""
    old_done = [_mk_order(id=f"tg-old-done-{i:04d}", processed=True) for i in range(202)]
    pending = [_mk_order(id=f"tg-pend-000{i:04d}", price=175_000, processed=False) for i in range(3)]
    res = apply_manual_orders(
        orders=old_done + pending,
        processed_ids=set(),
        sim_cash=5_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 188_800},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert len(res["orders"]) == 200
    pend_ids = {o["id"] for o in res["orders"] if o["processed"] is False}
    assert pend_ids == {p["id"] for p in pending}


def test_bad_schema_ignored(tmp_path: Path):
    """12) 최상위가 list/스키마 불일치 → 예외 없이 이전 장부 유지 + 검증기 차단."""
    bad_file = tmp_path / "sim_orders.json"
    bad_file.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    assert load_orders_doc(bad_file) is None

    res = apply_manual_orders(
        orders="not-a-list",
        processed_ids=set(),
        sim_cash=3_000_000,
        positions=[],
        trades=[],
        price_map={},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert res["sim_cash_krw"] == 3_000_000
    assert validate_orders_doc([1, 2, 3]) != []
    assert validate_orders_doc({"schema": 1, "orders": [_mk_order()]}) == []


def test_update_virtual_sim_wiring_order_and_queue_log():
    """배선 순서: 자동 매도 → 수동 주문 → 자동 매수(중복 편입 방지) + queue/orders_log 생성."""
    signals_list = [
        {
            "ticker": "005930.KS", "code": "005930", "name": "삼성전자",
            "market": "KR", "currency": "KRW", "price": 188_800,
            "final_score": 7, "composite": 80.0, "status": "매수 검토", "rsi": 48.0,
        },
        {
            "ticker": "000660.KS", "code": "000660", "name": "SK하이닉스",
            "market": "KR", "currency": "KRW", "price": 1_200_000,
            "final_score": -6, "composite": 20.0, "status": "매도 검토", "rsi": 72.0,
        },
    ]
    prev_sim = {
        "virtual": True,
        "initial_capital_krw": 10_000_000,
        "sim_cash_krw": 5_000_000,
        "positions": [
            {
                "ticker": "000660.KS", "code": "000660", "name": "SK하이닉스",
                "market": "KR", "currency": "KRW", "shares": 2, "avg_price": 1_250_000,
                "current_price": 1_200_000, "peak_price": 1_250_000, "entry_fee_krw": 375,
                "entry_date": "2026-12-01",
            }
        ],
        "trades": [],
        "equity_curve": [],
    }
    orders_doc = {
        "schema": 1,
        "updated_at": TS_NOW,
        "orders": [_mk_order(id="tg-wire-buy-0001", code="005930", qty=5, price=None)],
    }
    orders_out = {}
    sim = _update_virtual_sim(
        signals_list=signals_list,
        prev_sim=prev_sim,
        usdkrw=1400.0,
        generated_at=GEN_AT,
        orders_doc=orders_doc,
        prev_orders_log=None,
        orders_out=orders_out,
    )
    # 000660은 점수 -6으로 자동 매도, 005930은 수동 매수 5주 후 같은 틱 자동 매수 중복 금지
    assert [p["ticker"] for p in sim["positions"]] == ["005930.KS"]
    assert sim["positions"][0]["shares"] == 5
    assert sim["queue"] == {"pending": 0, "filled_today": 1, "rejected_today": 0}
    assert orders_out["changed"] is True
    assert orders_out["orders_doc"]["orders"][0]["processed"] is True
    assert orders_out["orders_log"]["results"][0]["status"] == "FILLED"
    assert "tg-wire-buy-0001" in orders_out["orders_log"]["processed_ids"]


def test_sim_history_pnl_identity_and_validator():
    """sim_history.json 항등식(실현+평가+기타 = 총자산-초기자본), 날짜 중복 제거, 250점 상한 및 검증기 확인."""
    sim_day1 = {
        "initial_capital_krw": 10_000_000,
        "sim_total_krw": 9_999_717,
        "sim_cash_krw": 8_111_717,
        "sim_stock_krw": 1_888_000,
        "return_pct": 0.0,
        "positions": [
            {"ticker": "005930.KS", "currency": "KRW", "shares": 10, "avg_price": 188_800, "eval_krw": 1_888_000, "entry_fee_krw": 283}
        ],
        "stats": {"closed_trades": 0},
        "equity_curve": [{"date": "2026-12-04", "sim_total_krw": 9_999_717, "return_pct": 0.0}],
    }
    h1 = _build_sim_history(sim_day1, prev_history=None, usdkrw=1400.0, generated_at="2026-12-04T15:30:00+09:00")
    pt1 = h1["points"][-1]
    assert pt1["unrealized_pnl_krw"] == -283
    assert pt1["realized_pnl_krw"] == 0
    assert pt1["other_pnl_krw"] == pt1["sim_total_krw"] - 10_000_000 - pt1["realized_pnl_krw"] - pt1["unrealized_pnl_krw"]
    assert (
        pt1["realized_pnl_krw"] + pt1["unrealized_pnl_krw"] + pt1["other_pnl_krw"]
        == pt1["sim_total_krw"] - 10_000_000
    )

    # 2일차 (부분 매도 후 실현/평가 분해)
    sim_day2 = {
        "initial_capital_krw": 10_000_000,
        "sim_total_krw": 10_050_000,
        "sim_cash_krw": 9_050_000,
        "sim_stock_krw": 1_000_000,
        "return_pct": 0.5,
        "positions": [
            {"ticker": "005930.KS", "currency": "KRW", "shares": 5, "avg_price": 188_800, "eval_krw": 1_000_000, "entry_fee_krw": 141}
        ],
        "stats": {"closed_trades": 1},
        "equity_curve": [],
    }
    h2 = _build_sim_history(sim_day2, prev_history=h1, usdkrw=1400.0, generated_at="2026-12-05T15:30:00+09:00")
    assert len(h2["points"]) == 2
    pt2 = h2["points"][-1]
    # 실현손익은 거래 원장(매도 net_pnl 합계) 기준이라, 매수만 있는 이력에서는 0이고
    # 차액은 기타(환율·반올림)로 잡힌다 — 항등식은 세 항의 합으로 유지된다(P0-4).
    assert pt2["realized_pnl_krw"] == 0
    assert (
        pt2["realized_pnl_krw"] + pt2["unrealized_pnl_krw"] + pt2["other_pnl_krw"]
        == pt2["sim_total_krw"] - 10_000_000
    )

    errs: list[str] = []
    _validate_sim_history(h2, errs)
    assert errs == []

    # 중복 날짜 차단
    dup_errs: list[str] = []
    _validate_sim_history({"schema": 1, "points": [pt1, pt1]}, dup_errs)
    assert len(dup_errs) == 1


def test_order_exceeds_max_krw_guard():
    """1회 주문 상한(max_order_krw) 초과 거절 및 0(무제한) 해제 검증."""
    # 기본값 3,000,000원 초과(20주 × 200,000원 = 4,000,000원, 가용현금 8,000,000원) → ORDER_EXCEEDS_MAX
    res = apply_manual_orders(
        orders=[_mk_order(id="web-maxcap-00001", qty=20, price=None, source="web")],
        processed_ids=set(),
        sim_cash=8_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 200_000},
        usdkrw=1400.0,
        cfg=SIM_DEFAULTS,
        generated_at=GEN_AT,
    )
    assert res["sim_cash_krw"] == 8_000_000
    assert res["positions"] == []
    assert res["rejected"][0]["reason_code"] == "ORDER_EXCEEDS_MAX"
    assert res["orders"][0]["processed"] is True

    # max_order_krw=0 (무제한) 설정 시 정상 체결
    cfg_unlimited = {**SIM_DEFAULTS, "max_order_krw": 0}
    res_ok = apply_manual_orders(
        orders=[_mk_order(id="web-maxcap-00002", qty=20, price=None, source="web")],
        processed_ids=set(),
        sim_cash=8_000_000,
        positions=[],
        trades=[],
        price_map={"005930.KS": 200_000},
        usdkrw=1400.0,
        cfg=cfg_unlimited,
        generated_at=GEN_AT,
    )
    assert len(res_ok["applied"]) == 1
    assert res_ok["positions"][0]["shares"] == 20



