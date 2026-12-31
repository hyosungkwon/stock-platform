"""tests/test_p2_reco_v2.py — P2(2026-12-31) 추천 엔진 v2 · 감시 22종목 · 모의투자 3A 규칙 테스트.

검증 범위
  1) score_model v2(가중치·보정 점수) 와 compose_mf_score 보정 (RSI 과열 · ATR · 거래량 · 시장 약세 · 수급 · DART)
  2) 오늘의 추천 TOP 3 선정 규칙(필터 · 섹터 캡 · 갭 보류 · 약세장 문턱 · 사유 한 줄)
  3) DART 공시 키워드 분류(긍정/부정 · 최근 며칠 창)
  4) 모의투자 3A 규칙(min_rr 1.0 · RSI<70 · 갭 +2% 가드 · 트레일링 6% arming)
  5) signal_perf 휴장일 가드 · 하루 1종목 추천 journal
  6) 수급 수집 대상 확장(감시 ∪ 국내 상위 30)
  7) 3관점 토론 LLM 호출 인자(max_tokens) 수정 · 정상 JSON 파싱 경로
  8) 감시 22종목(watchlist.json) · ATR 스냅샷 정의 공유
"""

from __future__ import annotations

import copy
import inspect
import json
from pathlib import Path

import pytest

from core.dart import classify_disclosure_title, classify_recent_disclosures
from core.factors import (
    DEFAULT_SCORE_MODEL,
    FACTOR_KEYS,
    compose_mf_score,
    flow_signal,
    load_score_model,
)
from core.recommend import build_reason, build_top_picks_payload, select_top_picks
from core.signal_perf import build_signal_performance, can_record_journal
from core.snapshot import _update_virtual_sim, load_sim_config
from scripts.build_investor_flow import select_flow_targets
from utils.indicators import calculate_atr, calculate_atr_series

ROOT = Path(__file__).resolve().parent.parent


def _scores(v: float = 60.0) -> dict:
    return {k: {"score": v, "notes": []} for k in FACTOR_KEYS}


# ─────────────────────── 1) 스코어 모델 v2 ───────────────────────

def test_score_model_v2_weights_sum_100_and_risk_15():
    m = load_score_model()
    assert int(m["version"]) == 2
    assert abs(sum(m["weights"].values()) - 1.0) < 1e-9
    assert m["weights"]["risk"] == 0.15
    assert m["weights"]["volume"] == 0.15
    # 기본값과 SSOT 파일이 같은 가중치
    assert DEFAULT_SCORE_MODEL["weights"] == m["weights"]


def test_v2_rsi_overheat_penalties():
    r70 = compose_mf_score(_scores(), [], 2.0, rsi=70.0, atr_ratio=0.03, vol_ratio=1.0)
    r74 = compose_mf_score(_scores(), [], 2.0, rsi=74.9, atr_ratio=0.03, vol_ratio=1.0)
    r75 = compose_mf_score(_scores(), [], 2.0, rsi=75.0, atr_ratio=0.03, vol_ratio=1.0)
    assert r70["composite"] == 54.0  # 60 - 6
    assert r74["composite"] == 54.0
    assert r75["composite"] == 50.0  # 60 - 10
    assert [a["code"] for a in r70["adjustments"]] == ["RSI_OVERHEAT_70"]
    assert [a["code"] for a in r75["adjustments"]] == ["RSI_OVERHEAT_75"]
    low = compose_mf_score(_scores(), [], 2.0, rsi=69.9, atr_ratio=0.03, vol_ratio=1.0)
    assert low["composite"] == 60.0 and low["adjustments"] == []


def test_v2_atr_sweetspot_and_high_vol():
    sweet = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.015, vol_ratio=1.0)
    assert sweet["composite"] == 68.0  # +8
    edge_hi = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.022, vol_ratio=1.0)
    assert edge_hi["composite"] == 68.0
    mid = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.030, vol_ratio=1.0)
    assert mid["composite"] == 60.0  # 2.2~3.5 구간 보정 없음
    high = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.035, vol_ratio=1.0)
    assert high["composite"] == 50.0  # -10
    assert [a["code"] for a in high["adjustments"]] == ["ATR_HIGH"]


