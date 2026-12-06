"""Phase 1 단위 테스트: Streamlit 비의존성, 스냅샷 정규화, L2 누출 검증기."""

from __future__ import annotations

import ast
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.snapshot import enrich_watchlist, load_watchlist, sanitize_json  # noqa: E402
from core.valuation import evaluate_virtual_portfolio  # noqa: E402
from scripts.validate_snapshot import validate_directory  # noqa: E402


def test_no_streamlit_imports_in_core_and_scripts():
    """core/ 와 scripts/ 어디에도 streamlit import가 없어야 합니다."""
    for folder in ("core", "scripts"):
        for py_file in (ROOT / folder).glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert not alias.name.startswith("streamlit"), f"{py_file} imports streamlit"
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    assert not mod.startswith("streamlit"), f"{py_file} imports from streamlit"


def test_core_imports_without_streamlit_installed():
    """streamlit이 sys.modules에서 차단된 환경에서도 core와 build_snapshot이 정상 import."""
    code = (
        "import sys; sys.modules['streamlit'] = None; "
        "import core.market, core.valuation, core.snapshot, scripts.build_snapshot, scripts.validate_snapshot; "
        "print('OK')"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"stderr: {res.stderr}"
    assert "OK" in res.stdout


def test_sanitize_json_replaces_nan_inf_and_numpy_types():
    raw = {
        "a": np.int64(42),
        "b": np.float64(3.14),
        "c": float("nan"),
        "d": float("inf"),
        "e": np.bool_(True),
        "nested": [float("-inf"), np.float32(1.5)],
    }
    cleaned = sanitize_json(raw)
    assert cleaned["a"] == 42 and type(cleaned["a"]) is int
    assert math.isclose(cleaned["b"], 3.14)
    assert cleaned["c"] is None
    assert cleaned["d"] is None
    assert cleaned["e"] is True
    assert cleaned["nested"][0] is None
    # 엄격 JSON 직렬화 통과
    json.dumps(cleaned, allow_nan=False)


def test_evaluate_virtual_portfolio_currency_conversion():
    positions = [
        {"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "currency": "KRW", "shares": 10, "avg_price": 100000},
        {"ticker": "NVDA", "code": "NVDA", "name": "NVIDIA", "currency": "USD", "shares": 10, "avg_price": 100.0},
    ]
    prices = {"005930.KS": 110000, "NVDA": 120.0}
    res = evaluate_virtual_portfolio(
        positions=positions,
        sim_cash_krw=5_000_000,
        initial_capital_krw=10_000_000,
        price_map=prices,
        usdkrw=1400.0,
    )
    # KR: 1,100,000 + US: 10*120*1400 = 1,680,000 => stock = 2,780,000; total = 7,780,000
    assert res["sim_stock_krw"] == 2_780_000
    assert res["sim_total_krw"] == 7_780_000
    assert len(res["positions"]) == 2


def _write_valid_fixture(tmp_path: Path) -> None:
    (tmp_path / "meta.json").write_text(json.dumps({
        "schema": 1,
        "generated_at": "2026-12-04T15:45:00+09:00",
        "counts": {"signals": 2, "watchlist": 2},
    }), encoding="utf-8")
    (tmp_path / "market.json").write_text(json.dumps({
        "schema": 1,
        "generated_at": "2026-12-04T15:45:00+09:00",
        "usdkrw": 1380.5,
        "indices": [{"key": "KOSPI", "price": 2500.0}],
        "sectors": {"us": [], "kr": []},
        "top_candidates": [],
    }), encoding="utf-8")
    (tmp_path / "signals.json").write_text(json.dumps({
        "schema": 1,
        "generated_at": "2026-12-04T15:45:00+09:00",
        "market": {"usdkrw": 1380.5, "KOSPI": {}, "KOSDAQ": {}, "SPY": {}},
        "signals": [
            {
                "ticker": "267260.KS", "code": "267260", "name": "HD현대일렉트릭",
                "market": "KR", "currency": "KRW", "price": 490000,
                "status": "관망 (중립)", "color": "gray", "final_score": 1,
                "tf_agreement": "중립", "rsi": 50.0, "macd": 0.0,
                "bb_upper": 510000, "bb_lower": 470000,
                "factors": {"trend": {"score": 50.0, "weight": 0.25}},
                "risk_reward": {"rr": 1.8},
                "flags": [],
                "daily": {"score": 1, "valid": True, "snapshot": {"rsi": 50.0}},
                "weekly": {"valid": True, "score": 0},
                "signals": ["[시장] 중립"],
            },
            {
                "ticker": "005930.KS", "code": "005930", "name": "삼성전자",
                "market": "KR", "currency": "KRW", "price": 198000,
                "status": "관망 (중립)", "color": "gray", "final_score": 2,
                "tf_agreement": "중립", "rsi": 48.0, "macd": 0.0,
                "bb_upper": 205000, "bb_lower": 189000,
                "factors": {"trend": {"score": 50.0, "weight": 0.25}},
                "risk_reward": {"rr": 1.8},
                "flags": [],
                "daily": {"score": 2, "valid": True, "snapshot": {"rsi": 48.0}},
                "weekly": {"valid": True, "score": 0},
                "signals": ["[시장] 중립"],
            },
        ],
        "watchlist": [
            {"code": "267260", "name": "HD현대일렉트릭"},
            {"code": "005930", "name": "삼성전자"},
        ],
    }), encoding="utf-8")
    # 검증기 교차검증(watchlist.json ↔ signals[])은 픽스처 자체의 감시 종목으로 확인합니다.
    # (실제 watchlist.json은 계속 늘어나므로 테스트가 그 크기에 묶이지 않게 합니다.)
    (tmp_path / "watchlist.json").write_text(json.dumps({
        "updated_at": "2026-12-04T15:45:00+09:00",
        "watchlist": [
            {"code": "267260", "name": "HD현대일렉트릭"},
            {"code": "005930", "name": "삼성전자"},
        ],
    }), encoding="utf-8")
    (tmp_path / "charts.json").write_text(json.dumps({
        "schema": 1,
        "generated_at": "2026-12-04T15:45:00+09:00",
        "tickers": {"005930.KS": {"d": ["261203", "261204"], "c": [197000, 198000]}},
    }), encoding="utf-8")
    (tmp_path / "sim.json").write_text(json.dumps({
        "schema": 1,
        "generated_at": "2026-12-04T15:45:00+09:00",
        "virtual": True,
        "initial_capital_krw": 10000000,
        "sim_total_krw": 10000000,
        "sim_cash_krw": 10000000,
        "sim_stock_krw": 0,
        "return_pct": 0.0,
        "positions": [],
        "trades": [],
        "equity_curve": [],
    }), encoding="utf-8")


def test_validator_passes_valid_snapshot(tmp_path: Path):
    _write_valid_fixture(tmp_path)
    errors = validate_directory(tmp_path, watchlist_path=tmp_path / "watchlist.json")
    assert errors == []


def test_validator_blocks_l2_forbidden_keys(tmp_path: Path):
    _write_valid_fixture(tmp_path)
    # L2 금지 키 주입 (value_krw, quantity, cost_krw)
    sim = json.loads((tmp_path / "sim.json").read_text(encoding="utf-8"))
    sim["positions"] = [{"ticker": "005930.KS", "quantity": 10, "value_krw": 1980000, "cost_krw": 1900000}]
    (tmp_path / "sim.json").write_text(json.dumps(sim), encoding="utf-8")

    errors = validate_directory(tmp_path, watchlist_path=tmp_path / "watchlist.json")
    assert any("value_krw" in e for e in errors)
    assert any("quantity" in e for e in errors)
    assert any("cost_krw" in e for e in errors)


def test_validator_blocks_git_sha_in_meta(tmp_path: Path):
    _write_valid_fixture(tmp_path)
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    meta["git_sha"] = "abc1234"
    (tmp_path / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    errors = validate_directory(tmp_path, watchlist_path=tmp_path / "watchlist.json")
    assert any("git_sha" in e for e in errors)


def test_watchlist_load_is_read_only():
    wl_path = ROOT / "watchlist.json"
    before = wl_path.read_text(encoding="utf-8")
    doc = load_watchlist(wl_path)
    after = wl_path.read_text(encoding="utf-8")
    assert before == after
    assert len(doc["watchlist"]) >= 2


def test_watchlist_schema_backward_compatible_and_new_fields_pass_through(tmp_path: Path):
    """작업 2: 기존 스키마는 그대로 동작하고, holding/tpPrice/slPrice는 signals.json까지 통과한다."""
    legacy = {
        "updated_at": "2026-12-04T01:05:00+09:00",
        "watchlist": [
            {"code": "267260", "name": "HD현대일렉트릭", "buy1": 493000, "buy2": 481000,
             "tp_pct": 2.5, "sl_pct": -2.0, "surgePct": 3.0, "dropPct": -2.5},
        ],
    }
    wl_path = tmp_path / "watchlist.json"
    wl_path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    doc = load_watchlist(wl_path)
    item = doc["watchlist"][0]
    assert item["buy1"] == 493000 and item["tp_pct"] == 2.5
    assert "holding" not in item

    new_schema = {
        "updated_at": "2026-12-04T01:05:00+09:00",
        "watchlist": [
            {"code": "005930", "name": "삼성전자", "buy1": 198000, "buy2": 195000,
             "tp_pct": 2.5, "sl_pct": -2.0, "surgePct": 3.0, "dropPct": -2.5,
             "holding": True, "tpPrice": 203000, "slPrice": 192000},
        ],
    }
    wl_path.write_text(json.dumps(new_schema, ensure_ascii=False), encoding="utf-8")
    loaded = load_watchlist(wl_path)["watchlist"]
    assert loaded[0]["holding"] is True

    enriched = enrich_watchlist(
        loaded,
        {"005930": {"ticker": "005930.KS", "price": 198000, "price_pct_1d": 0.5, "status": "관망",
                     "color": "gray", "final_score": 2, "rsi": 48.0, "bb_lower": 189000,
                     "bb_upper": 205000, "daily": {"snapshot": {"breakout_52w": False}}}},
    )
    assert enriched[0]["holding"] is True
    assert enriched[0]["tpPrice"] == 203000 and enriched[0]["slPrice"] == 192000
    assert enriched[0]["buy1"] == 198000 and enriched[0]["surgePct"] == 3.0
    assert enriched[0]["price"] == 198000  # 신호 요약도 덧붙음


def test_validator_rejects_l2_keys_in_watchlist(tmp_path: Path):
    """watchlist에 수량·평단·계좌가 들어오면 검증기가 차단해야 합니다(공개 저장소)."""
    _write_valid_fixture(tmp_path)
    signals = json.loads((tmp_path / "signals.json").read_text(encoding="utf-8"))
    signals["watchlist"][0]["avg_price"] = 190000
    signals["watchlist"][1]["account"] = "123-456-789"
    (tmp_path / "signals.json").write_text(json.dumps(signals, ensure_ascii=False), encoding="utf-8")

    errors = validate_directory(tmp_path, watchlist_path=tmp_path / "watchlist.json")
    assert any("avg_price" in e for e in errors)
    assert any("'account'" in e for e in errors)


def test_validator_rejects_bad_watchlist_field_types(tmp_path: Path):
    _write_valid_fixture(tmp_path)
    signals = json.loads((tmp_path / "signals.json").read_text(encoding="utf-8"))
    signals["watchlist"][0]["holding"] = "yes"
    signals["watchlist"][1]["tpPrice"] = "203000"
    (tmp_path / "signals.json").write_text(json.dumps(signals, ensure_ascii=False), encoding="utf-8")

    errors = validate_directory(tmp_path, watchlist_path=tmp_path / "watchlist.json")
    assert any("holding" in e for e in errors)
    assert any("tpPrice" in e for e in errors)


def test_analyze_index_drops_trailing_nan():
    """yfinance 최신 행에 Close=NaN이 섞여도 주간 수익률이 -100%로 왜곡되지 않아야 합니다."""
    import pandas as pd
    from utils.indicators import _analyze_index

    s = pd.Series([100.0 + i * 0.5 for i in range(80)] + [float("nan")])
    res = _analyze_index(s, "KOSPI")
    assert "-100.0%" not in res["description"]
    assert res["trend"] != "unknown"

