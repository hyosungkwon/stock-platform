"""tests/test_phase16_risk.py — Phase 16-A 포트폴리오 리스크·리밸런싱 대시보드 검증."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from core.risk import build_risk_report
from scripts.validate_snapshot import _validate_risk

ROOT = Path(__file__).resolve().parent.parent


def _base_signals(sector_map: dict[str, str]) -> dict:
    return {
        "schema": 1,
        "generated_at": "2026-12-10T07:40:00+09:00",
        "market": {"usdkrw": 1400.0},
        "signals": [
            {"ticker": tk, "code": tk.split(".")[0], "name": tk, "sector": sec, "price": 10000}
            for tk, sec in sector_map.items()
        ],
    }


def test_currency_conversion_krw_usd_and_cash():
    """통화 환산: KRW 1,000,000 + USD 1,000(usdkrw=1,400) + 현금 → by_currency KRW 78.4 / USD 21.6 검산."""
    # USD 1,000 * 1,400 = 1,400,000원 (21.6%), KRW 주식 1,000,000 + 현금 4,081,481 = 5,081,481원 (78.4%)
    sim_doc = {
        "generated_at": "2026-12-10T07:40:00+09:00",
        "sim_cash_krw": 4_081_481,
        "sim_total_krw": 6_481_481,
        "positions": [
            {
                "ticker": "005930.KS",
                "name": "삼성전자",
                "market": "KR",
                "currency": "KRW",
                "shares": 10,
                "current_price": 100_000,
                "eval_krw": 1_000_000,
            },
            {
                "ticker": "AAPL",
                "name": "Apple",
                "market": "US",
                "currency": "USD",
                "shares": 10,
                "current_price": 100.0,
            },
        ],
    }
    signals_doc = _base_signals({"005930.KS": "반도체", "AAPL": "빅테크"})
    report = build_risk_report(sim_doc, signals_doc, usdkrw=1400.0, now="2026-12-10T07:40:00+09:00")

    assert report["totals"]["usdkrw"] == 1400.0
    assert report["exposure"]["by_currency"]["KRW"] == pytest.approx(78.4, abs=0.1)
    assert report["exposure"]["by_currency"]["USD"] == pytest.approx(21.6, abs=0.1)
    assert sum(report["exposure"]["by_currency"].values()) == pytest.approx(100.0, abs=0.1)

    errs: list[str] = []
    _validate_risk(report, errs)
    assert errs == []


def test_hhi_sector_two_equal_and_single():
    """hhi_sector: 2종 50/50 → 0.5 · 단일 100% → 1.0."""
    # Case 1: 2종 50/50
    sim_two = {
        "sim_cash_krw": 2_000_000,
        "sim_total_krw": 10_000_000,
        "positions": [
            {"ticker": "A.KS", "name": "A", "market": "KR", "currency": "KRW", "eval_krw": 4_000_000, "shares": 40, "current_price": 100_000},
            {"ticker": "B.KS", "name": "B", "market": "KR", "currency": "KRW", "eval_krw": 4_000_000, "shares": 40, "current_price": 100_000},
        ],
    }
    sig_two = _base_signals({"A.KS": "반도체", "B.KS": "건설"})
    rep_two = build_risk_report(sim_two, sig_two)
    assert rep_two["exposure"]["hhi_sector"] == pytest.approx(0.5, abs=1e-4)

    # Case 2: 단일 100%
    sim_one = {
        "sim_cash_krw": 1_000_000,
        "sim_total_krw": 10_000_000,
        "positions": [
            {"ticker": "A.KS", "name": "A", "market": "KR", "currency": "KRW", "eval_krw": 9_000_000, "shares": 90, "current_price": 100_000},
        ],
    }
    rep_one = build_risk_report(sim_one, sig_two)
    assert rep_one["exposure"]["hhi_sector"] == pytest.approx(1.0, abs=1e-4)
    assert rep_one["exposure"]["sector_top"] == "반도체"


def test_single_warning_and_max_5_cap():
    """단일 30% → SINGLE 경고 1건 · 다중 위반 시 경고 5건 상한 및 warn→info 정렬."""
    # 단일 30% (1종 30%, 나머지 분산, 통화 분산으로 CURRENCY 회피)
    sim_single = {
        "usdkrw": 1400.0,
        "sim_cash_krw": 1_500_000,
        "sim_total_krw": 10_000_000,
        "positions": [
            {"ticker": "A.KS", "name": "알파", "market": "KR", "currency": "KRW", "eval_krw": 3_000_000, "shares": 30, "current_price": 100_000},
            {"ticker": "B", "name": "Beta", "market": "US", "currency": "USD", "eval_krw": 2_000_000, "shares": 10, "current_price": 142.86},
            {"ticker": "C", "name": "Gamma", "market": "US", "currency": "USD", "eval_krw": 2_000_000, "shares": 10, "current_price": 142.86},
            {"ticker": "D.KS", "name": "델타", "market": "KR", "currency": "KRW", "eval_krw": 1_500_000, "shares": 15, "current_price": 100_000},
        ],
    }
    sig_single = _base_signals({"A.KS": "반도체", "B": "빅테크", "C": "바이오", "D.KS": "건설"})
    rep = build_risk_report(sim_single, sig_single)
    single_warns = [w for w in rep["warnings"] if w["code"] == "SINGLE"]
    assert len(single_warns) == 1
    assert single_warns[0]["level"] == "warn"
    assert "알파" in single_warns[0]["text"]

    # 6건 이상 위반 유발 (SINGLE 4건 + SECTOR 1건 + CURRENCY 1건 + CASH_LOW 1건 = 7건 → 5건 상한)
    sim_many = {
        "sim_cash_krw": 100_000,  # 1% → CASH_LOW
        "sim_total_krw": 10_000_000,
        "positions": [
            {"ticker": f"K{i}.KS", "name": f"종목{i}", "market": "KR", "currency": "KRW", "eval_krw": 2_475_000, "shares": 10, "current_price": 247_500}
            for i in range(4)
        ],
    }
    sig_many = _base_signals({f"K{i}.KS": "반도체" for i in range(4)})
    rep_many = build_risk_report(sim_many, sig_many, max_single_pct=20.0)
    assert len(rep_many["warnings"]) == 5
    # warn이 info보다 앞에 와야 함 (5건 모두 warn으로 채워짐)
    assert all(w["level"] == "warn" for w in rep_many["warnings"])


def test_series_none_returns_null_vol_and_empty_corr():
    """series=None → volatility.portfolio_annual_pct is None · correlations == [] (추정 금지)."""
    sim_doc = {
        "sim_cash_krw": 2_000_000,
        "sim_total_krw": 10_000_000,
        "positions": [
            {"ticker": "A.KS", "name": "종목A", "market": "KR", "currency": "KRW", "eval_krw": 4_000_000, "shares": 40, "current_price": 100_000},
            {"ticker": "B.KS", "name": "종목B", "market": "KR", "currency": "KRW", "eval_krw": 4_000_000, "shares": 40, "current_price": 100_000},
        ],
    }
    sig_doc = _base_signals({"A.KS": "반도체", "B.KS": "반도체"})
    rep = build_risk_report(sim_doc, sig_doc, series=None)

    assert rep["volatility"]["portfolio_annual_pct"] is None
    assert rep["volatility"]["positions"]["A.KS"] is None
    assert rep["volatility"]["positions"]["B.KS"] is None
    assert rep["correlations"] == []
    assert "—" in rep["summary_lines"][1]

    # 반대로 40거래일 동일 패턴 시계열을 주면 변동성 > 0 · 상관 ~1.0 산출
    base_series = [100.0 * (1.0 + 0.01 * math.sin(i * 0.7) + 0.002 * i) for i in range(45)]
    rep_with_series = build_risk_report(
        sim_doc,
        sig_doc,
        series={"A.KS": base_series, "B.KS": [x * 2.0 for x in base_series]},
    )
    assert rep_with_series["volatility"]["portfolio_annual_pct"] is not None
    assert rep_with_series["volatility"]["portfolio_annual_pct"] > 0
    assert len(rep_with_series["correlations"]) == 1
    assert rep_with_series["correlations"][0]["rho"] >= 0.99


def test_missing_stop_price_gives_unknown_verdict():
    """stop_price 없음 → risk_budget.positions[*].verdict == 'unknown', 있으면 room/over 판정."""
    sim_doc = {
        "sim_cash_krw": 2_000_000,
        "sim_total_krw": 10_000_000,
        "positions": [
            {"ticker": "A.KS", "name": "손절없음", "market": "KR", "currency": "KRW", "eval_krw": 4_000_000, "shares": 40, "current_price": 100_000},
            {"ticker": "B.KS", "name": "손절있음", "market": "KR", "currency": "KRW", "eval_krw": 4_000_000, "shares": 40, "current_price": 100_000},
        ],
    }
    sig_doc = _base_signals({"A.KS": "반도체", "B.KS": "건설"})
    # details 없음 → 전부 unknown
    rep_none = build_risk_report(sim_doc, sig_doc, details=None)
    assert all(p["verdict"] == "unknown" for p in rep_none["risk_budget"]["positions"])
    assert all(p["stop_price"] is None and p["allowed_shares"] is None for p in rep_none["risk_budget"]["positions"])

    # B.KS만 entry_plan.stop=90,000 제공 → 1주당 리스크 10,000원, 예산 200,000원 → allowed=20 < shares=40 → over
    details = {"B.KS": {"entry_plan": {"stop": 90_000}}}
    rep_part = build_risk_report(sim_doc, sig_doc, details=details, risk_budget_pct=2.0)
    by_tk = {p["ticker"]: p for p in rep_part["risk_budget"]["positions"]}
    assert by_tk["A.KS"]["verdict"] == "unknown"
    assert by_tk["B.KS"]["stop_price"] == 90_000
    assert by_tk["B.KS"]["stop_distance_pct"] == 10.0
    assert by_tk["B.KS"]["allowed_shares"] == 20
    assert by_tk["B.KS"]["diff_shares"] == -20
    assert by_tk["B.KS"]["verdict"] == "over"


def test_rebalance_max_3_and_delta_signs():
    """rebalance 3건 상한 + delta_krw 부호(축소 음수 / 확대 양수) + CASH 줄 지원."""
    # 목표: 현금 20% + 4종 각 20%
    sim_doc = {
        "sim_cash_krw": 500_000,  # 5% → 목표 20% (확대 +1,500,000)
        "sim_total_krw": 10_000_000,
        "positions": [
            {"ticker": "A.KS", "name": "과대A", "market": "KR", "currency": "KRW", "eval_krw": 4_500_000, "shares": 45, "current_price": 100_000},  # 45% → -2,500,000
            {"ticker": "B.KS", "name": "과대B", "market": "KR", "currency": "KRW", "eval_krw": 3_500_000, "shares": 35, "current_price": 100_000},  # 35% → -1,500,000
            {"ticker": "C.KS", "name": "과소C", "market": "KR", "currency": "KRW", "eval_krw": 1_000_000, "shares": 10, "current_price": 100_000},  # 10% → +1,000,000
            {"ticker": "D.KS", "name": "과소D", "market": "KR", "currency": "KRW", "eval_krw": 500_000, "shares": 5, "current_price": 100_000},      # 5%  → +1,500,000
        ],
    }
    sig_doc = _base_signals({"A.KS": "반도체", "B.KS": "건설", "C.KS": "바이오", "D.KS": "금융"})
    rep = build_risk_report(sim_doc, sig_doc, target_cash_pct=20.0)
    rebs = rep["rebalance"]

    assert len(rebs) == 3
    for item in rebs:
        if item["action"] == "축소":
            assert item["delta_krw"] < 0
        else:
            assert item["action"] == "확대"
            assert item["delta_krw"] > 0
    # 가장 큰 괴리인 과대A(-250만)가 첫 번째
    assert rebs[0]["ticker"] == "A.KS"
    assert rebs[0]["action"] == "축소"
    assert rebs[0]["delta_krw"] == -2_500_000
    # CASH 확대 제안이 포함됨
    assert any(r["ticker"] == "CASH" and r["action"] == "확대" and r["delta_krw"] > 0 for r in rebs)


def test_validator_pass_and_existing_snapshot_keys_unchanged():
    """실제 docs/data 스냅샷으로 _validate_risk PASS 및 기존 sim/signals/signal_performance 키 불변 확인."""
    sim_path = ROOT / "docs" / "data" / "sim.json"
    sig_path = ROOT / "docs" / "data" / "signals.json"
    perf_path = ROOT / "docs" / "data" / "signal_performance.json"

    sim_doc = json.loads(sim_path.read_text(encoding="utf-8"))
    sig_doc = json.loads(sig_path.read_text(encoding="utf-8"))
    perf_doc = json.loads(perf_path.read_text(encoding="utf-8"))

    sim_keys_before = set(sim_doc.keys())
    sig_keys_before = set(sig_doc.keys())
    perf_keys_before = set(perf_doc.keys())

    # detail/charts 로컬 캐시에서 읽기
    details = {}
    series = {}
    for pos in sim_doc.get("positions", []):
        tk = pos["ticker"]
        cd = pos.get("code") or tk.split(".")[0]
        dp = ROOT / "docs" / "data" / "detail" / f"{cd}.json"
        if dp.exists():
            details[tk] = json.loads(dp.read_text(encoding="utf-8"))
        cp = ROOT / "docs" / "data" / "charts" / f"{cd}.json"
        if cp.exists():
            ch = json.loads(cp.read_text(encoding="utf-8"))
            if isinstance(ch.get("c"), list):
                series[tk] = ch["c"][-60:]

    report = build_risk_report(sim_doc, sig_doc, details=details, series=series or None)

    errs: list[str] = []
    _validate_risk(report, errs)
    assert errs == []
    assert len(report["summary_lines"]) == 3
    assert len(json.dumps(report, ensure_ascii=False).encode("utf-8")) < 40 * 1024

    # 기존 스냅샷 문서 키 diff 0 (읽기 전용 불변)
    assert set(sim_doc.keys()) == sim_keys_before
    assert set(sig_doc.keys()) == sig_keys_before
    assert set(perf_doc.keys()) == perf_keys_before

    # 검증기 음수 케이스: 합계 오류·warnings 6건·rebalance 4건·summary_lines 2줄 차단
    bad = {
        **report,
        "totals": {**report["totals"], "cash_pct": 80.0, "stock_pct": 80.0},
        "warnings": [{"code": "SINGLE", "level": "warn", "text": "x"}] * 6,
        "rebalance": [{"ticker": "A", "action": "축소", "current_pct": 10, "target_pct": 5, "delta_krw": -1}] * 4,
        "summary_lines": ["one", "two"],
    }
    bad_errs: list[str] = []
    _validate_risk(bad, bad_errs)
    assert len(bad_errs) >= 4
