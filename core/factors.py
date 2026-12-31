"""
core/factors.py — 전문가형 6요인 다중 팩터 채점 엔진 (mf_v1).

Streamlit 의존 없이 순수 pandas/numpy로 계산하며,
가중치·임계값·캡은 docs/data/score_model.json(SSOT)을 단일 기준으로 읽습니다.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

FACTOR_KEYS = ("trend", "volume", "rs", "rr", "momentum", "risk")

DEFAULT_SCORE_MODEL: dict[str, Any] = {
    "model": "mf_v1",
    "version": 2,
    # v2(2026-12-31): risk 가중치 10→15%, volume 20→15% (합 100% 유지) — 승자는 저변동(ATR 1~2%), 패자는 고변동이었다.
    "weights": {
        "trend": 0.25,
        "volume": 0.15,
        "rs": 0.20,
        "rr": 0.15,
        "momentum": 0.10,
        "risk": 0.15,
    },
    "thresholds": {
        "strong_buy": 90,
        "buy": 75,
        "sell": 25,
        "strong_sell": 10,
        "rr_min_entry": 1.0,
    },
    "caps": {
        "falling_knife": 45,
        "low_rr": 60,
    },
    "adjust": {
        "tf_agree": 3,
        "index_overbought": -5,
        "high_volatility": -5,
        # ── v2 보정 (종합점수 0~100 에 더한다 · 5점 = final_score 1점) ──
        "rsi_overheat_70": -6,       # RSI >= 70: 과열 감점
        "rsi_overheat_75": -10,      # RSI >= 75: 강한 과열 감점 (현대모비스 RSI 79.9 2연패)
        "atr_sweet_low": 0.012,      # ATR(스냅샷) 스위트스팟 1.2~2.2% → +8
        "atr_sweet_high": 0.022,
        "atr_sweet_bonus": 8,
        "atr_high_threshold": 0.035, # ATR >= 3.5% → -10
        "atr_high_penalty": -10,
        "low_vol_ratio": 0.6,        # vol_ratio < 0.6 → -4
        "low_vol_penalty": -4,
        "market_weak_penalty": -5,   # KOSPI 20일선 하회(KR) → -5
        "flow_positive_bonus": 4,    # 기관 streak>=3 또는 기관·외인 5일 동반 순매수 → +4
        "flow_negative_penalty": -5, # 기관·외인 모두 streak<=-2 → -5
        "dart_positive_bonus": 3,    # 긍정 공시(공급계약·자사주 소각·흑자전환 등) → +3
        "dart_positive_cap": 3,      # 중복 공시 캡
        "dart_negative_penalty": -5, # 부정 공시(유상증자·전환사채·영업정지·횡령·감사의견 등) → -5
        "dart_negative_cap": -5,
        "weak_market_min_composite": 75,  # 약세장 새 추천 문턱 상향 옵션(기본 75=final 5 그대로 · 78로 올리면 보수적)
    },
    "notes": "웹 상세·모의투자 편입·n8n 챗봇이 같은 가중치를 쓴다 (v2: ATR 정의는 스냅샷 ATR(2일 종가 레인지 14일 평균) 기준)",
}

DEFAULT_MODEL_PATH = Path(__file__).resolve().parent.parent / "docs" / "data" / "score_model.json"


def _sf(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, float(val)))


def load_score_model(path: Optional[str | Path] = None) -> dict[str, Any]:
    """docs/data/score_model.json을 읽어 기본 스키마와 병합해 반환합니다."""
    base: dict[str, Any] = {
        "model": DEFAULT_SCORE_MODEL["model"],
        "version": DEFAULT_SCORE_MODEL["version"],
        "weights": dict(DEFAULT_SCORE_MODEL["weights"]),
        "thresholds": dict(DEFAULT_SCORE_MODEL["thresholds"]),
        "caps": dict(DEFAULT_SCORE_MODEL["caps"]),
        "adjust": dict(DEFAULT_SCORE_MODEL["adjust"]),
        "notes": DEFAULT_SCORE_MODEL["notes"],
    }
    target = Path(path) if path is not None else DEFAULT_MODEL_PATH
    if not target.exists():
        return base
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return base
        for section in ("weights", "thresholds", "caps", "adjust"):
            if isinstance(raw.get(section), dict):
                base[section].update(raw[section])
        for k in ("model", "version", "notes"):
            if k in raw:
                base[k] = raw[k]
    except Exception:
        return base
    return base


def composite_to_final_score(composite: float) -> int:
    """0~100 종합점수를 기존 계약(-10~+10 정수)으로 매핑."""
    return max(-10, min(10, int(round((_sf(composite, 50.0) - 50.0) / 5.0))))


def status_from_composite(composite: float, model: Optional[dict[str, Any]] = None) -> tuple[str, str]:
    th = (model or DEFAULT_SCORE_MODEL)["thresholds"]
    c = _sf(composite, 50.0)
    if c >= float(th.get("strong_buy", 90)):
        return "적극 매수", "red"
    if c >= float(th.get("buy", 75)):
        return "매수 검토", "#ff4b4b"
    if c <= float(th.get("strong_sell", 10)):
        return "적극 매도", "blue"
    if c <= float(th.get("sell", 25)):
        return "매도 검토", "#1f77b4"
    return "관망 (중립)", "gray"


def score_trend(prices: pd.Series, rsi: float = 50.0) -> tuple[float, list[str], list[str]]:
    """요인 1: 추세 구조 · 눌림목 vs 역배열 낙폭과대 (0~100)."""
    notes: list[str] = []
    flags: list[str] = []
    if prices is None or len(prices) < 60:
        return 50.0, ["추세 데이터 부족"], flags

    c = _sf(prices.iloc[-1])
    ma5 = _sf(prices.rolling(5).mean().iloc[-1], c)
    ma20 = _sf(prices.rolling(20).mean().iloc[-1], c)
    ma60_s = prices.rolling(60).mean()
    ma60 = _sf(ma60_s.iloc[-1], c)
    ma60_prev = _sf(ma60_s.iloc[-21], ma60) if len(ma60_s) >= 80 else _sf(ma60_s.dropna().iloc[0], ma60)
    ma60_slope = ((ma60 / ma60_prev) - 1.0) * 100.0 if ma60_prev > 0 else 0.0

    hi20 = _sf(prices.tail(20).max(), c)
    hi20_prox = (c / hi20) if hi20 > 0 else 1.0
    p20_ago = _sf(prices.iloc[-21], c) if len(prices) >= 21 else c
    ret_20 = ((c / p20_ago) - 1.0) * 100.0 if p20_ago > 0 else 0.0

    score = 50.0
    bull_align = ma5 > ma20 > ma60
    bear_align = ma5 < ma20 < ma60

    if bull_align:
        score += 18.0
        notes.append("5>20>60 정배열")
    elif bear_align:
        score -= 18.0
        notes.append("5<20<60 역배열")
    elif ma5 > ma20:
        score += 6.0
        notes.append("단기 상승 배열 (5>20)")
    elif ma5 < ma20:
        score -= 6.0
        notes.append("단기 역배열 (5<20)")

    if ma60_slope >= 1.0:
        score += 10.0
        notes.append(f"MA60 상승 {ma60_slope:+.1f}%")
    elif ma60_slope > 0:
        score += 4.0
    elif ma60_slope <= -1.0:
        score -= 10.0
        notes.append(f"MA60 하락 {ma60_slope:+.1f}%")
    elif ma60_slope < 0:
        score -= 4.0

    if c > ma60:
        score += 6.0
    elif c < ma60:
        score -= 6.0

    if hi20_prox >= 0.97:
        score += 8.0
        notes.append("20일 고점 근접")

    if bull_align and c > ma60 and 35.0 <= rsi <= 55.0:
        score += 10.0
        flags.append("pullback_in_uptrend")
        notes.append(f"정배열 눌림목 (RSI {rsi:.1f})")

    if bear_align and ma60_slope < 0 and ret_20 <= -10.0:
        score -= 15.0
        flags.append("falling_knife")
        notes.append(f"역배열 낙폭과대 (20일 {ret_20:+.1f}%)")

    if rsi > 75.0:
        flags.append("overheated")
        notes.append(f"단기 과열 주의 (RSI {rsi:.1f})")

    return round(_clamp(score), 1), notes, flags


def score_volume(
    prices: pd.Series,
    volumes: Optional[pd.Series],
    macd_golden: bool = False,
    breakout_20d: bool = False,
) -> tuple[float, list[str], list[str]]:
    """요인 2: 거래량 · 거래대금 동반 여부 (0~100)."""
    notes: list[str] = []
    flags: list[str] = []
    if volumes is None or len(volumes) < 21 or prices is None or len(prices) < 21:
        return 50.0, ["거래량 데이터 부족"], flags

    v_curr = _sf(volumes.iloc[-1])
    v_ma20 = _sf(volumes.tail(20).mean())
    v_ma5 = _sf(volumes.tail(5).mean())
    vol_ratio = (v_curr / v_ma20) if v_ma20 > 0 else 1.0
    v5_v20 = (v_ma5 / v_ma20) if v_ma20 > 0 else 1.0

    turnover = (prices * volumes).tail(20)
    t_curr = _sf(turnover.iloc[-1])
    t_ma20 = _sf(turnover.mean())
    turnover_ratio = (t_curr / t_ma20) if t_ma20 > 0 else 1.0

    c_curr = _sf(prices.iloc[-1])
    c_prev = _sf(prices.iloc[-2], c_curr)
    ret_1d = ((c_curr / c_prev) - 1.0) * 100.0 if c_prev > 0 else 0.0

    score = 50.0
    if (breakout_20d or macd_golden or ret_1d >= 1.5) and vol_ratio >= 1.5:
        score += 24.0
        flags.append("volume_confirmed")
        notes.append(f"거래량 {vol_ratio:.1f}배 동반 상승")
    elif ret_1d >= 1.0 and vol_ratio < 0.8:
        score -= 14.0
        flags.append("fake_rebound")
        notes.append(f"거래량 미동반 반등 ({vol_ratio:.2f}배)")
    elif ret_1d <= -1.5 and vol_ratio >= 1.5:
        score -= 16.0
        flags.append("volume_divergence")
        notes.append(f"하락 거래량 급증 ({vol_ratio:.1f}배)")
    elif vol_ratio >= 1.2:
        score += 8.0
        notes.append(f"거래량 양호 ({vol_ratio:.1f}배)")
    elif vol_ratio < 0.7:
        score -= 6.0
        notes.append(f"거래량 부진 ({vol_ratio:.2f}배)")
    else:
        notes.append(f"거래량 보통 ({vol_ratio:.2f}배)")

    if v5_v20 >= 1.2 and ret_1d >= 0:
        score += 6.0
    elif v5_v20 <= 0.7:
        score -= 6.0

    if turnover_ratio >= 1.5 and ret_1d > 0:
        score += 6.0

    return round(_clamp(score), 1), notes, flags


def score_relative_strength(
    prices: pd.Series,
    index_prices: Optional[pd.Series] = None,
    index_name: str = "KOSPI",
    sector_ret_20: Optional[float] = None,
    sector_name: Optional[str] = None,
) -> tuple[float, list[str], dict[str, Any]]:
    """요인 3: 시장 지수 및 섹터 대비 20·60일 상대강도 (0~100)."""
    notes: list[str] = []
    if prices is None or len(prices) < 21:
        return 50.0, ["상대강도 데이터 부족"], {
            "index": index_name, "ret_20": 0.0, "index_ret_20": None, "rel_20": None, "rel_60": None,
            "sector": sector_name, "sector_rel_20": None,
        }

    c = _sf(prices.iloc[-1])
    p20 = _sf(prices.iloc[-21], c)
    ret_20 = ((c / p20) - 1.0) * 100.0 if p20 > 0 else 0.0
    ret_60: Optional[float] = None
    if len(prices) >= 61:
        p60 = _sf(prices.iloc[-61], c)
        ret_60 = ((c / p60) - 1.0) * 100.0 if p60 > 0 else 0.0

    idx_ret_20: Optional[float] = None
    rel_20: Optional[float] = None
    rel_60: Optional[float] = None
    score = 50.0

    if index_prices is not None:
        idx_clean = index_prices.dropna()
        if len(idx_clean) >= 21:
            ic = _sf(idx_clean.iloc[-1])
            i20 = _sf(idx_clean.iloc[-21], ic)
            idx_ret_20 = ((ic / i20) - 1.0) * 100.0 if i20 > 0 else 0.0
            rel_20 = ret_20 - idx_ret_20
            if rel_20 >= 5.0:
                score += 22.0
            elif rel_20 > 0:
                score += 12.0
            elif rel_20 <= -5.0:
                score -= 20.0
            elif rel_20 < 0:
                score -= 10.0
            notes.append(f"{index_name} 대비 20일 {rel_20:+.1f}%p")

        if ret_60 is not None and len(idx_clean) >= 61:
            ic = _sf(idx_clean.iloc[-1])
            i60 = _sf(idx_clean.iloc[-61], ic)
            idx_ret_60 = ((ic / i60) - 1.0) * 100.0 if i60 > 0 else 0.0
            rel_60 = ret_60 - idx_ret_60
            if rel_60 >= 8.0:
                score += 14.0
            elif rel_60 > 0:
                score += 7.0
            elif rel_60 <= -8.0:
                score -= 14.0
            elif rel_60 < 0:
                score -= 7.0
    else:
        if ret_20 >= 5.0:
            score += 12.0
        elif ret_20 <= -5.0:
            score -= 12.0
        notes.append(f"20일 절대수익 {ret_20:+.1f}% (지수 미비교)")

    sector_rel_20: Optional[float] = None
    if sector_ret_20 is not None and math.isfinite(float(sector_ret_20)):
        sector_rel_20 = ret_20 - float(sector_ret_20)
        if sector_rel_20 >= 3.0:
            score += 6.0
        elif sector_rel_20 <= -3.0:
            score -= 6.0
        if sector_name:
            notes.append(f"{sector_name} 섹터 대비 {sector_rel_20:+.1f}%p")

    rs_meta = {
        "index": index_name,
        "ret_20": round(ret_20, 2),
        "index_ret_20": round(idx_ret_20, 2) if idx_ret_20 is not None else None,
        "rel_20": round(rel_20, 2) if rel_20 is not None else None,
        "rel_60": round(rel_60, 2) if rel_60 is not None else None,
        "sector": sector_name,
        "sector_rel_20": round(sector_rel_20, 2) if sector_rel_20 is not None else None,
    }
    return round(_clamp(score), 1), notes, rs_meta


def score_risk_reward(
    prices: pd.Series,
    highs: Optional[pd.Series] = None,
    lows: Optional[pd.Series] = None,
    bb_lower: Optional[float] = None,
    ma20: Optional[float] = None,
    is_kr: bool = True,
    size_pct: int = 18,
) -> tuple[float, list[str], dict[str, Any], dict[str, Any]]:
    """요인 4: 지지·저항 기반 손익비(RR) 및 진입 계획 (0~100)."""
    dec = 0 if is_kr else 2

    def _r(v: float) -> int | float:
        return int(round(v)) if dec == 0 else round(v, dec)

    if prices is None or len(prices) < 20:
        return 50.0, ["손익비 데이터 부족"], {
            "support": 0, "resistance": 0, "stop_pct": 0.0, "target_pct": 0.0, "rr": 1.0
        }, {"buy_zone": [0, 0], "stop": 0, "target": 0, "rr": 1.0, "size_pct": size_pct}

    c = _sf(prices.iloc[-1])
    low_src = lows if (lows is not None and len(lows) >= 20) else prices
    high_src = highs if (highs is not None and len(highs) >= 20) else prices

    low_20 = _sf(low_src.tail(20).min(), c * 0.93)
    sup_cands = [x for x in (low_20, _sf(ma20, 0.0), _sf(bb_lower, 0.0)) if 0 < x < c * 0.995]
    support = max(sup_cands) if sup_cands else c * 0.93

    hi_60 = _sf(high_src.tail(min(60, len(high_src))).max(), c)
    hi_52w = _sf(high_src.tail(min(252, len(high_src))).max(), c)
    hi_20 = _sf(high_src.tail(20).max(), c)
    res_cands = [x for x in (hi_20, hi_60, hi_52w) if x > c * 1.005]
    # 52주 신고가 돌파 상태면 목표 저항을 +12% 확장
    resistance = min(res_cands) if res_cands else c * 1.12

    stop_pct = max(1.0, ((c - support) / c) * 100.0) if c > 0 else 7.0
    target_pct = max(0.5, ((resistance - c) / c) * 100.0) if c > 0 else 7.0
    rr = round(target_pct / stop_pct, 2)

    if rr >= 2.5:
        score = 88.0
    elif rr >= 2.0:
        score = 78.0
    elif rr >= 1.5:
        score = 68.0
    elif rr >= 1.0:
        score = 55.0
    elif rr >= 0.7:
        score = 38.0
    else:
        score = 25.0

    notes = [f"손익비 {rr:.2f} (손절 -{stop_pct:.1f}% / 목표 +{target_pct:.1f}%)"]
    rr_dict = {
        "support": _r(support),
        "resistance": _r(resistance),
        "stop_pct": round(stop_pct, 2),
        "target_pct": round(target_pct, 2),
        "rr": rr,
    }
    buy_lo = min(c, max(support * 1.01, c * 0.97))
    entry_plan = {
        "buy_zone": [_r(buy_lo), _r(c)],
        "stop": _r(support),
        "target": _r(resistance),
        "rr": rr,
        "size_pct": size_pct,
    }
    return score, notes, rr_dict, entry_plan


def score_momentum(
    prices: pd.Series,
    volumes: Optional[pd.Series],
    macd_hist: float,
    prev_macd_hist: float,
    breakout_52w: bool,
) -> tuple[float, list[str], list[str]]:
    """요인 5: OBV 수급 · MACD 방향 · 52주 고점 모멘텀 (0~100)."""
    notes: list[str] = []
    flags: list[str] = []
    score = 50.0

    if volumes is not None and len(volumes) >= 21 and prices is not None and len(prices) >= 21:
        obv = (np.sign(prices.diff()) * volumes).fillna(0).cumsum()
        obv_now = _sf(obv.iloc[-1])
        obv_20 = _sf(obv.iloc[-21])
        if obv_now > obv_20:
            score += 15.0
            notes.append("OBV 20일 상승")
        elif obv_now < obv_20:
            score -= 12.0
            notes.append("OBV 20일 하락")

    if macd_hist > 0 and macd_hist > prev_macd_hist:
        score += 15.0
        notes.append("MACD 히스토그램 상승 확산")
    elif macd_hist > 0:
        score += 8.0
    elif macd_hist < 0 and macd_hist < prev_macd_hist:
        score -= 15.0
        notes.append("MACD 히스토그램 하락 확산")
    elif macd_hist < 0:
        score -= 8.0

    if breakout_52w:
        score += 15.0
        flags.append("near_52w_high")
        notes.append("52주 신고가 돌파")
    elif prices is not None and len(prices) >= 60:
        hi_52w = _sf(prices.tail(min(252, len(prices))).max())
        c = _sf(prices.iloc[-1])
        if hi_52w > 0 and c >= hi_52w * 0.95:
            score += 6.0
            flags.append("near_52w_high")
            notes.append("52주 고점 95% 근접")

    return round(_clamp(score), 1), notes, flags


def score_risk(atr_ratio: float, bb_width: float, stop_pct: Optional[float] = None) -> tuple[float, list[str]]:
    """요인 6: 변동성 · 리스크 안정성 (0~100, 안정적일수록 높음)."""
    notes: list[str] = []
    atr_pct = _sf(atr_ratio) * 100.0
    bbw = _sf(bb_width)
    score = 70.0

    if atr_pct <= 2.5:
        score += 15.0
        notes.append(f"저변동성 안정 (ATR {atr_pct:.1f}%)")
    elif atr_pct <= 4.0:
        score += 5.0
        notes.append(f"ATR {atr_pct:.1f}%")
    elif atr_pct > 5.0:
        # 손절폭이 ATR×1.5 이상 여유 있으면 과변동 감점 완화
        if stop_pct is not None and stop_pct >= atr_pct * 1.5:
            score -= 12.0
            notes.append(f"고변동성·손절여유 확보 (ATR {atr_pct:.1f}%)")
        else:
            score -= 25.0
            notes.append(f"고변동성 주의 (ATR {atr_pct:.1f}%)")
    else:
        score -= 5.0
        notes.append(f"ATR {atr_pct:.1f}%")

    if bbw > 0.30:
        score -= 10.0
    elif 0 < bbw < 0.08:
        score += 5.0

    return round(_clamp(score), 1), notes


def flow_signal(investor_flow: Optional[dict[str, Any]]) -> str:
    """수급 보정 신호: 'positive' | 'negative' | '' (데이터 없으면 보정 없음)."""
    if not isinstance(investor_flow, dict):
        return ""
    try:
        inst_streak = int(_sf(investor_flow.get("institution_streak"), 0.0))
        frn_streak = int(_sf(investor_flow.get("foreign_streak"), 0.0))
        inst5 = _sf(investor_flow.get("institution_5d_net"), 0.0)
        frn5 = _sf(investor_flow.get("foreign_5d_net"), 0.0)
    except (TypeError, ValueError):
        return ""
    if inst_streak >= 3:
        return "positive"
    if inst_streak <= -2 and frn_streak <= -2:
        return "negative"
    if inst5 > 0 and frn5 > 0:
        return "positive"
    return ""


def dart_signal(dart_events: Optional[dict[str, Any]]) -> str:
    """공시 보정 신호: 'positive' | 'negative' | '' (부정 우선)."""
    if not isinstance(dart_events, dict):
        return ""
    if dart_events.get("negative"):
        return "negative"
    if dart_events.get("positive"):
        return "positive"
    return ""


def compose_mf_score(
    factor_scores: dict[str, dict[str, Any]],
    flags: list[str],
    rr_val: float,
    tf_agreement: str = "중립",
    market_trend: str = "neutral",
    high_volatility: bool = False,
    model: Optional[dict[str, Any]] = None,
    *,
    rsi: Optional[float] = None,
    atr_ratio: Optional[float] = None,
    vol_ratio: Optional[float] = None,
    market_weak: bool = False,
    investor_flow: Optional[dict[str, Any]] = None,
    dart_events: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """6개 요인 점수를 score_model 가중치·조정·캡 규칙으로 합성합니다.

    v2(score_model version>=2) 보정: RSI 과열 · ATR 스위트스팟/고변동 · 거래량 부족 ·
    시장 약세(KOSPI 20일선 하회) · 수급 · DART 공시. version 1 모델이면 보정을 건너뛴다.
    """
    m = model or load_score_model()
    weights = m["weights"]
    caps = m["caps"]
    adjust = m["adjust"]
    thresholds = m["thresholds"]
    is_v2 = int(_sf(m.get("version"), 1.0)) >= 2

    composite = 0.0
    factors_out: dict[str, dict[str, Any]] = {}
    for k in FACTOR_KEYS:
        w = float(weights.get(k, 0.0))
        sc = _clamp(_sf(factor_scores.get(k, {}).get("score"), 50.0))
        composite += w * sc
        factors_out[k] = {
            "score": round(sc, 1),
            "weight": w,
            "notes": list(factor_scores.get(k, {}).get("notes", [])),
        }

    tf_adj = float(adjust.get("tf_agree", 3))
    if tf_agreement.startswith("일치 (매수)"):
        composite += tf_adj
    elif tf_agreement.startswith("일치 (매도)"):
        composite -= tf_adj

    if market_trend == "overbought":
        composite += float(adjust.get("index_overbought", -5))
    if high_volatility:
        composite += float(adjust.get("high_volatility", -5))

    adjustments: list[dict[str, Any]] = []
    if is_v2:
        if rsi is not None:
            r = _sf(rsi, 0.0)
            p75, p70 = float(adjust.get("rsi_overheat_75", -10)), float(adjust.get("rsi_overheat_70", -6))
            if r >= 75.0:
                composite += p75
                adjustments.append({"code": "RSI_OVERHEAT_75", "points": p75, "note": f"RSI {r:.1f} 과열"})
            elif r >= 70.0:
                composite += p70
                adjustments.append({"code": "RSI_OVERHEAT_70", "points": p70, "note": f"RSI {r:.1f} 과열"})
        if atr_ratio is not None and _sf(atr_ratio, 0.0) > 0:
            a = _sf(atr_ratio, 0.0)
            lo, hi = float(adjust.get("atr_sweet_low", 0.012)), float(adjust.get("atr_sweet_high", 0.022))
            bonus = float(adjust.get("atr_sweet_bonus", 8))
            hi_thr = float(adjust.get("atr_high_threshold", 0.035))
            pen = float(adjust.get("atr_high_penalty", -10))
            if lo <= a <= hi:
                composite += bonus
                adjustments.append({"code": "ATR_SWEETSPOT", "points": bonus, "note": f"ATR {a * 100:.1f}% 안정 구간"})
            elif a >= hi_thr:
                composite += pen
                adjustments.append({"code": "ATR_HIGH", "points": pen, "note": f"ATR {a * 100:.1f}% 고변동"})
        if vol_ratio is not None and _sf(vol_ratio, 0.0) > 0:
            v = _sf(vol_ratio, 0.0)
            if v < float(adjust.get("low_vol_ratio", 0.6)):
                pen = float(adjust.get("low_vol_penalty", -4))
                composite += pen
                adjustments.append({"code": "LOW_VOLUME", "points": pen, "note": f"거래량 {v:.2f}배 부족"})
        if market_weak:
            pen = float(adjust.get("market_weak_penalty", -5))
            composite += pen
            adjustments.append({"code": "MARKET_WEAK", "points": pen, "note": "KOSPI 20일선 하회"})
        fs = flow_signal(investor_flow)
        if fs == "positive":
            pts = float(adjust.get("flow_positive_bonus", 4))
            composite += pts
            adjustments.append({"code": "FLOW_POSITIVE", "points": pts, "note": "기관·외인 순매수 흐름"})
        elif fs == "negative":
            pts = float(adjust.get("flow_negative_penalty", -5))
            composite += pts
            adjustments.append({"code": "FLOW_NEGATIVE", "points": pts, "note": "기관·외인 연속 순매도"})
        ds = dart_signal(dart_events)
        if ds == "positive":
            pts = min(float(adjust.get("dart_positive_cap", 3)), float(adjust.get("dart_positive_bonus", 3)))
            composite += pts
            adjustments.append({"code": "DART_POSITIVE", "points": pts, "note": "긍정 공시"})
        elif ds == "negative":
            pts = max(float(adjust.get("dart_negative_cap", -5)), float(adjust.get("dart_negative_penalty", -5)))
            composite += pts
            adjustments.append({"code": "DART_NEGATIVE", "points": pts, "note": "부정 공시"})

    if "falling_knife" in flags:
        composite = min(composite, float(caps.get("falling_knife", 45)))
    if _sf(rr_val, 1.0) < float(thresholds.get("rr_min_entry", 1.0)):
        composite = min(composite, float(caps.get("low_rr", 60)))

    composite = round(_clamp(composite), 1)
    final_score = composite_to_final_score(composite)
    status, color = status_from_composite(composite, m)

    return {
        "score_model": m.get("model", "mf_v1"),
        "score_model_version": int(_sf(m.get("version"), 1.0)),
        "composite": composite,
        "final_score": final_score,
        "status": status,
        "color": color,
        "factors": factors_out,
        "adjustments": adjustments,
        "adjust_total": round(sum(a["points"] for a in adjustments), 1),
    }


def evaluate_multifactor(
    prices: pd.Series,
    volumes: Optional[pd.Series] = None,
    highs: Optional[pd.Series] = None,
    lows: Optional[pd.Series] = None,
    index_prices: Optional[pd.Series] = None,
    index_name: str = "KOSPI",
    daily_snapshot: Optional[dict[str, Any]] = None,
    macd_golden: bool = False,
    prev_macd_hist: float = 0.0,
    tf_agreement: str = "중립",
    market_trend: str = "neutral",
    is_kr: bool = True,
    model: Optional[dict[str, Any]] = None,
    sector_ret_20: Optional[float] = None,
    sector_name: Optional[str] = None,
    investor_flow: Optional[dict[str, Any]] = None,
    dart_events: Optional[dict[str, Any]] = None,
    market_weak: bool = False,
) -> dict[str, Any]:
    """단일 종목에 대해 mf_v1 6요인·손익비·상대강도·진입계획·플래그를 모두 산출합니다.

    v2: investor_flow(수급) · dart_events(공시 분류) · market_weak(KOSPI 20일선 하회) 를
    넘기면 compose 단계에서 종합점수 보정이 들어갑니다. 없으면 보정 0.
    """
    snap = daily_snapshot or {}
    rsi = _sf(snap.get("rsi"), 50.0)
    macd_hist = _sf(snap.get("macd_hist"), 0.0)
    bb_lower = _sf(snap.get("bb_lower"), 0.0)
    bb_sma = _sf(snap.get("bb_sma"), 0.0)
    bb_width = _sf(snap.get("bb_width"), 0.0)
    atr_ratio = _sf(snap.get("atr_ratio"), 0.0)
    high_vol = bool(snap.get("high_volatility", atr_ratio > 0.05))
    breakout_52w = bool(snap.get("breakout_52w", False))

    hi20 = _sf(prices.iloc[-21:-1].max()) if prices is not None and len(prices) >= 21 else 0.0
    breakout_20d = bool(hi20 > 0 and _sf(prices.iloc[-1]) > hi20)

    t_sc, t_notes, t_flags = score_trend(prices, rsi=rsi)
    v_sc, v_notes, v_flags = score_volume(prices, volumes, macd_golden=macd_golden, breakout_20d=breakout_20d)
    rs_sc, rs_notes, rs_meta = score_relative_strength(
        prices,
        index_prices=index_prices,
        index_name=index_name,
        sector_ret_20=sector_ret_20,
        sector_name=sector_name,
    )
    rr_sc, rr_notes, rr_meta, entry_plan = score_risk_reward(
        prices, highs=highs, lows=lows, bb_lower=bb_lower, ma20=bb_sma, is_kr=is_kr
    )
    m_sc, m_notes, m_flags = score_momentum(prices, volumes, macd_hist=macd_hist, prev_macd_hist=prev_macd_hist, breakout_52w=breakout_52w)
    rk_sc, rk_notes = score_risk(atr_ratio=atr_ratio, bb_width=bb_width, stop_pct=rr_meta.get("stop_pct"))

    flags = list(dict.fromkeys(t_flags + v_flags + m_flags))
    factor_scores = {
        "trend": {"score": t_sc, "notes": t_notes},
        "volume": {"score": v_sc, "notes": v_notes},
        "rs": {"score": rs_sc, "notes": rs_notes},
        "rr": {"score": rr_sc, "notes": rr_notes},
        "momentum": {"score": m_sc, "notes": m_notes},
        "risk": {"score": rk_sc, "notes": rk_notes},
    }

    composed = compose_mf_score(
        factor_scores=factor_scores,
        flags=flags,
        rr_val=rr_meta["rr"],
        tf_agreement=tf_agreement,
        market_trend=market_trend,
        high_volatility=high_vol,
        model=model,
        rsi=rsi,
        atr_ratio=atr_ratio,
        vol_ratio=_sf(snap.get("vol_ratio"), 0.0) or None,
        market_weak=market_weak,
        investor_flow=investor_flow,
        dart_events=dart_events,
    )

    return {
        **composed,
        "risk_reward": rr_meta,
        "relative_strength": rs_meta,
        "entry_plan": entry_plan,
        "flags": flags,
    }
