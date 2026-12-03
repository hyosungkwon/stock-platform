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
import os
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import requests

from core.market import is_korean_ticker
from core.valuation import safe_number

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1

# SweetHome tx_*.json 압축 행 규격 (sweethome/backend/scripts/export_static.py)
#   [id, unit_type_id, 계약일(YYYY-MM-DD), 가격(만원), 층, 전용면적, 거래유형코드, 해제여부]
#   거래유형코드: 0=미상, 1=직거래, 2=중개거래 / 해제여부: 1=해제(취소)
TX_DEAL_TYPE_DIRECT = 1
TX_CACHE_TTL_SEC = 24 * 3600
TX_DEFAULT_BASE_URL = "https://raw.githubusercontent.com/hyosungkwon/sweethome/main/frontend/public/data"
TX_WINDOW_DAYS = 90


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
        "lawd_code": "41463",
        "area_m2": 84.92,
        "area_tol_m2": 0.5,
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


def _tx_cache_dir(cache_dir: str | Path | None = None) -> Path:
    """tx 스냅샷 캐시 디렉터리. 기본값은 HUB_DATA_DIR/cache (NAS: /volume1/docker/hub/data/cache)."""
    if cache_dir is not None:
        return Path(cache_dir)
    base = Path(os.getenv("HUB_DATA_DIR", str(Path(__file__).resolve().parents[1] / "data")))
    return base / "cache"


def tx_cache_path(lawd: str = "41463", cache_dir: str | Path | None = None) -> Path:
    return _tx_cache_dir(cache_dir) / f"tx_{lawd}.json"


def _parse_tx_date(value: Any) -> Optional[date]:
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except Exception:
        return None


def parse_tx_rows(rows: Any, area_m2: float = 84.92, tol: float = 0.5) -> list[dict]:
    """
    SweetHome tx_*.json의 단지별 압축 행을 유효 매매 거래 리스트로 변환합니다.

    제외 규칙:
      - 해제(취소) 1건 → 제외
      - 직거래(거래유형 1) → 기본 제외
      - 전용면적이 area_m2 ± tol 밖 → 제외
    정렬: 계약일 내림차순(같은 날은 id 내림차순).
    """
    deals: list[dict] = []
    for row in rows or []:
        if not isinstance(row, (list, tuple)) or len(row) < 8:
            continue
        tid, _utid, raw_date, raw_price, floor, raw_area, deal_type, is_canceled = row[:8]
        if int(round(safe_number(is_canceled))) != 0:
            continue
        if int(round(safe_number(deal_type))) == TX_DEAL_TYPE_DIRECT:
            continue
        area = safe_number(raw_area)
        if area <= 0 or abs(area - float(area_m2)) > float(tol):
            continue
        price_man = safe_number(raw_price)
        if price_man <= 0:
            continue
        deal_date = _parse_tx_date(raw_date)
        if deal_date is None:
            continue
        deals.append({
            "id": tid,
            "date": deal_date.isoformat(),
            "krw": int(round(price_man * 10_000)),
            "floor": int(round(safe_number(floor))) if floor is not None else None,
            "area_m2": round(area, 2),
            "deal_type": int(round(safe_number(deal_type))),
            "_date": deal_date,
        })
    deals.sort(key=lambda d: (d["_date"], str(d["id"])), reverse=True)
    return deals


def _median_krw(items: list[dict]) -> Optional[int]:
    vals = [int(i["krw"]) for i in items if i.get("krw")]
    if not vals:
        return None
    return int(round(statistics.median(vals)))


