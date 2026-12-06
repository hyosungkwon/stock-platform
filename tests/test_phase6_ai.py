"""Phase 6.5 단위 테스트: 종목별 사전 생성 AI 코멘트(stock_ai_briefs.json), 캐시, 폴백, L2 검증."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_stock_ai_briefs import build_stock_ai_briefs, main as briefs_main  # noqa: E402
from scripts.validate_snapshot import FORBIDDEN_L2_KEYS, _validate_stock_ai_briefs, validate_directory  # noqa: E402
from utils import llm  # noqa: E402


def _make_sample_env(tmp_path: Path) -> tuple[Path, Path]:
    wl_path = tmp_path / "watchlist.json"
    wl_doc = {
        "updated_at": "2026-12-04T10:25:00+09:00",
        "watchlist": [
            {"code": "000660", "name": "SK하이닉스", "buy1": 1337000, "buy2": 1305000, "tp_pct": 2.5, "sl_pct": -2, "surgePct": 3, "dropPct": -2.5},
            {"code": "005930", "name": "삼성전자", "buy1": 198000, "buy2": 195000, "tp_pct": 2.5, "sl_pct": -2, "surgePct": 3, "dropPct": -2.5},
            {"code": "035720", "name": "카카오", "buy1": 30400, "buy2": 29800, "tp_pct": 2.5, "sl_pct": -2, "surgePct": 3, "dropPct": -3},
        ],
    }
    wl_path.write_text(json.dumps(wl_doc, ensure_ascii=False), encoding="utf-8")

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    signals_doc = {
        "schema": 1,
        "generated_at": "2026-12-04T15:26:00+09:00",
        "market": {"usdkrw": 1400.0, "KOSPI": {}, "KOSDAQ": {}, "SPY": {}},
        "signals": [
            {
                "ticker": "000660.KS", "code": "000660", "name": "SK하이닉스", "market": "KR", "currency": "KRW",
                "price": 1258000, "status": "관망", "color": "gray", "final_score": 2, "tf_agreement": "혼조",
                "rsi": 59.9, "macd": 100.0, "bb_upper": 1400000, "bb_lower": 1200000,
                "daily": {"snapshot": {}}, "weekly": {"valid": True}, "signals": [],
                "factors": {"trend": {"score": 60.0, "weight": 0.25}},
                "relative_strength": {"rel_20": 5.2, "sector_rel_20": 14.0},
                "risk_reward": {"rr": 1.8}, "flags": [],
            },
            {
                "ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR", "currency": "KRW",
                "price": 201000, "status": "매수 검토", "color": "orange", "final_score": 6, "tf_agreement": "일치",
                "rsi": 44.2, "macd": 50.0, "bb_upper": 215000, "bb_lower": 185000,
                "daily": {"snapshot": {}}, "weekly": {"valid": True}, "signals": [],
                "factors": {"trend": {"score": 60.0, "weight": 0.25}},
                "flags": ["pullback_in_uptrend"],
            },
            {
                "ticker": "035720.KS", "code": "035720", "name": "카카오", "market": "KR", "currency": "KRW",
                "price": 29500, "status": "매도 검토", "color": "blue", "final_score": -6, "tf_agreement": "일치",
                "rsi": 28.5, "macd": -20.0, "bb_upper": 33000, "bb_lower": 29000,
                "daily": {"snapshot": {}}, "weekly": {"valid": True}, "signals": [],
                "factors": {"trend": {"score": 40.0, "weight": 0.25}},
                "flags": ["falling_knife"],
            },
        ],
        "watchlist": wl_doc["watchlist"],
    }
    (data_dir / "signals.json").write_text(json.dumps(signals_doc, ensure_ascii=False), encoding="utf-8")
    (data_dir / "meta.json").write_text(json.dumps({"schema": 1, "generated_at": "2026-12-04T15:26:00+09:00", "counts": {}}), encoding="utf-8")
    (data_dir / "market.json").write_text(json.dumps({
        "schema": 1, "generated_at": "2026-12-04T15:26:00+09:00", "usdkrw": 1400.0,
        "indices": [], "sectors": {"us": [], "kr": []}, "top_candidates": [],
    }), encoding="utf-8")
    (data_dir / "charts.json").write_text(json.dumps({
        "schema": 1, "tickers": {"000660.KS": {"d": ["261204"], "c": [1258000]}},
    }), encoding="utf-8")
    (data_dir / "sim.json").write_text(json.dumps({
        "schema": 1, "virtual": True, "sim_version": 2,
        "initial_capital_krw": 10000000, "sim_total_krw": 10000000,
        "sim_cash_krw": 10000000, "sim_stock_krw": 0, "return_pct": 0.0,
        "positions": [], "trades": [], "equity_curve": [],
        "engine": {"id": "github_actions"}, "strategy": {"buy": [], "sell": [], "fee_policy": {}}, "stats": {},
    }), encoding="utf-8")
    return data_dir, wl_path


def test_fallback_mode_populates_all_watchlist_and_passes_validator(tmp_path: Path, monkeypatch):
    """LLM_PROVIDER=none 폴백 모드에서 watchlist 전체가 채워지고 L2 키 없이 검증기를 통과해야 한다."""
    monkeypatch.setenv("LLM_PROVIDER", "none")
    llm.clear_cache()
    data_dir, wl_path = _make_sample_env(tmp_path)

    doc = build_stock_ai_briefs(data_dir=data_dir, watchlist_path=wl_path, max_calls=20)
    assert doc["schema"] == 1
    assert doc["provider"] == "rule"
    assert set(doc["briefs"].keys()) == {"000660", "005930", "035720"}
    assert doc["briefs"]["000660"]["stance"] == "watch"
    assert doc["briefs"]["005930"]["stance"] == "buy"
    assert doc["briefs"]["035720"]["stance"] == "reduce"
    for item in doc["briefs"].values():
        assert 0 < len(item["summary"]) <= 400
        assert not (set(item.keys()) & FORBIDDEN_L2_KEYS)

    errors = validate_directory(data_dir=data_dir, watchlist_path=wl_path)
    assert errors == []


def test_cache_reuses_briefs_with_zero_second_run_calls(tmp_path: Path, monkeypatch):
    """같은 입력으로 두 번 실행하면 두 번째 실행에서는 llm.generate 호출이 0회여야 한다."""
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    llm.clear_cache()

    assert llm.get_gemini_model() == "gemini-3.6-flash"

    data_dir, wl_path = _make_sample_env(tmp_path)
    calls = {"n": 0}

    def _fake_generate(prompt: str, model: str = "", temperature: float = 0.1) -> str:
        calls["n"] += 1
        return json.dumps({
            "summary": "2차 매수선 부근 조정 구간입니다. 분할 접근 시 거래량 유입 여부를 함께 점검하세요.",
            "stance": "watch",
            "key_points": ["1차선 이탈", "RSI 중립"],
            "risk_note": "추세 이탈 시 관망 전환이 필요합니다.",
        }, ensure_ascii=False)

    monkeypatch.setattr(llm, "generate", _fake_generate)

    first = build_stock_ai_briefs(data_dir=data_dir, watchlist_path=wl_path, max_calls=20)
    assert calls["n"] == 3
    assert first["provider"] == "gemini"
    assert first["model"] == "gemini-3.6-flash"

    second = build_stock_ai_briefs(data_dir=data_dir, watchlist_path=wl_path, max_calls=20)
    assert calls["n"] == 3  # 두 번째 실행은 0회 추가 호출
    assert second["briefs"]["000660"]["summary"] == first["briefs"]["000660"]["summary"]


def test_max_calls_cap_and_validator_rejects_bad_brief(tmp_path: Path, monkeypatch):
    """--max-calls 상한이 지켜지고, 잘못된 stock_ai_briefs.json은 검증기가 차단해야 한다."""
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    llm.clear_cache()

    data_dir, wl_path = _make_sample_env(tmp_path)
    calls = {"n": 0}

    def _fake_generate(prompt: str, model: str = "", temperature: float = 0.1) -> str:
        calls["n"] += 1
        return '{"summary": "테스트 요약입니다.", "stance": "buy", "key_points": ["A"], "risk_note": "주의"}'

    monkeypatch.setattr(llm, "generate", _fake_generate)
    build_stock_ai_briefs(data_dir=data_dir, watchlist_path=wl_path, max_calls=1)
    assert calls["n"] == 1

    # Always exit 0 even with missing dir
    assert briefs_main(["--dir", str(tmp_path / "nonexistent"), "--max-calls", "0"]) == 0

    # Validator catches bad stance & oversized summary
    errs: list[str] = []
    _validate_stock_ai_briefs({
        "schema": 1,
        "briefs": {
            "000660": {"code": "000660", "name": "SK하이닉스", "summary": "x" * 405, "stance": "strong_buy"}
        },
    }, errs)
    assert len(errs) == 2
