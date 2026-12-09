"""
core/risk.py — 가상 포트폴리오 리스크·집중도·변동성·리밸런싱 분석 엔진 (Phase 16-A).

- 순수 함수 · 네트워크 호출 0 · Streamlit/backtest_buyline 의존 0.
- sim.json · signals.json · detail/*.json · charts/*.json(선택)을 읽기 전용으로 소비한다.
- 자동 주문을 생성하지 않으며, series가 없을 때 변동성·상관을 추정하지 않는다(null).
- 공개 L1 전용: L2 금지 키(value_krw·quantity·cost_krw·total_krw·cash 등)를 절대 포함하지 않는다.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1
MIN_COMMON_DAYS = 30
VOL_LOOKBACK_CLOSES = 60
ANNUALIZE_FACTOR = math.sqrt(252.0)
MAX_WARNINGS = 5
MAX_CORRELATIONS = 3
MAX_CORR_POSITIONS = 8
CORR_THRESHOLD = 0.7
MAX_REBALANCE = 3
REBALANCE_THRESHOLD_PCT = 3.0
CURRENCY_WARN_PCT = 70.0
CASH_LOW_PCT = 5.0


def _sf(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        v = float(val)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _opt_num(val: Any) -> Optional[float]:
    if isinstance(val, bool) or val is None:
        return None
    try:
        v = float(val)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _format_now(now: Any) -> str:
    if isinstance(now, datetime):
        dt = now if now.tzinfo else now.replace(tzinfo=KST)
        return dt.astimezone(KST).replace(microsecond=0).isoformat()
    if isinstance(now, str) and now.strip():
        return now.strip()
    return datetime.now(KST).replace(microsecond=0).isoformat()


def _normalize_pct_dict(raw_map: dict[str, float]) -> dict[str, float]:
    """양수 원시 비중 맵을 합 100.0(소수 1자리)으로 정규화하고 내림차순 정렬한다."""
    clean = {str(k): max(0.0, float(v)) for k, v in raw_map.items() if float(v) > 0}
    total = sum(clean.values())
    if total <= 0:
        return {}

    ordered_keys = sorted(clean.keys(), key=lambda k: (-clean[k], k))
    rounded = {k: round((clean[k] / total) * 100.0, 1) for k in ordered_keys}
    diff = round(100.0 - sum(rounded.values()), 1)
    if diff != 0.0 and ordered_keys:
        top_k = ordered_keys[0]
        rounded[top_k] = round(max(0.0, rounded[top_k] + diff), 1)
    return rounded


def _fmt_manwon(amount_krw: float) -> str:
    abs_val = abs(float(amount_krw))
    if abs_val >= 10_000:
        return f"{round(abs_val / 10_000):,}만원"
    return f"{round(abs_val):,}원"


def _clean_closes(raw: Any) -> list[float]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[float] = []
    for x in raw:
        v = _opt_num(x)
        if v is not None and v > 0:
            out.append(v)
    return out[-VOL_LOOKBACK_CLOSES:]


def _daily_returns(closes: list[float]) -> list[float]:
    if len(closes) < 2:
        return []
    return [(closes[i] / closes[i - 1]) - 1.0 for i in range(1, len(closes))]


def _sample_std(vals: list[float]) -> Optional[float]:
    n = len(vals)
    if n < 2:
        return None
    mean = sum(vals) / n
    var = sum((x - mean) ** 2 for x in vals) / (n - 1)
    return math.sqrt(max(0.0, var))


def _pearson_corr(xs: list[float], ys: list[float]) -> Optional[float]:
    n = min(len(xs), len(ys))
    if n < 2:
        return None
    x = xs[-n:]
    y = ys[-n:]
    mx = sum(x) / n
    my = sum(y) / n
    vx = sum((a - mx) ** 2 for a in x)
    vy = sum((b - my) ** 2 for b in y)
    if vx <= 0 or vy <= 0:
        return None
    cov = sum((a - mx) * (b - my) for a, b in zip(x, y))
    rho = cov / math.sqrt(vx * vy)
    return max(-1.0, min(1.0, rho)) if math.isfinite(rho) else None


def _extract_stop_price(detail: Optional[dict[str, Any]]) -> Optional[float]:
    if not isinstance(detail, dict):
        return None
    ep = detail.get("entry_plan")
    if isinstance(ep, dict):
        stop = _opt_num(ep.get("stop"))
        if stop is not None and stop > 0:
            return stop
    rr = detail.get("risk_reward")
    if isinstance(rr, dict):
        sup = _opt_num(rr.get("support"))
        if sup is not None and sup > 0:
            return sup
    return None


def build_risk_report(
    sim_doc: dict[str, Any],
    signals_doc: dict[str, Any],
    *,
    usdkrw: float | None = None,
    details: dict[str, dict[str, Any]] | None = None,
    series: dict[str, list[float]] | None = None,
    now: Any = None,
    risk_budget_pct: float = 2.0,
    max_single_pct: float = 25.0,
    sector_max_pct: float = 40.0,
    target_cash_pct: float = 20.0,
) -> dict[str, Any]:
    """
    가상 포트폴리오의 노출·집중도·경고·변동성·상관·손절 이격·리스크 예산·리밸런싱 제안을 산출한다.
    """
    sim = sim_doc if isinstance(sim_doc, dict) else {}
    sig_doc = signals_doc if isinstance(signals_doc, dict) else {}
    generated_at = _format_now(now or sim.get("generated_at"))

    # 환율 결정: 명시 usdkrw 우선 → sim_doc.usdkrw → signals_doc.market.usdkrw → 1400.0
    usdkrw_override_val = _opt_num(usdkrw)
    usdkrw_override = usdkrw_override_val is not None and usdkrw_override_val > 0
    sim_usdkrw = _opt_num(sim.get("usdkrw"))
    mkt_usdkrw = _opt_num((sig_doc.get("market") or {}).get("usdkrw")) if isinstance(sig_doc.get("market"), dict) else None
    if usdkrw_override:
        fx_rate = float(usdkrw_override_val)  # type: ignore[arg-type]
    elif sim_usdkrw is not None and sim_usdkrw > 0:
        fx_rate = float(sim_usdkrw)
    elif mkt_usdkrw is not None and mkt_usdkrw > 0:
        fx_rate = float(mkt_usdkrw)
    else:
        fx_rate = 1400.0

    # signals_doc 에서 ticker/code → sector·price 색인
    sig_by_ticker: dict[str, dict[str, Any]] = {}
    sig_by_code: dict[str, dict[str, Any]] = {}
    for s in sig_doc.get("signals") or []:
        if not isinstance(s, dict):
            continue
        tk = str(s.get("ticker") or "").strip()
        cd = str(s.get("code") or tk.split(".")[0]).strip()
        if tk:
            sig_by_ticker[tk] = s
        if cd:
            sig_by_code[cd] = s

    # 포지션 정규화 및 KRW 환산
    raw_positions = [p for p in (sim.get("positions") or []) if isinstance(p, dict)]
    positions: list[dict[str, Any]] = []
    for p in raw_positions:
        ticker = str(p.get("ticker") or "").strip()
        if not ticker:
            continue
        code = str(p.get("code") or ticker.split(".")[0]).strip()
        name = str(p.get("name") or ticker).strip()
        is_kr_tk = ticker.upper().endswith((".KS", ".KQ"))
        currency = str(p.get("currency") or ("KRW" if is_kr_tk else "USD")).upper()
        market = str(p.get("market") or ("KR" if currency == "KRW" or is_kr_tk else "US")).upper()
        shares = max(0.0, _sf(p.get("shares"), 0.0))

        sig_item = sig_by_ticker.get(ticker) or sig_by_code.get(code) or {}
        cur_price = _opt_num(p.get("current_price"))
        if cur_price is None or cur_price <= 0:
            cur_price = _opt_num(sig_item.get("price"))
        if cur_price is None or cur_price <= 0:
            cur_price = _opt_num(p.get("avg_price"))

        raw_eval_krw = _opt_num(p.get("eval_krw"))
        raw_eval_usd = _opt_num(p.get("eval_usd"))
        fx_mult = fx_rate if currency == "USD" else 1.0

        if currency == "USD":
            if usdkrw_override:
                if shares > 0 and cur_price is not None and cur_price > 0:
                    eval_krw = shares * cur_price * fx_rate
                elif raw_eval_usd is not None and raw_eval_usd >= 0:
                    eval_krw = raw_eval_usd * fx_rate
                elif raw_eval_krw is not None and raw_eval_krw >= 0:
                    if sim_usdkrw is not None and sim_usdkrw > 0:
                        eval_krw = raw_eval_krw * (fx_rate / sim_usdkrw)
                    else:
                        eval_krw = raw_eval_krw
                else:
                    eval_krw = 0.0
            else:
                if raw_eval_krw is not None and raw_eval_krw >= 0:
                    eval_krw = raw_eval_krw
                elif raw_eval_usd is not None and raw_eval_usd >= 0:
                    eval_krw = raw_eval_usd * fx_rate
                elif shares > 0 and cur_price is not None and cur_price > 0:
                    eval_krw = shares * cur_price * fx_rate
                else:
                    eval_krw = 0.0
        else:
            if raw_eval_krw is not None and raw_eval_krw >= 0:
                eval_krw = raw_eval_krw
            elif shares > 0 and cur_price is not None and cur_price > 0:
                eval_krw = shares * cur_price
            else:
                eval_krw = 0.0

        sector_raw = str(sig_item.get("sector") or p.get("sector") or "").strip()
        sector = sector_raw if sector_raw else "미분류"

        positions.append({
            "ticker": ticker,
            "code": code,
            "name": name,
            "market": market,
            "currency": currency,
            "fx_mult": fx_mult,
            "shares": shares,
            "current_price": cur_price,
            "eval_krw": max(0.0, float(eval_krw)),
            "raw_weight_pct": _opt_num(p.get("weight_pct")),
            "sector": sector,
        })

    cash_krw = max(0.0, _sf(sim.get("sim_cash_krw"), 0.0))
    stock_krw_sum = sum(p["eval_krw"] for p in positions)
    raw_total_krw = _opt_num(sim.get("sim_total_krw"))
    computed_total_krw = cash_krw + stock_krw_sum

    if (
        usdkrw_override
        or raw_total_krw is None
        or raw_total_krw <= 0
        or (computed_total_krw > 0 and abs(computed_total_krw - raw_total_krw) > max(1.0, raw_total_krw * 0.005))
    ):
        total_krw = computed_total_krw
    else:
        total_krw = float(raw_total_krw)

    # 1. 비중 산출: sim_doc.weight_pct 전체 사용 vs eval_krw/sim_total_krw 재계산 (둘 중 하나만, 혼용 금지)
    raw_cash_w = _opt_num(sim.get("cash_weight_pct"))
    can_use_reported_weights = (
        not usdkrw_override
        and len(positions) > 0
        and all(p["raw_weight_pct"] is not None and p["raw_weight_pct"] >= 0 for p in positions)
        and (raw_cash_w is not None and raw_cash_w >= 0 if cash_krw > 0 else True)
    )
    use_reported_weights = False
    if can_use_reported_weights:
        cw = float(raw_cash_w) if raw_cash_w is not None else 0.0
        sum_w = cw + sum(float(p["raw_weight_pct"]) for p in positions)
        if abs(sum_w - 100.0) <= 0.5:
            use_reported_weights = True

    if use_reported_weights:
        cash_w = float(raw_cash_w) if raw_cash_w is not None else 0.0
        for p in positions:
            p["weight_pct"] = float(p["raw_weight_pct"])
        cash_pct = round(cash_w, 1)
        stock_pct = round(sum(p["weight_pct"] for p in positions), 1)
        if abs((cash_pct + stock_pct) - 100.0) > 0.5:
            stock_pct = round(max(0.0, 100.0 - cash_pct), 1)
    else:
        if total_krw > 0:
            cash_w = (cash_krw / total_krw) * 100.0
            for p in positions:
                p["weight_pct"] = (p["eval_krw"] / total_krw) * 100.0
            cash_pct = round(cash_w, 1)
            stock_pct = round(max(0.0, 100.0 - cash_pct), 1) if positions else 0.0
        else:
            cash_w = 100.0
            for p in positions:
                p["weight_pct"] = 0.0
            cash_pct = 100.0
            stock_pct = 0.0

    # 2. 노출 (통화: 현금 KRW 포함 합 100 · 시장/섹터: 주식 비중 기준 합 100)
    cur_raw: dict[str, float] = {}
    if cash_w > 0:
        cur_raw["KRW"] = cur_raw.get("KRW", 0.0) + cash_w
    mkt_raw: dict[str, float] = {}
    sec_raw: dict[str, float] = {}
    for p in positions:
        w = p["weight_pct"]
        if w <= 0:
            continue
        cur_raw[p["currency"]] = cur_raw.get(p["currency"], 0.0) + w
        mkt_raw[p["market"]] = mkt_raw.get(p["market"], 0.0) + w
        sec_raw[p["sector"]] = sec_raw.get(p["sector"], 0.0) + w

    by_currency = _normalize_pct_dict(cur_raw) if cur_raw else {"KRW": 100.0}
    by_market = _normalize_pct_dict(mkt_raw)
    by_sector = _normalize_pct_dict(sec_raw)

    if by_sector:
        hhi_sector = round(sum((v / 100.0) ** 2 for v in by_sector.values()), 4)
        sector_top: Optional[str] = next(iter(by_sector.keys()))
    else:
        hhi_sector = 0.0
        sector_top = None

    # 3. 경고 (최대 5건, warn → info 순)
    warn_items: list[tuple[int, float, dict[str, str]]] = []
    for p in positions:
        w = round(p["weight_pct"], 1)
        if w >= max_single_pct:
            warn_items.append((
                0,
                w - max_single_pct,
                {
                    "code": "SINGLE",
                    "level": "warn",
                    "text": f"{p['name']} {w:.1f}% — 단일 종목 {max_single_pct:.0f}% 이하 권장",
                },
            ))
    for sec_name, pct in by_sector.items():
        if pct >= sector_max_pct:
            warn_items.append((
                0,
                pct - sector_max_pct,
                {
                    "code": "SECTOR",
                    "level": "warn",
                    "text": f"{sec_name} {pct:.1f}% — 섹터 {sector_max_pct:.0f}% 이하 권장",
                },
            ))
    for cur_name, pct in by_currency.items():
        if pct >= CURRENCY_WARN_PCT:
            warn_items.append((
                0,
                pct - CURRENCY_WARN_PCT,
                {
                    "code": "CURRENCY",
                    "level": "warn",
                    "text": f"{cur_name} {pct:.1f}% — 단일 통화 {CURRENCY_WARN_PCT:.0f}% 이하 권장",
                },
            ))
    if total_krw > 0 and cash_pct < CASH_LOW_PCT:
        warn_items.append((
            1,
            CASH_LOW_PCT - cash_pct,
            {
                "code": "CASH_LOW",
                "level": "info",
                "text": f"현금 {cash_pct:.1f}% — 현금 여력 {CASH_LOW_PCT:.0f}% 이상 권장",
            },
        ))

    warn_items.sort(key=lambda x: (x[0], -x[1], x[2]["code"], x[2]["text"]))
    warnings = [item[2] for item in warn_items[:MAX_WARNINGS]]

    # 4. 변동성 (series 없으면 null, 추정 금지)
    warnings_meta: list[str] = []
    vol_positions: dict[str, Optional[float]] = {}
    returns_by_ticker: dict[str, list[float]] = {}

    if series is None:
        for p in positions:
            vol_positions[p["ticker"]] = None
        portfolio_annual_pct: Optional[float] = None
    else:
        for p in positions:
            tk = p["ticker"]
            raw_s = series.get(tk) if isinstance(series, dict) else None
            if raw_s is None and isinstance(series, dict):
                raw_s = series.get(p["code"])
            closes = _clean_closes(raw_s)
            rets = _daily_returns(closes)
            if len(rets) >= 2:
                std = _sample_std(rets)
                vol_positions[tk] = round(std * ANNUALIZE_FACTOR * 100.0, 1) if std is not None else None
                returns_by_ticker[tk] = rets
            else:
                vol_positions[tk] = None

        # 포트폴리오 변동성: 보유 전 종목 공통 30거래일 이상 (수익률 29일 이상)
        active_pos = [p for p in positions if p["weight_pct"] > 0]
        if active_pos and all(len(returns_by_ticker.get(p["ticker"], [])) >= (MIN_COMMON_DAYS - 1) for p in active_pos):
            common_r = min(len(returns_by_ticker[p["ticker"]]) for p in active_pos)
            n_pos = len(active_pos)
            aligned = [returns_by_ticker[p["ticker"]][-common_r:] for p in active_pos]
            means = [sum(r) / common_r for r in aligned]
            ws = [p["weight_pct"] / 100.0 for p in active_pos]

            port_var = 0.0
            for i in range(n_pos):
                for j in range(n_pos):
                    cov_ij = sum((aligned[i][k] - means[i]) * (aligned[j][k] - means[j]) for k in range(common_r)) / (common_r - 1)
                    port_var += ws[i] * ws[j] * cov_ij
            portfolio_annual_pct = round(math.sqrt(max(0.0, port_var)) * ANNUALIZE_FACTOR * 100.0, 1)
        else:
            portfolio_annual_pct = None
            if active_pos:
                warnings_meta.append("공통 30거래일 이상 시계열 부족으로 포트폴리오 변동성을 산출하지 않았습니다.")

    # 5. 상관 (보유 2~8종 · 60일 피어슨 상관 상위 3쌍 중 |ρ| >= 0.7)
    correlations: list[dict[str, Any]] = []
    if series is not None and len(positions) >= 2:
        ranked_pos = sorted(positions, key=lambda p: -p["weight_pct"])[:MAX_CORR_POSITIONS]
        corr_cands: list[tuple[float, dict[str, Any]]] = []
        for i in range(len(ranked_pos)):
            for j in range(i + 1, len(ranked_pos)):
                pa, pb = ranked_pos[i], ranked_pos[j]
                ra = returns_by_ticker.get(pa["ticker"], [])
                rb = returns_by_ticker.get(pb["ticker"], [])
                common_r = min(len(ra), len(rb))
                if common_r < (MIN_COMMON_DAYS - 1):
                    continue
                rho = _pearson_corr(ra[-common_r:], rb[-common_r:])
                if rho is None or abs(rho) < CORR_THRESHOLD:
                    continue
                rho_r = round(rho, 2)
                same_sec = pa["sector"] == pb["sector"] and pa["sector"] != "미분류"
                if rho_r > 0:
                    note = "같은 업종 동시 하락 위험" if same_sec else "동시 변동 위험"
                else:
                    note = "강한 역상관"
                corr_cands.append((
                    abs(rho),
                    {
                        "a": pa["ticker"],
                        "b": pb["ticker"],
                        "rho": rho_r,
                        "text": f"{pa['name']}·{pb['name']} {rho_r:.2f} — {note}",
                    },
                ))
        corr_cands.sort(key=lambda x: (-x[0], x[1]["a"], x[1]["b"]))
        correlations = [c[1] for c in corr_cands[:MAX_CORRELATIONS]]

    # 6 & 7. 손절 이격 · 리스크 예산
    budget_krw = round(total_krw * float(risk_budget_pct) / 100.0)
    rb_positions: list[dict[str, Any]] = []
    det_map = details if isinstance(details, dict) else {}
    for p in positions:
        detail = det_map.get(p["ticker"]) or det_map.get(p["code"])
        stop_price = _extract_stop_price(detail)
        cur_p = p["current_price"]
        shares_val = int(round(p["shares"])) if abs(p["shares"] - round(p["shares"])) < 1e-6 else round(p["shares"], 4)

        if stop_price is not None and cur_p is not None and cur_p > 0:
            stop_dist_pct = round(((cur_p - stop_price) / cur_p) * 100.0, 2)
            if cur_p > stop_price:
                risk_per_share_krw = max(1.0, (cur_p - stop_price) * p["fx_mult"])
                allowed = int(math.floor(budget_krw / risk_per_share_krw))
            else:
                allowed = 0
            diff_sh = int(allowed - round(p["shares"])) if isinstance(shares_val, int) else round(allowed - p["shares"], 4)
            verdict = "over" if p["shares"] > allowed else "room"
            stop_out = round(stop_price, 0 if p["currency"] == "KRW" else 2)
        else:
            stop_out = None
            stop_dist_pct = None
            allowed = None
            diff_sh = None
            verdict = "unknown"

        rb_positions.append({
            "ticker": p["ticker"],
            "name": p["name"],
            "stop_price": stop_out,
            "stop_distance_pct": stop_dist_pct,
            "allowed_shares": allowed,
            "shares": shares_val,
            "diff_shares": diff_sh,
            "verdict": verdict,
        })

    # 8. 리밸런싱 제안 (현금 target_cash_pct + 보유 종목 동일가중 · 괴리 >= 3% · 최대 3건 · 주문 생성 금지)
    rebalance: list[dict[str, Any]] = []
    if total_krw > 0 and len(positions) > 0:
        threshold_krw = total_krw * (REBALANCE_THRESHOLD_PCT / 100.0)
        target_stock_total_pct = max(0.0, 100.0 - float(target_cash_pct))
        target_each_pct = target_stock_total_pct / len(positions)
        reb_cands: list[dict[str, Any]] = []

        for p in positions:
            cur_pct = round(p["weight_pct"], 1)
            tgt_pct = round(target_each_pct, 1)
            cur_krw = total_krw * (p["weight_pct"] / 100.0) if use_reported_weights else p["eval_krw"]
            tgt_krw = total_krw * (target_each_pct / 100.0)
            delta_krw = round(tgt_krw - cur_krw)
            if abs(delta_krw) >= threshold_krw:
                action = "축소" if delta_krw < 0 else "확대"
                reb_cands.append({
                    "ticker": p["ticker"],
                    "name": p["name"],
                    "action": action,
                    "current_pct": cur_pct,
                    "target_pct": tgt_pct,
                    "delta_krw": int(delta_krw),
                    "text": f"{p['name']} {cur_pct:.1f}% → {tgt_pct:.1f}% ({action} {_fmt_manwon(delta_krw)})",
                })

        # 현금 줄
        tgt_cash_krw = total_krw * (float(target_cash_pct) / 100.0)
        cur_cash_for_reb = total_krw * (cash_w / 100.0) if use_reported_weights else cash_krw
        cash_delta = round(tgt_cash_krw - cur_cash_for_reb)
        if abs(cash_delta) >= threshold_krw:
            action = "축소" if cash_delta < 0 else "확대"
            reb_cands.append({
                "ticker": "CASH",
                "name": "현금",
                "action": action,
                "current_pct": round(cash_pct, 1),
                "target_pct": round(float(target_cash_pct), 1),
                "delta_krw": int(cash_delta),
                "text": f"현금 {cash_pct:.1f}% → {target_cash_pct:.1f}% ({action} {_fmt_manwon(cash_delta)})",
            })

        reb_cands.sort(key=lambda r: (-abs(int(r["delta_krw"])), r["ticker"]))
        rebalance = reb_cands[:MAX_REBALANCE]

    # 9. summary_lines (항상 3줄 · 숫자 없으면 '—')
    if positions:
        kr_pct = by_market.get("KR", 0.0)
        us_pct = by_market.get("US", 0.0)
        mkt_part = f"국내 {kr_pct:.0f}%" if kr_pct >= us_pct else f"미국 {us_pct:.0f}%"
        if sector_top:
            top_sec_pct = by_sector.get(sector_top, 0.0)
            conc_tag = " (집중)" if top_sec_pct >= sector_max_pct else ""
            line1 = f"현금 {cash_pct:.1f}% · {mkt_part} · {sector_top} {top_sec_pct:.0f}%{conc_tag}"
        else:
            line1 = f"현금 {cash_pct:.1f}% · {mkt_part}"
    else:
        line1 = f"현금 {cash_pct:.1f}% · 보유 종목 없음"

    if portfolio_annual_pct is not None:
        line2 = f"포트폴리오 변동성 {portfolio_annual_pct:.1f}%/년"
    else:
        line2 = "포트폴리오 변동성 — (표본 부족)"

    if correlations:
        c0 = correlations[0]
        pair_label = str(c0["text"]).split(" — ")[0]
        line3 = f"상위 상관 {pair_label}"
    elif warnings:
        w0_head = str(warnings[0]["text"]).split(" — ")[0]
        line3 = f"주의 {len(warnings)}건 · {w0_head}"
    elif series is None:
        line3 = "상위 상관 — · 특이 집중 없음"
    else:
        line3 = "상위 상관 없음 · 특이 집중 없음"

    return {
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "as_of": {
            "sim_generated_at": sim.get("generated_at"),
            "signals_generated_at": sig_doc.get("generated_at"),
        },
        "totals": {
            "sim_total_krw": round(total_krw),
            "cash_krw": round(cash_krw),
            "cash_pct": cash_pct,
            "stock_pct": stock_pct,
            "usdkrw": round(fx_rate, 2),
        },
        "exposure": {
            "by_market": by_market,
            "by_currency": by_currency,
            "by_sector": by_sector,
            "hhi_sector": hhi_sector,
            "sector_top": sector_top,
        },
        "warnings": warnings,
        "volatility": {
            "portfolio_annual_pct": portfolio_annual_pct,
            "positions": vol_positions,
        },
        "correlations": correlations,
        "risk_budget": {
            "budget_pct": round(float(risk_budget_pct), 2),
            "budget_krw": int(budget_krw),
            "positions": rb_positions,
        },
        "rebalance": rebalance,
        "summary_lines": [line1, line2, line3],
        "warnings_meta": warnings_meta,
    }
