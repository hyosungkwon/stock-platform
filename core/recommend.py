"""
core/recommend.py — "오늘의 추천 TOP 3" 선정 (추천 엔진 v2 · 2026-12-31 P2).

규칙(국내 기본 · 미국은 같은 규칙으로 별도):
  1) final_score >= 5  (약세장이면 보정 composite >= 78 ↔ final >= 6 로 문턱 상향)
  2) RSI < 70            (과열 추격 제외)
  3) vol_ratio >= 0.6    (거래량 부족 제외)
  4) ATR <= 3.5%         (스냅샷 ATR 비율 · 고변동 제외)
  5) falling_knife · fake_rebound · overheated 제외
  6) chase_gap_guard(갭 +2% 이상) 종목은 "추천 대기"로 분리
  7) 같은 섹터 1종목 캡
  8) 보정 composite 내림차순 (동점: 기관 streak ↑ → RSI 낮은순 → ticker)
  9) 각 행에 추천 사유 한 줄 자동 생성

순수 함수만 둔다(네트워크·파일 I/O 없음 → 단위 테스트·로컬 드라이런 용이).
"""

from __future__ import annotations

import math
from typing import Any, Optional

DEFAULT_RULES: dict[str, Any] = {
    "min_final_score": 5,
    "max_rsi": 70.0,
    "min_vol_ratio": 0.6,
    "max_atr_ratio": 0.035,
    "exclude_flags": ["falling_knife", "fake_rebound", "overheated"],
    "sector_cap": 1,
    "limit": 3,
    # 약세장(KOSPI 20일선 하회)에서 문턱을 올리는 옵션 — 75 = 기존 final>=5 와 같음(기본 꺼짐), 78 = final 6 상당
    "weak_market_min_composite": 75.0,
    "gap_guard_pct": 2.0,
}

FLAG_KO = {
    "falling_knife": "하락 추세 급락",
    "pullback_in_uptrend": "상승 추세 눌림목",
    "overheated": "단기 과열",
    "fake_rebound": "거짓 반등(거래량 미동반)",
    "volume_confirmed": "거래량 동반",
    "near_52w_high": "52주 고점 근접",
    "volume_divergence": "하락 거래량 급증",
}


