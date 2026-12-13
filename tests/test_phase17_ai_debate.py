"""
tests/test_phase17_ai_debate.py — Phase 17-B 핵심 종목 3관점 AI 토론 단위·검증기 테스트.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from scripts import build_ai_debate as debate_mod
from scripts.validate_snapshot import _validate_ai_debate, validate_directory


def _seed_data_dir(tmp_path: Path, *, with_holdings: bool = True, same_a_and_c: bool = False) -> tuple[Path, Path]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    signals = [
        {"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "currency": "KRW", "price": 75000, "final_score": 8, "composite": 82.0, "rsi": 58.0, "flags": [], "factors": {"trend": {"score": 85}, "momentum": {"score": 80}, "risk": {"score": 45}}},
        {"ticker": "000660.KS", "code": "000660", "name": "SK하이닉스", "currency": "KRW", "price": 210000, "final_score": -6, "composite": 28.0, "rsi": 29.0, "flags": ["falling_knife"], "factors": {"trend": {"score": 20}, "momentum": {"score": 30}, "risk": {"score": 70}}},
        {"ticker": "035420.KS", "code": "035420", "name": "NAVER", "currency": "KRW", "price": 195000, "final_score": 2, "composite": 55.0, "rsi": 50.0, "flags": [], "factors": {"trend": {"score": 60}, "risk": {"score": 50}}},
        {"ticker": "NVDA", "code": "NVDA", "name": "엔비디아", "currency": "USD", "price": 135.5, "final_score": 6, "composite": 78.0, "rsi": 62.0, "flags": [], "factors": {"trend": {"score": 82}, "momentum": {"score": 77}, "risk": {"score": 40}}},
    ]
    watchlist = [
        {"code": "005930", "name": "삼성전자", "ticker": "005930.KS"},
        {"code": "000660", "name": "SK하이닉스", "ticker": "000660.KS"},
        {"code": "035420", "name": "NAVER", "ticker": "035420.KS"},
        {"code": "NVDA", "name": "엔비디아", "ticker": "NVDA"},
    ]
    positions = []
    if with_holdings:
        if same_a_and_c:
            positions = [{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "weight_pct": 35.0, "current_price": 75000}]
        else:
            positions = [{"ticker": "035420.KS", "code": "035420", "name": "NAVER", "weight_pct": 32.0, "current_price": 195000}]

    (data_dir / "signals.json").write_text(json.dumps({"schema": 1, "signals": signals, "watchlist": watchlist}, ensure_ascii=False), encoding="utf-8")
    (data_dir / "sim.json").write_text(json.dumps({"schema": 1, "positions": positions}, ensure_ascii=False), encoding="utf-8")
    (data_dir / "meta.json").write_text(json.dumps({"schema": 1, "generated_at": "2026-12-11T20:20:00+09:00", "counts": {}, "files": ["meta.json", "signals.json", "sim.json"]}, ensure_ascii=False), encoding="utf-8")

    wl_path = tmp_path / "watchlist.json"
    wl_path.write_text(json.dumps({"watchlist": watchlist}, ensure_ascii=False), encoding="utf-8")
    return data_dir, wl_path


def test_1_selection_distinct_abc():
    signals = [
        {"ticker": "A.KS", "code": "A", "name": "종목A", "price": 10000, "final_score": 7, "composite": 80},
        {"ticker": "B.KS", "code": "B", "name": "종목B", "price": 20000, "final_score": -7, "composite": 20},
        {"ticker": "C.KS", "code": "C", "name": "종목C", "price": 30000, "final_score": 1, "composite": 50},
        {"ticker": "D.KS", "code": "D", "name": "종목D", "price": 40000, "final_score": 4, "composite": 65},
    ]
    wl = [{"code": x["code"], "ticker": x["ticker"], "name": x["name"]} for x in signals]
    pos = [{"ticker": "C.KS", "code": "C", "name": "종목C", "weight_pct": 25.0}]
    selected, total = debate_mod.select_debate_candidates(wl, pos, signals)
    assert total == 4
    assert len(selected) == 3
    assert [s["ticker"] for s in selected] == ["A.KS", "B.KS", "C.KS"]
    assert [s["selected_reason"] for s in selected] == ["매수 우위 대표", "약세 대표", "보유 비중 최대"]


def test_2_selection_dedup_a_and_c_same():
    signals = [
        {"ticker": "A.KS", "code": "A", "name": "종목A", "price": 10000, "final_score": 8, "composite": 85},
        {"ticker": "B.KS", "code": "B", "name": "종목B", "price": 20000, "final_score": -6, "composite": 25},
        {"ticker": "D.KS", "code": "D", "name": "종목D", "price": 40000, "final_score": 5, "composite": 72},
        {"ticker": "E.KS", "code": "E", "name": "종목E", "price": 50000, "final_score": 1, "composite": 50},
    ]
    wl = [{"code": x["code"], "ticker": x["ticker"], "name": x["name"]} for x in signals]
    pos = [{"ticker": "A.KS", "code": "A", "name": "종목A", "weight_pct": 40.0}]
    selected, _ = debate_mod.select_debate_candidates(wl, pos, signals)
    assert len(selected) == 3
    assert [s["ticker"] for s in selected] == ["A.KS", "B.KS", "D.KS"]
    assert selected[2]["selected_reason"] == "차순위 신호"


def test_3_selection_no_holdings():
    signals = [
        {"ticker": "A.KS", "code": "A", "name": "종목A", "price": 10000, "final_score": 8, "composite": 85},
        {"ticker": "B.KS", "code": "B", "name": "종목B", "price": 20000, "final_score": -6, "composite": 25},
        {"ticker": "D.KS", "code": "D", "name": "종목D", "price": 40000, "final_score": -5, "composite": 30},
        {"ticker": "E.KS", "code": "E", "name": "종목E", "price": 50000, "final_score": 2, "composite": 55},
    ]
    wl = [{"code": x["code"], "ticker": x["ticker"], "name": x["name"]} for x in signals]
    selected, _ = debate_mod.select_debate_candidates(wl, [], signals)
    assert len(selected) == 3
    assert [s["ticker"] for s in selected] == ["A.KS", "B.KS", "D.KS"]
    assert selected[2]["selected_reason"] == "차순위 신호"


def test_4_llm_unavailable_rule_fallback_and_exit_0(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir, wl_path = _seed_data_dir(tmp_path)
    monkeypatch.setattr(debate_mod.llm, "available", lambda: False)
    rc = debate_mod.main(["--dir", str(data_dir), "--watchlist", str(wl_path), "--max-calls", "3"])
    assert rc == 0

    doc = json.loads((data_dir / "ai_debate.json").read_text(encoding="utf-8"))
    assert doc["provider"] == "rule"
    assert doc["calls_used"] == 0
    assert len(doc["items"]) == 3
    for it in doc["items"]:
        assert it["source"] == "rule"
        assert it["bull"].strip() and it["bear"].strip() and it["risk"].strip()
        assert 0.0 <= it["blind_score"] <= 10.0
    # stance 규칙 일치 확인
    by_tk = {it["ticker"]: it for it in doc["items"]}
    assert by_tk["005930.KS"]["stance"] == "buy"
    assert by_tk["000660.KS"]["stance"] == "reduce"
    assert by_tk["035420.KS"]["stance"] == "watch"


def test_5_broken_json_falls_back_to_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir, wl_path = _seed_data_dir(tmp_path)
    monkeypatch.setattr(debate_mod.llm, "available", lambda: True)
    monkeypatch.setattr(debate_mod.llm, "generate", lambda *a, **kw: "{not valid json!!!")
    doc = debate_mod.build_ai_debate(data_dir, watchlist_path=wl_path, max_calls=3)
    assert len(doc["items"]) == 3
    assert all(it["source"] == "rule" for it in doc["items"])
    assert all(it["bull"].strip() and it["bear"].strip() and it["risk"].strip() for it in doc["items"])


def test_6_cache_reuses_same_day_zero_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir, wl_path = _seed_data_dir(tmp_path)
    calls = {"n": 0}

    def fake_gen(*args, **kwargs):
        calls["n"] += 1
        return json.dumps({
            "bull": "추세와 모멘텀이 견조합니다.",
            "bear": "매도 관점에서는 단기 차익 실현 압력이 있습니다.",
            "risk": "손절선 이탈 시 변동성 확대에 유의해야 합니다.",
            "blind_score": 7.4,
            "stance": "buy",
        }, ensure_ascii=False)

    monkeypatch.setattr(debate_mod.llm, "available", lambda: True)
    monkeypatch.setattr(debate_mod.llm, "generate", fake_gen)

    doc1 = debate_mod.build_ai_debate(data_dir, watchlist_path=wl_path, max_calls=3)
    assert calls["n"] == 3
    assert doc1["calls_used"] == 3

    calls["n"] = 0
    doc2 = debate_mod.build_ai_debate(data_dir, watchlist_path=wl_path, max_calls=3)
    assert calls["n"] == 0
    assert doc2["calls_used"] == 0
    assert len(doc2["items"]) == 3


def test_7_max_calls_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir, wl_path = _seed_data_dir(tmp_path)
    calls = {"n": 0}

    def fake_gen(*args, **kwargs):
        calls["n"] += 1
        return json.dumps({
            "bull": "강세 의견입니다.",
            "bear": "매도자 논리입니다.",
            "risk": "손절선 타당성 점검입니다.",
            "blind_score": 6.8,
            "stance": "watch",
        }, ensure_ascii=False)

    monkeypatch.setattr(debate_mod.llm, "available", lambda: True)
    monkeypatch.setattr(debate_mod.llm, "generate", fake_gen)

    doc = debate_mod.build_ai_debate(data_dir, watchlist_path=wl_path, max_calls=1)
    assert calls["n"] == 1
    assert doc["calls_used"] == 1
    sources = [it["source"] for it in doc["items"]]
    assert sources.count("llm") == 1
    assert sources.count("rule") == 2


def test_8_validator_pass_and_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir, wl_path = _seed_data_dir(tmp_path)
    monkeypatch.setattr(debate_mod.llm, "available", lambda: False)
    doc = debate_mod.build_ai_debate(data_dir, watchlist_path=wl_path, max_calls=3)

    errs_ok: list[str] = []
    _validate_ai_debate(doc, errs_ok)
    assert errs_ok == []

    # stance:"hold" → FAIL
    bad1 = copy.deepcopy(doc)
    bad1["items"][0]["stance"] = "hold"
    errs1: list[str] = []
    _validate_ai_debate(bad1, errs1)
    assert any("stance" in e for e in errs1)

    # 빈 bull → FAIL
    bad2 = copy.deepcopy(doc)
    bad2["items"][0]["bull"] = "   "
    errs2: list[str] = []
    _validate_ai_debate(bad2, errs2)
    assert any(".bull" in e for e in errs2)

    # 4건 → FAIL
    bad3 = copy.deepcopy(doc)
    extra = copy.deepcopy(bad3["items"][0])
    extra["ticker"] = "EXTRA.KS"
    bad3["items"].append(extra)
    errs3: list[str] = []
    _validate_ai_debate(bad3, errs3)
    assert any("개수 초과" in e for e in errs3)

    # meta.files 누락 → FAIL
    (data_dir / "meta.json").write_text(json.dumps({
        "schema": 1, "generated_at": "2026-12-11T20:20:00+09:00",
        "counts": {}, "files": ["meta.json", "signals.json", "sim.json"],
    }), encoding="utf-8")
    dir_errs = validate_directory(data_dir, watchlist_path=tmp_path / "none.json")
    assert any("files[]에 ai_debate.json 누락" in e for e in dir_errs)