def test_v2_low_volume_market_weak_flow_dart():
    lowvol = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.03, vol_ratio=0.59)
    assert lowvol["composite"] == 56.0  # -4
    okvol = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.03, vol_ratio=0.60)
    assert okvol["composite"] == 60.0

    weak = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.03, vol_ratio=1.0, market_weak=True)
    assert weak["composite"] == 55.0  # -5

    f_pos = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.03, vol_ratio=1.0,
                             investor_flow={"institution_streak": 3, "foreign_streak": 0, "institution_5d_net": -1, "foreign_5d_net": -1})
    assert f_pos["composite"] == 64.0
    f_both5 = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.03, vol_ratio=1.0,
                               investor_flow={"institution_streak": 0, "foreign_streak": 0, "institution_5d_net": 10, "foreign_5d_net": 20})
    assert f_both5["composite"] == 64.0
    f_neg = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.03, vol_ratio=1.0,
                             investor_flow={"institution_streak": -2, "foreign_streak": -3, "institution_5d_net": 5, "foreign_5d_net": 5})
    assert f_neg["composite"] == 55.0
    assert flow_signal(None) == "" and flow_signal({}) == ""

    d_pos = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.03, vol_ratio=1.0,
                             dart_events={"positive": ["공급계약", "흑자전환"], "negative": []})
    assert d_pos["composite"] == 63.0  # 중복 공시여도 캡 +3
    d_neg = compose_mf_score(_scores(), [], 2.0, rsi=50, atr_ratio=0.03, vol_ratio=1.0,
                             dart_events={"positive": ["공급계약"], "negative": ["유상증자", "횡령"]})
    assert d_neg["composite"] == 55.0  # 부정 우선 · 캡 -5


def test_v1_model_ignores_v2_adjustments():
    v1 = copy.deepcopy(DEFAULT_SCORE_MODEL)
    v1["version"] = 1
    v1["weights"] = {"trend": 0.25, "volume": 0.20, "rs": 0.20, "rr": 0.15, "momentum": 0.10, "risk": 0.10}
    res = compose_mf_score(_scores(), [], 2.0, model=v1, rsi=80, atr_ratio=0.05, vol_ratio=0.3, market_weak=True)
    assert res["composite"] == 60.0 and res["adjustments"] == []


# ─────────────────────── 2) 오늘의 추천 TOP 3 ───────────────────────

def _sig(code, name, market="KR", sector="기타", final=6, comp=80.0, rsi=50.0, atr=0.02, vr=1.0,
         flags=None, price=10000.0, gap=None, adj=None):
    snap = {"rsi": rsi, "atr_ratio": atr, "vol_ratio": vr}
    return {
        "ticker": f"{code}.KS" if market == "KR" else code,
        "code": code,
        "name": name,
        "market": market,
        "currency": "KRW" if market == "KR" else "USD",
        "sector": sector,
        "price": price,
        "price_pct_1d": 1.0,
        "final_score": final,
        "composite": comp,
        "status": "매수 검토",
        "rsi": rsi,
        "flags": flags or [],
        "gap_open_pct": gap,
        "chase_gap_guard": bool(gap is not None and gap >= 2.0),
        "adjustments": adj or [],
        "daily": {"score": 3, "valid": True, "snapshot": snap},
    }


