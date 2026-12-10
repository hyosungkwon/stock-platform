"""
core/journal.py — 모의투자 FIFO 매매일지 · 월별 손익/승률 리포트 엔진 (Phase 15-2).

- 순수 함수 · 네트워크 호출 0 (벤치마크 시계열은 호출자가 선택적으로 주입).
- sim.json 의 trades[] 를 읽기 전용으로 소비해 FIFO 라운드트립과 월별 통계를 파생한다.
- 공개 L1 전용: quantity·avg_price·cost_krw·value_krw·cash 등 L2 금지 키를 절대 포함하지 않는다.
"""

from __future__ import annotations

import math
from collections import deque
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1
MAX_ROUND_TRIPS = 200


def _sf(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _norm_date(raw: Any) -> str:
    s = str(raw or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    return ""


def _parse_date(d_str: str) -> Optional[date]:
    try:
        return date.fromisoformat(d_str[:10])
    except Exception:
        return None


def _calc_hold_days(entry_date: str, exit_date: str, fallback: Any = None) -> int:
    d0 = _parse_date(entry_date)
    d1 = _parse_date(exit_date)
    if d0 is not None and d1 is not None:
        return max(0, (d1 - d0).days)
    if fallback is not None:
        return max(0, int(_sf(fallback, 0.0)))
    return 0


def _format_now(now: Any) -> str:
    if isinstance(now, datetime):
        dt = now if now.tzinfo else now.replace(tzinfo=KST)
        return dt.astimezone(KST).replace(microsecond=0).isoformat()
    if isinstance(now, str) and now.strip():
        return now.strip()
    return datetime.now(KST).replace(microsecond=0).isoformat()


def _clean_shares(val: float) -> int | float:
    if abs(val - round(val)) < 1e-6:
        return int(round(val))
    return round(val, 4)


def _best_worst(trips: list[dict[str, Any]]) -> tuple[Optional[dict[str, Any]], Optional[dict[str, Any]]]:
    if not trips:
        return None, None
    best_t = max(trips, key=lambda r: (float(r["return_pct"]), int(r["net_pnl_krw"])))
    worst_t = min(trips, key=lambda r: (float(r["return_pct"]), int(r["net_pnl_krw"])))

    def _pick(t: dict[str, Any]) -> dict[str, Any]:
        return {
            "ticker": t["ticker"],
            "name": t["name"],
            "return_pct": t["return_pct"],
            "net_pnl_krw": t["net_pnl_krw"],
        }

    return _pick(best_t), _pick(worst_t)


def _aggregate_trips(trips: list[dict[str, Any]]) -> dict[str, Any]:
    cnt = len(trips)
    if cnt == 0:
        return {
            "closed_trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate_pct": None,
            "realized_pnl_krw": 0,
            "avg_return_pct": None,
            "payoff": None,
            "profit_factor": None,
            "avg_hold_days": None,
            "fees_krw": 0,
            "taxes_krw": 0,
            "best": None,
            "worst": None,
        }

    wins_list = [t for t in trips if int(t["net_pnl_krw"]) > 0]
    losses_list = [t for t in trips if int(t["net_pnl_krw"]) <= 0]
    wins = len(wins_list)
    losses = len(losses_list)

    realized = sum(int(t["net_pnl_krw"]) for t in trips)
    fees = sum(int(t["fee_krw"]) for t in trips)
    taxes = sum(int(t["tax_krw"]) for t in trips)
    avg_ret = sum(float(t["return_pct"]) for t in trips) / cnt
    avg_hold = sum(int(t["hold_days"]) for t in trips) / cnt

    avg_win_ret = (sum(float(t["return_pct"]) for t in wins_list) / wins) if wins else 0.0
    avg_loss_ret = (sum(float(t["return_pct"]) for t in losses_list) / losses) if losses else 0.0
    payoff = round(avg_win_ret / abs(avg_loss_ret), 2) if (wins and avg_loss_ret < 0) else None

    sum_win_krw = sum(int(t["net_pnl_krw"]) for t in wins_list)
    sum_loss_krw = abs(sum(int(t["net_pnl_krw"]) for t in losses_list))
    profit_factor = round(min(99.0, sum_win_krw / sum_loss_krw), 2) if sum_loss_krw > 0 else None

    best, worst = _best_worst(trips)
    return {
        "closed_trades": cnt,
        "wins": wins,
        "losses": losses,
        "win_rate_pct": round((wins / cnt) * 100.0, 1),
        "realized_pnl_krw": int(realized),
        "avg_return_pct": round(avg_ret, 2),
        "payoff": payoff,
        "profit_factor": profit_factor,
        "avg_hold_days": round(avg_hold, 1),
        "fees_krw": int(fees),
        "taxes_krw": int(taxes),
        "best": best,
        "worst": worst,
    }


def _bench_return_between(bench_close: Any, start_date: str, end_date: str) -> Optional[float]:
    """벤치마크 종가 시계열(pandas.Series 또는 {date: close} dict)의 기간 수익률(%). 없으면 None."""
    if bench_close is None or not start_date or not end_date:
        return None
    try:
        if isinstance(bench_close, dict):
            items = sorted((str(k)[:10], _sf(v, float("nan"))) for k, v in bench_close.items())
            items = [(d, v) for d, v in items if math.isfinite(v) and v > 0]
            if len(items) < 2:
                return None
            b0 = next((v for d, v in reversed(items) if d <= start_date), None)
            b1 = next((v for d, v in reversed(items) if d <= end_date), None)
            if b0 is None or b1 is None or b0 <= 0:
                return None
            return round(((b1 / b0) - 1.0) * 100.0, 2)

        # pandas Series 호환
        s = bench_close.dropna().sort_index()
        if len(s) < 2:
            return None
        s0 = s.loc[:start_date]
        s1 = s.loc[:end_date]
        if s0.empty or s1.empty:
            return None
        b0 = float(s0.iloc[-1])
        b1 = float(s1.iloc[-1])
        if not (math.isfinite(b0) and math.isfinite(b1)) or b0 <= 0:
            return None
        return round(((b1 / b0) - 1.0) * 100.0, 2)
    except Exception:
        return None


def build_sim_journal(
    sim_doc: dict[str, Any],
    history_doc: Optional[dict[str, Any]] = None,
    *,
    now: Any = None,
    bench_close: Any = None,
) -> dict[str, Any]:
    """
    sim.json 원장을 FIFO 라운드트립으로 짝지어 매매일지·월별 손익/승률 리포트를 생성한다.
    """
    sim = sim_doc if isinstance(sim_doc, dict) else {}
    usdkrw = max(1.0, _sf(sim.get("usdkrw"), 1400.0))
    generated_at = _format_now(now or sim.get("generated_at"))

    raw_trades = [t for t in (sim.get("trades") or []) if isinstance(t, dict)]
    # 원본 trades[] 는 최신순(insert(0))이므로 먼저 뒤집은 뒤 (at/date, BUY 우선) 오름차순 안정 정렬
    chronological = list(reversed(raw_trades))
    chronological.sort(
        key=lambda t: (
            str(t.get("at") or t.get("date") or ""),
            0 if str(t.get("action") or "").upper() == "BUY" else 1,
        )
    )

    queues: dict[str, deque[dict[str, Any]]] = {}
    round_trips_asc: list[dict[str, Any]] = []
    rt_seq = 0

    for tr in chronological:
        action = str(tr.get("action") or "").upper()
        ticker = str(tr.get("ticker") or "").strip()
        if not ticker or action not in ("BUY", "SELL"):
            continue

        shares = _sf(tr.get("shares"), 0.0)
        price = _sf(tr.get("price"), 0.0)
        if shares <= 0 or price <= 0:
            continue

        currency = str(tr.get("currency") or ("KRW" if ticker.endswith((".KS", ".KQ")) else "USD")).upper()
        fx = 1.0 if currency == "KRW" else usdkrw
        tr_date = _norm_date(tr.get("date") or tr.get("at"))
        fee_krw = int(round(_sf(tr.get("fee_krw"), 0.0)))
        tax_krw = int(round(_sf(tr.get("tax_krw"), 0.0)))
        name = str(tr.get("name") or ticker)

        if action == "BUY":
            queues.setdefault(ticker, deque()).append({
                "shares": shares,
                "price": price,
                "fee_krw": fee_krw,
                "date": tr_date,
                "name": name,
                "currency": currency,
            })
            continue

        # SELL: FIFO 큐에서 같은 ticker 를 앞에서부터 소진
        q = queues.setdefault(ticker, deque())
        rem_shares = shares
        rem_sell_fee = fee_krw
        rem_tax = tax_krw
        is_manual = bool(tr.get("order_source") or tr.get("order_id"))
        source = "manual" if is_manual else "auto"
        reason_code = str(tr.get("reason_code") or "")
        reason = str(tr.get("reason") or "")

        while rem_shares > 1e-9 and q:
            lot = q[0]
            lot_shares = float(lot["shares"])
            take = min(rem_shares, lot_shares)

            if abs(take - lot_shares) <= 1e-9:
                buy_fee_part = int(lot["fee_krw"])
                q.popleft()
            else:
                buy_fee_part = int(round(lot["fee_krw"] * (take / lot_shares)))
                lot["shares"] = lot_shares - take
                lot["fee_krw"] = int(lot["fee_krw"]) - buy_fee_part

            if abs(take - rem_shares) <= 1e-9:
                sell_fee_part = rem_sell_fee
                tax_part = rem_tax
            else:
                ratio = take / rem_shares
                sell_fee_part = int(round(rem_sell_fee * ratio))
                tax_part = int(round(rem_tax * ratio))
            rem_sell_fee -= sell_fee_part
            rem_tax -= tax_part
            rem_shares -= take

            entry_price = float(lot["price"])
            basis_krw = entry_price * take * fx
            proceeds_krw = price * take * fx
            gross_pnl_krw = round(proceeds_krw) - round(basis_krw)
            total_fee_krw = buy_fee_part + sell_fee_part
            net_pnl_krw = gross_pnl_krw - total_fee_krw - tax_part
            ret_pct = round((net_pnl_krw / basis_krw) * 100.0, 2) if basis_krw > 0 else 0.0
            hold_days = _calc_hold_days(lot["date"], tr_date, fallback=tr.get("hold_days"))

            rt_seq += 1
            code = ticker.split(".")[0]
            round_trips_asc.append({
                "id": f"{tr_date or 'rt'}-{code}-{rt_seq}",
                "ticker": ticker,
                "name": name or lot["name"],
                "currency": currency,
                "entry_date": lot["date"],
                "entry_price": round(entry_price, 0 if currency == "KRW" else 2),
                "exit_date": tr_date,
                "exit_price": round(price, 0 if currency == "KRW" else 2),
                "shares": _clean_shares(take),
                "hold_days": hold_days,
                "return_pct": ret_pct,
                "gross_pnl_krw": int(gross_pnl_krw),
                "fee_krw": int(total_fee_krw),
                "tax_krw": int(tax_part),
                "net_pnl_krw": int(net_pnl_krw),
                "reason_code": reason_code,
                "reason": reason,
                "source": source,
            })

    # 최신 청산순 정렬 + 최근 200건 유지
    round_trips_desc = list(reversed(round_trips_asc))
    round_trips_capped = round_trips_desc[:MAX_ROUND_TRIPS]

    # sim_history.points 월별 마지막 점 정리
    hist_points = [
        p for p in ((history_doc or {}).get("points") or [])
        if isinstance(p, dict) and len(_norm_date(p.get("date"))) == 10
    ]
    hist_points.sort(key=lambda p: _norm_date(p.get("date")))

    month_last_pt: dict[str, dict[str, Any]] = {}
    month_first_pt: dict[str, dict[str, Any]] = {}
    for pt in hist_points:
        d = _norm_date(pt.get("date"))
        ym = d[:7]
        if ym not in month_first_pt:
            month_first_pt[ym] = pt
        month_last_pt[ym] = pt

    # 월 목록 수집 (라운드트립 exit_date + sim_history)
    trips_by_month: dict[str, list[dict[str, Any]]] = {}
    for rt in round_trips_asc:
        ym = (rt.get("exit_date") or "")[:7]
        if len(ym) == 7 and ym[4] == "-":
            trips_by_month.setdefault(ym, []).append(rt)

    all_months_asc = sorted(set(trips_by_month.keys()) | set(month_last_pt.keys()))

    months_asc_out: list[dict[str, Any]] = []
    prev_hist_pt: Optional[dict[str, Any]] = None
    init_cap = max(1.0, _sf((history_doc or {}).get("initial_capital_krw") or sim.get("initial_capital_krw"), 10_000_000.0))

    for idx_m, ym in enumerate(all_months_asc):
        m_trips = trips_by_month.get(ym, [])
        agg = _aggregate_trips(m_trips)
        last_pt = month_last_pt.get(ym)
        first_pt = month_first_pt.get(ym)

        sim_total_end: Optional[int] = None
        month_ret: Optional[float] = None
        bench_pct: Optional[float] = None
        excess_pct: Optional[float] = None

        if last_pt is not None:
            sim_total_end = int(round(_sf(last_pt.get("sim_total_krw"), 0.0)))
            cur_ret = last_pt.get("return_pct")
            if cur_ret is None:
                cur_ret = ((sim_total_end / init_cap) - 1.0) * 100.0
            cur_ret_f = _sf(cur_ret, 0.0)
            if prev_hist_pt is None:
                # 첫 달: initial_capital_krw 대비
                month_ret = round(cur_ret_f, 2)
                start_d = _norm_date(first_pt.get("date")) if first_pt else ""
            else:
                prev_ret = prev_hist_pt.get("return_pct")
                if prev_ret is None:
                    prev_tot = _sf(prev_hist_pt.get("sim_total_krw"), init_cap)
                    prev_ret = ((prev_tot / init_cap) - 1.0) * 100.0
                month_ret = round(cur_ret_f - _sf(prev_ret, 0.0), 2)
                start_d = _norm_date(prev_hist_pt.get("date"))

            end_d = _norm_date(last_pt.get("date"))
            if start_d and end_d and start_d < end_d:
                bench_pct = _bench_return_between(bench_close, start_d, end_d)
                if bench_pct is not None and month_ret is not None:
                    excess_pct = round(month_ret - bench_pct, 2)
            prev_hist_pt = last_pt

        months_asc_out.append({
            "month": ym,
            **agg,
            "sim_total_krw_end": sim_total_end,
            "month_return_pct": month_ret,
            "bench_pct": bench_pct,
            "excess_pct": excess_pct,
        })

    months_desc = list(reversed(months_asc_out))

    # 전체 요약 (전체 라운드트립 기준)
    total_agg = _aggregate_trips(round_trips_asc)
    open_positions = len(sim.get("positions") or [])
    sim_pnl_krw = int(round(_sf(sim.get("sim_pnl_krw"), 0.0)))
    # 누적 실현손익은 sim.stats 의 전체 원장 필드를 우선한다. sim.trades 는 최근 60건만
    # 남으므로 청산이 60건을 넘으면 라운드트립 집계(창 기준)만으로는 모자란다.
    sim_stats = sim.get("stats") or {}
    closed_trades_total = int(_sf(sim_stats.get("closed_trades_total"), total_agg["closed_trades"]))
    realized_total = int(round(_sf(sim_stats.get("realized_pnl_krw_total"), total_agg["realized_pnl_krw"])))
    window_truncated = bool((sim_stats.get("window") or {}).get("truncated", False))
    open_unrealized_pnl_krw = sim_pnl_krw - realized_total
    sim_total_krw = int(round(_sf(sim.get("sim_total_krw"), init_cap)))
    total_return_pct = round(_sf(sim.get("return_pct"), ((sim_total_krw / init_cap) - 1.0) * 100.0), 2)

    summary = {
        "closed_trades": total_agg["closed_trades"],
        "wins": total_agg["wins"],
        "losses": total_agg["losses"],
        "win_rate_pct": total_agg["win_rate_pct"],
        "realized_pnl_krw": total_agg["realized_pnl_krw"],
        "avg_return_pct": total_agg["avg_return_pct"],
        "payoff": total_agg["payoff"],
        "profit_factor": total_agg["profit_factor"],
        "avg_hold_days": total_agg["avg_hold_days"],
        "best": total_agg["best"],
        "worst": total_agg["worst"],
        "open_positions": open_positions,
        "open_unrealized_pnl_krw": open_unrealized_pnl_krw,
        "sim_total_krw": sim_total_krw,
        "total_return_pct": total_return_pct,
        # 전체 원장 기준 누적값(창 밖 거래 포함) — 화면의 "누적 실현손익"이 쓴다.
        "closed_trades_total": closed_trades_total,
        "realized_pnl_krw_total": realized_total,
        "window_truncated": window_truncated,
        "window_trades_max": int(_sf((sim_stats.get("window") or {}).get("trades_max"), 60)),
    }

    return {
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "summary": summary,
        "months": months_desc,
        "round_trips": round_trips_capped,
    }
