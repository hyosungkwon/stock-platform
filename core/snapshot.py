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
    fetch_ohlcv_batch,
    US_SECTOR_ETFS,
    fetch_indices,
    fetch_ohlcv,
    fetch_sectors,
    get_stock_name,
    get_ticker_sector,
    is_korean_ticker,
    resolve_ticker,
    ticker_code,
    ticker_currency,
    ticker_market,
)
from core.factors import load_score_model
from core.journal import build_sim_journal
from core.montecarlo import build_montecarlo_report
from core.news import enrich_details_with_news
from core.orders import MAX_ORDERS, ORDER_SCHEMA, apply_manual_orders, load_orders_doc
from core.risk import build_risk_report
from core.rsi2 import build_rsi2_signals
from core.signal_perf import build_signal_performance
from core.dart import classify_recent_disclosures
from core.investor_flow import load_holidays, is_trading_day as _is_trading_day
from core.recommend import build_top_picks_payload
from core.valuation import evaluate_virtual_portfolio, safe_number, to_krw
from utils.indicators import _analyze_index, get_trading_signals

logger = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1
SIM_VERSION = 2
VIRTUAL_INITIAL_CAPITAL = 10_000_000
MAX_SIM_POSITIONS = 5
PER_SIM_POSITION_BUDGET = 1_800_000

SIM_DEFAULTS: dict[str, Any] = {
    "initial_capital_krw": VIRTUAL_INITIAL_CAPITAL,
    "max_positions": MAX_SIM_POSITIONS,
    "position_weight_pct": 18.0,
    "min_cash_krw": 400_000,
    "max_order_krw": 3_000_000,
    "buy_score": 5,
    "cold_start_buy_score": 1,
    "sell_score": -5,
    "take_profit_pct": 15.0,
    "stop_loss_pct": -7.0,
    "trailing_stop_pct": 6.0,      # 3A(2026-12-31): 고점 대비 -6% 트레일링(고점 수익 +6% 이상일 때 가동)
    "min_rr": 1.0,                 # 3A: 손익비 1.0 미만 신규 진입 금지
    "max_rsi": 70.0,               # 3A: RSI 70 이상 과열 신규 진입 보류
    "max_gap_open_pct": 2.0,       # 3A: 시초 갭 +2% 이상 추격 진입 보류
    "reset_token": "",
    "fee_policy": {
        "buy_bps": 1.5,
        "sell_bps": 1.5,
        "tax_bps_kr": 20.0,
        "tax_bps_us": 0.0,
        "note": "토스증권 KRX 정규장 기준(원 미만 절사)",
    },
}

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


UNIVERSE_PATH = "universe.json"


def load_universe(path: str | Path = UNIVERSE_PATH) -> Optional[dict]:
    """universe.json(분석 유니버스) 로드 — 없으면 None(레거시 DEFAULT_UNIVERSE 사용)."""
    p = Path(path)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning("universe.json 파싱 실패(무시): %s", e)
        return None
    items = [
        {"symbol": str(t.get("symbol", "")).strip(), "name": str(t.get("name", "")).strip(),
         "sector": str(t.get("sector", "")).strip()}
        for t in (data.get("tickers") or [])
        if isinstance(t, dict) and str(t.get("symbol", "")).strip()
    ]
    if not items:
        return None
    try:
        cap = int(data.get("max_tickers") or len(items))
    except Exception:  # noqa: BLE001
        cap = len(items)
    return {"max_tickers": max(1, cap), "tickers": items}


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


def enrich_watchlist(
    watchlist_items: list[dict],
    signals_by_code: dict[str, dict],
    bt_tickers: Optional[dict[str, dict]] = None,
) -> list[dict]:
    """
    watchlist.json 항목을 그대로 복사하고 신호 요약만 덧붙입니다(원본 파일 수정 금지).

    작업 2 스키마: holding(bool)·tpPrice·slPrice 같은 선택 필드는 손대지 않고 통과시키며,
    1차/2차 매수선·급등·급락 기준(buy1·buy2·surgePct·dropPct)도 그대로 보존합니다.
    Phase 7.3: backtest_strategies.json이 있으면 suggested_* 키만 덧붙입니다.
    """
    enriched_items: list[dict] = []
    for raw_item in watchlist_items or []:
        if not isinstance(raw_item, dict):
            continue
        enriched = dict(raw_item)
        code = str(raw_item.get("code", "")).strip()
        matched = signals_by_code.get(code)
        if matched:
            snap = matched.get("daily", {}).get("snapshot", {}) if isinstance(matched.get("daily"), dict) else {}
            enriched.update({
                "ticker": matched["ticker"],
                "price": matched["price"],
                "price_pct_1d": matched["price_pct_1d"],
                "status": matched["status"],
                "color": matched["color"],
                "final_score": matched["final_score"],
                "rsi": matched["rsi"],
                "bb_lower": matched.get("bb_lower", (snap or {}).get("bb_lower")),
                "bb_upper": matched.get("bb_upper", (snap or {}).get("bb_upper")),
                "breakout_52w": bool(matched.get("breakout_52w", snap.get("breakout_52w", False))),
            })
            bt_item = (bt_tickers or {}).get(matched["ticker"])
            rec = (bt_item or {}).get("recommended") if isinstance(bt_item, dict) else None
            if isinstance(rec, dict) and rec.get("buy1") and rec.get("buy2"):
                enriched.update({
                    "suggested_buy1": rec["buy1"],
                    "suggested_buy2": rec["buy2"],
                    "suggested_tp_pct": rec.get("tp_pct"),
                    "suggested_sl_pct": rec.get("sl_pct"),
                    "suggest_basis": rec.get("basis", ""),
                })
        enriched_items.append(enriched)
    return enriched_items