def test_top_picks_filters_and_sector_cap_and_reason():
    signals = [
        _sig("A", "알파", sector="식품", comp=90, rsi=45, atr=0.015, vr=1.2, flags=["pullback_in_uptrend"], adj=[{"note": "ATR 1.5% 안정 구간", "points": 8}]),
        _sig("B", "베타", sector="식품", comp=89, rsi=45),          # 같은 섹터 캡으로 제외
        _sig("C", "감마", sector="전기C", comp=88, rsi=71),          # RSI >= 70 제외
        _sig("D", "델타", sector="전기D", comp=87, rsi=50, vr=0.59), # 거래량 < 0.6 제외
        _sig("E", "엡실론", sector="전기E", comp=86, atr=0.036),     # ATR > 3.5% 제외
        _sig("F", "제타", sector="전기F", comp=85, flags=["falling_knife"]),
        _sig("G", "에타", sector="전기G", comp=84, flags=["fake_rebound"]),
        _sig("H", "세타", sector="전기H", comp=83, flags=["overheated"]),
        _sig("I", "이오타", sector="전기", comp=82, rsi=48),
        _sig("J", "카파", sector="전기J", comp=81, gap=2.3),         # 갭 보류
        _sig("K", "람다", sector="전기", comp=80, rsi=52),
        _sig("L", "뮤", sector="화학", comp=79, rsi=53),
        _sig("US1", "유에스원", market="US", comp=95),
    ]
    res = select_top_picks(signals, market_key="KR", flow_items={"I": {"institution_streak": 4, "foreign_streak": 0, "institution_5d_net": 1, "foreign_5d_net": 1}})
    picks = res["picks"]
    assert [p["code"] for p in picks] == ["A", "I", "L"]  # 식품1 + 전기1(K는 같은 전기라 캡) + 화학1 · 최대 3
    assert len({p["sector"] for p in picks}) == len(picks)
    # 갭 보류 대기 목록에 J 포함
    assert [w["code"] for w in res["waiting"]] == ["J"]
    assert "추격 보류" in res["waiting"][0]["reason"]
    # 사유 한 줄: 수급 · ATR · RSI · 거래량 · 플래그 · 보정
    r_a = next(p for p in picks if p["code"] == "A")["reason"]
    assert "ATR 1.5%" in r_a and "RSI 45" in r_a and "거래량 1.20배" in r_a and "상승 추세 눌림목" in r_a and "+8" in r_a
    r_i = next(p for p in picks if p["code"] == "I")["reason"]
    assert "기관 4일 연속 순매수" in r_i
    # US 는 별도
    us = build_top_picks_payload(signals, generated_at="2026-12-31T15:00:00+09:00")
    assert [p["code"] for p in us["us"]] == ["US1"]
    assert "추천 엔진 v2" in us["rule_note"]
    assert us["kr"][0]["code"] == "A"


def test_top_picks_min_score_and_weak_market_threshold():
    mkts = [
        _sig("A", "알파", sector="전기", comp=80.0, final=6),
        _sig("B", "베타", sector="식품", comp=78.0, final=6),
        _sig("C", "감마", sector="게임", comp=77.0, final=5),   # normal: 통과(final>=5 ↔ comp>=75) / weak: 제외(comp<78)
        _sig("D", "델타", sector="바이오", comp=74.0, final=4),   # final<5 제외
    ]
    normal = select_top_picks(mkts, market_weak=False)
    weak = select_top_picks(mkts, market_weak=True)
    assert [p["code"] for p in normal["picks"]] == ["A", "B", "C"]
    # 기본은 문턱 그대로(final>=5 ↔ 종합>=75) — 약세 보정 -5 는 점수 단계에서 이미 반영된다
    assert [p["code"] for p in weak["picks"]] == ["A", "B", "C"]
    # 옵션을 켜면(종합>=78) 77 인 C 제외
    weak_opt = select_top_picks(mkts, market_weak=True, rules={"weak_market_min_composite": 78.0})
    assert [p["code"] for p in weak_opt["picks"]] == ["A", "B"]
    payload = build_top_picks_payload(mkts, market_weak_kr=True)
    assert "KOSPI 20일선 하회" in payload["rule_note"] and payload["market_weak_kr"] is True
    payload_opt = build_top_picks_payload(mkts, market_weak_kr=True, rules={"weak_market_min_composite": 78.0})
    assert "상향" in payload_opt["rule_note"]


def test_build_reason_handles_empty():
    assert build_reason(_sig("A", "알파", atr=0, vr=0, rsi=0)) == "점수 상위 후보"


# ─────────────────────── 3) DART 공시 분류 ───────────────────────

def test_dart_keyword_classification():
    assert classify_disclosure_title("단일판매ㆍ공급계약체결") == "positive"
    assert classify_disclosure_title("[기재정정]자기주식 소각 결정") == "positive"
    assert classify_disclosure_title("영업이익 흑자전환") == "positive"
    assert classify_disclosure_title("주요사항보고서(유상증자결정)") == "negative"
    assert classify_disclosure_title("전환사채권발행결정") == "negative"
    assert classify_disclosure_title("영업정지결정") == "negative"
    assert classify_disclosure_title("횡령ㆍ배임혐의발생") == "negative"
    assert classify_disclosure_title("감사의견 거절") == "negative"
    assert classify_disclosure_title("자기주식처분결과보고서") == "negative"
    assert classify_disclosure_title("임원ㆍ주요주주특정증권등소유상황보고서") == ""


