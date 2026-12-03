"""
hub/calc/networth.py — SweetHome × stock-platform 통합 총자산 · 내집마련 준비도 계산기.

데이터 공개 등급 엄수:
  - L2 개인 파일(holdings.json, assets.json, networth.json, networth_history.db):
    NAS 내부 디렉터리(HUB_DATA_DIR)에만 보관. 절대 GitHub 커밋 금지.
  - L2' 공개 파일(networth_public.json):
    금액 전부 제거, 준비도(%)와 구간 표기(gap_band)만 포함.
"""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import requests

from core.market import is_korean_ticker
from core.valuation import safe_number

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1


def now_kst_iso() -> str:
    return datetime.now(KST).replace(microsecond=0).isoformat()


def load_json_file(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("JSON 읽기 실패 (%s): %s", path, e)
        return default


def load_home_config(config_path: str | Path) -> dict:
    cfg = load_json_file(Path(config_path), default={})
    defaults = {
        "complex": "기흥역더퍼스트푸르지오",
        "complex_id": 1040,
        "area_m2": 84.92,
        "target_price_krw": 970_000_000,
        "target_date": "2026-12-31",
        "ltv_pct": 40,
        "acquisition_cost_krw": 34_000_000,
        "loan_rate_pct": 5.1,
        "lease_reminder_date": "2026-12-26",
        "show_amounts_public": False,
        "sweethome_base_url": "https://raw.githubusercontent.com/hyosungkwon/sweethome/main/frontend/public/data",
        "signals_url": "https://raw.githubusercontent.com/hyosungkwon/stock-platform/main/docs/data/signals.json",
    }
    defaults.update(cfg or {})
    return defaults


def format_gap_band(gap_krw: float) -> str:
    """금액 노출 없이 부족액을 1억 원 구간 문자열로 마스킹합니다."""
    if gap_krw <= 0:
        return "목표 달성"
    eok = int(gap_krw // 100_000_000)
    if eok <= 0:
        return "1억 원 미만"
    return f"{eok}억 원대"


def fetch_sweethome_source(home_cfg: dict, timeout: int = 10) -> dict:
    """
    SweetHome 공개 JSON(latest.json, bargains.json)을 읽기 전용으로 조회해
    대상 단지(complex_id / complex명)의 최신 실거래·급매 여부를 추출합니다.
    """
    base = str(home_cfg.get("sweethome_base_url", "")).rstrip("/")
    complex_name = str(home_cfg.get("complex", ""))
    complex_id = home_cfg.get("complex_id")
    default_source = {
        "latest_tx": None,
        "latest_tx_krw": int(home_cfg.get("target_price_krw", 970_000_000)),
        "bargain": False,
    }
    if not base:
        return default_source

    def _matches(item: dict) -> bool:
        if not isinstance(item, dict):
            return False
        cid = item.get("complex_id") or item.get("complexId") or item.get("id")
        cname = str(item.get("complex") or item.get("complex_name") or item.get("aptName") or "")
        if complex_id is not None and cid is not None and str(cid) == str(complex_id):
            return True
        if complex_name and complex_name in cname:
            return True
        return False

    def _extract_price_krw(item: dict) -> Optional[int]:
        for key in ("price_krw", "dealAmountKrw", "amount_krw"):
            if item.get(key):
                return int(round(safe_number(item[key])))
        for key in ("price_man", "deal_amount", "price"):
            v = safe_number(item.get(key))
            if v > 0:
                # 만원 단위(예: 97000) vs 원 단위 구분
                return int(round(v * 10_000 if v < 10_000_000 else v))
        return None

    source = dict(default_source)
    try:
        r = requests.get(f"{base}/latest.json", timeout=timeout)
        if r.ok:
            data = r.json()
            items = data if isinstance(data, list) else data.get("items", data.get("transactions", []))
            matched = [it for it in items if _matches(it)]
            if matched:
                top = matched[0]
                tx_date = top.get("date") or top.get("deal_date") or top.get("contract_date")
                tx_price = _extract_price_krw(top)
                if tx_date:
                    source["latest_tx"] = str(tx_date)
                if tx_price:
                    source["latest_tx_krw"] = tx_price
    except Exception as e:
        logger.debug("SweetHome latest.json 조회 스킵: %s", e)

    try:
        r = requests.get(f"{base}/bargains.json", timeout=timeout)
        if r.ok:
            data = r.json()
            items = data if isinstance(data, list) else data.get("items", data.get("bargains", []))
            source["bargain"] = any(_matches(it) for it in items)
    except Exception as e:
        logger.debug("SweetHome bargains.json 조회 스킵: %s", e)

    return source


def _sum_asset_bucket(bucket: Any) -> tuple[int, int]:
    """
    assets.json의 cash / savings 항목을 dict, list, 숫자 형태 모두 호환 파싱합니다.
    Returns: (total_krw, count)
    """
    if isinstance(bucket, (int, float)):
        return int(round(max(0.0, safe_number(bucket)))), 1
    if isinstance(bucket, dict):
        if "value_krw" in bucket:
            return int(round(max(0.0, safe_number(bucket["value_krw"])))), int(bucket.get("accounts", 1))
        if "amount" in bucket:
            return int(round(max(0.0, safe_number(bucket["amount"])))), 1
        vals = [max(0.0, safe_number(v)) for v in bucket.values() if isinstance(v, (int, float))]
        return int(round(sum(vals))), len(vals)
    if isinstance(bucket, list):
        total = 0.0
        for item in bucket:
            if isinstance(item, dict):
                total += max(0.0, safe_number(item.get("amount", item.get("value_krw", 0))))
            elif isinstance(item, (int, float)):
                total += max(0.0, safe_number(item))
        return int(round(total)), len(bucket)
    return 0, 0


def evaluate_holdings(
    holdings: dict,
    price_map: dict[str, float],
    usdkrw: float,
) -> dict:
    """L2 개인 보유 종목 평가액·원금·손익 계산."""
    rate_usd = safe_number(usdkrw, 1400.0)
    value_krw = 0.0
    cost_krw = 0.0
    positions = 0

    for ticker, info in (holdings or {}).items():
        if not isinstance(info, dict):
            continue
        qty = max(0.0, safe_number(info.get("quantity", info.get("shares", 0))))
        if qty <= 0:
            continue
        avg_p = max(0.0, safe_number(info.get("avg_price", info.get("buy_price", 0))))
        cur_p = safe_number(price_map.get(ticker), avg_p)
        fx = 1.0 if is_korean_ticker(ticker) else rate_usd

        value_krw += cur_p * qty * fx
        cost_krw += avg_p * qty * fx
        positions += 1

    pnl_krw = value_krw - cost_krw
    pnl_pct = round(((value_krw / cost_krw) - 1.0) * 100.0, 2) if cost_krw > 0 else 0.0

    return {
        "value_krw": int(round(value_krw)),
        "cost_krw": int(round(cost_krw)),
        "pnl_krw": int(round(pnl_krw)),
        "pnl_pct": pnl_pct,
        "usdkrw": round(rate_usd, 2),
        "positions": positions,
    }


def calculate_networth(
    holdings: dict,
    assets_data: dict,
    home_cfg: dict,
    price_map: dict[str, float],
    usdkrw: float,
    sweethome_source: Optional[dict] = None,
    as_of: Optional[str] = None,
) -> dict:
    """
    ROADMAP §5.2 공식에 따른 networth.json(L2, NAS 내부 전용) 계산.

    공식(2026-12-03 아침 브리핑 기준):
      - max_loan_krw        = target_price_krw * ltv_pct / 100   (9.7억 * 40% = 3.88억)
      - down_payment_krw    = target_price_krw - max_loan_krw    (5.82억)
      - required_krw        = down_payment_krw + acquisition_cost_krw (5.82억 + 0.34억 = 6.16억)
      - have_krw            = 현금 + 예적금 (보증금은 liquid에 미포함, 별도 표기)
      - gap_krw             = max(0, required_krw - have_krw)
      - readiness_pct       = have_krw / required_krw * 100
      - monthly_interest_krw = actual_loan_krw * (loan_rate_pct / 100) / 12
    """
    as_of_iso = as_of or now_kst_iso()
    stock_eval = evaluate_holdings(holdings, price_map, usdkrw)

    cash_krw, cash_accounts = _sum_asset_bucket((assets_data or {}).get("cash", []))
    savings_krw, _ = _sum_asset_bucket((assets_data or {}).get("savings", []))

    raw_dep = (assets_data or {}).get("jeonse_deposit", {})
    if isinstance(raw_dep, dict):
        dep_krw = int(round(max(0.0, safe_number(raw_dep.get("value_krw", raw_dep.get("amount", 0))))))
        dep_note = str(raw_dep.get("note", "월세 보증금(회수 가능)"))
    else:
        dep_krw = int(round(max(0.0, safe_number(raw_dep))))
        dep_note = "월세 보증금(회수 가능)"

    # liquid_krw: 보증금 제외 유동성 자산(주식 + 현금 + 예적금)
    liquid_krw = stock_eval["value_krw"] + cash_krw + savings_krw
    total_krw = liquid_krw + dep_krw

    # 내집마련 목표 계산
    target_price_krw = int(round(safe_number(home_cfg.get("target_price_krw"), 970_000_000)))
    ltv_pct = safe_number(home_cfg.get("ltv_pct"), 40.0)
    acquisition_cost_krw = int(round(safe_number(home_cfg.get("acquisition_cost_krw"), 34_000_000)))
    loan_rate_pct = safe_number(home_cfg.get("loan_rate_pct"), 5.1)

    max_loan_krw = int(round(target_price_krw * (ltv_pct / 100.0)))
    down_payment_krw = target_price_krw - max_loan_krw
    required_krw = down_payment_krw + acquisition_cost_krw

    # §5.2: have_krw = 현금 + 예적금 (보증금은 별도 표기)
    have_krw = cash_krw + savings_krw
    gap_krw = max(0, required_krw - have_krw)
    readiness_pct = round((have_krw / required_krw) * 100.0, 1) if required_krw > 0 else 0.0

    # 실제 필요 대출액 = min(max_loan_krw, max(0, target_price_krw + acquisition_cost_krw - have_krw))
    total_need = target_price_krw + acquisition_cost_krw
    actual_loan_krw = min(max_loan_krw, max(0, total_need - have_krw))
    monthly_interest_krw = int(round(actual_loan_krw * (loan_rate_pct / 100.0) / 12.0))

    src = sweethome_source or {
        "latest_tx": None,
        "latest_tx_krw": target_price_krw,
        "bargain": False,
    }

    return {
        "schema": SCHEMA_VERSION,
        "as_of": as_of_iso,
        "assets": {
            "stock": stock_eval,
            "cash": {"value_krw": cash_krw, "accounts": cash_accounts},
            "savings": {"value_krw": savings_krw},
            "jeonse_deposit": {"value_krw": dep_krw, "note": dep_note},
        },
        "total_krw": total_krw,
        "liquid_krw": liquid_krw,
        "home": {
            "complex": str(home_cfg.get("complex", "기흥역더퍼스트푸르지오")),
            "area_m2": float(safe_number(home_cfg.get("area_m2"), 84.92)),
            "target_price_krw": target_price_krw,
            "target_date": str(home_cfg.get("target_date", "2026-12-31")),
            "ltv_pct": int(round(ltv_pct)),
            "max_loan_krw": max_loan_krw,
            "down_payment_krw": down_payment_krw,
            "acquisition_cost_krw": acquisition_cost_krw,
            "required_krw": required_krw,
            "have_krw": have_krw,
            "gap_krw": gap_krw,
            "readiness_pct": readiness_pct,
            "loan_rate_pct": round(loan_rate_pct, 2),
            "monthly_interest_krw": monthly_interest_krw,
            "source": src,
        },
        "public": {
            "readiness_pct": readiness_pct,
            "gap_band": format_gap_band(gap_krw),
            "show_amounts": False,
        },
    }


def build_public_networth(
    networth_doc: dict,
    history_rows: Optional[list[dict]] = None,
) -> dict:
    """
    GitHub Pages 공개용 L2' 마스킹 JSON(docs/data/networth_public.json) 생성.
    금액 관련 키·숫자는 일절 포함하지 않고 준비도 %와 구간 표기만 내보냅니다.
    """
    home = networth_doc.get("home", {})
    pub = networth_doc.get("public", {})
    history_pct = [
        {
            "date": str(r.get("date", "")),
            "readiness_pct": round(safe_number(r.get("readiness_pct")), 1),
        }
        for r in (history_rows or [])
        if r.get("date")
    ][-90:]

    return {
        "schema": SCHEMA_VERSION,
        "generated_at": str(networth_doc.get("as_of") or now_kst_iso()),
        "complex": str(home.get("complex", "")),
        "area_m2": float(safe_number(home.get("area_m2"), 84.92)),
        "target_date": str(home.get("target_date", "")),
        "readiness_pct": round(safe_number(pub.get("readiness_pct", home.get("readiness_pct"))), 1),
        "gap_band": str(pub.get("gap_band", "비공개")),
        "show_amounts": False,
        "bargain_detected": bool(home.get("source", {}).get("bargain", False)),
        "history_pct": history_pct,
    }


def _fmt_manwon(krw: int) -> str:
    man = round(krw / 10_000)
    if abs(man) >= 10_000:
        eok = man // 10_000
        rem = abs(man) % 10_000
        return f"{eok}억 {rem:,}만 원" if rem else f"{eok}억 원"
    return f"{man:,}만 원"


def format_daily_briefing(networth_doc: dict, lease_reminder_date: str = "2026-12-26") -> str:
    """
    07:31 텔레그램 1건 요약 문구 생성.
    총자산 · 준비도 · 부족액 · 월 이자를 모두 포함하며,
    12-26 월세 연장 연락일에는 중복 알림 없이 1건으로 합쳐 보냅니다.
    """
    as_of = str(networth_doc.get("as_of", ""))
    today = as_of[:10]
    total_krw = int(networth_doc.get("total_krw", 0))
    liquid_krw = int(networth_doc.get("liquid_krw", 0))
    home = networth_doc.get("home", {})
    stock = networth_doc.get("assets", {}).get("stock", {})

    lines = [
        f"🏦 [아침 자산 · 내집마련 브리핑] ({today})",
        f"• 총자산: {_fmt_manwon(total_krw)} (유동 {_fmt_manwon(liquid_krw)} · 주식 {stock.get('pnl_pct', 0):+.2f}%)",
        f"• 목표: {home.get('complex', '')} ({home.get('area_m2', 0)}㎡ · 목표가 {_fmt_manwon(int(home.get('target_price_krw', 0)))})",
        f"• 준비도: {home.get('readiness_pct', 0):.1f}% (필요 {_fmt_manwon(int(home.get('required_krw', 0)))} / 부족 {_fmt_manwon(int(home.get('gap_krw', 0)))})",
        f"• 예상 월 이자: {int(home.get('monthly_interest_krw', 0)):,}원 (금리 {home.get('loan_rate_pct', 5.1)}% 기준)",
    ]
    if home.get("source", {}).get("bargain"):
        lines.append("🔥 SweetHome 대상 단지 급매 감지됨!")
    if lease_reminder_date and today == lease_reminder_date:
        lines.append(
            f"🏠 [월세 연장 판단일] 현재 부족액 {_fmt_manwon(int(home.get('gap_krw', 0)))} — "
            "집주인 월세 연장 연락 여부를 오늘 확정하세요."
        )
    return "\n".join(lines)