def select_universe(
    watchlist_items: list[dict],
    max_tickers: int = 35,
    custom_codes: Optional[list[str]] = None,
    universe_items: Optional[list[dict]] = None,
) -> list[dict]:
    """
    감시 종목을 최우선으로 두고 중복 없이 최대 max_tickers 종목 목록을 구성합니다.
    `universe_items`(universe.json)가 있으면 DEFAULT_UNIVERSE 대신 그 순서를 사용합니다.
    """
    seen: set[str] = set()
    universe: list[dict] = []

    def add_ticker(raw: str, name_override: str = "", sector_override: str = "") -> None:
        if len(universe) >= max_tickers:
            return
        resolved = resolve_ticker(raw)
        if resolved in seen:
            # P2 수정(2027-01-01): 감시 종목이 먼저 추가되면 같은 종목의 universe.json 섹터가 버려졌다.
            #   먼저 들어간 항목의 섹터가 비어 있으면 나중에 온 섹터로 채운다(섹터 캡이 '기타'로 뭉치지 않게).
            if sector_override:
                for u in universe:
                    if u["ticker"] == resolved and not u.get("sector"):
                        u["sector"] = sector_override
            return
        seen.add(resolved)
        universe.append({
            "ticker": resolved,
            "code": ticker_code(resolved),
            "name": get_stock_name(resolved, fallback=name_override),
            "market": ticker_market(resolved),
            "currency": ticker_currency(resolved),
            "sector": sector_override or (get_ticker_sector(resolved) or ""),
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

    if universe_items:
        for item in universe_items:
            add_ticker(item.get("symbol", ""), str(item.get("name") or ""), str(item.get("sector") or ""))
    else:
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


def load_sim_config(path: str | Path = "sim_config.json") -> dict[str, Any]:
    """모의투자 전략 설정 파일(sim_config.json)을 읽고 기본값과 안전하게 병합합니다."""
    cfg: dict[str, Any] = {
        **SIM_DEFAULTS,
        "fee_policy": dict(SIM_DEFAULTS["fee_policy"]),
    }
    p = Path(path)
    if not p.exists():
        return cfg
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            logger.warning("sim_config.json 최상위가 dict가 아니므로 기본값을 사용합니다.")
            return cfg
    except Exception as e:
        logger.warning("sim_config.json 읽기 실패 (%s) — 기본값 사용", e)
        return cfg

    numeric_bounds: dict[str, tuple[type, float, float]] = {
        "initial_capital_krw": (int, 100_000, 10_000_000_000),
        "max_positions": (int, 1, 20),
        "position_weight_pct": (float, 1.0, 100.0),
        "min_cash_krw": (int, 0, 1_000_000_000),
        "max_order_krw": (int, 0, 10_000_000_000),
        "buy_score": (int, -10, 10),
        "cold_start_buy_score": (int, -10, 10),
        "sell_score": (int, -10, 10),
        "take_profit_pct": (float, 0.5, 500.0),
        "stop_loss_pct": (float, -95.0, -0.5),
        "trailing_stop_pct": (float, 0.0, 50.0),
        "min_rr": (float, 0.0, 10.0),
        "max_rsi": (float, 0.0, 100.0),
        "max_gap_open_pct": (float, 0.0, 30.0),
    }
    for key, (caster, lo, hi) in numeric_bounds.items():
        if key not in raw or raw[key] is None:
            continue
        try:
            val = raw[key]
            if isinstance(val, bool):
                raise ValueError("bool not allowed")
            num = float(val)
            if not math.isfinite(num) or num < lo or num > hi:
                raise ValueError(f"out of range [{lo}, {hi}]")
            cfg[key] = caster(round(num)) if caster is int else float(num)
        except Exception as e:
            logger.warning("sim_config.%s 잘못된 값(%r): %s — 기본값 유지", key, raw[key], e)

    if "reset_token" in raw and raw["reset_token"] is not None:
        cfg["reset_token"] = str(raw["reset_token"]).strip()

    raw_fee = raw.get("fee_policy")
    if isinstance(raw_fee, dict):
        fee_out = dict(cfg["fee_policy"])
        for fk in ("buy_bps", "sell_bps", "tax_bps_kr", "tax_bps_us"):
            if fk in raw_fee and raw_fee[fk] is not None and not isinstance(raw_fee[fk], bool):
                try:
                    fv = float(raw_fee[fk])
                    if math.isfinite(fv) and 0.0 <= fv <= 500.0:
                        fee_out[fk] = fv
                    else:
                        logger.warning("sim_config.fee_policy.%s 범위 초과: %r", fk, raw_fee[fk])
                except (TypeError, ValueError):
                    logger.warning("sim_config.fee_policy.%s 숫자 아님: %r", fk, raw_fee[fk])
        if isinstance(raw_fee.get("note"), str) and raw_fee["note"].strip():
            fee_out["note"] = raw_fee["note"].strip()
        cfg["fee_policy"] = fee_out

    return cfg


def _merge_sim_config(sim_config: Optional[dict[str, Any]]) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        **SIM_DEFAULTS,
        "fee_policy": dict(SIM_DEFAULTS["fee_policy"]),
    }
    if not isinstance(sim_config, dict):
        return cfg
    for k, v in sim_config.items():
        if k == "fee_policy" and isinstance(v, dict):
            cfg["fee_policy"] = {**cfg["fee_policy"], **v}
        elif k in cfg and v is not None:
            cfg[k] = v
    return cfg


def _calc_hold_days(entry_date: str, today: str) -> int:
    try:
        d0 = datetime.strptime(str(entry_date)[:10], "%Y-%m-%d").date()
        d1 = datetime.strptime(str(today)[:10], "%Y-%m-%d").date()
        return max(0, (d1 - d0).days)
    except Exception:
        return 0


def _build_strategy_meta(cfg: dict[str, Any], universe_count: int) -> dict[str, Any]:
    buy_score = int(cfg["buy_score"])
    sell_score = int(cfg["sell_score"])
    stop_loss = float(cfg["stop_loss_pct"])
    take_profit = float(cfg["take_profit_pct"])
    trailing = float(cfg["trailing_stop_pct"])
    min_rr = float(cfg["min_rr"])
    max_rsi = float(cfg.get("max_rsi", 0.0) or 0.0)
    max_gap = float(cfg.get("max_gap_open_pct", 0.0) or 0.0)

    buy_rules = [{"code": "ENTRY_SCORE", "label": f"종합 점수 ≥ {buy_score}", "value": buy_score}]
    if min_rr > 0:
        buy_rules.append({"code": "ENTRY_RR", "label": f"손익비(보상÷위험) ≥ {min_rr:.1f}", "value": round(min_rr, 2)})
    if max_rsi > 0:
        buy_rules.append({"code": "ENTRY_RSI_GUARD", "label": f"RSI < {max_rsi:.0f} (과열 제외)", "value": round(max_rsi, 1)})
    if max_gap > 0:
        buy_rules.append({"code": "ENTRY_GAP_WAIT", "label": f"시초 갭 +{max_gap:.1f}% 이상 보류", "value": round(max_gap, 1)})

    sell_rules = [
        {"code": "EXIT_SCORE", "label": f"종합 점수 ≤ {sell_score}", "value": sell_score},
        {"code": "EXIT_STOP", "label": f"손절 {stop_loss:+.1f}%", "value": round(stop_loss, 2)},
        {"code": "EXIT_TAKE", "label": f"익절 {take_profit:+.1f}%", "value": round(take_profit, 2)},
        {
            "code": "EXIT_TRAILING",
            "label": (
                f"트레일링 스톱 고점 대비 -{trailing:.1f}% (고점 수익 +{trailing:.1f}% 이상 가동)"
                if trailing > 0 else "트레일링 스톱 미사용"
            ),
            "value": round(trailing, 2),
        },
    ]

    return {
        "name": "신호 편입 기본 전략",
        "universe": f"signals.json {universe_count}종목",
        "initial_capital_krw": int(cfg["initial_capital_krw"]),
        "max_positions": int(cfg["max_positions"]),
        "position_weight_pct": round(float(cfg["position_weight_pct"]), 1),
        "min_cash_krw": int(cfg["min_cash_krw"]),
        "max_order_krw": int(cfg.get("max_order_krw", 0)),
        "min_rr": round(min_rr, 2),
        "buy": buy_rules,
        "sell": sell_rules,
        "fee_policy": dict(cfg["fee_policy"]),
    }


def _compute_sim_stats(trades: list[dict], equity_curve: list[dict]) -> dict[str, Any]:
    sells = [t for t in trades if t.get("action") == "SELL"]
    closed_trades = len(sells)

    if closed_trades > 0:
        wins = sum(
            1 for t in sells
            if (t.get("net_pnl_krw") is not None and float(t["net_pnl_krw"]) > 0)
            or (t.get("net_pnl_krw") is None and float(t.get("return_pct", 0)) > 0)
        )
        win_rate_pct: Optional[float] = round((wins / closed_trades) * 100.0, 1)
        hold_vals = [int(t["hold_days"]) for t in sells if isinstance(t.get("hold_days"), (int, float))]
        avg_hold_days: Optional[float] = round(sum(hold_vals) / len(hold_vals), 1) if hold_vals else None
        realized_pnl_krw = round(sum(safe_number(t.get("net_pnl_krw"), 0.0) for t in sells))
        rets = [safe_number(t.get("return_pct"), 0.0) for t in sells]
        best_pct: Optional[float] = round(max(rets), 2) if rets else None
        worst_pct: Optional[float] = round(min(rets), 2) if rets else None
    else:
        win_rate_pct = None
        avg_hold_days = None
        realized_pnl_krw = 0
        best_pct = None
        worst_pct = None

    mdd_pct = 0.0
    peak = 0.0
    for pt in equity_curve:
        tot = safe_number(pt.get("sim_total_krw"), 0.0)
        if tot > peak:
            peak = tot
        if peak > 0:
            dd = ((tot / peak) - 1.0) * 100.0
            if dd < mdd_pct:
                mdd_pct = dd

    return {
        "closed_trades": closed_trades,
        "win_rate_pct": win_rate_pct,
        "avg_hold_days": avg_hold_days,
        "realized_pnl_krw": realized_pnl_krw,
        "best_pct": best_pct,
        "worst_pct": worst_pct,
        "mdd_pct": round(mdd_pct, 2),
    }


def _trade_signal_snapshot(sig: Optional[dict]) -> Optional[dict]:
    if not isinstance(sig, dict):
        return None
    snap = {
        "final_score": int(sig.get("final_score", 0)),
        "rsi": round(safe_number(sig.get("rsi")), 2) if sig.get("rsi") is not None else None,
        "status": str(sig.get("status", "")),
    }
    if sig.get("composite") is not None:
        snap["composite"] = round(safe_number(sig.get("composite")), 1)
    return snap


def _format_top_factors_suffix(sig: Optional[dict]) -> str:
    if not isinstance(sig, dict):
        return ""
    factors = sig.get("factors")
    if not isinstance(factors, dict) or not factors:
        return ""
    label_map = {
        "trend": "추세",
        "volume": "거래량",
        "rs": "상대강도",
        "rr": "손익비",
        "momentum": "모멘텀",
        "risk": "리스크",
    }
    ranked = sorted(
        [(k, safe_number(v.get("score"), 0.0)) for k, v in factors.items() if isinstance(v, dict)],
        key=lambda x: x[1],
        reverse=True,
    )[:2]
    if not ranked:
        return ""
    parts = "·".join(f"{label_map.get(k, k)} {round(sc)}" for k, sc in ranked)
    comp = sig.get("composite")
    rr = (sig.get("entry_plan") or {}).get("rr") or (sig.get("risk_reward") or {}).get("rr")
    prefix = f"종합 {safe_number(comp):.1f}({parts})" if comp is not None else f"({parts})"
    return f"{prefix} · 손익비 {safe_number(rr):.1f}" if rr is not None else prefix


def _build_sim_history(
    sim_payload: dict,
    prev_history: Optional[dict],
    usdkrw: float,
    generated_at: str,
    reset_triggered: bool = False,
) -> dict:
    """일별 총자산 · 실현/평가손익 항등식 이력(docs/data/sim_history.json, 최대 250거래일)."""
    today = str(generated_at)[:10] if generated_at and len(str(generated_at)) >= 10 else today_kst_str()
    init_cap = round(safe_number(sim_payload.get("initial_capital_krw"), VIRTUAL_INITIAL_CAPITAL))
    sim_total = round(safe_number(sim_payload.get("sim_total_krw"), init_cap))
    sim_cash = round(safe_number(sim_payload.get("sim_cash_krw"), 0.0))
    sim_stock = round(safe_number(sim_payload.get("sim_stock_krw"), 0.0))
    return_pct = round(safe_number(sim_payload.get("return_pct"), 0.0), 2)
    positions = sim_payload.get("positions") or []
    sim_stats = sim_payload.get("stats") or {}
    closed_trades = int(safe_number(sim_stats.get("closed_trades_total"), sim_stats.get("closed_trades", 0)))

    # 손익 분해(P0-4): 실현손익은 **거래 원장(매도 net_pnl_krw 합계)** 으로 계산한다.
    # 예전에는 realized = (총자산 - 초기자본) - 평가손익 으로 역산했는데, 그러면 환율 변동·
    # 반올림 오차가 실현손익에 섞여 화면의 거래 원장 합계(+258,105원)와 다른 값(+261,314원)이
    # 같은 화면에 나왔다. 이제 실현=원장 합계, 평가=보유 포지션 평가차, 나머지는 기타(잔차)로
    # 나눠 항등식을 유지한다.
    unrealized_pnl = 0
    for p in positions:
        if not isinstance(p, dict):
            continue
        eval_krw = round(safe_number(p.get("eval_krw"), 0.0))
        shares = safe_number(p.get("shares"), 0.0)
        avg_p = safe_number(p.get("avg_price"), 0.0)
        currency = str(p.get("currency") or "KRW")
        basis_krw = round(to_krw(shares * avg_p, currency, usdkrw))
        entry_fee = int(safe_number(p.get("entry_fee_krw"), 0))
        unrealized_pnl += (eval_krw - basis_krw - entry_fee)
    sells = [
        t for t in (sim_payload.get("trades") or [])
        if isinstance(t, dict) and t.get("action") == "SELL"
    ]
    realized_window = round(sum(safe_number(t.get("net_pnl_krw"), 0.0) for t in sells)) if sells else 0
    # 실현손익은 **전체 원장 누적**(stats.realized_pnl_krw_total)을 쓴다. 스냅샷 trades 는
    # 최근 60건만 남으므로 청산이 60건을 넘으면 창 합계(realized_window)로는 모자란다.
    # 누적 필드가 없는 옛 스냅샷에서는 창 합계로 되돌아간다.
    realized_pnl = round(safe_number(sim_stats.get("realized_pnl_krw_total"), realized_window))
    # 잔차: 총자산 - 초기자본 - 실현(누적) - 평가. 환율(usdkrw) 변동·원 미만 반올림 몫이다.
    other_pnl = (sim_total - init_cap) - realized_pnl - unrealized_pnl

    today_pt = {
        "date": today,
        "sim_total_krw": sim_total,
        "return_pct": return_pct,
        "realized_pnl_krw": realized_pnl,
        "unrealized_pnl_krw": unrealized_pnl,
        "other_pnl_krw": other_pnl,
        "sim_cash_krw": sim_cash,
        "sim_stock_krw": sim_stock,
        "positions": len(positions),
        "closed_trades": closed_trades,
    }

    by_date: dict[str, dict] = {}
    if not reset_triggered:
        if isinstance(prev_history, dict) and isinstance(prev_history.get("points"), list):
            for pt in prev_history["points"]:
                if isinstance(pt, dict) and isinstance(pt.get("date"), str) and len(pt["date"]) == 10:
                    keep = dict(pt)
                    keep.setdefault("other_pnl_krw", 0)
                    by_date[pt["date"]] = keep
        else:
            # 최초 생성 시 기존 equity_curve 의 이전 날짜를 이관
            for pt in sim_payload.get("equity_curve") or []:
                if isinstance(pt, dict) and isinstance(pt.get("date"), str) and len(pt["date"]) == 10 and pt["date"] != today:
                    pt_tot = round(safe_number(pt.get("sim_total_krw"), init_cap))
                    by_date[pt["date"]] = {
                        "date": pt["date"],
                        "sim_total_krw": pt_tot,
                        "return_pct": round(safe_number(pt.get("return_pct"), 0.0), 2),
                        "realized_pnl_krw": 0,
                        "unrealized_pnl_krw": pt_tot - init_cap,
                        "sim_cash_krw": 0,
                        "sim_stock_krw": pt_tot,
                        "positions": 0,
                        "closed_trades": 0,
                    }

    by_date[today] = today_pt
    points = [by_date[d] for d in sorted(by_date.keys())][-250:]

    return sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "initial_capital_krw": init_cap,
        "points": points,
    })