def test_dart_recent_window_only():
    discs = [
        {"rcept_dt": "20261230", "report_nm": "단일판매ㆍ공급계약체결"},
        {"rcept_dt": "20261220", "report_nm": "유상증자결정"},   # 3일 창 밖 → 무시
        {"rcept_dt": "20261231", "report_nm": "전환사채권발행결정"},
        {"rcept_dt": "bad", "report_nm": "횡령혐의발생"},
    ]
    res = classify_recent_disclosures(discs, "2026-12-31", max_age_days=3)
    assert res["positive"] == ["단일판매ㆍ공급계약체결"]
    assert res["negative"] == ["전환사채권발행결정"]
    assert classify_recent_disclosures([], "2026-12-31") == {"positive": [], "negative": []}


# ─────────────────────── 4) 모의투자 3A 규칙 ───────────────────────

def test_sim_config_3a_values_in_file_and_defaults():
    raw = json.loads((ROOT / "sim_config.json").read_text(encoding="utf-8"))
    assert raw["min_rr"] == 1.0
    assert raw["trailing_stop_pct"] == 6.0
    assert raw["max_rsi"] == 70.0
    assert raw["max_gap_open_pct"] == 2.0
    cfg = load_sim_config(ROOT / "sim_config.json")
    assert cfg["min_rr"] == 1.0 and cfg["trailing_stop_pct"] == 6.0
    assert cfg["max_rsi"] == 70.0 and cfg["max_gap_open_pct"] == 2.0
    assert DEFAULT_SCORE_MODEL["version"] == 2


def _sim_sig(ticker, name, price, score=7, rsi=45.0, gap=0.5, rr=2.0, market="KR"):
    return {
        "ticker": ticker, "code": ticker.split(".")[0], "name": name, "market": market,
        "currency": "KRW" if market == "KR" else "USD", "price": price,
        "price_pct_1d": 1.0, "final_score": score, "composite": 80.0, "status": "매수 검토",
        "rsi": rsi, "gap_open_pct": gap, "chase_gap_guard": bool(gap is not None and gap >= 2.0),
        "risk_reward": {"rr": rr}, "entry_plan": {"rr": rr}, "flags": [],
    }


def _cfg(**kw):
    base = {"initial_capital_krw": 10_000_000, "max_positions": 5, "position_weight_pct": 18.0,
            "min_cash_krw": 400_000, "max_order_krw": 3_000_000, "buy_score": 5,
            "cold_start_buy_score": 1, "sell_score": -5, "take_profit_pct": 15.0,
            "stop_loss_pct": -7.0, "trailing_stop_pct": 6.0, "min_rr": 1.0,
            "max_rsi": 70.0, "max_gap_open_pct": 2.0, "reset_token": "T",
            "fee_policy": {"buy_bps": 1.5, "sell_bps": 1.5, "tax_bps_kr": 20.0, "tax_bps_us": 0.0, "note": ""}}
    base.update(kw)
    return base


def test_sim_entry_filters_rr_rsi_gap():
    signals = [
        _sim_sig("111111.KS", "RR부족", 10000, rr=0.9),      # 손익비 < 1.0 → 제외
        _sim_sig("222222.KS", "RSI과열", 10000, rsi=70.0),   # RSI >= 70 → 제외
        _sim_sig("333333.KS", "갭과열", 10000, gap=2.0),     # 갭 >= +2% → 제외
        _sim_sig("444444.KS", "통과종목", 10000, gap=1.99, rsi=69.9, rr=1.0),
    ]
    sim = _update_virtual_sim(
        signals_list=signals, prev_sim=None, usdkrw=1400.0,
        generated_at="2027-01-04T09:00:00+09:00", sim_config=_cfg(reset_token=""),
    )
    bought = [t["ticker"] for t in sim["trades"] if t["action"] == "BUY"]
    assert bought == ["444444.KS"]
    assert sim["trades"][0]["reason_code"] == "ENTRY_RR"
    # 전략 메타에 새 규칙 노출
    codes = {r["code"] for r in sim["strategy"]["buy"]}
    assert {"ENTRY_SCORE", "ENTRY_RR", "ENTRY_RSI_GUARD", "ENTRY_GAP_WAIT"} <= codes
    trail_rule = next(r for r in sim["strategy"]["sell"] if r["code"] == "EXIT_TRAILING")
    assert "-6.0%" in trail_rule["label"] and "가동" in trail_rule["label"]


