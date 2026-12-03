"""
core/snapshot.py — GitHub Pages 정적 웹앱용 L1 공개 스냅샷 조립 모듈.

생성 파일:
  - signals.json : 시장 필터 + 종목별 기술적 신호(utils/indicators.py 단일 원본) + watchlist 요약
  - charts.json  : 종목별 1년 일봉 시계열 (Chart.js 오버레이 렌더링용, 콤팩트 포맷)
  - market.json  : 주요 지수·환율·섹터 히트맵·상위 신호 후보
  - sim.json     : 가상 1,000만 원 공개 모의투자 현황·거래내역·자산추이
  - meta.json    : 스키마 버전·생성시각·카운트 (git_sha 제외 — 불필요 커밋 방지)
"""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from core.market import (
    fetch_indices,
    fetch_ohlcv,
    fetch_sectors,
    get_stock_name,
    is_korean_ticker,
    resolve_ticker,
    ticker_code,
    ticker_currency,
    ticker_market,
)
from core.valuation import evaluate_virtual_portfolio, safe_number, to_krw
from utils.indicators import _analyze_index, get_trading_signals

logger = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1
VIRTUAL_INITIAL_CAPITAL = 10_000_000
MAX_SIM_POSITIONS = 5
PER_SIM_POSITION_BUDGET = 1_800_000

# 기본 공개 유니버스 (watchlist 우선 포함 후 아래 순서로 최대 max_tickers 까지 채움)
DEFAULT_UNIVERSE: list[str] = [
    # 국내 대형주 (KOSPI)
    "005930.KS", "000660.KS", "267260.KS", "373220.KS", "207940.KS",
    "005380.KS", "000270.KS", "068270.KS", "035420.KS", "035720.KS",
    "105560.KS", "055550.KS", "034020.KS", "012450.KS", "005490.KS",
    # 국내 코스닥 (KOSDAQ)
    "247540.KQ", "196170.KQ", "086520.KQ",
    # 미국 빅테크 · AI · 반도체
    "NVDA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "AVGO",
    "TSM", "AMD", "PLTR", "ORCL", "NFLX",
    # 미국 헬스케어 · 금융 · 소비재 · 에너지
    "LLY", "JPM", "V", "COST", "BRK-B", "XOM",
]


def now_kst_iso() -> str:
    return datetime.now(KST).replace(microsecond=0).isoformat()


def today_kst_str() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


def sanitize_json(obj: Any) -> Any:
    """NaN/Inf → None, numpy 스칼라 → Python 기본형 재귀 정규화."""
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return f if math.isfinite(f) else None
    if isinstance(obj, dict):
        return {str(k): sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize_json(v) for v in obj]
    return str(obj)


def load_watchlist(watchlist_path: str | Path = "watchlist.json") -> dict:
    """watchlist.json을 읽기 전용으로 파싱합니다 (절대 쓰지 않음)."""
    p = Path(watchlist_path)
    if not p.exists():
        return {"updated_at": None, "watchlist": []}
    try:
        with p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"updated_at": None, "watchlist": []}
        items = data.get("watchlist", [])
        return {
            "updated_at": data.get("updated_at"),
            "watchlist": items if isinstance(items, list) else [],
        }
    except Exception as e:
        logger.warning("Failed to read watchlist.json: %s", e)
        return {"updated_at": None, "watchlist": []}