def _merge_orders_log(
    prev_log: Optional[dict],
    applied: list[dict],
    rejected: list[dict],
    ids_marked: list[str],
    generated_at: str,
) -> dict:
    """sim_orders_log.json 누적 병합 (results 최신 20건, processed_ids 최근 200개)."""
    prev_ids: list[str] = []
    prev_results: list[dict] = []
    if isinstance(prev_log, dict):
        if isinstance(prev_log.get("processed_ids"), list):
            prev_ids = [str(x) for x in prev_log["processed_ids"] if isinstance(x, str)]
        if isinstance(prev_log.get("results"), list):
            prev_results = [dict(r) for r in prev_log["results"] if isinstance(r, dict)]

    # processed_ids: 순서 보존 중복 제거 후 최근 200개
    id_list = list(prev_ids)
    seen_id = set(id_list)
    for oid in ids_marked:
        if oid and oid not in seen_id:
            id_list.append(oid)
            seen_id.add(oid)
    id_list = id_list[-MAX_ORDERS:]

    # results: 신규 결과(최신 먼저)로 같은 id 덮어쓰기 후 최근 20건
    new_results = list(reversed(applied + rejected))
    by_id: dict[str, dict] = {}
    ordered_results: list[dict] = []
    for item in new_results + prev_results:
        oid = str(item.get("id") or "")
        if oid:
            if oid in by_id:
                continue
            by_id[oid] = item
        ordered_results.append(item)

    return sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "processed_ids": id_list,
        "results": ordered_results[:20],
    })