def _pos(ticker, avg, cur, peak, shares=10):
    return {"ticker": ticker, "code": ticker.split(".")[0], "name": ticker, "market": "KR", "currency": "KRW",
            "shares": shares, "avg_price": avg, "current_price": cur, "peak_price": peak,
            "entry_fee_krw": 15, "entry_date": "2026-12-01"}


def test_trailing_6pct_arming_and_trigger():
    # JYP Ent. 실측: avg 47,700 · peak 53,400 · cur 53,300 → 트리거 50,196 (고점×0.94)
    # 삼성E&A 실측: avg 66,200 · peak 73,600 · cur 68,100 → -7.47% → 즉시 발동
    # Abbott: avg 105.98 · peak 111.44 (+5.15% < +6%) → arming 전 → 미발동
    prev = {
        "schema": 1, "sim_version": 2, "virtual": True, "initial_capital_krw": 10_000_000,
        "sim_cash_krw": 5_000_000, "reset_token": "T", "trades": [], "equity_curve": [],
        "positions": [
            _pos("035900.KQ", 47700, 53300, 53400, 37),
            _pos("028050.KS", 66200, 68100, 73600, 24),
            _pos("ABT", 105.98, 111.44, 111.44, 10),
            _pos("V", 428.69, 443.11, 447.41, 10),
        ],
    }
    sigs = [
        _sim_sig("035900.KQ", "JYP Ent.", 53300, score=1, gap=None),
        _sim_sig("028050.KS", "삼성E&A", 68100, score=1, gap=None),
        _sim_sig("ABT", "Abbott", 111.44, score=1, gap=None, market="US"),
        _sim_sig("V", "Visa", 443.11, score=1, gap=None, market="US"),
    ]
    sim = _update_virtual_sim(
        signals_list=sigs, prev_sim=prev, usdkrw=1326.08,
        generated_at="2027-01-05T09:00:00+09:00", sim_config=_cfg(),
    )
    sold = {t["ticker"]: t for t in sim["trades"] if t["action"] == "SELL"}
    assert set(sold) == {"028050.KS"}
    assert sold["028050.KS"]["reason_code"] == "EXIT_TRAILING"
    assert "-6.0%" in sold["028050.KS"]["reason"]
    kept = {p["ticker"] for p in sim["positions"]}
    assert kept == {"035900.KQ", "ABT", "V"}


def test_trailing_trigger_price_math():
    # peak 53400 × (1 - 0.06) = 50196 → 가격이 50196 이하이면 발동
    prev = {
        "schema": 1, "sim_version": 2, "virtual": True, "initial_capital_krw": 10_000_000,
        "sim_cash_krw": 9_000_000, "reset_token": "T", "trades": [], "equity_curve": [],
        "positions": [
            _pos("035900.KQ", 47700, 50197, 53400, 37),
            _pos("035901.KQ", 47700, 50196, 53400, 37),
        ],
    }
    sigs = [
        _sim_sig("035900.KQ", "JYP Ent.", 50197, score=1, gap=None),
        _sim_sig("035901.KQ", "JYP Ent.2", 50196, score=1, gap=None),
    ]
    sim = _update_virtual_sim(signals_list=sigs, prev_sim=prev, usdkrw=1326.08,
                              generated_at="2027-01-05T09:00:00+09:00", sim_config=_cfg())
    sold = [t["ticker"] for t in sim["trades"] if t["action"] == "SELL"]
    assert sold == ["035901.KQ"]


# ─────────────────────── 5) signal_perf 휴장일 가드 ───────────────────────

def _chart(n=40, start="2026-11-01"):
    import pandas as pd
    dates = pd.bdate_range(start, periods=n)
    closes = [100.0 + i for i in range(n)]
    return {"d": [d.strftime("%y%m%d") for d in dates], "c": closes}


