"""
core/orders.py — 모의투자(L1 가상 장부) 수동 주문 큐(sim_orders.json) 정산 엔진.

텔레그램 챗봇(source="telegram")과 웹(source="web")이 저장소 루트 `sim_orders.json`에
주문을 적재하면, 스냅샷 실행 시 이 모듈이 단일 진실 원천(SSOT)으로 체결·거절·만료를
정산합니다.
"""

from __future__ import annotations

import copy
import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from core.market import (
    get_stock_name,
    resolve_ticker,
    ticker_code,
    ticker_currency,
    ticker_market,
)
from core.valuation import safe_number, to_krw

ORDER_SCHEMA = 1
MAX_ORDERS = 200
PRICE_GUARD_PCT = 15.0  # 지정가가 현재가 대비 ±15% 밖이면 거절
LIMIT_TTL_HOURS = 24    # 지정가 미체결은 24시간 뒤 만료
FUTURE_TS_TOLERANCE_MIN = 5

KST = timezone(timedelta(hours=9))
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
CODE_RE = re.compile(r"^(\d{6}(\.(KS|KQ))?|[A-Z][A-Z0-9.\-]{0,9})$")
VALID_ACTIONS = frozenset({"BUY", "SELL"})
VALID_SOURCES = frozenset({"telegram", "web"})


class OrderError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def _parse_iso(ts_str: str) -> datetime:
    if not isinstance(ts_str, str) or not ts_str.strip():
        raise OrderError("BAD_TS", "주문 시각(ts)이 비어 있습니다.")
    s = ts_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except Exception as e:
        raise OrderError("BAD_TS", f"잘못된 ISO8601 시각: {ts_str!r}") from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt


def _calc_hold_days(entry_date: str, today: str) -> int:
    try:
        d0 = datetime.strptime(str(entry_date)[:10], "%Y-%m-%d").date()
        d1 = datetime.strptime(str(today)[:10], "%Y-%m-%d").date()
        return max(0, (d1 - d0).days)
    except Exception:
        return 0


def _round_price(val: float, currency: str) -> float | int:
    return round(val) if str(currency).upper() == "KRW" else round(val, 2)


def _fmt_price(val: float, currency: str) -> str:
    if str(currency).upper() == "KRW":
        return f"{round(val):,}원"
    return f"${val:,.2f}"


def load_orders_doc(path: str | Path) -> Optional[dict]:
    """루트 sim_orders.json을 안전하게 읽습니다. 스키마 불일치 시 None 반환(장부 보호)."""
    p = Path(path)
    if not p.exists():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    if raw.get("schema") != ORDER_SCHEMA:
        return None
    orders = raw.get("orders")
    if not isinstance(orders, list):
        return None
    return raw


def trim_orders(orders: list[dict], max_orders: int = MAX_ORDERS) -> list[dict]:
    """최대 max_orders건 유지: 초과 시 processed==True 인 오래된 주문부터 제거(미처리 우선 보존)."""
    if len(orders) <= max_orders:
        return list(orders)
    drop_needed = len(orders) - max_orders
    keep_flags = [True] * len(orders)
    # 1차: processed==True 인 오래된 항목부터 제거
    for i, item in enumerate(orders):
        if drop_needed <= 0:
            break
        if isinstance(item, dict) and item.get("processed") is True:
            keep_flags[i] = False
            drop_needed -= 1
    # 2차: 여전히 초과하면(미처리만 200건 초과인 극단 상황) 가장 오래된 항목 제거
    for i in range(len(orders)):
        if drop_needed <= 0:
            break
        if keep_flags[i]:
            keep_flags[i] = False
            drop_needed -= 1
    return [item for item, keep in zip(orders, keep_flags) if keep]