def summarize_tx(deals: list[dict]) -> Optional[dict]:
    """유효 거래 리스트 → 3개월 중위·전분기 대비·연도별 중위·최근 3건·52주 최저."""
    if not deals:
        return None
    anchor = deals[0]["_date"]

    def _window(start_days: int, end_days: int) -> list[dict]:
        lo = anchor - timedelta(days=start_days)
        hi = anchor - timedelta(days=end_days)
        return [d for d in deals if lo <= d["_date"] <= hi]

    last3m = _window(TX_WINDOW_DAYS, 0)
    prev3m = _window(TX_WINDOW_DAYS * 2, TX_WINDOW_DAYS + 1)
    last3y = _window(365 * 3, 0)
    last52w = _window(365, 0)

    median_3m = _median_krw(last3m)
    median_prev3m = _median_krw(prev3m)
    chg_pct = None
    if median_3m and median_prev3m:
        chg_pct = round((median_3m / median_prev3m - 1.0) * 100.0, 2)

    median_by_year: dict[str, int] = {}
    for year in range(anchor.year - 2, anchor.year + 1):
        year_items = [d for d in deals if d["_date"].year == year]
        med = _median_krw(year_items)
        if med:
            median_by_year[str(year)] = med

    min_52w = min((int(d["krw"]) for d in last52w), default=None)
    max_52w = max((int(d["krw"]) for d in last52w), default=None)

    return {
        "anchor_date": anchor.isoformat(),
        "median_3m_krw": median_3m,
        "median_prev3m_krw": median_prev3m,
        "chg_pct": chg_pct,
        "median_3y_krw": _median_krw(last3y),
        "median_by_year": median_by_year,
        "min_52w_krw": min_52w,
        "max_52w_krw": max_52w,
        "recent3": [
            {"date": d["date"], "krw": int(d["krw"]), "floor": d.get("floor")}
            for d in deals[:3]
        ],
        "counts": {
            "valid": len(deals),
            "last_3m": len(last3m),
            "prev_3m": len(prev3m),
            "last_52w": len(last52w),
            "last_3y": len(last3y),
        },
    }