def test_signal_perf_holiday_guard_and_cleanup():
    assert can_record_journal("2026-12-31") is False   # KRX 휴장일
    assert can_record_journal("2026-12-25") is False
    assert can_record_journal("2026-12-27") is False   # 일요일
    assert can_record_journal("2026-12-30") is True

    charts = {"005930.KS": _chart(), "SPY": _chart()}
    prev = {"schema": 1, "journal": [
        {"date": "2026-12-25", "ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR",
         "source": "buy_signal", "entry_price": 100.0, "score": 6, "origin": "live"},
        {"date": "2026-12-24", "ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR",
         "source": "buy_signal", "entry_price": 100.0, "score": 6, "origin": "live"},
    ]}
    sig = [{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR", "price": 110.0, "final_score": 6}]
    # 휴장일(12-31) 실행: 새 기록 0 · 12-25 정리 · 12-24 유지
    doc_h = build_signal_performance(signals_list=sig, watchlist=[], charts_map=charts,
                                     generated_at="2026-12-31T15:40:00+09:00", prev_doc=prev,
                                     holidays={"2026-12-25", "2026-12-31"})
    dates = [j["date"] for j in doc_h["journal"]]
    assert "2026-12-31" not in dates and "2026-12-25" not in dates
    assert "2026-12-24" in dates
    assert doc_h["live_summary"]["recorded_today"] is False
    # 거래일(12-30) 실행 + 하루 1종목 추천: 신규 기록 + daily_pick source
    doc_t = build_signal_performance(
        signals_list=sig, watchlist=[], charts_map=charts,
        generated_at="2026-12-30T15:40:00+09:00", prev_doc=prev,
        daily_pick={"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR",
                    "price": 110.0, "final_score": 6},
        holidays={"2026-12-25", "2026-12-31"},
    )
    srcs = {(j["date"], j["source"]) for j in doc_t["journal"]}
    assert ("2026-12-30", "buy_signal") in srcs
    assert ("2026-12-30", "daily_pick") in srcs
    assert "daily_pick" in doc_t["by_source"]


# ─────────────────────── 6) 수급 수집 대상 확장 ───────────────────────

def test_select_flow_targets_watchlist_union_top_n():
    wl = [{"code": "005930", "name": "삼성전자"}, {"code": "112040", "name": "위메이드"}]
    sigs = [{"code": f"{i:06d}", "name": f"종목{i}", "market": "KR", "composite": 50 + i, "final_score": 5} for i in range(1, 41)]
    sigs.append({"code": "AAPL", "name": "Apple", "market": "US", "composite": 99, "final_score": 8})
    sigs.append({"code": "005930", "name": "삼성전자", "market": "KR", "composite": 10, "final_score": 1})
    targets = select_flow_targets(wl, {"signals": sigs}, top_n=30)
    codes = [t["code"] for t in targets]
    assert codes[:2] == ["005930", "112040"]           # 감시 우선
    assert len(codes) == 32                            # 감시 2 + 상위 30(중복 제거)
    assert len(codes) == len(set(codes))
    assert "AAPL" not in codes
    assert all(len(c) == 6 and c.isdigit() for c in codes)


# ─────────────────────── 7) 3관점 토론 LLM 호출 ───────────────────────

def test_llm_generate_accepts_max_tokens():
    from utils import llm
    sig = inspect.signature(llm.generate)
    assert "max_tokens" in sig.parameters
    assert callable(llm.provider_name) and callable(llm.model_name)


def test_build_ai_debate_llm_path_uses_max_tokens_and_parses(tmp_path, monkeypatch):
    from scripts import build_ai_debate as bad
    data = tmp_path
    (data / "detail").mkdir()
    sig_doc = {"signals": [
        {"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KR", "currency": "KRW",
         "price": 70000, "final_score": 6, "composite": 80.0, "rsi": 45.0, "flags": [],
         "daily": {"snapshot": {"atr_ratio": 0.015, "vol_ratio": 1.1}}},
        {"ticker": "000660.KS", "code": "000660", "name": "SK하이닉스", "market": "KR", "currency": "KRW",
         "price": 100000, "final_score": -6, "composite": 20.0, "rsi": 30.0, "flags": ["falling_knife"],
         "daily": {"snapshot": {"atr_ratio": 0.03, "vol_ratio": 0.9}}},
    ]}
    (data / "signals.json").write_text(json.dumps(sig_doc, ensure_ascii=False), encoding="utf-8")
    wl = tmp_path / "watchlist.json"
    wl.write_text(json.dumps({"watchlist": [
        {"code": "005930", "name": "삼성전자"}, {"code": "000660", "name": "SK하이닉스"},
    ]}, ensure_ascii=False), encoding="utf-8")
    calls = []

    def fake_available():
        return True

    def fake_generate(prompt, **kw):
        calls.append(kw)
        assert kw.get("max_tokens") == 450  # 이전 TypeError 원인 인자
        return json.dumps({"bull": "강세 근거", "bear": "약세 근거", "risk": "리스크 근거",
                           "blind_score": 7.2, "stance": "buy"}, ensure_ascii=False)

    monkeypatch.setattr(bad.llm, "available", fake_available)
    monkeypatch.setattr(bad.llm, "generate", fake_generate)
    monkeypatch.setattr(bad.llm, "provider_name", lambda: "gemini")
    monkeypatch.setattr(bad.llm, "model_name", lambda: "gemini-3.6-flash")
    doc = bad.build_ai_debate(data_dir=data, watchlist_path=wl, max_calls=3, force=True)
    assert doc["calls_used"] == len(calls) == len(doc["items"])
    assert doc["provider"] != "rule"
    assert all(it["source"] == "llm" for it in doc["items"])
    assert all(it["bull"] and it["bear"] and it["risk"] for it in doc["items"])


# ─────────────────────── 8) 감시 22종목 · ATR 정의 ───────────────────────

def test_watchlist_22_keeps_17_and_adds_five():
    wl = json.loads((ROOT / "watchlist.json").read_text(encoding="utf-8"))["watchlist"]
    codes = [str(w["code"]) for w in wl]
    assert len(codes) == 22 and len(set(codes)) == 22
    first17 = ["000660", "005930", "267260", "298040", "010120", "034020", "012450", "064350", "329180",
               "042660", "068270", "035420", "012330", "042700", "006400", "035720", "277810"]
    assert codes[:17] == first17  # 기존 17 전부 유지(삼성전자·SK하이닉스·한미반도체 포함)
    added = {"003550": "LG", "097950": "CJ제일제당", "271560": "오리온", "112040": "위메이드", "326030": "SK바이오팜"}
    assert codes[17:] == list(added.keys())
    for w in wl[17:]:
        assert w["name"] == added[w["code"]]
        assert 0 < w["buy2"] < w["buy1"]
        assert w["tp_pct"] in (2.5, 4.0) and w["sl_pct"] in (-2, -2.0, -3.0)


def test_signals_json_watchlist_matches_watchlist_json():
    doc = json.loads((ROOT / "docs/data/signals.json").read_text(encoding="utf-8"))
    wl = json.loads((ROOT / "watchlist.json").read_text(encoding="utf-8"))["watchlist"]
    assert [str(w["code"]) for w in doc["watchlist"]] == [str(w["code"]) for w in wl]


def test_atr_snapshot_definition_shared_with_buyline():
    import pandas as pd
    prices = pd.Series([100, 102, 101, 105, 104, 108, 107, 110, 112, 111, 115, 114, 118, 117, 121, 120], dtype=float)
    series = calculate_atr_series(prices, period=14)
    # 스냅샷 ATR = 2일 종가 레인지의 14일 평균 (TR14 가 아니다)
    manual = ((prices.rolling(2).max() - prices.rolling(2).min()).rolling(14).mean()).iloc[-1]
    assert abs(series.iloc[-1] - manual) < 1e-9
    assert abs(calculate_atr(prices, 14) - manual) < 1e-9
    src = (ROOT / "scripts" / "backtest_buyline.py").read_text(encoding="utf-8")
    assert "calculate_atr_series" in src  # 백테스트도 실운영과 같은 ATR 정의 사용


def test_unknown_sector_does_not_cap_each_other():
    sigs = [
        _sig("A", "알파", sector="", comp=90),
        _sig("B", "베타", sector="", comp=88),
        _sig("C", "감마", sector="", comp=86),
    ]
    res = select_top_picks(sigs)
    assert [p["code"] for p in res["picks"]] == ["A", "B", "C"]


def test_select_universe_backfills_sector_for_watchlist_first_items():
    from core.snapshot import select_universe
    wl = [{"code": "097950", "name": "CJ제일제당"}, {"code": "112040", "name": "위메이드"}]
    uni = [
        {"symbol": "097950.KS", "name": "CJ제일제당", "sector": "식품"},
        {"symbol": "112040.KQ", "name": "위메이드", "sector": "게임"},
        {"symbol": "003550.KS", "name": "LG", "sector": "지주"},
    ]
    out = select_universe(wl, max_tickers=225, universe_items=uni)
    by = {u["code"]: u for u in out}
    assert by["097950"]["sector"] == "식품"
    assert by["112040"]["sector"] == "게임"
    assert by["003550"]["sector"] == "지주"