def _update_virtual_sim(
    signals_list: list[dict],
    prev_sim: Optional[dict],
    usdkrw: float,
    generated_at: str,
    sim_config: Optional[dict[str, Any]] = None,
    orders_doc: Optional[dict] = None,
    prev_orders_log: Optional[dict] = None,
    orders_out: Optional[dict[str, Any]] = None,
) -> dict:
    """
    가상 모의투자 스냅샷 정산 (v2, L1 전용).
    - 전략 규칙(strategy), 엔진 메타(engine), 세후 수수료·거래세, 체결 사유(reason_code/signal),
      통계(stats), reset_token 콜드 스타트 초기화를 지원합니다.
    """
    today = str(generated_at)[:10] if generated_at and len(str(generated_at)) >= 10 else today_kst_str()
    cfg = _merge_sim_config(sim_config)
    fee_policy = cfg["fee_policy"]
    buy_bps = float(fee_policy.get("buy_bps", 1.5))
    sell_bps = float(fee_policy.get("sell_bps", 1.5))
    tax_bps_kr = float(fee_policy.get("tax_bps_kr", 20.0))
    tax_bps_us = float(fee_policy.get("tax_bps_us", 0.0))

    initial_cap = float(cfg["initial_capital_krw"])
    max_positions = int(cfg["max_positions"])
    position_weight_pct = float(cfg["position_weight_pct"])
    min_cash_krw = float(cfg["min_cash_krw"])
    buy_score = int(cfg["buy_score"])
    cold_start_buy_score = int(cfg["cold_start_buy_score"])
    sell_score = int(cfg["sell_score"])
    take_profit_pct = float(cfg["take_profit_pct"])
    stop_loss_pct = float(cfg["stop_loss_pct"])
    trailing_stop_pct = float(cfg["trailing_stop_pct"])
    min_rr = float(cfg["min_rr"])
    max_rsi = float(cfg.get("max_rsi", 0.0) or 0.0)
    max_gap_open_pct = float(cfg.get("max_gap_open_pct", 0.0) or 0.0)
    reset_token = str(cfg.get("reset_token") or "")

    sig_by_ticker = {s["ticker"]: s for s in signals_list}
    price_map = {s["ticker"]: safe_number(s.get("price")) for s in signals_list if s.get("price")}

    prev_token = str((prev_sim or {}).get("reset_token") or "")
    reset_triggered = bool(reset_token and reset_token != prev_token)

    if prev_sim and prev_sim.get("virtual") is True and not reset_triggered:
        sim_cash = safe_number(prev_sim.get("sim_cash_krw"), initial_cap)
        positions = [dict(p) for p in prev_sim.get("positions", [])]
        trades = list(prev_sim.get("trades", []))
        equity_curve = list(prev_sim.get("equity_curve", []))
        initial_cap = safe_number(prev_sim.get("initial_capital_krw"), initial_cap)
    else:
        sim_cash = float(initial_cap)
        positions = []
        trades = []
        equity_curve = []

    # 1) 기존 보유 포지션 매도 조건 점검 (손절 / 익절 / 트레일링 / 매도 신호)
    kept_positions: list[dict] = []
    new_sell_pnls: list[int] = []  # 이번 틱에 청산된 매도 손익(누적 실현손익 계산용)
    for pos in positions:
        t = pos["ticker"]
        cur_p = price_map.get(t, safe_number(pos.get("current_price"), pos.get("avg_price", 0)))
        avg_p = safe_number(pos.get("avg_price"), cur_p)
        peak_p = max(safe_number(pos.get("peak_price"), avg_p), cur_p)
        pos["peak_price"] = round(peak_p, 0 if pos.get("currency") == "KRW" else 2)
        ret_pct = ((cur_p / avg_p) - 1.0) * 100.0 if avg_p > 0 else 0.0
        trail_drop_pct = ((cur_p / peak_p) - 1.0) * 100.0 if peak_p > 0 else 0.0
        # 3A 트레일링 스톱 정의(P2 · 2026-12-31): 표준 = 고점(peak) 대비 -trailing_stop_pct% 하락 시 청산.
        #   단, 고점 수익률이 +trailing_stop_pct% 이상에 도달했을 때만 가동(arming)해
        #   진입가 대비 최소 본전 이상을 보호한다(예: 6% → 고점 53,400이면 트리거 50,196 > 평단 47,700).
        trail_armed = bool(trailing_stop_pct > 0 and avg_p > 0 and peak_p >= avg_p * (1.0 + trailing_stop_pct / 100.0))
        sig = sig_by_ticker.get(t)
        score = int(sig.get("final_score", 0)) if sig else 0

        reason_code = ""
        sell_reason = ""
        if ret_pct <= stop_loss_pct:
            reason_code = "EXIT_STOP"
            sell_reason = f"손절 라인 ({ret_pct:+.1f}% ≤ {stop_loss_pct:+.1f}%)"
        elif ret_pct >= take_profit_pct:
            reason_code = "EXIT_TAKE"
            sell_reason = f"목표 익절 ({ret_pct:+.1f}% ≥ {take_profit_pct:+.1f}%)"
        elif trail_armed and trail_drop_pct <= -trailing_stop_pct:
            reason_code = "EXIT_TRAILING"
            sell_reason = f"트레일링 스톱 (고점 대비 {trail_drop_pct:+.1f}% ≤ -{trailing_stop_pct:.1f}%)"
        elif score <= sell_score:
            reason_code = "EXIT_SCORE"
            sell_reason = f"매도 신호 (점수 {score} ≤ {sell_score})"

        if reason_code and cur_p > 0:
            currency = pos.get("currency", "KRW")
            shares = safe_number(pos.get("shares"), 0.0)
            proceeds_krw = to_krw(shares * cur_p, currency, usdkrw)
            basis_krw = to_krw(shares * avg_p, currency, usdkrw)
            sell_fee_krw = int(proceeds_krw * sell_bps / 10000.0)
            is_kr_pos = (pos.get("market") == "KR") or (currency.upper() == "KRW")
            tax_bps = tax_bps_kr if is_kr_pos else tax_bps_us
            tax_krw = int(proceeds_krw * tax_bps / 10000.0)
            entry_fee_krw = int(safe_number(pos.get("entry_fee_krw"), 0.0))
            net_pnl_krw = round(proceeds_krw) - round(basis_krw) - entry_fee_krw - sell_fee_krw - tax_krw
            hold_days = _calc_hold_days(pos.get("entry_date", today), today)

            sim_cash += max(0.0, proceeds_krw - sell_fee_krw - tax_krw)
            factor_suffix = _format_top_factors_suffix(sig)
            full_reason = f"{sell_reason} · {factor_suffix}" if factor_suffix else sell_reason

            trades.insert(0, {
                "date": today,
                "at": generated_at,
                "action": "SELL",
                "ticker": t,
                "name": pos.get("name", t),
                "currency": currency,
                "shares": pos.get("shares", 0),
                "price": round(cur_p, 0 if currency == "KRW" else 2),
                "amount_krw": round(proceeds_krw),
                "return_pct": round(ret_pct, 2),
                "reason_code": reason_code,
                "reason": full_reason,
                "signal": _trade_signal_snapshot(sig),
                "fee_krw": sell_fee_krw,
                "tax_krw": tax_krw,
                "net_pnl_krw": net_pnl_krw,
                "hold_days": hold_days,
            })
            new_sell_pnls.append(int(net_pnl_krw))
        else:
            kept_positions.append(pos)

    positions = kept_positions
    held_tickers = {p["ticker"] for p in positions}

    # 1.5) 수동 주문 큐(sim_orders.json) 정산 — 자동 매도 직후 · 자동 매수 직전
    #      reset_triggered 직후 틱에서도 사용자가 넣은 주문은 유실하지 않고 적용
    queue_summary = {"pending": 0, "filled_today": 0, "rejected_today": 0}
    if isinstance(orders_doc, dict) and isinstance(orders_doc.get("orders"), list):
        prev_proc_ids = set(
            str(x) for x in ((prev_orders_log or {}).get("processed_ids") or [])
            if isinstance(x, str)
        )
        ord_res = apply_manual_orders(
            orders=orders_doc["orders"],
            processed_ids=prev_proc_ids,
            sim_cash=sim_cash,
            positions=positions,
            trades=trades,
            price_map=price_map,
            usdkrw=usdkrw,
            cfg=cfg,
            generated_at=generated_at,
            sig_by_ticker=sig_by_ticker,
        )
        sim_cash = ord_res["sim_cash_krw"]
        positions = ord_res["positions"]
        trades = ord_res["trades"]
        held_tickers = {p["ticker"] for p in positions}
        # 수동 주문으로 청산된 매도도 누적 실현손익에 넣는다(자동 매도와 같은 원장 기준).
        for applied in ord_res.get("applied") or []:
            if str(applied.get("action") or "").upper() == "SELL" and applied.get("net_pnl_krw") is not None:
                new_sell_pnls.append(int(applied["net_pnl_krw"]))

        updated_orders = ord_res["orders"]
        updated_orders_doc = sanitize_json({
            "schema": ORDER_SCHEMA,
            "updated_at": generated_at if ord_res["ids_marked"] else orders_doc.get("updated_at", generated_at),
            "orders": updated_orders,
        })
        updated_orders_log = _merge_orders_log(
            prev_log=prev_orders_log,
            applied=ord_res["applied"],
            rejected=ord_res["rejected"],
            ids_marked=ord_res["ids_marked"],
            generated_at=generated_at,
        )
        pending_cnt = sum(1 for o in updated_orders if isinstance(o, dict) and o.get("processed") is False)
        filled_today = sum(
            1 for o in updated_orders
            if isinstance(o, dict) and o.get("processed") is True and o.get("fill")
            and str(o.get("processed_at") or "").startswith(today)
        )
        rejected_today = sum(
            1 for o in updated_orders
            if isinstance(o, dict) and o.get("processed") is True and o.get("reject")
            and str(o.get("processed_at") or "").startswith(today)
        )
        queue_summary = {
            "pending": pending_cnt,
            "filled_today": filled_today,
            "rejected_today": rejected_today,
        }
        if orders_out is not None:
            orders_out["orders_doc"] = updated_orders_doc
            orders_out["orders_log"] = updated_orders_log
            orders_out["changed"] = bool(ord_res["ids_marked"]) or len(updated_orders) != len(orders_doc["orders"])

    # 2) 신규 가상 매수 (reset_token 직후 틱은 깨끗한 초기화 상태 유지)
    if not reset_triggered:
        is_cold_start = len(positions) == 0 and len(trades) == 0
        min_score_entry = cold_start_buy_score if is_cold_start else buy_score

        def _passes_rr(cand: dict) -> bool:
            if min_rr <= 0:
                return True
            rr_val = (cand.get("entry_plan") or {}).get("rr")
            if rr_val is None:
                rr_val = (cand.get("risk_reward") or {}).get("rr")
            if rr_val is None:
                return True  # 구 스키마(mf_v1 이전) 호환
            return safe_number(rr_val, 0.0) >= min_rr

        def _passes_entry_filters(cand: dict) -> bool:
            # 3A(2026-12-31): 과열(RSI>=70) · 시초 갭(+2% 이상) 신규 진입 보류
            rsi_val = cand.get("rsi")
            if rsi_val is None:
                rsi_val = ((cand.get("daily") or {}).get("snapshot") or {}).get("rsi")
            if max_rsi > 0 and rsi_val is not None and safe_number(rsi_val, 0.0) >= max_rsi:
                return False
            gap_val = cand.get("gap_open_pct")
            if max_gap_open_pct > 0 and gap_val is not None and safe_number(gap_val, -999.0) >= max_gap_open_pct:
                return False
            if cand.get("chase_gap_guard") is True:
                return False
            return True

        candidates = [
            s for s in signals_list
            if s["ticker"] not in held_tickers
            and s.get("price") and s["price"] > 0
            and int(s.get("final_score", 0)) >= min_score_entry
            and _passes_rr(s)
            and _passes_entry_filters(s)
        ]
        candidates.sort(
            key=lambda s: (s.get("composite", s.get("final_score", 0)), s.get("final_score", 0), -(s.get("rsi") or 50)),
            reverse=True,
        )

        # 콜드 스타트인데 전부 0 이하인 하락장이라면 상위 3개 종목으로 최소 시드
        if is_cold_start and not candidates:
            candidates = sorted(
                [
                    s for s in signals_list
                    if s.get("price") and s["price"] > 0 and _passes_rr(s) and _passes_entry_filters(s)
                ],
                key=lambda s: s.get("final_score", 0),
                reverse=True,
            )[:3]

        per_position_budget = initial_cap * (position_weight_pct / 100.0)
        for cand in candidates:
            if len(positions) >= max_positions or sim_cash < min_cash_krw:
                break
            t = cand["ticker"]
            cur_p = safe_number(cand["price"])
            currency = cand.get("currency", "KRW")
            unit_krw = to_krw(cur_p, currency, usdkrw)
            if unit_krw <= 0:
                continue
            budget = min(per_position_budget, sim_cash)
            shares = int(budget // unit_krw)
            while shares > 0:
                spent_try = shares * unit_krw
                fee_try = int(spent_try * buy_bps / 10000.0)
                if spent_try + fee_try <= sim_cash:
                    break
                shares -= 1
            if shares <= 0:
                continue

            spent_krw = shares * unit_krw
            buy_fee_krw = int(spent_krw * buy_bps / 10000.0)
            sim_cash -= (spent_krw + buy_fee_krw)
            rounded_price = round(cur_p, 0 if currency == "KRW" else 2)

            positions.append({
                "ticker": t,
                "code": cand.get("code", ticker_code(t)),
                "name": cand.get("name", t),
                "market": cand.get("market", "KR"),
                "currency": currency,
                "shares": shares,
                "avg_price": rounded_price,
                "current_price": rounded_price,
                "peak_price": rounded_price,
                "entry_fee_krw": buy_fee_krw,
                "entry_date": today,
            })
            held_tickers.add(t)

            if is_cold_start and int(cand.get("final_score", 0)) < buy_score:
                entry_code = "ENTRY_COLDSTART"
                base_reason = f"최초 시드 편입 (점수 {cand.get('final_score', 0)}, {cand.get('status', '')})"
            elif min_rr > 0:
                entry_code = "ENTRY_RR"
                base_reason = f"종합 점수 {cand.get('final_score', 0)}점 ≥ {buy_score} · 손익비 통과 ({cand.get('status', '')})"
            else:
                entry_code = "ENTRY_SCORE"
                base_reason = f"종합 점수 {cand.get('final_score', 0)}점 ≥ {buy_score} ({cand.get('status', '')})"

            factor_suffix = _format_top_factors_suffix(cand)
            full_reason = f"{base_reason} · {factor_suffix}" if factor_suffix else base_reason

            trades.insert(0, {
                "date": today,
                "at": generated_at,
                "action": "BUY",
                "ticker": t,
                "name": cand.get("name", t),
                "currency": currency,
                "shares": shares,
                "price": rounded_price,
                "amount_krw": round(spent_krw),
                "return_pct": 0.0,
                "reason_code": entry_code,
                "reason": full_reason,
                "signal": _trade_signal_snapshot(cand),
                "fee_krw": buy_fee_krw,
                "tax_krw": 0,
                "net_pnl_krw": None,
                "hold_days": None,
            })

    # 3) 최종 평가 및 포지션 메타(peak_price, entry_fee_krw, hold_days) 병합
    pos_meta_by_ticker = {p["ticker"]: p for p in positions}
    evaluated = evaluate_virtual_portfolio(
        positions=positions,
        sim_cash_krw=sim_cash,
        initial_capital_krw=initial_cap,
        price_map=price_map,
        usdkrw=usdkrw,
    )
    for ep in evaluated["positions"]:
        meta = pos_meta_by_ticker.get(ep["ticker"], {})
        cur_p = safe_number(ep.get("current_price"), safe_number(ep.get("avg_price"), 0.0))
        peak_p = max(safe_number(meta.get("peak_price"), cur_p), cur_p)
        ep["peak_price"] = round(peak_p, 0 if ep.get("currency") == "KRW" else 2)
        ep["entry_fee_krw"] = int(safe_number(meta.get("entry_fee_krw"), 0.0))
        ep["hold_days"] = _calc_hold_days(ep.get("entry_date", today), today)

    curve_point = {
        "date": today,
        "sim_total_krw": evaluated["sim_total_krw"],
        "return_pct": evaluated["return_pct"],
    }
    if equity_curve and equity_curve[-1].get("date") == today:
        equity_curve[-1] = curve_point
    else:
        equity_curve.append(curve_point)
    equity_curve = equity_curve[-180:]

    trades_trimmed = trades[:60]
    stats = _compute_sim_stats(trades_trimmed, equity_curve)
    # 누적 실현손익(전체 원장 기준) 분리 — stats 는 스냅샷에 남는 최근 60건 창이라
    # 청산이 60건을 넘으면 창 밖 거래 손익이 빠져 원장 합계와 벌어진다.
    # 이전 스냅샷에 남긴 누적값에 **이번 틱에 새로 청산된 매도**만 더해 이어 간다
    # (창 안의 옛 매도를 다시 더하지 않으므로 중복 집계가 없다).
    prev_stats = {} if reset_triggered else ((prev_sim or {}).get("stats") or {})
    try:
        base_closed_total = int(safe_number(prev_stats.get("closed_trades_total"), prev_stats.get("closed_trades", 0)))
    except (TypeError, ValueError):
        base_closed_total = 0
    base_realized_total = round(safe_number(prev_stats.get("realized_pnl_krw_total"), safe_number(prev_stats.get("realized_pnl_krw"), 0.0)))
    realized_total = base_realized_total + sum(new_sell_pnls)
    window_truncated = len(trades) > len(trades_trimmed)
    stats["closed_trades_total"] = base_closed_total + len(new_sell_pnls)
    stats["realized_pnl_krw_total"] = realized_total
    stats["window"] = {
        "trades_max": 60,
        "closed_trades": stats.get("closed_trades", 0),
        "realized_pnl_krw": stats.get("realized_pnl_krw", 0),
        "truncated": bool(window_truncated),
    }
    strategy = _build_strategy_meta(cfg, universe_count=len(signals_list))

    return sanitize_json({
        "schema": SCHEMA_VERSION,
        "sim_version": SIM_VERSION,
        "generated_at": generated_at,
        "virtual": True,
        "reset_token": reset_token,
        "note": f"가상 {int(initial_cap // 10_000):,}만 원 공개 모의투자 스냅샷 (실계좌 아님)",
        "usdkrw": round(safe_number(usdkrw, 1400.0), 2),
        "engine": {
            "id": "github_actions",
            "label": "GitHub Actions 자동 정산",
            "schedule": "평일 30분",
            "source": "core/snapshot.py::_update_virtual_sim",
        },
        "strategy": strategy,
        "stats": stats,
        "queue": queue_summary,
        **evaluated,
        "trades": trades_trimmed,
        "equity_curve": equity_curve,
    })


def build_all_snapshots(
    out_dir: str | Path,
    watchlist_path: str | Path = "watchlist.json",
    max_tickers: Optional[int] = None,
    custom_codes: Optional[list[str]] = None,
    cache_dir: Optional[str] = "cache",
    ttl_sec: int = 600,
    sim_config_path: str | Path = "sim_config.json",
    orders_path: Optional[str | Path] = "sim_orders.json",
    universe_path: str | Path = UNIVERSE_PATH,
) -> tuple[dict[str, dict], Optional[dict]]:
    """
    모든 공개 스냅샷 페이로드(signals, charts, market, sim, meta)를 생성해 반환합니다.
    개별 종목 실패 시 직전 스냅샷의 해당 종목 항목을 보존합니다.
    """
    out_path = Path(out_dir)
    generated_at = now_kst_iso()

    # 유니버스 SSOT: universe.json이 있으면 종목 목록·상한 모두 그 파일이 결정한다.
    uni = load_universe(universe_path)
    if uni:
        effective_cap = int(uni["max_tickers"])
        if max_tickers is not None and int(max_tickers) != effective_cap:
            logger.info(
                "유니버스 상한: universe.json(%d종목) 우선 — 레거시 --max-tickers=%s 무시",
                effective_cap, max_tickers,
            )
        max_tickers = effective_cap
    else:
        max_tickers = int(max_tickers or 35)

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

    # P2(2026-12-31): 수급(investor_flow.json)·공시(dart_disclosures.json) 보정 + KRX 휴장일/as-of 메타
    today_str = str(generated_at)[:10]
    krx_holidays = load_holidays(Path("config/krx_holidays.json"))
    try:
        _gen_date = datetime.strptime(today_str, "%Y-%m-%d").date()
        is_trading_day_today = bool(_is_trading_day(_gen_date, krx_holidays))
    except Exception:
        is_trading_day_today = True
    investor_flow_doc = load_json_if_exists(out_path / "investor_flow.json") or {}
    flow_items = investor_flow_doc.get("items") if isinstance(investor_flow_doc.get("items"), dict) else {}
    dart_doc = load_json_if_exists(out_path / "dart_disclosures.json") or {}
    dart_items = dart_doc.get("items") if isinstance(dart_doc.get("items"), dict) else {}

    # 1) 지수 · 환율 · 섹터 조회
    indices_summary, index_series, usdkrw = fetch_indices(cache_dir=cache_dir, ttl_sec=ttl_sec)
    if not indices_summary and prev_market_doc.get("indices"):
        logger.warning("Using previous market indices due to empty fetch.")
        indices_summary = prev_market_doc["indices"]
        usdkrw = safe_number(prev_market_doc.get("usdkrw"), usdkrw)

    market_regimes = _market_regime_dict(index_series, usdkrw)
    spy_series = index_series.get("SPY")

    # 시장 약세 게이트(P2): KOSPI 종가가 20일선 아래면 국내 종목 종합점수 -5 + 추천 문턱 상향
    kospi_above_ma20: Optional[bool] = None
    try:
        _ks = index_series.get("KOSPI")
        if _ks is not None:
            _ks_clean = _ks.dropna()
            if len(_ks_clean) >= 20:
                kospi_above_ma20 = bool(float(_ks_clean.iloc[-1]) > float(_ks_clean.tail(20).mean()))
    except Exception:
        kospi_above_ma20 = None
    market_weak_kr = kospi_above_ma20 is False
    sectors = fetch_sectors()
    if not sectors["us"] and not sectors["kr"] and prev_market_doc.get("sectors"):
        sectors = prev_market_doc["sectors"]

    # 2) 종목 유니버스 OHLCV 사전 조회 + 섹터별 20일 기준 수익률 집계
    universe = select_universe(
        wl_items, max_tickers=int(max_tickers), custom_codes=custom_codes,
        universe_items=(uni or {}).get("tickers"),
    )

    sector_ret_map: dict[str, tuple[str, float]] = {}
    for row in sectors.get("us", []):
        if row.get("symbol") and row.get("m1") is not None:
            sector_ret_map[row["symbol"]] = (f"{row.get('name', row['symbol'])}({row['symbol']})", float(row["m1"]))
    kr_sec_buckets: dict[str, list[float]] = {}
    for row in sectors.get("kr", []):
        if row.get("sector") and row.get("m1") is not None:
            kr_sec_buckets.setdefault(row["sector"], []).append(float(row["m1"]))

    # 유니버스 OHLCV는 배치(yf.download 청크)로 한 번에 — 200종목도 수십 초.
    fetched_dfs: dict[str, pd.DataFrame] = {}
    batch = fetch_ohlcv_batch(
        [item["ticker"] for item in universe],
        period="2y",
        cache_dir=cache_dir,
        ttl_sec=ttl_sec,
    )
    for item in universe:
        t = item["ticker"]
        try:
            df = batch.get(t)
            if df is not None and not df.empty and len(df) >= 60:
                fetched_dfs[t] = df
                sec_key = item.get("sector") or get_ticker_sector(t)
                if sec_key and is_korean_ticker(t) and len(df) >= 21:
                    c_now = float(df["Close"].iloc[-1])
                    c_20 = float(df["Close"].iloc[-21])
                    if c_20 > 0:
                        kr_sec_buckets.setdefault(sec_key, []).append((c_now / c_20 - 1.0) * 100.0)
            else:
                logger.warning("OHLCV 없음(%s) — 직전 스냅샷 유지", t)
        except Exception as e:
            logger.warning("OHLCV prefetch failed (%s): %s", t, e)

    for sec_name, vals in kr_sec_buckets.items():
        if vals:
            sector_ret_map[sec_name] = (sec_name, round(sum(vals) / len(vals), 2))

    signals_list: list[dict] = []
    charts_map: dict[str, dict] = {}
    detail_files: dict[str, dict] = {}
    fresh_count = 0

    for item in universe:
        t = item["ticker"]
        is_kr = is_korean_ticker(t)
        try:
            df = fetched_dfs.get(t)
            if df is None or df.empty or len(df) < 60:
                raise ValueError(f"insufficient rows ({0 if df is None else len(df)})")

            prices = df["Close"]
            volumes = df["Volume"] if "Volume" in df.columns else None
            highs = df["High"] if "High" in df.columns else None
            lows = df["Low"] if "Low" in df.columns else None
            idx_series = (
                index_series.get("KOSDAQ")
                if t.upper().endswith(".KQ")
                else (index_series.get("KOSPI") if is_kr else spy_series)
            )
            sec_key = get_ticker_sector(t)
            sec_label, sec_ret_20 = sector_ret_map.get(sec_key, (US_SECTOR_ETFS.get(sec_key) if sec_key else None, None))
            _code = str(item["code"])
            _flow = flow_items.get(_code) if isinstance(flow_items, dict) else None
            _dart_row = dart_items.get(_code) if isinstance(dart_items, dict) else None
            _dart_raw = _dart_row.get("disclosures") if isinstance(_dart_row, dict) else None
            _dart_events = classify_recent_disclosures(_dart_raw, today_str) if _dart_raw else None
            if _dart_events == {"positive": [], "negative": []}:
                _dart_events = None
            sig = get_trading_signals(
                prices,
                volumes,
                spy_series,
                ticker=t,
                highs=highs,
                lows=lows,
                index_prices=idx_series,
                sector_ret_20=sec_ret_20,
                sector_name=sec_label,
                investor_flow=_flow if isinstance(_flow, dict) else None,
                dart_events=_dart_events,
                market_weak=bool(market_weak_kr and is_kr),
            )

            # 시초 갭(전일 종가 대비 %) — 결측/휴장 등으로 계산 불가면 null. >= +2% 이면 추격 보류.
            gap_open_pct: Optional[float] = None
            try:
                if "Open" in df.columns and len(df) >= 2:
                    _op = float(df["Open"].iloc[-1])
                    _prev_close = float(prices.iloc[-2])
                    if math.isfinite(_op) and math.isfinite(_prev_close) and _op > 0 and _prev_close > 0:
                        gap_open_pct = round((_op / _prev_close - 1.0) * 100.0, 2)
            except Exception:
                gap_open_pct = None
            chase_gap_guard = bool(gap_open_pct is not None and gap_open_pct >= 2.0)
            try:
                as_of_date: Optional[str] = str(df.index[-1].date())
            except Exception:
                as_of_date = None

            daily = sig.get("daily", {})
            weekly = sig.get("weekly", {})
            raw_snap = daily.get("snapshot", {})
            snap = _round_snapshot(raw_snap, is_kr=is_kr)

            price_dec = 0 if is_kr else 2
            price_val = snap.get("price")
            if price_val is None:
                price_val = round(float(prices.iloc[-1]), price_dec) if price_dec > 0 else round(float(prices.iloc[-1]))

            sector_val = str(item.get("sector") or sec_label or "").strip()
            entry = {
                "ticker": t,
                "code": item["code"],
                "name": item["name"],
                "market": item["market"],
                "currency": item["currency"],
                **({"sector": sector_val} if sector_val else {}),
                "price": price_val,
                "price_pct_1d": snap.get("price_pct_1d", 0.0),
                "status": sig.get("status", "관망 (중립)"),
                "color": sig.get("color", "gray"),
                "composite": sig.get("composite", 50.0),
                "final_score": int(sig.get("final_score", 0)),
                "risk_reward": {"rr": (sig.get("risk_reward") or {}).get("rr")},
                "breakout_52w": bool(snap.get("breakout_52w", False)),
                "factors": {
                    k: {"score": v.get("score"), "weight": v.get("weight")}
                    for k, v in (sig.get("factors") or {}).items()
                    if isinstance(v, dict)
                },
                "flags": list(sig.get("flags", [])),
                "rsi": round(safe_number(sig.get("rsi")), 2),
                "gap_open_pct": gap_open_pct,
                "chase_gap_guard": chase_gap_guard,
                "as_of": as_of_date,
                # n8n 알림 노드가 읽는 최소 스냅샷(전체 스냅샷은 detail/*.json)
                "daily": {
                    "score": int(daily.get("score", 0)),
                    "valid": bool(daily.get("valid", False)),
                    "snapshot": {
                        k: snap.get(k)
                        for k in (
                            "rsi", "stoch_k", "bb_lower", "price", "vol_ratio",
                            "breakout_52w", "bullish_align", "vol_surge", "atr_ratio", "bb_width",
                        )
                        if k in snap
                    },
                },
                "signals": list(sig.get("signals", []))[:1],
            }
            signals_list.append(entry)
            detail_files[f"detail/{item['code']}.json"] = {
                "ticker": t,
                "code": item["code"],
                "name": item["name"],
                "generated_at": generated_at,
                # 목록(signals.json)에 담지 않은 무거운 필드 — 상세 화면에서만 내려받는다.
                "factors": sig.get("factors", {}),
                "relative_strength": sig.get("relative_strength", {}),
                "entry_plan": sig.get("entry_plan", {}),
                "risk_reward": sig.get("risk_reward", {}),
                "daily_snapshot": snap,
                "signals": list(sig.get("signals", [])),
                "score_model": sig.get("score_model", "mf_v1"),
                "score_model_version": sig.get("score_model_version", 1),
                "adjustments": sig.get("adjustments", []),
                "gap_open_pct": gap_open_pct,
                "as_of": as_of_date,
                "final_score_legacy": int(sig.get("final_score_legacy", sig.get("final_score", 0))),
                "tf_agreement": sig.get("tf_agreement", "N/A"),
                "macd": round(safe_number(sig.get("macd")), 2),
                "bb_upper": round(safe_number(sig.get("bb_upper")), price_dec) if price_dec > 0 else round(safe_number(sig.get("bb_upper"))),
                "bb_lower": round(safe_number(sig.get("bb_lower")), price_dec) if price_dec > 0 else round(safe_number(sig.get("bb_lower"))),
                "weekly": {"valid": bool(weekly.get("valid", False)), "score": int(weekly.get("score", 0))},
            }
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

    # 3) watchlist.json 항목 그대로 복사 + 신호 요약 + 추천 매수선(있을 때만) 덧붙임
    sig_by_code = {s["code"]: s for s in signals_list}
    bt_doc = load_json_if_exists(out_path / "backtest_strategies.json") or {}
    bt_tickers = bt_doc.get("tickers") if isinstance(bt_doc.get("tickers"), dict) else None
    watchlist_enriched = enrich_watchlist(wl_items, sig_by_code, bt_tickers=bt_tickers)

    # 4) 최종 페이로드 5종 조립
    signals_payload = sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "market": market_regimes,
        "signals": signals_list,
        "watchlist": watchlist_enriched,
    })

    # charts.json 은 '매니페스트'(공유 날짜 + 종목별 요약)로 가볍게, 실제 시계열은
    # charts/<code>.json 으로 쪼개 상세 화면에서만 내려받는다(초기 로딩 절감).
    code_by_ticker = {item["ticker"]: item["code"] for item in universe}
    shared_dates: list[str] = []
    chart_manifest: dict[str, dict] = {}
    extra_files: dict[str, dict] = {}
    for t, series in charts_map.items():
        closes = series.get("c") or []
        dates = series.get("d") or []
        if not shared_dates and dates:
            shared_dates = dates
        chart_manifest[t] = {"points": len(closes), "last": closes[-1] if closes else None}
        code = code_by_ticker.get(t) or ticker_code(t)
        extra_files[f"charts/{code}.json"] = {"ticker": t, "d": dates, "c": closes}

    charts_payload = sanitize_json({
        "schema": 2,
        "generated_at": generated_at,
        "dates": shared_dates,
        "tickers": chart_manifest,
    })

    top_candidates = sorted(
        signals_list,
        key=lambda s: (s.get("final_score", 0), -(s.get("rsi") or 50)),
        reverse=True,
    )[:10]

    # Phase 13-4: 우선 종목(감시 + 상위 10 후보) detail/<코드>.json에 최신 뉴스 3건 경량 첨부 (6시간 캐시)
    try:
        priority_news_codes = [str(w.get("code")) for w in watchlist_enriched if w.get("code")] + [
            str(s.get("code")) for s in top_candidates if s.get("code")
        ]
        enrich_details_with_news(
            detail_files=detail_files,
            priority_codes=priority_news_codes,
            sig_by_code=sig_by_code,
            prev_details_dir=out_path / "detail",
            generated_at=generated_at,
            max_fetch=25,
            timeout=2.5,
        )
    except Exception as e:
        logger.warning("News enrichment skipped: %s", e)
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

    # P2(2026-12-31): "오늘의 추천 TOP 3" (추천 엔진 v2 규칙 · 국내 기본 / 미국 별도)
    top_picks_payload = build_top_picks_payload(
        signals_list,
        flow_items=flow_items,
        market_weak_kr=bool(market_weak_kr),
        generated_at=generated_at,
    )

    market_payload = sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "usdkrw": round(safe_number(usdkrw, 1400.0), 2),
        "indices": indices_summary,
        "regimes": market_regimes,
        "sectors": sectors,
        "top_candidates": top_compact,
        "top_picks": top_picks_payload,
        "market_gate": {
            "kospi_above_ma20": kospi_above_ma20,
            "market_weak_kr": bool(market_weak_kr),
        },
    })

    sim_cfg = load_sim_config(sim_config_path)
    orders_doc_in = load_orders_doc(orders_path) if orders_path else None
    prev_orders_log = load_json_if_exists(out_path / "sim_orders_log.json")
    prev_sim_history = load_json_if_exists(out_path / "sim_history.json")
    prev_token = str((prev_sim_doc or {}).get("reset_token") or "")
    reset_triggered = bool(str(sim_cfg.get("reset_token") or "") and str(sim_cfg.get("reset_token") or "") != prev_token)
    orders_out: dict[str, Any] = {}
    sim_payload = _update_virtual_sim(
        signals_list=signals_list,
        prev_sim=prev_sim_doc,
        usdkrw=usdkrw,
        generated_at=generated_at,
        sim_config=sim_cfg,
        orders_doc=orders_doc_in,
        prev_orders_log=prev_orders_log,
        orders_out=orders_out,
    )
    sim_history_payload = _build_sim_history(
        sim_payload=sim_payload,
        prev_history=prev_sim_history,
        usdkrw=usdkrw,
        generated_at=generated_at,
        reset_triggered=reset_triggered,
    )
    sim_journal_payload = sanitize_json(
        build_sim_journal(
            sim_payload,
            sim_history_payload,
            now=generated_at,
            bench_close=index_series.get("KOSPI"),
        )
    )

    # Phase 16-A: 가상 포트폴리오 리스크·리밸런싱 리포트 (신규 네트워크 호출 0)
    risk_details: dict[str, dict] = {}
    risk_series: dict[str, list[float]] = {}
    for pos in sim_payload.get("positions") or []:
        if not isinstance(pos, dict):
            continue
        tk = str(pos.get("ticker") or "").strip()
        if not tk:
            continue
        cd = str(pos.get("code") or code_by_ticker.get(tk) or ticker_code(tk)).strip()
        det = detail_files.get(f"detail/{cd}.json")
        if det is None:
            det = load_json_if_exists(out_path / "detail" / f"{cd}.json")
        if isinstance(det, dict):
            risk_details[tk] = det
        ch = charts_map.get(tk)
        if isinstance(ch, dict) and isinstance(ch.get("c"), list) and ch["c"]:
            risk_series[tk] = ch["c"][-60:]
        else:
            ch_disk = load_json_if_exists(out_path / "charts" / f"{cd}.json")
            if isinstance(ch_disk, dict) and isinstance(ch_disk.get("c"), list) and ch_disk["c"]:
                risk_series[tk] = ch_disk["c"][-60:]

    risk_payload = sanitize_json(
        build_risk_report(
            sim_payload,
            signals_payload,
            usdkrw=usdkrw,
            details=risk_details or None,
            series=risk_series or None,
            now=generated_at,
        )
    )

    # Phase 17-A: 몬테카를로 목표·손절 도달 확률 (관심 ∪ 모의보유, 최대 25종목, 신규 네트워크 0)
    sig_by_ticker = {s["ticker"]: s for s in signals_list if isinstance(s, dict) and s.get("ticker")}
    wl_by_ticker: dict[str, dict] = {}
    for w in watchlist_enriched:
        if not isinstance(w, dict):
            continue
        wtk = str(w.get("ticker") or "").strip()
        if not wtk and w.get("code"):
            s_match = sig_by_code.get(str(w["code"]))
            wtk = str(s_match["ticker"]) if s_match else ""
        if wtk:
            wl_by_ticker[wtk] = w

    sim_positions = [p for p in (sim_payload.get("positions") or []) if isinstance(p, dict) and p.get("ticker")]
    held_ticker_set = {str(p["ticker"]).strip() for p in sim_positions}

    exit_take_pct: Optional[float] = None
    exit_stop_pct: Optional[float] = None
    for rule in ((sim_payload.get("strategy") or {}).get("sell") or []):
        if not isinstance(rule, dict):
            continue
        rc = rule.get("code")
        rv = rule.get("value")
        if isinstance(rv, (int, float)) and not isinstance(rv, bool):
            if rc == "EXIT_TAKE" and float(rv) > 0:
                exit_take_pct = float(rv)
            elif rc == "EXIT_STOP" and float(rv) < 0:
                exit_stop_pct = float(rv)

    mc_candidates: list[tuple[str, dict[str, Any]]] = []
    seen_mc: set[str] = set()
    for w in watchlist_enriched:
        if not isinstance(w, dict):
            continue
        wtk = str(w.get("ticker") or "").strip()
        if not wtk and w.get("code"):
            s_match = sig_by_code.get(str(w["code"]))
            wtk = str(s_match["ticker"]) if s_match else ""
        if not wtk or wtk in seen_mc:
            continue
        seen_mc.add(wtk)
        mc_candidates.append((wtk, {"wl": w, "pos": None}))

    sim_positions_sorted = sorted(
        sim_positions,
        key=lambda p: (safe_number(p.get("weight_pct"), 0.0), safe_number(p.get("eval_krw"), 0.0)),
        reverse=True,
    )
    for pos in sim_positions_sorted:
        ptk = str(pos["ticker"]).strip()
        if not ptk or ptk in seen_mc:
            continue
        seen_mc.add(ptk)
        mc_candidates.append((ptk, {"wl": wl_by_ticker.get(ptk), "pos": pos}))

    mc_entries: list[dict[str, Any]] = []
    for tk, ctx in mc_candidates[:25]:
        s_row = sig_by_ticker.get(tk) or {}
        w_row = ctx["wl"] or {}
        p_row = ctx["pos"] or {}
        cd = str(s_row.get("code") or w_row.get("code") or p_row.get("code") or code_by_ticker.get(tk) or ticker_code(tk)).strip()
        name = str(s_row.get("name") or w_row.get("name") or p_row.get("name") or tk).strip()
        market = str(s_row.get("market") or p_row.get("market") or ticker_market(tk)).strip()
        currency = str(s_row.get("currency") or p_row.get("currency") or ticker_currency(tk)).strip()
        price_val = s_row.get("price")
        if price_val is None:
            price_val = p_row.get("current_price") or w_row.get("price")

        ch = charts_map.get(tk)
        closes_list: list[float] = []
        if isinstance(ch, dict) and isinstance(ch.get("c"), list) and ch["c"]:
            closes_list = ch["c"]
        else:
            ch_disk = load_json_if_exists(out_path / "charts" / f"{cd}.json")
            if isinstance(ch_disk, dict) and isinstance(ch_disk.get("c"), list) and ch_disk["c"]:
                closes_list = ch_disk["c"]

        target_val: Optional[float] = None
        stop_val: Optional[float] = None
        basis_val: Optional[str] = None

        det = detail_files.get(f"detail/{cd}.json")
        if det is None:
            det = load_json_if_exists(out_path / "detail" / f"{cd}.json")
        ep = (det or {}).get("entry_plan") if isinstance(det, dict) else None
        if isinstance(ep, dict):
            ep_t = ep.get("target")
            ep_s = ep.get("stop")
            if (
                isinstance(ep_t, (int, float)) and not isinstance(ep_t, bool) and float(ep_t) > 0
                and isinstance(ep_s, (int, float)) and not isinstance(ep_s, bool) and float(ep_s) > 0
            ):
                target_val = float(ep_t)
                stop_val = float(ep_s)
                basis_val = "entry_plan"

        if basis_val is None and isinstance(price_val, (int, float)) and not isinstance(price_val, bool) and float(price_val) > 0:
            tp_pct = w_row.get("tp_pct")
            sl_pct = w_row.get("sl_pct")
            if (
                isinstance(tp_pct, (int, float)) and not isinstance(tp_pct, bool) and float(tp_pct) > 0
                and isinstance(sl_pct, (int, float)) and not isinstance(sl_pct, bool) and float(sl_pct) < 0
            ):
                target_val = float(price_val) * (1.0 + float(tp_pct) / 100.0)
                stop_val = float(price_val) * (1.0 + float(sl_pct) / 100.0)
                basis_val = "watchlist_tp"
            elif exit_take_pct is not None and exit_stop_pct is not None:
                target_val = float(price_val) * (1.0 + exit_take_pct / 100.0)
                stop_val = float(price_val) * (1.0 + exit_stop_pct / 100.0)
                basis_val = "sim_strategy"

        mc_entries.append({
            "ticker": tk,
            "code": cd,
            "name": name,
            "market": market,
            "currency": currency,
            "price": price_val,
            "target": target_val,
            "stop": stop_val,
            "basis": basis_val,
            "is_holding": tk in held_ticker_set,
            "closes": closes_list,
        })

    montecarlo_payload = sanitize_json(
        build_montecarlo_report(mc_entries, now=generated_at)
    )

    # Phase 17-C-1: 래리 코너스 RSI-2 눌림목 신호 (국내 KR 전 종목, 신규 네트워크 0)
    rsi2_entries: list[dict[str, Any]] = []
    rsi2_series: dict[str, list[float]] = {}
    for s_row in signals_list:
        if not isinstance(s_row, dict) or s_row.get("market") != "KR":
            continue
        tk = str(s_row.get("ticker") or "").strip()
        if not tk:
            continue
        cd = str(s_row.get("code") or code_by_ticker.get(tk) or ticker_code(tk)).strip()
        ch = charts_map.get(tk)
        closes_r2: list[float] = []
        last_date: Optional[str] = None
        if isinstance(ch, dict) and isinstance(ch.get("c"), list) and ch["c"]:
            closes_r2 = ch["c"]
            if isinstance(ch.get("d"), list) and ch["d"]:
                last_date = str(ch["d"][-1])
        else:
            ch_disk = load_json_if_exists(out_path / "charts" / f"{cd}.json")
            if isinstance(ch_disk, dict) and isinstance(ch_disk.get("c"), list) and ch_disk["c"]:
                closes_r2 = ch_disk["c"]
                if isinstance(ch_disk.get("d"), list) and ch_disk["d"]:
                    last_date = str(ch_disk["d"][-1])
        if closes_r2:
            rsi2_series[tk] = closes_r2
        rsi2_entries.append({
            "ticker": tk,
            "code": cd,
            "name": str(s_row.get("name") or tk).strip(),
            "market": "KR",
            "currency": str(s_row.get("currency") or "KRW").strip(),
            "price": s_row.get("price"),
            "date": last_date,
            "in_watchlist": tk in wl_by_ticker,
            "is_holding": tk in held_ticker_set,
        })

    rsi2_payload = sanitize_json(
        build_rsi2_signals(rsi2_entries, series=rsi2_series, now=generated_at)
    )

    score_model_payload = sanitize_json(load_score_model())
    prev_sig_perf = load_json_if_exists(out_path / "signal_performance.json")
    _dp_list = top_picks_payload.get("kr") or []
    signal_perf_payload = sanitize_json(
        build_signal_performance(
            signals_list=signals_list,
            watchlist=watchlist_enriched,
            charts_map=charts_map,
            generated_at=generated_at,
            prev_doc=prev_sig_perf,
            daily_pick=_dp_list[0] if _dp_list else None,
            holidays=krx_holidays,
        )
    )

    files_list = [
        "meta.json",
        "market.json",
        "signals.json",
        "charts.json",
        "sim.json",
        "sim_history.json",
        "sim_journal.json",
        "risk.json",
        "montecarlo.json",
        "rsi2_signals.json",
        "score_model.json",
        "signal_performance.json",
    ]
    if orders_out.get("orders_log") is not None:
        files_list.append("sim_orders_log.json")
    if (out_path / "backtest_strategies.json").exists():
        files_list.append("backtest_strategies.json")
    if (out_path / "buyline_backtest.json").exists():
        files_list.append("buyline_backtest.json")
    if (out_path / "ai_debate.json").exists():
        files_list.append("ai_debate.json")
    if (out_path / "rsi2_backtest.json").exists():
        files_list.append("rsi2_backtest.json")

    _as_of_list = [str(x.get("as_of")) for x in signals_list if isinstance(x, dict) and x.get("as_of")]
    last_as_of = max(_as_of_list) if _as_of_list else None
    meta_payload = sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "watchlist_updated_at": wl_doc.get("updated_at"),
        "as_of": last_as_of,
        "is_trading_day": bool(is_trading_day_today),
        "score_model_version": 2,
        "counts": {
            "signals": len(signals_list),
            "watchlist": len(watchlist_enriched),
            "charts": len(charts_map),
            "details": len(detail_files),
            "universe": int(max_tickers),
            "indices": len(indices_summary),
            "us_sectors": len(sectors.get("us", [])),
            "kr_sectors": len(sectors.get("kr", [])),
            "sim_positions": len(sim_payload.get("positions", [])),
            "sim_orders_pending": int((sim_payload.get("queue") or {}).get("pending", 0)),
            "montecarlo": len(montecarlo_payload.get("items", {})),
            "rsi2_signals": len(rsi2_payload.get("signals", [])),
        },
        "files": files_list,
    })

    payloads: dict[str, dict] = {
        "__extra_files__": {**extra_files, **detail_files},
        "signals.json": signals_payload,
        "charts.json": charts_payload,
        "market.json": market_payload,
        "sim.json": sim_payload,
        "sim_history.json": sim_history_payload,
        "sim_journal.json": sim_journal_payload,
        "risk.json": risk_payload,
        "montecarlo.json": montecarlo_payload,
        "rsi2_signals.json": rsi2_payload,
        "score_model.json": score_model_payload,
        "signal_performance.json": signal_perf_payload,
        "meta.json": meta_payload,
    }
    if orders_out.get("orders_log") is not None:
        payloads["sim_orders_log.json"] = orders_out["orders_log"]

    updated_orders_doc = orders_out.get("orders_doc") if orders_out.get("changed") else None
    return payloads, updated_orders_doc