def fetch_sweethome_tx(
    lawd: str = "41463",
    complex_id: int = 1040,
    area: float = 84.92,
    tol: float = 0.5,
    base_url: Optional[str] = None,
    cache_dir: str | Path | None = None,
    cache_ttl_sec: int = TX_CACHE_TTL_SEC,
    timeout: int = 20,
    force: bool = False,
    session: Any = None,
    now: Optional[datetime] = None,
) -> Optional[dict]:
    """
    SweetHome 3년 실거래 스냅샷(tx_{lawd}.json)을 읽어 단지·면적 기준 시세 요약을 반환합니다.

    캐시 정책(ROADMAP §7 Phase 3):
      - 하루 1회 다운로드, 결과는 HUB_DATA_DIR/cache/tx_{lawd}.json 에 보관
      - 다운로드 실패 시 직전 캐시(stale) 사용
      - 캐시도 없으면 None 반환 → 호출측은 기존 latest.json 경로로 폴백
    """
    lawd = str(lawd or "41463").strip()
    base = str(base_url or TX_DEFAULT_BASE_URL).rstrip("/")
    cpath = tx_cache_path(lawd, cache_dir)
    now_dt = now or datetime.now(KST)

    payload: Any = None
    origin: Optional[str] = None

    cache_fresh = False
    if cpath.exists():
        try:
            cache_fresh = (now_dt.timestamp() - cpath.stat().st_mtime) < int(cache_ttl_sec)
        except Exception:
            cache_fresh = False

    if cache_fresh and not force:
        payload = load_json_file(cpath)
        origin = "fresh_cache" if payload else None

    if not isinstance(payload, dict):
        getter = getattr(session, "get", None) or requests.get
        try:
            resp = getter(f"{base}/tx_{lawd}.json", timeout=timeout)
            if getattr(resp, "ok", False):
                payload = resp.json()
                origin = "network"
                try:
                    cpath.parent.mkdir(parents=True, exist_ok=True)
                    cpath.write_text(
                        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                        encoding="utf-8",
                    )
                except Exception as e:
                    logger.warning("tx 캐시 저장 실패 (%s): %s", cpath, e)
            else:
                logger.warning(
                    "SweetHome tx_%s.json 응답 이상: HTTP %s", lawd, getattr(resp, "status_code", "?")
                )
        except Exception as e:
            logger.warning("SweetHome tx_%s.json 조회 실패: %s", lawd, e)

    if not isinstance(payload, dict) and cpath.exists():
        payload = load_json_file(cpath)
        origin = "stale_cache" if payload else None

    if not isinstance(payload, dict):
        logger.warning("tx_%s.json 사용 불가 — latest.json 경로로 폴백합니다.", lawd)
        return None

    rows = payload.get(str(complex_id))
    if rows is None:
        rows = payload.get(complex_id)
    deals = parse_tx_rows(rows or [], area_m2=area, tol=tol)
    if not deals:
        logger.warning(
            "tx_%s.json에 단지 %s / %.2f㎡(±%s) 유효 거래가 없습니다.", lawd, complex_id, area, tol
        )
        return None

    summary = summarize_tx(deals) or {}
    summary.update({
        "source": f"tx_{lawd}.json",
        "lawd": lawd,
        "complex_id": int(safe_number(complex_id)),
        "area_m2": round(float(area), 2),
        "area_tol_m2": float(tol),
        "origin": origin,
    })
    return summary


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
    sweethome_tx: Optional[dict] = None,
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

    sweethome_tx(fetch_sweethome_tx 결과)가 있으면 home.market에 3년 실거래 시세를 덧붙입니다.
    금액은 L2(networth.json, NAS 내부)에만 두고 networth_public.json에는 넣지 않습니다.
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

    src = dict(sweethome_source) if sweethome_source else {
        "latest_tx": None,
        "latest_tx_krw": target_price_krw,
        "bargain": False,
    }

    # tx_41463.json(3년 실거래) 요약이 있으면 시세 블록과 최신 거래를 덮어씁니다.
    market_block: Optional[dict] = None
    target_vs_median_pct: Optional[float] = None
    if isinstance(sweethome_tx, dict) and sweethome_tx.get("median_3m_krw"):
        market_block = {
            "median_3m_krw": sweethome_tx.get("median_3m_krw"),
            "median_prev3m_krw": sweethome_tx.get("median_prev3m_krw"),
            "chg_pct": sweethome_tx.get("chg_pct"),
            "median_3y_krw": sweethome_tx.get("median_3y_krw"),
            "median_by_year": dict(sweethome_tx.get("median_by_year") or {}),
            "min_52w_krw": sweethome_tx.get("min_52w_krw"),
            "max_52w_krw": sweethome_tx.get("max_52w_krw"),
            "recent3": list(sweethome_tx.get("recent3") or []),
            "anchor_date": sweethome_tx.get("anchor_date"),
            "source": sweethome_tx.get("source", "tx_41463.json"),
            "cache": sweethome_tx.get("origin"),
            "counts": dict(sweethome_tx.get("counts") or {}),
        }
        target_vs_median_pct = round(
            (target_price_krw / float(market_block["median_3m_krw"]) - 1.0) * 100.0, 1
        )
        recent = market_block["recent3"]
        if market_block.get("anchor_date"):
            src["latest_tx"] = market_block["anchor_date"]
        if recent and recent[0].get("krw"):
            src["latest_tx_krw"] = int(recent[0]["krw"])
        src["market_source"] = market_block["source"]
        src["market_cache"] = market_block.get("cache")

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
            "market": market_block,
            "target_vs_median_pct": target_vs_median_pct,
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
    ]
    market = home.get("market") or {}
    if market.get("median_3m_krw"):
        market_line = f"• 시세: 3개월 중위 {_fmt_manwon(int(market['median_3m_krw']))}"
        if market.get("chg_pct") is not None:
            market_line += f" (전분기 {float(market['chg_pct']):+.1f}%)"
        if home.get("target_vs_median_pct") is not None:
            market_line += f" · 목표가 대비 {float(home['target_vs_median_pct']):+.1f}%"
        lines.append(market_line)
    lines += [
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