def _f(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        v = float(val)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _flow_bits(flow: Optional[dict[str, Any]]) -> list[str]:
    if not isinstance(flow, dict):
        return []
    inst_s = int(_f(flow.get("institution_streak"), 0.0))
    frn_s = int(_f(flow.get("foreign_streak"), 0.0))
    inst5 = _f(flow.get("institution_5d_net"), 0.0)
    frn5 = _f(flow.get("foreign_5d_net"), 0.0)
    if inst_s >= 3:
        return [f"기관 {inst_s}일 연속 순매수"]
    if frn_s >= 3:
        return [f"외인 {frn_s}일 연속 순매수"]
    if inst5 > 0 and frn5 > 0:
        return ["외인·기관 5일 동반 순매수"]
    return []


def build_reason(sig: dict[str, Any], flow: Optional[dict[str, Any]] = None) -> str:
    """추천 사유 한 줄 — 수급 · ATR · RSI · 거래량 · 플래그(한국어) 순."""
    bits: list[str] = []
    bits.extend(_flow_bits(flow))
    snap = ((sig.get("daily") or {}).get("snapshot") or {}) if isinstance(sig.get("daily"), dict) else {}
    atr = _f(snap.get("atr_ratio"), 0.0)
    if atr > 0:
        bits.append(f"ATR {atr * 100:.1f}%")
    rsi = _f(sig.get("rsi"), 0.0)
    if rsi > 0:
        bits.append(f"RSI {rsi:.0f}")
    vr = _f(snap.get("vol_ratio"), 0.0)
    if vr > 0:
        bits.append(f"거래량 {vr:.2f}배")
    flags = [fl for fl in (sig.get("flags") or []) if fl in FLAG_KO]
    if flags:
        bits.append(FLAG_KO[flags[0]])
    adj = sig.get("adjustments") or []
    if isinstance(adj, list) and adj:
        top = max(adj, key=lambda a: _f(a.get("points"), 0.0))
        pts = _f(top.get("points"), 0.0)
        if pts > 0 and top.get("note"):
            bits.append(f"{top['note']} +{pts:.0f}")
    return " · ".join(bits) if bits else "점수 상위 후보"


def _row(sig: dict[str, Any], flow: Optional[dict[str, Any]]) -> dict[str, Any]:
    snap = ((sig.get("daily") or {}).get("snapshot") or {}) if isinstance(sig.get("daily"), dict) else {}
    return {
        "ticker": sig.get("ticker"),
        "code": sig.get("code"),
        "name": sig.get("name"),
        "sector": sig.get("sector") or "",
        "price": sig.get("price"),
        "currency": sig.get("currency", "KRW"),
        "price_pct_1d": sig.get("price_pct_1d"),
        "final_score": int(sig.get("final_score") or 0),
        "composite": round(_f(sig.get("composite"), 0.0), 1),
        "rsi": round(_f(sig.get("rsi"), 0.0), 2),
        "atr_ratio": round(_f(snap.get("atr_ratio"), 0.0), 4),
        "vol_ratio": round(_f(snap.get("vol_ratio"), 0.0), 2),
        "gap_open_pct": sig.get("gap_open_pct"),
        "reason": build_reason(sig, flow),
    }


def select_top_picks(
    signals: list[dict[str, Any]],
    *,
    market_key: str = "KR",
    flow_items: Optional[dict[str, dict]] = None,
    market_weak: bool = False,
    limit: Optional[int] = None,
    rules: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """단일 시장(KR|US)의 오늘의 추천 TOP N + 추천 대기(갭 보류) 목록."""
    r = dict(DEFAULT_RULES)
    if isinstance(rules, dict):
        r.update(rules)
    want = int(limit if limit is not None else r.get("limit", 3))
    mk = "US" if str(market_key).upper() == "US" else "KR"
    flow_map = flow_items if isinstance(flow_items, dict) else {}
    excl_flags = set(r.get("exclude_flags") or [])
    min_final = int(r.get("min_final_score", 5))
    min_comp_weak = _f(r.get("weak_market_min_composite"), 78.0)
    gap_guard = _f(r.get("gap_guard_pct"), 2.0)
    sector_cap = max(1, int(r.get("sector_cap", 1)))
    max_rsi = _f(r.get("max_rsi"), 70.0)
    min_vr = _f(r.get("min_vol_ratio"), 0.6)
    max_atr = _f(r.get("max_atr_ratio"), 0.035)

    eligible: list[dict[str, Any]] = []
    waiting: list[dict[str, Any]] = []
    sector_seen: dict[str, int] = {}

    for s in signals or []:
        if not isinstance(s, dict):
            continue
        if str(s.get("market") or "").upper() != mk:
            continue
        if _f(s.get("price"), 0.0) <= 0:
            continue
        snap = ((s.get("daily") or {}).get("snapshot") or {}) if isinstance(s.get("daily"), dict) else {}
        final_score = int(s.get("final_score") or 0)
        comp = _f(s.get("composite"), 0.0)
        rsi = _f(s.get("rsi"), 50.0)
        atr = _f(snap.get("atr_ratio"), 0.0)
        vr = _f(snap.get("vol_ratio"), 0.0)
        flags = set(s.get("flags") or [])

        if final_score < min_final:
            continue
        if market_weak and mk == "KR" and comp < min_comp_weak - 1e-9:
            continue
        if rsi >= max_rsi:
            continue
        if vr > 0 and vr < min_vr:
            continue
        if atr > 0 and atr > max_atr:
            continue
        if flags & excl_flags:
            continue
        gap = s.get("gap_open_pct")
        if (isinstance(gap, (int, float)) and not isinstance(gap, bool) and gap >= gap_guard) or s.get("chase_gap_guard") is True:
            row = _row(s, flow_map.get(str(s.get("code"))))
            row["reason"] = f"갭 +{_f(gap, gap_guard):.1f}% 추격 보류 · " + row["reason"]
            waiting.append(row)
            continue
        eligible.append(s)

    eligible.sort(
        key=lambda s: (
            -_f(s.get("composite"), 0.0),
            -int(_f((flow_map.get(str(s.get("code"))) or {}).get("institution_streak"), 0.0)),
            _f(s.get("rsi"), 50.0),
            str(s.get("ticker") or ""),
        )
    )

    picks: list[dict[str, Any]] = []
    for s in eligible:
        # 섹터 미상 종목은 같은 섹터로 단정할 수 없으므로 종목별 키로 둔다(서로 캡으로 묶이지 않게).
        sec = str(s.get("sector") or "").strip() or f"__unknown__{s.get('ticker') or s.get('code')}"
        if sector_seen.get(sec, 0) >= sector_cap:
            continue
        sector_seen[sec] = sector_seen.get(sec, 0) + 1
        picks.append(_row(s, flow_map.get(str(s.get("code")))))
        if len(picks) >= want:
            break

    return {"picks": picks, "waiting": waiting[:5], "eligible_count": len(eligible)}


def build_top_picks_payload(
    signals: list[dict[str, Any]],
    *,
    flow_items: Optional[dict[str, dict]] = None,
    market_weak_kr: bool = False,
    rules: Optional[dict[str, Any]] = None,
    generated_at: str = "",
) -> dict[str, Any]:
    """market.json 의 top_picks 페이로드(국내/미국 · 규칙 안내 문구 포함)."""
    kr = select_top_picks(signals, market_key="KR", flow_items=flow_items, market_weak=market_weak_kr, rules=rules)
    us = select_top_picks(signals, market_key="US", flow_items=flow_items, market_weak=False, rules=rules)
    r = dict(DEFAULT_RULES)
    if isinstance(rules, dict):
        r.update(rules)
    parts = [
        f"점수 ≥{r['min_final_score']}",
        f"RSI <{r['max_rsi']:.0f}",
        f"거래량 ≥{r['min_vol_ratio']}배",
        f"ATR ≤{r['max_atr_ratio'] * 100:.1f}%",
        "급락·거짓반등·과열 제외",
        "섹터 1종목",
        f"갭 +{r['gap_guard_pct']:.0f}% 이상 보류",
    ]
    note = "추천 엔진 v2: " + " · ".join(parts)
    if market_weak_kr:
        note += " · 약세장(KOSPI 20일선 하회) → 국내 전 종목 -5 보정"
        if _f(r.get("weak_market_min_composite"), 75.0) > 77.5:
            note += f" · 문턱 종합 ≥{_f(r['weak_market_min_composite'], 75.0):.0f}로 상향"
    return {
        "schema": 1,
        "generated_at": generated_at,
        "rule_note": note,
        "market_weak_kr": bool(market_weak_kr),
        "kr": kr["picks"],
        "us": us["picks"],
        "waiting": {"kr": kr["waiting"], "us": us["waiting"]},
        "eligible_count": {"kr": kr["eligible_count"], "us": us["eligible_count"]},
    }