def normalize_order(raw: dict, now_dt: Optional[datetime] = None) -> dict:
    """원본 주문 dict 검증 및 티커 정규화. 실패 시 OrderError 발생."""
    if not isinstance(raw, dict):
        raise OrderError("BAD_ORDER", "주문 항목은 객체여야 합니다.")

    oid = raw.get("id")
    if not isinstance(oid, str) or not ID_RE.fullmatch(oid):
        raise OrderError("BAD_ID", f"유효하지 않은 주문 ID: {oid!r}")

    ref_now = now_dt or datetime.now(KST)
    ts_dt = _parse_iso(raw.get("ts", ""))
    if ts_dt - ref_now > timedelta(minutes=FUTURE_TS_TOLERANCE_MIN):
        raise OrderError("BAD_TS", f"주문 시각이 현재보다 5분 이상 미래입니다: {raw.get('ts')}")

    action = str(raw.get("action", "")).strip().upper()
    if action not in VALID_ACTIONS:
        raise OrderError("BAD_ACTION", f"허용되지 않는 action: {raw.get('action')!r}")

    source = str(raw.get("source", "")).strip().lower()
    if source not in VALID_SOURCES:
        raise OrderError("BAD_SOURCE", f"허용되지 않는 source: {raw.get('source')!r}")

    code_raw = str(raw.get("code", "")).strip().upper()
    if not code_raw or not CODE_RE.fullmatch(code_raw):
        raise OrderError("UNKNOWN_CODE", f"유효하지 않은 종목코드: {raw.get('code')!r}")

    try:
        ticker = resolve_ticker(code_raw)
    except Exception as e:
        raise OrderError("UNKNOWN_CODE", f"종목코드 정규화 실패: {code_raw}") from e
    if not ticker:
        raise OrderError("UNKNOWN_CODE", f"종목코드 정규화 실패: {code_raw}")

    qty_raw = raw.get("qty")
    if isinstance(qty_raw, bool) or not isinstance(qty_raw, int) or qty_raw < 0:
        raise OrderError("QTY_INVALID", f"수량(qty)은 0 이상의 정수여야 합니다: {qty_raw!r}")
    if action == "BUY" and qty_raw == 0:
        raise OrderError("QTY_INVALID", "매수 수량은 1 이상이어야 합니다.")

    price_raw = raw.get("price")
    price: Optional[float] = None
    if price_raw is not None:
        if isinstance(price_raw, bool) or not isinstance(price_raw, (int, float)):
            raise OrderError("BAD_PRICE", f"가격은 숫자 또는 null이어야 합니다: {price_raw!r}")
        pf = float(price_raw)
        if not math.isfinite(pf) or pf <= 0:
            raise OrderError("BAD_PRICE", f"가격은 0보다 커야 합니다: {price_raw!r}")
        price = pf

    name = str(raw.get("name") or "").strip() or get_stock_name(ticker)
    note = str(raw.get("note") or "").strip()[:40]
    processed = bool(raw.get("processed", False))

    return {
        "id": oid,
        "ts": str(raw.get("ts")).strip(),
        "ts_dt": ts_dt,
        "action": action,
        "code": ticker_code(ticker),
        "ticker": ticker,
        "name": name,
        "market": ticker_market(ticker),
        "currency": ticker_currency(ticker),
        "qty": qty_raw,
        "price": price,
        "source": source,
        "note": note,
        "processed": processed,
    }


def split_pending(
    orders: list[dict],
    processed_ids: set[str],
    now_dt: Optional[datetime] = None,
) -> tuple[list[dict], list[dict], list[dict]]:
    """
    반환: (적용 후보, 이미 로그에 있어 재적용 금지인데 processed=false인 것, 만료 후보)
    """
    ref_now = now_dt or datetime.now(KST)
    candidates: list[dict] = []
    already_logged: list[dict] = []
    expired_candidates: list[dict] = []

    if not isinstance(orders, list):
        return candidates, already_logged, expired_candidates

    for raw in orders:
        if not isinstance(raw, dict):
            candidates.append(raw)
            continue
        if raw.get("processed") is True:
            continue
        oid = raw.get("id")
        if isinstance(oid, str) and oid in processed_ids:
            already_logged.append(raw)
            continue
        if raw.get("price") is not None:
            try:
                ts_dt = _parse_iso(str(raw.get("ts", "")))
                if ref_now - ts_dt > timedelta(hours=LIMIT_TTL_HOURS):
                    expired_candidates.append(raw)
                    continue
            except OrderError:
                pass
        candidates.append(raw)

    return candidates, already_logged, expired_candidates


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