def load_json_if_exists(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def enrich_watchlist(watchlist_items: list[dict], signals_by_code: dict[str, dict]) -> list[dict]:
    """
    watchlist.json 항목을 그대로 복사하고 신호 요약만 덧붙입니다(원본 파일 수정 금지).

    작업 2 스키마: holding(bool)·tpPrice·slPrice 같은 선택 필드는 손대지 않고 통과시키며,
    1차/2차 매수선·급등·급락 기준(buy1·buy2·surgePct·dropPct)도 그대로 보존합니다.
    """
    enriched_items: list[dict] = []
    for raw_item in watchlist_items or []:
        if not isinstance(raw_item, dict):
            continue
        enriched = dict(raw_item)
        code = str(raw_item.get("code", "")).strip()
        matched = signals_by_code.get(code)
        if matched:
            snap = matched.get("daily", {}).get("snapshot", {})
            enriched.update({
                "ticker": matched["ticker"],
                "price": matched["price"],
                "price_pct_1d": matched["price_pct_1d"],
                "status": matched["status"],
                "color": matched["color"],
                "final_score": matched["final_score"],
                "rsi": matched["rsi"],
                "bb_lower": matched["bb_lower"],
                "bb_upper": matched["bb_upper"],
                "breakout_52w": bool(snap.get("breakout_52w", False)),
            })
        enriched_items.append(enriched)
    return enriched_items


def select_universe(
    watchlist_items: list[dict],
    max_tickers: int = 35,
    custom_codes: Optional[list[str]] = None,
) -> list[dict]:
    """
    감시 종목을 최우선으로 두고 중복 없이 최대 max_tickers 종목 목록을 구성합니다.
    """
    seen: set[str] = set()
    universe: list[dict] = []

    def add_ticker(raw: str, name_override: str = "") -> None:
        if len(universe) >= max_tickers:
            return
        resolved = resolve_ticker(raw)
        if resolved in seen:
            return
        seen.add(resolved)
        universe.append({
            "ticker": resolved,
            "code": ticker_code(resolved),
            "name": get_stock_name(resolved, fallback=name_override),
            "market": ticker_market(resolved),
            "currency": ticker_currency(resolved),
        })

    # 1) custom_codes가 명시되면 watchlist + custom_codes만 사용
    if custom_codes:
        for item in watchlist_items:
            code = str(item.get("code", "")).strip()
            if code:
                add_ticker(code, name_override=str(item.get("name", "")).strip())
        for code in custom_codes:
            if code.strip():
                add_ticker(code.strip())
        return universe

    # 2) 기본 모드: watchlist 최우선 + DEFAULT_UNIVERSE
    for item in watchlist_items:
        code = str(item.get("code", "")).strip()
        if code:
            add_ticker(code, name_override=str(item.get("name", "")).strip())

    for sym in DEFAULT_UNIVERSE:
        add_ticker(sym)

    return universe


def _round_snapshot(snap: dict, is_kr: bool) -> dict:
    """daily.snapshot 수치를 보기 좋고 가볍게 반올림."""
    price_dec = 0 if is_kr else 2
    out: dict[str, Any] = {}
    for k, v in snap.items():
        if isinstance(v, (bool, np.bool_)):
            out[k] = bool(v)
        elif isinstance(v, (int, float, np.integer, np.floating)):
            fv = float(v)
            if not math.isfinite(fv):
                out[k] = None
            elif k in ("price", "bb_upper", "bb_lower", "bb_sma", "atr"):
                out[k] = round(fv, price_dec) if price_dec > 0 else round(fv)
            elif k in ("obv", "obv_ma20"):
                out[k] = round(fv)
            elif k in ("bb_width", "atr_ratio"):
                out[k] = round(fv, 4)
            else:
                out[k] = round(fv, 2)
        else:
            out[k] = v
    return out


def _compact_chart_series(df: pd.DataFrame, is_kr: bool, max_days: int = 252) -> dict:
    """1년 일봉 차트용 콤팩트 시계열(d: YYMMDD, c: 종가)."""
    tail = df.tail(max_days)
    dates = [idx.strftime("%y%m%d") for idx in tail.index]
    closes = [
        int(round(float(v))) if is_kr else round(float(v), 2)
        for v in tail["Close"].values
    ]
    return {"d": dates, "c": closes}


def _market_regime_dict(index_series: dict[str, pd.Series], usdkrw: float) -> dict:
    """signals.json의 market 블록 구성 (KOSPI, KOSDAQ, SPY)."""
    out: dict[str, Any] = {"usdkrw": round(safe_number(usdkrw, 1400.0), 2)}
    for name in ("KOSPI", "KOSDAQ", "SPY"):
        s = index_series.get(name)
        info = _analyze_index(s, name) if s is not None else _analyze_index(None, name)
        out[name] = {
            "trend": info.get("trend", "unknown"),
            "index_rsi": info.get("index_rsi"),
            "index_ma_above": info.get("index_ma_above"),
            "description": info.get("description", ""),
        }
    return out


def _update_virtual_sim(
    signals_list: list[dict],
    prev_sim: Optional[dict],
    usdkrw: float,
    generated_at: str,
) -> dict:
    """
    가상 1,000만 원 공개 모의투자 스냅샷 정산 (L1 전용).
    - 직전 sim.json이 있으면 보유 포지션을 최신가로 평가하고 신호 기반 가상 매매 수행.
    - 최초 실행 시 상위 매수 신호 종목으로 초기 가상 포트폴리오 구성.
    """
    today = today_kst_str()
    sig_by_ticker = {s["ticker"]: s for s in signals_list}
    price_map = {s["ticker"]: safe_number(s.get("price")) for s in signals_list if s.get("price")}

    if prev_sim and prev_sim.get("virtual") is True:
        sim_cash = safe_number(prev_sim.get("sim_cash_krw"), VIRTUAL_INITIAL_CAPITAL)
        positions = [dict(p) for p in prev_sim.get("positions", [])]
        trades = list(prev_sim.get("trades", []))
        equity_curve = list(prev_sim.get("equity_curve", []))
        initial_cap = safe_number(prev_sim.get("initial_capital_krw"), VIRTUAL_INITIAL_CAPITAL)
    else:
        sim_cash = float(VIRTUAL_INITIAL_CAPITAL)
        positions = []
        trades = []
        equity_curve = []
        initial_cap = float(VIRTUAL_INITIAL_CAPITAL)

    # 1) 기존 보유 포지션 매도 조건 점검 (신호 <= -5 또는 손절 <= -7% 또는 익절 >= +15%)
    kept_positions: list[dict] = []
    for pos in positions:
        t = pos["ticker"]
        cur_p = price_map.get(t, safe_number(pos.get("current_price"), pos.get("avg_price", 0)))
        avg_p = safe_number(pos.get("avg_price"), cur_p)
        ret_pct = ((cur_p / avg_p) - 1.0) * 100.0 if avg_p > 0 else 0.0
        sig = sig_by_ticker.get(t)
        score = sig.get("final_score", 0) if sig else 0

        sell_reason = ""
        if score <= -5:
            sell_reason = f"매도 신호 (점수 {score})"
        elif ret_pct <= -7.0:
            sell_reason = f"손절 라인 ({ret_pct:+.1f}%)"
        elif ret_pct >= 15.0:
            sell_reason = f"목표 익절 ({ret_pct:+.1f}%)"

        if sell_reason and cur_p > 0:
            proceeds_krw = to_krw(safe_number(pos.get("shares")) * cur_p, pos.get("currency", "KRW"), usdkrw)
            sim_cash += proceeds_krw
            trades.insert(0, {
                "date": today,
                "action": "SELL",
                "ticker": t,
                "name": pos.get("name", t),
                "currency": pos.get("currency", "KRW"),
                "shares": pos.get("shares", 0),
                "price": round(cur_p, 0 if pos.get("currency") == "KRW" else 2),
                "amount_krw": round(proceeds_krw),
                "return_pct": round(ret_pct, 2),
                "reason": sell_reason,
            })
        else:
            kept_positions.append(pos)

    positions = kept_positions
    held_tickers = {p["ticker"] for p in positions}

    # 2) 신규 가상 매수 (초기 시드 또는 여력 있을 때 상위 점수 종목 편입)
    is_cold_start = len(positions) == 0 and len(trades) == 0
    min_score_entry = 1 if is_cold_start else 5
    candidates = [
        s for s in signals_list
        if s["ticker"] not in held_tickers
        and s.get("price") and s["price"] > 0
        and s.get("final_score", 0) >= min_score_entry
    ]
    candidates.sort(key=lambda s: (s.get("final_score", 0), -(s.get("rsi") or 50)), reverse=True)

    # 콜드 스타트인데 전부 0 이하인 하락장이라면 상위 3개 종목으로 최소 시드
    if is_cold_start and not candidates:
        candidates = sorted(
            [s for s in signals_list if s.get("price") and s["price"] > 0],
            key=lambda s: s.get("final_score", 0),
            reverse=True,
        )[:3]

    for cand in candidates:
        if len(positions) >= MAX_SIM_POSITIONS or sim_cash < 400_000:
            break
        t = cand["ticker"]
        cur_p = safe_number(cand["price"])
        currency = cand.get("currency", "KRW")
        unit_krw = to_krw(cur_p, currency, usdkrw)
        if unit_krw <= 0:
            continue
        budget = min(PER_SIM_POSITION_BUDGET, sim_cash)
        shares = int(budget // unit_krw)
        if shares <= 0:
            continue
        spent_krw = shares * unit_krw
        sim_cash -= spent_krw
        positions.append({
            "ticker": t,
            "code": cand.get("code", ticker_code(t)),
            "name": cand.get("name", t),
            "market": cand.get("market", "KR"),
            "currency": currency,
            "shares": shares,
            "avg_price": round(cur_p, 0 if currency == "KRW" else 2),
            "current_price": round(cur_p, 0 if currency == "KRW" else 2),
            "entry_date": today,
        })
        held_tickers.add(t)
        trades.insert(0, {
            "date": today,
            "action": "BUY",
            "ticker": t,
            "name": cand.get("name", t),
            "currency": currency,
            "shares": shares,
            "price": round(cur_p, 0 if currency == "KRW" else 2),
            "amount_krw": round(spent_krw),
            "return_pct": 0.0,
            "reason": f"신호 편입 (점수 {cand.get('final_score', 0)}, {cand.get('status', '')})",
        })

    # 3) 최종 평가 및 에쿼티 커브 갱신
    evaluated = evaluate_virtual_portfolio(
        positions=positions,
        sim_cash_krw=sim_cash,
        initial_capital_krw=initial_cap,
        price_map=price_map,
        usdkrw=usdkrw,
    )

    curve_point = {
        "date": today,
        "sim_total_krw": evaluated["sim_total_krw"],
        "return_pct": evaluated["return_pct"],
    }
    if equity_curve and equity_curve[-1].get("date") == today:
        equity_curve[-1] = curve_point
    else:
        equity_curve.append(curve_point)
    equity_curve = equity_curve[-90:]

    return sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "virtual": True,
        "note": "가상 1,000만 원 공개 모의투자 스냅샷 (실계좌 아님)",
        "usdkrw": round(safe_number(usdkrw, 1400.0), 2),
        **evaluated,
        "trades": trades[:30],
        "equity_curve": equity_curve,
    })


