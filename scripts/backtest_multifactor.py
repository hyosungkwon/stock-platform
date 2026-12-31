#!/usr/bin/env python3
"""
scripts/backtest_multifactor.py — mf_v1 다중 팩터 정확 백테스트 실행기.

2년 일봉 데이터에 core/factors.py의 mf_v1 6요인 엔진을 일별로 재생하고,
요약 결과를 backtest_multifactor_result.json (로컬 전용 · .gitignore 대상)으로 출력합니다.

사용 예시:
    python scripts/backtest_multifactor.py --config sim_config.json --out backtest_multifactor_result.json
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.factors import load_score_model  # noqa: E402
from core.market import fetch_indices, fetch_ohlcv, is_korean_ticker  # noqa: E402
from core.snapshot import load_sim_config, load_watchlist, select_universe  # noqa: E402
from core.valuation import to_krw  # noqa: E402
from utils.indicators import get_trading_signals  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("backtest_multifactor")
KST = timezone(timedelta(hours=9))


def run_backtest(
    cfg: dict[str, Any],
    max_tickers: int = 15,
    step_days: int = 5,
    lookback_days: int = 180,
    cache_dir: str | None = "cache",
) -> dict[str, Any]:
    wl = load_watchlist("watchlist.json")["watchlist"]
    universe = select_universe(wl, max_tickers=max_tickers)
    _, index_series, usdkrw = fetch_indices(cache_dir=cache_dir, ttl_sec=3600)
    model = load_score_model()

    ohlcv_map: dict[str, tuple[dict, Any]] = {}
    for item in universe:
        t = item["ticker"]
        df = fetch_ohlcv(t, period="2y", cache_dir=cache_dir, ttl_sec=3600)
        if not df.empty and len(df) >= 120:
            ohlcv_map[t] = (item, df)

    if not ohlcv_map:
        raise RuntimeError("백테스트용 OHLCV 데이터를 불러오지 못했습니다.")

    min_len = min(len(df) for _, df in ohlcv_map.values())
    start_offset = min(lookback_days, max(20, min_len - 80))

    init_cap = float(cfg["initial_capital_krw"])
    cash = init_cap
    max_pos = int(cfg["max_positions"])
    weight_pct = float(cfg["position_weight_pct"])
    min_cash = float(cfg["min_cash_krw"])
    buy_score = int(cfg["buy_score"])
    sell_score = int(cfg["sell_score"])
    tp_pct = float(cfg["take_profit_pct"])
    sl_pct = float(cfg["stop_loss_pct"])
    trail_pct = float(cfg["trailing_stop_pct"])
    min_rr = float(cfg.get("min_rr") or model["thresholds"].get("rr_min_entry", 1.0))
    fp = cfg["fee_policy"]
    buy_bps = float(fp.get("buy_bps", 1.5))
    sell_bps = float(fp.get("sell_bps", 1.5))
    tax_kr = float(fp.get("tax_bps_kr", 20.0))

    held: dict[str, dict[str, Any]] = {}
    closed: list[dict[str, Any]] = []
    peak_eq = init_cap
    mdd_pct = 0.0

    for offset in range(start_offset, -1, -max(1, step_days)):
        scored: list[tuple[dict, dict, float]] = []
        cur_prices: dict[str, float] = {}
        for t, (item, df) in ohlcv_map.items():
            end_i = len(df) - offset
            sub = df.iloc[:end_i]
            if len(sub) < 60:
                continue
            is_kr = is_korean_ticker(t)
            idx_s = index_series.get("KOSDAQ") if t.endswith(".KQ") else (index_series.get("KOSPI") if is_kr else index_series.get("SPY"))
            idx_sub = idx_s.loc[:sub.index[-1]] if idx_s is not None else None
            sig = get_trading_signals(
                sub["Close"],
                sub["Volume"] if "Volume" in sub.columns else None,
                index_series.get("SPY"),
                ticker=t,
                highs=sub["High"] if "High" in sub.columns else None,
                lows=sub["Low"] if "Low" in sub.columns else None,
                index_prices=idx_sub,
            )
            cur_p = float(sub["Close"].iloc[-1])
            cur_prices[t] = cur_p
            scored.append((item, sig, cur_p))

        sig_map = {item["ticker"]: sig for item, sig, _ in scored}

        # 1) 매도
        for t in list(held.keys()):
            pos = held[t]
            cur_p = cur_prices.get(t, pos["avg"])
            pos["peak"] = max(pos["peak"], cur_p)
            ret = ((cur_p / pos["avg"]) - 1.0) * 100.0
            drop = ((cur_p / pos["peak"]) - 1.0) * 100.0
            sc = int(sig_map.get(t, {}).get("final_score", 0))
            if ret <= sl_pct or ret >= tp_pct or (trail_pct > 0 and drop <= -trail_pct) or sc <= sell_score:
                proceeds = to_krw(pos["shares"] * cur_p, pos["currency"], usdkrw)
                fee = int(proceeds * sell_bps / 10000.0)
                tax = int(proceeds * tax_kr / 10000.0) if pos["market"] == "KR" else 0
                net_pnl = round(proceeds - pos["basis"] - pos["entry_fee"] - fee - tax)
                cash += proceeds - fee - tax
                closed.append({"ticker": t, "ret_pct": round(ret, 2), "net_pnl_krw": net_pnl})
                del held[t]

        # 2) 매수
        cands = [
            (item, sig, cur_p)
            for item, sig, cur_p in scored
            if item["ticker"] not in held
            and int(sig.get("final_score", 0)) >= buy_score
            and float((sig.get("entry_plan") or {}).get("rr", 1.0)) >= min_rr
        ]
        cands.sort(key=lambda x: x[1].get("composite", 50.0), reverse=True)
        per_budget = init_cap * (weight_pct / 100.0)
        for item, sig, cur_p in cands:
            if len(held) >= max_pos or cash < min_cash:
                break
            unit_krw = to_krw(cur_p, item["currency"], usdkrw)
            if unit_krw <= 0:
                continue
            shares = int(min(per_budget, cash) // unit_krw)
            while shares > 0 and (shares * unit_krw + int(shares * unit_krw * buy_bps / 10000.0)) > cash:
                shares -= 1
            if shares <= 0:
                continue
            spent = shares * unit_krw
            fee = int(spent * buy_bps / 10000.0)
            cash -= spent + fee
            held[item["ticker"]] = {
                "shares": shares,
                "avg": cur_p,
                "peak": cur_p,
                "basis": spent,
                "entry_fee": fee,
                "currency": item["currency"],
                "market": item["market"],
            }

        stock_val = sum(
            to_krw(pos["shares"] * cur_prices.get(t, pos["avg"]), pos["currency"], usdkrw)
            for t, pos in held.items()
        )
        eq = cash + stock_val
        if eq > peak_eq:
            peak_eq = eq
        dd = ((eq / peak_eq) - 1.0) * 100.0 if peak_eq > 0 else 0.0
        if dd < mdd_pct:
            mdd_pct = dd

    final_stock = sum(
        to_krw(pos["shares"] * float(ohlcv_map[t][1]["Close"].iloc[-1]), pos["currency"], usdkrw)
        for t, pos in held.items()
    )
    final_eq = cash + final_stock
    wins = sum(1 for c in closed if c["net_pnl_krw"] > 0)

    return {
        "model": model.get("model", "mf_v1"),
        "generated_at": datetime.now(KST).replace(microsecond=0).isoformat(),
        "universe_count": len(ohlcv_map),
        "lookback_days": start_offset,
        "step_days": step_days,
        "initial_capital_krw": round(init_cap),
        "final_equity_krw": round(final_eq),
        "return_pct": round(((final_eq / init_cap) - 1.0) * 100.0, 2),
        "mdd_pct": round(mdd_pct, 2),
        "closed_trades": len(closed),
        "win_rate_pct": round((wins / len(closed)) * 100.0, 1) if closed else None,
        "realized_pnl_krw": sum(c["net_pnl_krw"] for c in closed),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Replay mf_v1 multi-factor backtest over 2y daily OHLCV.")
    p.add_argument("--config", default="sim_config.json", help="전략 설정 JSON 경로")
    p.add_argument("--out", default="backtest_multifactor_result.json", help="결과 요약 JSON 출력 경로 (로컬 전용)")
    p.add_argument("--max-tickers", type=int, default=15, help="백테스트 종목 수 상한")
    p.add_argument("--step-days", type=int, default=5, help="리밸런싱 간격(거래일)")
    p.add_argument("--lookback-days", type=int, default=180, help="백테스트 기간(거래일)")
    p.add_argument("--no-cache", action="store_true", help="로컬 캐시 비활성화")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cfg = load_sim_config(args.config)
    summary = run_backtest(
        cfg=cfg,
        max_tickers=args.max_tickers,
        step_days=args.step_days,
        lookback_days=args.lookback_days,
        cache_dir=None if args.no_cache else str(ROOT_DIR / "cache"),
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out_path)
    logger.info(
        "mf_v1 백테스트 완료 -> %s (수익률 %+.2f%%, MDD %.2f%%, 청산 %d건)",
        out_path,
        summary["return_pct"],
        summary["mdd_pct"],
        summary["closed_trades"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