def apply_manual_orders(
    *,
    orders: Any,
    processed_ids: set[str],
    sim_cash: float,
    positions: list[dict],
    trades: list[dict],
    price_map: dict[str, float],
    usdkrw: float,
    cfg: dict,
    generated_at: str,
    sig_by_ticker: Optional[dict[str, dict]] = None,
) -> dict:
    """
    미처리 수동 주문을 가상 장부에 정산하고 마킹 결과와 로그를 반환합니다.
    """
    out_positions = [copy.deepcopy(p) for p in (positions or [])]
    out_trades = [copy.deepcopy(t) for t in (trades or [])]
    cash = float(sim_cash)

    if not isinstance(orders, list):
        return {
            "sim_cash_krw": cash,
            "positions": out_positions,
            "trades": out_trades[:60],
            "orders": [],
            "applied": [],
            "rejected": [],
            "ids_marked": [],
        }

    try:
        now_dt = _parse_iso(generated_at)
    except OrderError:
        now_dt = datetime.now(KST)
    today = str(generated_at)[:10] if generated_at and len(str(generated_at)) >= 10 else now_dt.strftime("%Y-%m-%d")

    fee_policy = (cfg or {}).get("fee_policy") or {}
    buy_bps = float(fee_policy.get("buy_bps", 1.5))
    sell_bps = float(fee_policy.get("sell_bps", 1.5))
    tax_bps_kr = float(fee_policy.get("tax_bps_kr", 20.0))
    tax_bps_us = float(fee_policy.get("tax_bps_us", 0.0))

    seen_processed = set(processed_ids or ())
    out_orders: list[dict] = []
    applied: list[dict] = []
    rejected: list[dict] = []
    ids_marked: list[str] = []

    def _mark_reject(entry: dict, oid: str, code_val: str, name_val: str, action_val: str, qty_val: Any, ts_val: str, reason_code: str, message: str) -> None:
        entry["processed"] = True
        entry["processed_at"] = generated_at
        entry["reject"] = {"reason_code": reason_code, "message": message}
        if oid:
            seen_processed.add(oid)
            ids_marked.append(oid)
        rejected.append({
            "id": oid,
            "ts": ts_val,
            "action": action_val,
            "code": code_val,
            "name": name_val,
            "qty": qty_val,
            "status": "REJECTED",
            "reason_code": reason_code,
            "message": message,
        })

    for raw in orders:
        if not isinstance(raw, dict):
            continue
        entry = copy.deepcopy(raw)
        if entry.get("processed") is True:
            out_orders.append(entry)
            continue

        raw_id = str(entry.get("id") or "")
        # 2) 이미 로그에 있어 재적용 금지 (processed=true 마킹만 복구)
        if raw_id and raw_id in seen_processed:
            entry["processed"] = True
            entry.setdefault("processed_at", generated_at)
            ids_marked.append(raw_id)
            out_orders.append(entry)
            continue

        # 3) 스키마 검증 & 티커 정규화
        try:
            norm = normalize_order(entry, now_dt=now_dt)
        except OrderError as e:
            _mark_reject(
                entry,
                raw_id,
                str(entry.get("code") or ""),
                str(entry.get("name") or ""),
                str(entry.get("action") or ""),
                entry.get("qty"),
                str(entry.get("ts") or ""),
                e.code,
                e.message,
            )
            out_orders.append(entry)
            continue

        oid = norm["id"]
        ticker = norm["ticker"]
        code = norm["code"]
        name = norm["name"]
        action = norm["action"]
        qty = norm["qty"]
        limit_price = norm["price"]
        currency = norm["currency"]
        market = norm["market"]
        source = norm["source"]
        source_label = "텔레그램 주문" if source == "telegram" else "웹 주문"
        sig = (sig_by_ticker or {}).get(ticker)

        # 4) 현재가 결정
        pos_idx = next((i for i, p in enumerate(out_positions) if p.get("ticker") == ticker), -1)
        current = safe_number(price_map.get(ticker), 0.0)
        if current <= 0 and pos_idx >= 0:
            current = safe_number(out_positions[pos_idx].get("current_price"), 0.0)

        if current <= 0:
            _mark_reject(entry, oid, code, name, action, qty, norm["ts"], "NO_PRICE", f"현재가 조회 불가 ({ticker})")
            out_orders.append(entry)
            continue

        # 5) 지정가 가드 (±15%)
        if limit_price is not None:
            dev_pct = abs(limit_price / current - 1.0) * 100.0
            if dev_pct > PRICE_GUARD_PCT:
                _mark_reject(
                    entry,
                    oid,
                    code,
                    name,
                    action,
                    qty,
                    norm["ts"],
                    "PRICE_OUT_OF_RANGE",
                    f"현재가 {_fmt_price(current, currency)} 대비 15% 밖({_fmt_price(limit_price, currency)})",
                )
                out_orders.append(entry)
                continue

        is_expired = (limit_price is not None) and (now_dt - norm["ts_dt"] > timedelta(hours=LIMIT_TTL_HOURS))

        # 6) BUY
        if action == "BUY":
            if limit_price is not None and current > limit_price:
                if is_expired:
                    _mark_reject(
                        entry, oid, code, name, action, qty, norm["ts"],
                        "EXPIRED", f"지정가({_fmt_price(limit_price, currency)}) 24시간 미체결 만료",
                    )
                # 미체결 대기: processed=False 유지
                out_orders.append(entry)
                continue

            fill_price = min(limit_price, current) if limit_price is not None else current
            rounded_fill = _round_price(fill_price, currency)
            unit_krw = to_krw(fill_price, currency, usdkrw)
            amount_krw = round(qty * unit_krw)
            fee_krw = int(amount_krw * buy_bps / 10000.0)

            if amount_krw + fee_krw > cash:
                _mark_reject(
                    entry,
                    oid,
                    code,
                    name,
                    action,
                    qty,
                    norm["ts"],
                    "INSUFFICIENT_CASH",
                    f"필요 {amount_krw + fee_krw:,}원 / 가용 {round(cash):,}원",
                )
                out_orders.append(entry)
                continue

            max_order_krw = int(safe_number((cfg or {}).get("max_order_krw"), 0))
            if max_order_krw > 0 and amount_krw > max_order_krw:
                _mark_reject(
                    entry,
                    oid,
                    code,
                    name,
                    action,
                    qty,
                    norm["ts"],
                    "ORDER_EXCEEDS_MAX",
                    f"1회 주문 상한 초과 (주문 {amount_krw:,}원 / 상한 {max_order_krw:,}원)",
                )
                out_orders.append(entry)
                continue

            cash -= (amount_krw + fee_krw)

            if pos_idx >= 0:
                pos = out_positions[pos_idx]
                old_shares = int(safe_number(pos.get("shares"), 0))
                old_avg = safe_number(pos.get("avg_price"), fill_price)
                new_shares = old_shares + qty
                new_avg = (old_avg * old_shares + fill_price * qty) / new_shares
                pos["shares"] = new_shares
                pos["avg_price"] = _round_price(new_avg, currency)
                pos["current_price"] = _round_price(current, currency)
                pos["peak_price"] = _round_price(max(safe_number(pos.get("peak_price"), old_avg), fill_price, current), currency)
                pos["entry_fee_krw"] = int(safe_number(pos.get("entry_fee_krw"), 0)) + fee_krw
                # entry_date 는 최초 진입일 유지
            else:
                out_positions.append({
                    "ticker": ticker,
                    "code": code,
                    "name": name,
                    "market": market,
                    "currency": currency,
                    "shares": qty,
                    "avg_price": rounded_fill,
                    "current_price": _round_price(current, currency),
                    "peak_price": _round_price(max(fill_price, current), currency),
                    "entry_fee_krw": fee_krw,
                    "entry_date": today,
                })

            price_desc = f"지정가 {_fmt_price(limit_price, currency)}" if limit_price is not None else "시장가"
            reason_txt = f"{source_label} · {price_desc}" + (f" ({norm['note']})" if norm["note"] else "")

            out_trades.insert(0, {
                "date": today,
                "at": generated_at,
                "action": "BUY",
                "ticker": ticker,
                "name": name,
                "currency": currency,
                "shares": qty,
                "price": rounded_fill,
                "amount_krw": amount_krw,
                "return_pct": 0.0,
                "reason_code": "MANUAL_BUY",
                "reason": reason_txt,
                "signal": _trade_signal_snapshot(sig),
                "fee_krw": fee_krw,
                "tax_krw": 0,
                "net_pnl_krw": None,
                "hold_days": None,
                "order_id": oid,
                "order_source": source,
            })

            entry["name"] = name
            entry["processed"] = True
            entry["processed_at"] = generated_at
            entry["fill"] = {
                "price": rounded_fill,
                "qty": qty,
                "amount_krw": amount_krw,
                "fee_krw": fee_krw,
                "tax_krw": 0,
                "net_pnl_krw": None,
            }
            seen_processed.add(oid)
            ids_marked.append(oid)
            applied.append({
                "id": oid,
                "ts": norm["ts"],
                "action": "BUY",
                "code": code,
                "name": name,
                "qty": qty,
                "status": "FILLED",
                "fill_price": rounded_fill,
                "amount_krw": amount_krw,
                "fee_krw": fee_krw,
                "tax_krw": 0,
                "net_pnl_krw": None,
                "message": "체결",
            })
            out_orders.append(entry)
            continue

        # 7) SELL
        if pos_idx < 0:
            _mark_reject(entry, oid, code, name, action, qty, norm["ts"], "NO_POSITION", f"보유 종목 없음 ({name})")
            out_orders.append(entry)
            continue

        pos = out_positions[pos_idx]
        pos_shares = int(safe_number(pos.get("shares"), 0))
        sell_qty = pos_shares if qty == 0 else qty
        if sell_qty <= 0 or sell_qty > pos_shares:
            _mark_reject(
                entry,
                oid,
                code,
                name,
                action,
                qty,
                norm["ts"],
                "QTY_EXCEEDS_POSITION",
                f"보유 {pos_shares}주 / 주문 {sell_qty}주",
            )
            out_orders.append(entry)
            continue

        if limit_price is not None and current < limit_price:
            if is_expired:
                _mark_reject(
                    entry, oid, code, name, action, qty, norm["ts"],
                    "EXPIRED", f"지정가({_fmt_price(limit_price, currency)}) 24시간 미체결 만료",
                )
            out_orders.append(entry)
            continue

        fill_price = max(limit_price, current) if limit_price is not None else current
        rounded_fill = _round_price(fill_price, currency)
        pos_currency = str(pos.get("currency") or currency)
        proceeds_krw = to_krw(sell_qty * fill_price, pos_currency, usdkrw)
        sell_fee_krw = int(proceeds_krw * sell_bps / 10000.0)
        is_kr_pos = (pos.get("market") == "KR") or (pos_currency.upper() == "KRW")
        tax_bps = tax_bps_kr if is_kr_pos else tax_bps_us
        tax_krw = int(proceeds_krw * tax_bps / 10000.0)

        avg_p = safe_number(pos.get("avg_price"), fill_price)
        basis_krw = to_krw(sell_qty * avg_p, pos_currency, usdkrw)
        old_entry_fee = int(safe_number(pos.get("entry_fee_krw"), 0))
        entry_fee_part = int(old_entry_fee * sell_qty / pos_shares) if pos_shares > 0 else 0
        net_pnl_krw = round(proceeds_krw) - round(basis_krw) - entry_fee_part - sell_fee_krw - tax_krw
        ret_pct = ((fill_price / avg_p) - 1.0) * 100.0 if avg_p > 0 else 0.0
        hold_days = _calc_hold_days(str(pos.get("entry_date", today)), today)

        cash += max(0.0, proceeds_krw - sell_fee_krw - tax_krw)
        if sell_qty >= pos_shares:
            out_positions.pop(pos_idx)
        else:
            pos["shares"] = pos_shares - sell_qty
            pos["entry_fee_krw"] = max(0, old_entry_fee - entry_fee_part)

        qty_desc = "전량 매도" if qty == 0 else f"{sell_qty}주 매도"
        price_desc = f"지정가 {_fmt_price(limit_price, pos_currency)}" if limit_price is not None else "시장가"
        reason_txt = f"{source_label} · {qty_desc} ({price_desc})" + (f" ({norm['note']})" if norm["note"] else "")

        out_trades.insert(0, {
            "date": today,
            "at": generated_at,
            "action": "SELL",
            "ticker": ticker,
            "name": pos.get("name", name),
            "currency": pos_currency,
            "shares": sell_qty,
            "price": rounded_fill,
            "amount_krw": round(proceeds_krw),
            "return_pct": round(ret_pct, 2),
            "reason_code": "MANUAL_SELL",
            "reason": reason_txt,
            "signal": _trade_signal_snapshot(sig),
            "fee_krw": sell_fee_krw,
            "tax_krw": tax_krw,
            "net_pnl_krw": net_pnl_krw,
            "hold_days": hold_days,
            "order_id": oid,
            "order_source": source,
        })

        entry["name"] = pos.get("name", name)
        entry["processed"] = True
        entry["processed_at"] = generated_at
        entry["fill"] = {
            "price": rounded_fill,
            "qty": sell_qty,
            "amount_krw": round(proceeds_krw),
            "fee_krw": sell_fee_krw,
            "tax_krw": tax_krw,
            "net_pnl_krw": net_pnl_krw,
        }
        seen_processed.add(oid)
        ids_marked.append(oid)
        applied.append({
            "id": oid,
            "ts": norm["ts"],
            "action": "SELL",
            "code": code,
            "name": pos.get("name", name),
            "qty": sell_qty,
            "status": "FILLED",
            "fill_price": rounded_fill,
            "amount_krw": round(proceeds_krw),
            "fee_krw": sell_fee_krw,
            "tax_krw": tax_krw,
            "net_pnl_krw": net_pnl_krw,
            "message": "체결",
        })
        out_orders.append(entry)

    return {
        "sim_cash_krw": cash,
        "positions": out_positions,
        "trades": out_trades[:60],
        "orders": trim_orders(out_orders, MAX_ORDERS),
        "applied": applied,
        "rejected": rejected,
        "ids_marked": ids_marked,
    }