def build_all_snapshots(
    out_dir: str | Path,
    watchlist_path: str | Path = "watchlist.json",
    max_tickers: int = 35,
    custom_codes: Optional[list[str]] = None,
    cache_dir: Optional[str] = "cache",
    ttl_sec: int = 600,
) -> dict[str, dict]:
    """
    모든 공개 스냅샷 페이로드(signals, charts, market, sim, meta)를 생성해 반환합니다.
    개별 종목 실패 시 직전 스냅샷의 해당 종목 항목을 보존합니다.
    """
    out_path = Path(out_dir)
    generated_at = now_kst_iso()

    prev_signals_doc = load_json_if_exists(out_path / "signals.json") or {}
    prev_charts_doc = load_json_if_exists(out_path / "charts.json") or {}
    prev_market_doc = load_json_if_exists(out_path / "market.json") or {}
    prev_sim_doc = load_json_if_exists(out_path / "sim.json")

    prev_signals_map = {
        item["ticker"]: item
        for item in prev_signals_doc.get("signals", [])
        if isinstance(item, dict) and "ticker" in item
    }
    prev_charts_map = prev_charts_doc.get("tickers", {}) if isinstance(prev_charts_doc.get("tickers"), dict) else {}

    wl_doc = load_watchlist(watchlist_path)
    wl_items = wl_doc["watchlist"]

    # 1) 지수 · 환율 · 섹터 조회
    indices_summary, index_series, usdkrw = fetch_indices(cache_dir=cache_dir, ttl_sec=ttl_sec)
    if not indices_summary and prev_market_doc.get("indices"):
        logger.warning("Using previous market indices due to empty fetch.")
        indices_summary = prev_market_doc["indices"]
        usdkrw = safe_number(prev_market_doc.get("usdkrw"), usdkrw)

    market_regimes = _market_regime_dict(index_series, usdkrw)
    spy_series = index_series.get("SPY")
    sectors = fetch_sectors()
    if not sectors["us"] and not sectors["kr"] and prev_market_doc.get("sectors"):
        sectors = prev_market_doc["sectors"]

    # 2) 종목 유니버스 분석 (utils/indicators.py 단일 기준)
    universe = select_universe(wl_items, max_tickers=max_tickers, custom_codes=custom_codes)
    signals_list: list[dict] = []
    charts_map: dict[str, dict] = {}
    fresh_count = 0

    for item in universe:
        t = item["ticker"]
        is_kr = is_korean_ticker(t)
        try:
            df = fetch_ohlcv(t, period="2y", cache_dir=cache_dir, ttl_sec=ttl_sec)
            if df.empty or len(df) < 60:
                raise ValueError(f"insufficient rows ({len(df)})")

            prices = df["Close"]
            volumes = df["Volume"] if "Volume" in df.columns else None
            sig = get_trading_signals(prices, volumes, spy_series, ticker=t)

            daily = sig.get("daily", {})
            weekly = sig.get("weekly", {})
            raw_snap = daily.get("snapshot", {})
            snap = _round_snapshot(raw_snap, is_kr=is_kr)

            price_dec = 0 if is_kr else 2
            price_val = snap.get("price")
            if price_val is None:
                price_val = round(float(prices.iloc[-1]), price_dec) if price_dec > 0 else round(float(prices.iloc[-1]))

            entry = {
                "ticker": t,
                "code": item["code"],
                "name": item["name"],
                "market": item["market"],
                "currency": item["currency"],
                "price": price_val,
                "price_pct_1d": snap.get("price_pct_1d", 0.0),
                "status": sig.get("status", "관망 (중립)"),
                "color": sig.get("color", "gray"),
                "final_score": int(sig.get("final_score", 0)),
                "tf_agreement": sig.get("tf_agreement", "N/A"),
                "rsi": round(safe_number(sig.get("rsi")), 2),
                "macd": round(safe_number(sig.get("macd")), 2),
                "bb_upper": round(safe_number(sig.get("bb_upper")), price_dec) if price_dec > 0 else round(safe_number(sig.get("bb_upper"))),
                "bb_lower": round(safe_number(sig.get("bb_lower")), price_dec) if price_dec > 0 else round(safe_number(sig.get("bb_lower"))),
                "daily": {
                    "score": int(daily.get("score", 0)),
                    "valid": bool(daily.get("valid", False)),
                    "snapshot": snap,
                },
                "weekly": {
                    "valid": bool(weekly.get("valid", False)),
                    "score": int(weekly.get("score", 0)),
                },
                "signals": list(sig.get("signals", [])),
            }
            signals_list.append(entry)
            charts_map[t] = _compact_chart_series(df, is_kr=is_kr, max_days=252)
            fresh_count += 1
        except Exception as e:
            logger.warning("Ticker analysis failed (%s): %s", t, e)
            if t in prev_signals_map:
                signals_list.append(prev_signals_map[t])
                if t in prev_charts_map:
                    charts_map[t] = prev_charts_map[t]

    if fresh_count == 0 and prev_signals_doc.get("signals"):
        raise RuntimeError("모든 종목 시세 조회에 실패하여 직전 스냅샷을 유지합니다.")

    # 3) watchlist.json 항목 그대로 복사 + 신호 요약 덧붙임 (원본 파일 수정 금지)
    sig_by_code = {s["code"]: s for s in signals_list}
    watchlist_enriched = enrich_watchlist(wl_items, sig_by_code)

    # 4) 최종 페이로드 5종 조립
    signals_payload = sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "market": market_regimes,
        "signals": signals_list,
        "watchlist": watchlist_enriched,
    })

    charts_payload = sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "tickers": charts_map,
    })

    top_candidates = sorted(
        signals_list,
        key=lambda s: (s.get("final_score", 0), -(s.get("rsi") or 50)),
        reverse=True,
    )[:10]
    top_compact = [
        {
            "ticker": s["ticker"],
            "code": s["code"],
            "name": s["name"],
            "market": s["market"],
            "currency": s["currency"],
            "price": s["price"],
            "price_pct_1d": s["price_pct_1d"],
            "final_score": s["final_score"],
            "status": s["status"],
            "color": s["color"],
            "rsi": s["rsi"],
        }
        for s in top_candidates
    ]

    market_payload = sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "usdkrw": round(safe_number(usdkrw, 1400.0), 2),
        "indices": indices_summary,
        "regimes": market_regimes,
        "sectors": sectors,
        "top_candidates": top_compact,
    })

    sim_payload = _update_virtual_sim(
        signals_list=signals_list,
        prev_sim=prev_sim_doc,
        usdkrw=usdkrw,
        generated_at=generated_at,
    )

    meta_payload = sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "watchlist_updated_at": wl_doc.get("updated_at"),
        "counts": {
            "signals": len(signals_list),
            "watchlist": len(watchlist_enriched),
            "charts": len(charts_map),
            "indices": len(indices_summary),
            "us_sectors": len(sectors.get("us", [])),
            "kr_sectors": len(sectors.get("kr", [])),
            "sim_positions": len(sim_payload.get("positions", [])),
        },
        "files": ["meta.json", "market.json", "signals.json", "charts.json", "sim.json"],
    })

    return {
        "signals.json": signals_payload,
        "charts.json": charts_payload,
        "market.json": market_payload,
        "sim.json": sim_payload,
        "meta.json": meta_payload,
    }
