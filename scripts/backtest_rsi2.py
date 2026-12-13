#!/usr/bin/env python3
"""
scripts/backtest_rsi2.py — 래리 코너스 200·2·10·5 (RSI-2) 한국장 10년 백테스트 (Phase 17-C-2).

사용 예시:
    python scripts/backtest_rsi2.py --out docs/data/rsi2_backtest.json --years 10 --cache-dir cache
    python scripts/backtest_rsi2.py --out docs/data/rsi2_backtest.json --years 10 --max-tickers 40

규칙:
  - 대상: signals.json 중 market == "KR" 종목 (기본 전체, --max-tickers로 제한 가능)
  - 데이터: core.market.fetch_ohlcv(t, period="10y", cache_dir="cache", ttl_sec=86400)
  - 신호 판정: core.rsi2.evaluate_signal import (규칙 복제 금지)
  - 진입: 신호일 다음 거래일 시가 (시가 > 신호일 종가 * 1.05 이면 skipped_gap_up)
  - 1회 1포지션 · 보유 중 재신호 무시
  - 청산 우선순위: ① 손절(low <= 진입가*0.93 → min(open, 손절가)) ② 당일 close > MA5 → 종가 ③ 10거래일째 종가
  - 순수익률: (청산가 / 진입가 - 1) * 100 - 0.23 (buy 1.5 + sell 1.5 + tax 20 bps)
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.market import fetch_ohlcv  # noqa: E402
from core.rsi2 import (  # noqa: E402
    RSI2_ENTRY_MAX,
    RSI2_EXIT_MA,
    RSI2_MAX_HOLD,
    RSI2_PERIOD,
    RSI2_STOP_PCT,
    RSI2_TREND_MA,
    evaluate_signal,
)
from core.snapshot import SIM_DEFAULTS, load_sim_config, now_kst_iso, sanitize_json  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("backtest_rsi2")

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1
GAP_SKIP_PCT = 5.0
DEFAULT_BARS_MIN = 500
MAX_BY_TICKER = 40
BT_DISCLAIMER = "과거 데이터 백테스트 · 미래 수익 보장 아님 · 투자 조언 아님"


def _write_json_atomic(path: Path, payload: dict, compact: bool = False) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    if compact:
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    else:
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(path)
    return path.stat().st_size


def _load_json(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _confidence_label(trades: int) -> str:
    cnt = int(trades)
    if cnt < 30:
        return "낮음"
    if cnt < 100:
        return "보통"
    return "높음"


def _fee_total_pct(fee_policy: Optional[dict[str, Any]] = None) -> tuple[float, dict[str, float]]:
    fp = fee_policy or SIM_DEFAULTS["fee_policy"]
    buy_bps = float(fp.get("buy_bps", 1.5))
    sell_bps = float(fp.get("sell_bps", 1.5))
    tax_bps = float(fp.get("tax_bps_kr", 20.0))
    total_pct = (buy_bps + sell_bps + tax_bps) / 100.0
    return total_pct, {"buy_bps": buy_bps, "sell_bps": sell_bps, "tax_bps_kr": tax_bps}


def run_rsi2_backtest_single(
    df: pd.DataFrame,
    *,
    entry_mode: str = "open_next",
    fee_policy: Optional[dict[str, Any]] = None,
    gap_skip_pct: float = GAP_SKIP_PCT,
    stop_pct: float = RSI2_STOP_PCT,
    max_hold_days: int = RSI2_MAX_HOLD,
) -> dict[str, Any]:
    """
    단일 종목 OHLCV DataFrame에 대해 RSI-2 눌림목 백테스트를 수행한다.
    신호 판정은 반드시 core.rsi2.evaluate_signal을 호출한다.
    """
    if df is None or df.empty or "Close" not in df.columns:
        return {"trades": [], "skipped_gap_up": 0, "from_date": None, "to_date": None}

    work = df.copy()
    work["Close"] = pd.to_numeric(work["Close"], errors="coerce")
    work["Open"] = pd.to_numeric(work["Open"], errors="coerce") if "Open" in work.columns else work["Close"]
    work["Low"] = pd.to_numeric(work["Low"], errors="coerce") if "Low" in work.columns else work["Close"]
    work = work.dropna(subset=["Close"])
    work["Open"] = work["Open"].fillna(work["Close"])
    work["Low"] = work["Low"].fillna(work["Close"])

    n = len(work)
    min_needed = RSI2_TREND_MA + 2
    if n < min_needed:
        return {"trades": [], "skipped_gap_up": 0, "from_date": None, "to_date": None}

    closes = work["Close"].to_numpy(dtype=np.float64)
    opens = work["Open"].to_numpy(dtype=np.float64)
    lows = work["Low"].to_numpy(dtype=np.float64)
    ma200_arr = work["Close"].rolling(RSI2_TREND_MA).mean().to_numpy(dtype=np.float64)
    ma5_arr = work["Close"].rolling(RSI2_EXIT_MA).mean().to_numpy(dtype=np.float64)

    if isinstance(work.index, pd.DatetimeIndex):
        dates = [d.strftime("%Y-%m-%d") for d in work.index]
    else:
        dates = [str(d)[:10] for d in work.index]

    fee_pct, _ = _fee_total_pct(fee_policy)
    stop_mult = 1.0 + float(stop_pct) / 100.0
    gap_mult = 1.0 + float(gap_skip_pct) / 100.0

    trades: list[dict[str, Any]] = []
    skipped_gap_up = 0
    equity_curve: dict[str, float] = {}
    eq = 1.0

    in_pos = False
    entry_idx = -1
    entry_price = 0.0
    entry_date = ""
    worst_mtm_ret = 0.0

    # 신호 판정 시작 인덱스: RSI2_TREND_MA (= 200, 즉 201번째 봉)
    i = RSI2_TREND_MA
    while i < n:
        if in_pos:
            hold_days = (i - entry_idx + 1) if entry_mode == "open_next" else (i - entry_idx)
            stop_px = entry_price * stop_mult

            # 보유 중 장중/종가 평가손익(MDD 계산용)
            day_low = lows[i]
            day_open = opens[i]
            day_close = closes[i]
            m5 = ma5_arr[i]

            exit_px: Optional[float] = None
            exit_reason: Optional[str] = None

            # 청산 우선순위: ① 손절 ② 당일 close > MA5 ③ 보유 상한 10거래일
            if math.isfinite(day_low) and day_low <= stop_px:
                exit_px = min(day_open, stop_px) if math.isfinite(day_open) and day_open > 0 else stop_px
                exit_reason = "stop"
            elif math.isfinite(m5) and math.isfinite(day_close) and day_close > m5:
                exit_px = day_close
                exit_reason = "ma5"
            elif hold_days >= int(max_hold_days):
                exit_px = day_close
                exit_reason = "max_hold"

            mtm_px = exit_px if exit_px is not None else day_close
            if entry_price > 0 and math.isfinite(mtm_px):
                cur_mtm = (mtm_px / entry_price - 1.0) * 100.0
                if cur_mtm < worst_mtm_ret:
                    worst_mtm_ret = cur_mtm

            if exit_px is not None and entry_price > 0:
                ret_pct = (exit_px / entry_price - 1.0) * 100.0 - fee_pct
                eq *= max(0.0, 1.0 + ret_pct / 100.0)
                equity_curve[dates[i]] = eq
                trades.append({
                    "entry_date": entry_date,
                    "exit_date": dates[i],
                    "year": entry_date[:4],
                    "entry_price": float(entry_price),
                    "exit_price": float(exit_px),
                    "ret_pct": float(ret_pct),
                    "hold_days": int(max(1, hold_days)),
                    "exit_reason": exit_reason,
                    "min_mtm_ret_pct": float(min(worst_mtm_ret, ret_pct)),
                })
                in_pos = False
                entry_idx = -1
                entry_price = 0.0
                entry_date = ""
                worst_mtm_ret = 0.0
            else:
                equity_curve[dates[i]] = eq * (mtm_px / entry_price) if (entry_price > 0 and math.isfinite(mtm_px)) else eq

            i += 1
            continue

        equity_curve[dates[i]] = eq

        # 미보유 상태: 200일선 위일 때만 core.rsi2.evaluate_signal 호출 (200일선 이하는 반드시 below_ma200)
        if math.isfinite(ma200_arr[i]) and closes[i] > ma200_arr[i]:
            window_closes = closes[i - RSI2_TREND_MA : i + 1]
            ev = evaluate_signal(window_closes)
            if ev.get("state") == "signal":
                if entry_mode == "open_next":
                    if i + 1 >= n:
                        break
                    next_open = opens[i + 1]
                    sig_close = closes[i]
                    if not (math.isfinite(next_open) and next_open > 0 and math.isfinite(sig_close) and sig_close > 0):
                        i += 1
                        continue
                    if next_open > sig_close * gap_mult:
                        skipped_gap_up += 1
                        i += 1
                        continue
                    in_pos = True
                    entry_idx = i + 1
                    entry_price = float(next_open)
                    entry_date = dates[i + 1]
                    worst_mtm_ret = 0.0
                    # 다음 루프(i + 1)에서 진입 당일 손절/MA5 청산 여부를 검사한다
                    i += 1
                    continue
                else:
                    # close 진입: 신호일 종가로 진입하고 다음 봉부터 청산 검사
                    if i + 1 >= n:
                        break
                    sig_close = closes[i]
                    if math.isfinite(sig_close) and sig_close > 0:
                        in_pos = True
                        entry_idx = i
                        entry_price = float(sig_close)
                        entry_date = dates[i]
                        worst_mtm_ret = 0.0

        i += 1

    return {
        "trades": trades,
        "skipped_gap_up": skipped_gap_up,
        "from_date": dates[0],
        "to_date": dates[-1],
        "equity_curve": equity_curve,
    }


def _portfolio_mdd_pct(equity_curves: list[dict[str, float]]) -> Optional[float]:
    """종목별 일간 복리+보유평가 자산곡선을 동일비중 평균해 포트폴리오 MDD(%)를 계산한다."""
    if not equity_curves:
        return None
    all_dates = sorted({d for curve in equity_curves for d in curve.keys()})
    if not all_dates:
        return 0.0
    n_curves = len(equity_curves)
    last_vals = [1.0] * n_curves
    peak = 1.0
    max_dd = 0.0
    for dt in all_dates:
        s = 0.0
        for idx, curve in enumerate(equity_curves):
            v = curve.get(dt)
            if v is not None:
                last_vals[idx] = v
            s += last_vals[idx]
        port_eq = s / n_curves
        if port_eq > peak:
            peak = port_eq
        if peak > 0:
            dd = (port_eq / peak) - 1.0
            if dd < max_dd:
                max_dd = dd
    return round(max_dd * 100.0, 1)


def summarize_trades(trades: list[dict[str, Any]]) -> dict[str, Any]:
    cnt = len(trades)
    if cnt == 0:
        return {
            "trades": 0,
            "win_rate_pct": 0.0,
            "avg_ret_pct": 0.0,
            "median_ret_pct": 0.0,
            "avg_win_pct": None,
            "avg_loss_pct": None,
            "payoff": None,
            "profit_factor": None,
            "expectancy_pct": 0.0,
            "mdd_pct": 0.0,
            "best_pct": None,
            "worst_pct": None,
            "avg_hold_days": 0.0,
            "confidence": _confidence_label(0),
            "exit_reasons": {"ma5_pct": 0.0, "stop_pct": 0.0, "max_hold_pct": 0.0},
        }

    ordered = sorted(trades, key=lambda t: (t.get("exit_date") or "", t.get("entry_date") or ""))
    rets = [float(t["ret_pct"]) for t in ordered]
    holds = [int(t["hold_days"]) for t in ordered]

    wins = [r for r in rets if r > 0.0]
    losses = [r for r in rets if r <= 0.0]

    win_rate = round(len(wins) / cnt * 100.0, 1)
    avg_ret = round(float(np.mean(rets)), 2)
    med_ret = round(float(np.median(rets)), 2)
    avg_win = round(float(np.mean(wins)), 2) if wins else None
    avg_loss = round(float(np.mean(losses)), 2) if losses else None

    payoff: Optional[float] = None
    if avg_win is not None and avg_loss is not None and abs(avg_loss) > 1e-9:
        payoff = round(avg_win / abs(avg_loss), 2)

    profit_factor: Optional[float] = None
    sum_wins = sum(wins)
    sum_losses = abs(sum(losses))
    if sum_losses > 1e-9:
        profit_factor = round(sum_wins / sum_losses, 2)

    # 복리 자산곡선 + 보유 중 평가손익 포함 MDD
    equity = 1.0
    peak_eq = 1.0
    max_dd = 0.0
    for t in ordered:
        mtm_r = float(t.get("min_mtm_ret_pct", t["ret_pct"]))
        trough_eq = equity * max(0.0, 1.0 + mtm_r / 100.0)
        if peak_eq > 0:
            dd_intra = (trough_eq / peak_eq) - 1.0
            if dd_intra < max_dd:
                max_dd = dd_intra
        equity *= max(0.0, 1.0 + float(t["ret_pct"]) / 100.0)
        if equity > peak_eq:
            peak_eq = equity
        if peak_eq > 0:
            dd_post = (equity / peak_eq) - 1.0
            if dd_post < max_dd:
                max_dd = dd_post

    ma5_cnt = sum(1 for t in ordered if t.get("exit_reason") == "ma5")
    stop_cnt = sum(1 for t in ordered if t.get("exit_reason") == "stop")
    ma5_pct = round(ma5_cnt / cnt * 100.0, 1)
    stop_pct_val = round(stop_cnt / cnt * 100.0, 1)
    max_hold_pct = round(max(0.0, 100.0 - ma5_pct - stop_pct_val), 1)

    return {
        "trades": cnt,
        "win_rate_pct": win_rate,
        "avg_ret_pct": avg_ret,
        "median_ret_pct": med_ret,
        "avg_win_pct": avg_win,
        "avg_loss_pct": avg_loss,
        "payoff": payoff,
        "profit_factor": profit_factor,
        "expectancy_pct": avg_ret,
        "mdd_pct": round(max_dd * 100.0, 1),
        "best_pct": round(max(rets), 2),
        "worst_pct": round(min(rets), 2),
        "avg_hold_days": round(float(np.mean(holds)), 1),
        "confidence": _confidence_label(cnt),
        "exit_reasons": {
            "ma5_pct": ma5_pct,
            "stop_pct": stop_pct_val,
            "max_hold_pct": max_hold_pct,
        },
    }


def _summarize_by_year(trades: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[float]] = {}
    for t in trades:
        yr = str(t.get("year") or "")[:4]
        if len(yr) == 4 and yr.isdigit():
            groups.setdefault(yr, []).append(float(t["ret_pct"]))
    out: dict[str, dict[str, Any]] = {}
    for yr in sorted(groups.keys()):
        rets = groups[yr]
        cnt = len(rets)
        wins = sum(1 for r in rets if r > 0.0)
        out[yr] = {
            "trades": cnt,
            "win_rate_pct": round(wins / cnt * 100.0, 1) if cnt else 0.0,
            "avg_ret_pct": round(float(np.mean(rets)), 2) if cnt else 0.0,
        }
    return out


def _is_fresh(out_path: Path, stale_days: int) -> bool:
    if stale_days <= 0 or not out_path.exists():
        return False
    doc = _load_json(out_path)
    if not doc or not isinstance(doc.get("generated_at"), str):
        return False
    try:
        gen_dt = datetime.fromisoformat(doc["generated_at"])
        if gen_dt.tzinfo is None:
            gen_dt = gen_dt.replace(tzinfo=KST)
        age = datetime.now(KST) - gen_dt.astimezone(KST)
        return age.total_seconds() < stale_days * 86400
    except Exception:
        return False


def build_rsi2_backtest(
    *,
    signals_path: Path = Path("docs/data/signals.json"),
    sim_config_path: Path = Path("sim_config.json"),
    years: int = 10,
    cache_dir: Optional[str] = "cache",
    max_tickers: int = 0,
    bars_min: int = DEFAULT_BARS_MIN,
    entry_mode: str = "open_next",
    max_fetch_seconds: float = 480.0,
) -> dict[str, Any]:
    sig_doc = _load_json(signals_path)
    if not sig_doc or not isinstance(sig_doc.get("signals"), list):
        raise RuntimeError(f"signals.json을 읽을 수 없습니다: {signals_path}")

    kr_stocks: list[dict[str, str]] = []
    seen_tk: set[str] = set()
    for row in sig_doc["signals"]:
        if not isinstance(row, dict) or row.get("market") != "KR":
            continue
        tk = str(row.get("ticker") or "").strip()
        if not tk or tk in seen_tk:
            continue
        seen_tk.add(tk)
        kr_stocks.append({
            "ticker": tk,
            "code": str(row.get("code") or tk.split(".")[0]).strip(),
            "name": str(row.get("name") or tk).strip(),
        })

    if max_tickers > 0:
        kr_stocks = kr_stocks[:max_tickers]

    sim_cfg = load_sim_config(sim_config_path)
    fee_policy = sim_cfg.get("fee_policy") or SIM_DEFAULTS["fee_policy"]
    _, fee_meta = _fee_total_pct(fee_policy)

    period_str = f"{max(1, int(years))}y"
    all_trades: list[dict[str, Any]] = []
    close_entry_trades: list[dict[str, Any]] = []
    equity_curves: list[dict[str, float]] = []
    by_ticker_raw: list[tuple[str, dict[str, Any]]] = []
    warnings: list[str] = []

    tested = 0
    skipped = 0
    skipped_gap_up = 0
    from_dates: list[str] = []
    to_dates: list[str] = []

    t0 = time.monotonic()
    for idx, st in enumerate(kr_stocks, start=1):
        if max_fetch_seconds > 0 and (time.monotonic() - t0) > max_fetch_seconds and tested >= 40:
            warnings.append(f"수집 시간 상한({int(max_fetch_seconds)}초) 도달로 {idx - 1}/{len(kr_stocks)}종목까지만 집계")
            skipped += len(kr_stocks) - (idx - 1)
            break

        tk = st["ticker"]
        code = st["code"]
        name = st["name"]
        try:
            df = fetch_ohlcv(tk, period=period_str, cache_dir=cache_dir, ttl_sec=86400)
        except Exception as e:
            warnings.append(f"{code}({name}) 수집 실패: {e}")
            skipped += 1
            continue

        if df is None or df.empty or len(df) < int(bars_min):
            bar_cnt = 0 if df is None else len(df)
            warnings.append(f"{code}({name}) 표본 부족: {bar_cnt}봉 < {bars_min}봉")
            skipped += 1
            continue

        tested += 1
        res_main = run_rsi2_backtest_single(df, entry_mode=entry_mode, fee_policy=fee_policy)
        t_list = res_main["trades"]
        all_trades.extend(t_list)
        if res_main.get("equity_curve"):
            equity_curves.append(res_main["equity_curve"])
        skipped_gap_up += int(res_main["skipped_gap_up"])
        if res_main["from_date"]:
            from_dates.append(res_main["from_date"])
        if res_main["to_date"]:
            to_dates.append(res_main["to_date"])

        if t_list:
            rets = [float(t["ret_pct"]) for t in t_list]
            wins = sum(1 for r in rets if r > 0.0)
            by_ticker_raw.append((
                code,
                {
                    "name": name,
                    "trades": len(rets),
                    "win_rate_pct": round(wins / len(rets) * 100.0, 1),
                    "avg_ret_pct": round(float(np.mean(rets)), 2),
                },
            ))

        # 민감도 변형: 신호일 종가 진입
        res_close = run_rsi2_backtest_single(df, entry_mode="close", fee_policy=fee_policy)
        close_entry_trades.extend(res_close["trades"])

        if idx % 20 == 0 or idx == len(kr_stocks):
            logger.info("진행 %d/%d (유효 %d, 누적 거래 %d건, %.1fs)", idx, len(kr_stocks), tested, len(all_trades), time.monotonic() - t0)

    if tested == 0:
        raise RuntimeError("유효한 백테스트 종목이 0건입니다.")

    result = summarize_trades(all_trades)
    port_mdd = _portfolio_mdd_pct(equity_curves)
    if port_mdd is not None:
        result["mdd_pct"] = port_mdd
    by_year = _summarize_by_year(all_trades)

    close_sum = summarize_trades(close_entry_trades)
    close_variant = {
        "trades": close_sum["trades"],
        "win_rate_pct": close_sum["win_rate_pct"],
        "avg_ret_pct": close_sum["avg_ret_pct"],
    }

    by_ticker_raw.sort(key=lambda kv: (kv[1]["trades"], kv[1]["avg_ret_pct"]), reverse=True)
    truncated = len(by_ticker_raw) > MAX_BY_TICKER
    by_ticker = {k: v for k, v in by_ticker_raw[:MAX_BY_TICKER]}

    now_iso = now_kst_iso()
    win_from = min(from_dates) if from_dates else now_iso[:10]
    win_to = max(to_dates) if to_dates else now_iso[:10]

    caveats = [
        f"생존편향: 오늘도 상장된 국내 {len(kr_stocks)}종목만 대상이며 상장폐지·합병 종목은 미포함",
        "배당·세금 변동 미반영: 자동조정 종가(auto_adjust)와 고정 23bps(매수 1.5·매도 1.5·거래세 20bps) 적용",
        "유동성·호가 슬리피지 미반영: 시가·종가 체결 가정이며 거래량 부족·호가 갭 비용은 별도",
    ]

    return sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": now_iso,
        "window": {
            "from": win_from,
            "to": win_to,
            "years": int(years),
            "bars_min": int(bars_min),
        },
        "params": {
            "trend_ma": RSI2_TREND_MA,
            "rsi_period": RSI2_PERIOD,
            "rsi_entry_max": RSI2_ENTRY_MAX,
            "exit_ma": RSI2_EXIT_MA,
            "max_hold_days": RSI2_MAX_HOLD,
            "stop_pct": RSI2_STOP_PCT,
            "entry": entry_mode,
            "gap_skip_pct": GAP_SKIP_PCT,
        },
        "fees": fee_meta,
        "universe": {
            "market": "KR",
            "tickers": len(kr_stocks),
            "tested": tested,
            "skipped": skipped,
        },
        "result": result,
        "by_year": by_year,
        "variants": {
            "close_entry": close_variant,
        },
        "by_ticker": by_ticker,
        "skipped_gap_up": skipped_gap_up,
        "caveats": caveats,
        "warnings": warnings[:30],
        "truncated": truncated,
        "disclaimer": BT_DISCLAIMER,
    })


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run 10-year KR RSI-2 (200-2-10-5) pullback backtest.")
    parser.add_argument("--out", default="docs/data/rsi2_backtest.json", help="출력 JSON 경로")
    parser.add_argument("--signals", default="docs/data/signals.json", help="signals.json 경로")
    parser.add_argument("--sim-config", default="sim_config.json", help="sim_config.json 경로")
    parser.add_argument("--years", type=int, default=10, help="백테스트 기간(년, 기본 10)")
    parser.add_argument("--cache-dir", default="cache", help="OHLCV 캐시 디렉터리 (기본: cache)")
    parser.add_argument("--max-tickers", type=int, default=0, help="최대 종목 수 (0=전체)")
    parser.add_argument("--bars-min", type=int, default=DEFAULT_BARS_MIN, help="최소 일봉 수 (기본: 500)")
    parser.add_argument("--entry", choices=["open_next", "close"], default="open_next", help="진입 방식")
    parser.add_argument("--if-stale", type=int, default=0, help="N일 이내 생성 파일이 있으면 스킵 (0=항상 실행)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out_path = Path(args.out)

    if args.if_stale > 0 and _is_fresh(out_path, args.if_stale):
        logger.info("%s 이(가) 최근 %d일 이내 갱신되어 스킵합니다.", out_path, args.if_stale)
        return 0

    try:
        doc = build_rsi2_backtest(
            signals_path=Path(args.signals),
            sim_config_path=Path(args.sim_config),
            years=args.years,
            cache_dir=args.cache_dir or None,
            max_tickers=max(0, int(args.max_tickers)),
            bars_min=max(RSI2_TREND_MA + 2, int(args.bars_min)),
            entry_mode=args.entry,
        )
    except Exception as e:
        logger.error("RSI-2 백테스트 실패(직전 파일 유지): %s", e)
        return 1

    size = _write_json_atomic(out_path, doc, compact=False)
    if size > 38 * 1024:
        size = _write_json_atomic(out_path, doc, compact=True)

    # meta.json files[]에 rsi2_backtest.json 등록
    meta_path = out_path.parent / "meta.json"
    meta_doc = _load_json(meta_path)
    if meta_doc is not None and isinstance(meta_doc.get("files"), list):
        if out_path.name not in meta_doc["files"]:
            meta_doc["files"].append(out_path.name)
            _write_json_atomic(meta_path, meta_doc, compact=False)

    res = doc["result"]
    logger.info(
        "RSI-2 백테스트 완료: %s (%.1f KB) — 유효 %d/%d종목, %d건, 승률 %.1f%%, 평균 %+.2f%%, MDD %.1f%%",
        out_path,
        size / 1024.0,
        doc["universe"]["tested"],
        doc["universe"]["tickers"],
        res["trades"],
        res["win_rate_pct"],
        res["avg_ret_pct"],
        res["mdd_pct"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
