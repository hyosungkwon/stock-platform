"""
core/investor_flow.py — 네이버 금융 투자자 매매동향(외국인·기관·개인 순매매) 수집 (Phase 21 · 쓰론 1단계).

실측 엔드포인트 (2026-12-24 KST 확인):
  - 기존 `finance.naver.com/item/investorDealTrendDay.nhn` 은 404,
    `finance.naver.com/item/frgn.naver?code=...` 는 `stock.naver.com/domestic/stock/{code}/investmentinfo` 로 302.
  - 위 페이지(인사이트)가 실제로 쓰는 내부 JSON API:
      GET https://stock.naver.com/api/stockSecurity/investor-trend/v2/domestic/{code}?exchangeType=krx&size=10
    응답 items[]: localTradedAt(YYYY-MM-DD), foreignHoldingStockQuantity, foreignHoldingRatio,
                  krx{ foreignNetVolume, organizationNetVolume, individualNetVolume, closingPrice, ... } (최신 거래일부터 내림차순)
  - 이 API 는 최근 5거래일을 주므로 "최근 거래일 + 5일 합계"를 한 번의 호출로 계산한다.

- 1일 1회 멱등 캐시: `docs/data/investor_flow.json`의 bizdate 가 오늘(KST)이거나
  "이미 끝난 마지막 거래일"과 같으면 네트워크 호출 0건으로 skip.
- 네트워크 오류·응답 변경 시 예외를 전파하지 않고 경고 로그 + 기존 캐시 유지.
- 공개 L1 데이터만 다룬다(L2 금지).
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import requests

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))

NAVER_INVESTOR_TREND_URL = "https://stock.naver.com/api/stockSecurity/investor-trend/v2/domestic/{code}"
NAVER_INVESTOR_PAGE_URL = "https://stock.naver.com/domestic/stock/{code}/investmentinfo"
DEFAULT_EXCHANGE_TYPE = "krx"
DEFAULT_SIZE = 10
SUMMARY_DAYS = 5
DEFAULT_TIMEOUT_SEC = 10.0
DEFAULT_SLEEP_SEC = 0.3
MARKET_CLOSE_HHMM = (15, 30)  # 정규장 마감 15:30 KST
HOLIDAYS_PATH = Path("config/krx_holidays.json")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


def now_kst() -> datetime:
    return datetime.now(KST).replace(microsecond=0)


# ────────────────────────────── 숫자 정규화 ──────────────────────────────

def parse_number(val: Any) -> int | None:
    """'+918,557' · '-2,284,593' · '1,062,345' · 123 → int (실패/빈값 None)."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        try:
            f = float(val)
        except (TypeError, ValueError):
            return None
        return int(round(f)) if math.isfinite(f) else None
    s = str(val).strip().replace(",", "").replace(" ", "")
    if s in ("", "-", "--", "N/A", "null", "None", "NaN"):
        return None
    s = s.replace("+", "")
    try:
        f = float(s)
        return int(round(f)) if math.isfinite(f) else None
    except ValueError:
        m = re.search(r"-?\d+(?:\.\d+)?", s)
        if not m:
            return None
        try:
            return int(round(float(m.group(0))))
        except ValueError:
            return None


def parse_float(val: Any) -> float | None:
    """'45.55' · '45.55%' → 45.55 (실패/빈값 None)."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else None
    s = str(val).strip().replace(",", "").replace("%", "").replace(" ", "")
    if s in ("", "-", "--", "N/A", "null", "None", "NaN"):
        return None
    try:
        f = float(s)
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def _signed_streak(values: list[int | None]) -> int:
    """최신일부터 같은 부호(순매수 + / 순매도 -)가 연속된 일수(부호 포함)."""
    if not values:
        return 0
    first = values[0]
    if first is None or first == 0:
        return 0
    sign = 1 if first > 0 else -1
    streak = 0
    for v in values:
        if v is None or v == 0 or (v > 0) != (sign > 0):
            break
        streak += 1
    return sign * streak


def parse_investor_trend_payload(
    payload: Any,
    code: str,
    name: str | None = None,
    now: datetime | None = None,
) -> dict | None:
    """
    investor-trend v2 응답 → 정규화된 종목 항목(dict). 항목이 없으면 None.

    반환 필드: code, name, bizdate, foreign_net, institution_net, individual_net,
              foreign_5d_net, institution_5d_net, foreign_hold_ratio, foreign_hold_shares,
              foreign_streak, institution_streak, days, fetched_at
    """
    if not isinstance(payload, dict):
        return None
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        return None

    rows: list[tuple[str, dict, dict]] = []
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        day = str(it.get("localTradedAt") or "").strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            continue
        blk = it.get("krx")
        if not isinstance(blk, dict):
            blk = it
        rows.append((day, it if isinstance(it.get("krx"), dict) else {}, blk))
    if not rows:
        return None

    rows.sort(key=lambda r: r[0], reverse=True)
    latest_day, latest_wrap, latest = rows[0]
    bizdate = latest_day.replace("-", "")

    foreign_vals = [parse_number((r[2] or {}).get("foreignNetVolume")) for r in rows]
    inst_vals = [parse_number((r[2] or {}).get("organizationNetVolume")) for r in rows]
    indiv_vals = [parse_number((r[2] or {}).get("individualNetVolume")) for r in rows]

    def _sum(vals: list[int | None]) -> int | None:
        present = [v for v in vals if v is not None]
        return sum(present) if present else None

    latest_wrap_dict = latest_wrap if isinstance(latest_wrap, dict) else {}
    fetched = (now or now_kst()).isoformat()

    return {
        "code": str(code),
        "name": name,
        "bizdate": bizdate,
        "foreign_net": foreign_vals[0] if foreign_vals else None,
        "institution_net": inst_vals[0] if inst_vals else None,
        "individual_net": indiv_vals[0] if indiv_vals else None,
        "foreign_5d_net": _sum(foreign_vals[:SUMMARY_DAYS]),
        "institution_5d_net": _sum(inst_vals[:SUMMARY_DAYS]),
        "foreign_hold_ratio": parse_float(latest_wrap_dict.get("foreignHoldingRatio")),
        "foreign_hold_shares": parse_number(latest_wrap_dict.get("foreignHoldingStockQuantity")),
        "foreign_streak": _signed_streak(foreign_vals),
        "institution_streak": _signed_streak(inst_vals),
        "days": len(rows),
        "fetched_at": fetched,
    }


# ────────────────────────────── 네트워크 ──────────────────────────────

def fetch_investor_flow(
    code: str,
    name: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    retries: int = 1,
    retry_sleep_sec: float = 0.5,
    now: datetime | None = None,
) -> dict | None:
    """단일 종목 네이버 금융 투자자 매매동향 조회 (실패 시 경고 로그 후 None)."""
    code = str(code).strip()
    if not code:
        return None
    url = NAVER_INVESTOR_TREND_URL.format(code=code)
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/plain, */*",
        "Referer": NAVER_INVESTOR_PAGE_URL.format(code=code),
        "Accept-Language": "ko-KR,ko;q=0.9",
    }
    params = {"exchangeType": DEFAULT_EXCHANGE_TYPE, "size": DEFAULT_SIZE}
    last_err = ""
    for attempt in range(max(0, int(retries)) + 1):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                try:
                    payload = resp.json()
                except Exception as e:  # noqa: BLE001
                    last_err = f"JSON 파싱 실패: {e}"
                    payload = None
                if payload is not None:
                    parsed = parse_investor_trend_payload(payload, code, name=name, now=now)
                    if parsed is not None:
                        return parsed
                    last_err = "응답 구조에서 items를 찾지 못함"
            else:
                last_err = f"HTTP {resp.status_code}"
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
        if attempt < int(retries):
            if retry_sleep_sec > 0:
                time.sleep(retry_sleep_sec)
    logger.warning("네이버 수급 조회 실패 (%s): %s", code, last_err)
    return None


# ────────────────────────────── 거래일 계산 ──────────────────────────────

def load_holidays(holidays_path: Path | None = HOLIDAYS_PATH) -> set[str]:
    """config/krx_holidays.json → {'YYYY-MM-DD', ...} (없거나 실패 시 빈 집합)."""
    if not holidays_path:
        return set()
    p = Path(holidays_path)
    candidates = [p]
    if not p.is_absolute():
        candidates.append(Path(__file__).resolve().parent.parent / p)
    for cand in candidates:
        try:
            data = json.loads(cand.read_text(encoding="utf-8"))
            days = data.get("holidays", []) if isinstance(data, dict) else data
            if isinstance(days, list):
                return {str(x) for x in days}
        except Exception:  # noqa: BLE001
            continue
    return set()


def is_trading_day(d: date, holidays: set[str] | None = None) -> bool:
    if d.weekday() >= 5:
        return False
    return d.isoformat() not in (holidays or set())


def last_completed_trading_date(now: datetime, holidays: set[str] | None = None) -> str:
    """now(KST) 기준 '이미 끝난 마지막 거래일' YYYYMMDD. (오늘 거래일 & 15:30 이후면 오늘)"""
    d = now.date()
    if is_trading_day(d, holidays) and (now.hour, now.minute) >= MARKET_CLOSE_HHMM:
        return d.strftime("%Y%m%d")
    d = d - timedelta(days=1)
    for _ in range(30):
        if is_trading_day(d, holidays):
            break
        d = d - timedelta(days=1)
    return d.strftime("%Y%m%d")


# ────────────────────────────── 수집·문서 ──────────────────────────────

def build_investor_flow_doc(items: dict[str, dict], now: datetime, bizdate: str | None = None) -> dict:
    biz = bizdate
    if not biz:
        dates = [str(v.get("bizdate") or "") for v in items.values() if isinstance(v, dict)]
        dates = [d for d in dates if d]
        biz = max(dates) if dates else now.strftime("%Y%m%d")
    return {
        "schema": 1,
        "generated_at": now.isoformat(),
        "bizdate": biz,
        "source": "naver_finance_investor_deal_trend",
        "unit": "shares",
        "items": items,
    }


def should_skip(existing_doc: dict | None, now: datetime, holidays: set[str] | None = None, force: bool = False) -> str | None:
    """멱등 캐시 판정. skip 사유 문자열 또는 None(수집 필요)."""
    if force or not isinstance(existing_doc, dict):
        return None
    existing_biz = str(existing_doc.get("bizdate") or "").strip()
    if not existing_biz:
        return None
    if existing_biz == now.strftime("%Y%m%d"):
        return "already_today"
    expected = last_completed_trading_date(now, holidays)
    if existing_biz >= expected:
        return "up_to_date"
    return None


def collect_investor_flow(
    watchlist_items: list[dict],
    existing_doc: dict | None = None,
    now: datetime | None = None,
    holidays_path: Path | None = HOLIDAYS_PATH,
    force: bool = False,
    sleep_sec: float = DEFAULT_SLEEP_SEC,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    retries: int = 1,
    max_stocks: int | None = None,
    fetcher: Callable[[str, str | None], dict | None] | None = None,
) -> dict:
    """
    watchlist 종목 수급 수집 → {"doc": dict|None, "skipped": bool, "reason": str, "success": int, "failed": [codes], "calls": int}
    doc 이 None 이면 기존 investor_flow.json 유지(덮어쓰지 않음).
    """
    now = now or now_kst()
    holidays = load_holidays(holidays_path)
    out: dict[str, Any] = {"doc": None, "skipped": False, "reason": "", "success": 0, "failed": [], "calls": 0}

    skip_reason = should_skip(existing_doc, now, holidays, force=force)
    if skip_reason:
        logger.info("investor_flow 수집 생략(%s) — 기존 캐시 유지", skip_reason)
        out["skipped"] = True
        out["reason"] = skip_reason
        out["doc"] = existing_doc if isinstance(existing_doc, dict) else None
        return out

    old_items = existing_doc.get("items") if isinstance(existing_doc, dict) else None
    items: dict[str, dict] = dict(old_items) if isinstance(old_items, dict) else {}

    codes_in_wl = [str(w.get("code") or "").strip() for w in (watchlist_items or []) if isinstance(w, dict)]
    codes_in_wl = [c for c in codes_in_wl if c]
    if max_stocks is not None:
        codes_in_wl = codes_in_wl[: max(0, int(max_stocks))]

    if fetcher is None:
        def fetcher(code: str, name: str | None) -> dict | None:  # type: ignore[misc]
            return fetch_investor_flow(code, name=name, timeout=timeout, retries=retries, now=now)

    calls = 0
    success = 0
    failed: list[str] = []
    for w in watchlist_items or []:
        if not isinstance(w, dict):
            continue
        code = str(w.get("code") or "").strip()
        if not code or code not in codes_in_wl:
            continue
        if calls > 0 and sleep_sec > 0:
            time.sleep(sleep_sec)
        calls += 1
        try:
            parsed = fetcher(code, w.get("name"))
        except Exception as e:  # noqa: BLE001
            logger.warning("수급 수집 예외 (%s): %s", code, e)
            parsed = None
        if isinstance(parsed, dict) and parsed.get("bizdate"):
            parsed = dict(parsed)
            parsed.setdefault("code", code)
            parsed.setdefault("name", w.get("name"))
            parsed.setdefault("fetched_at", now.isoformat())
            items[code] = parsed
            success += 1
        else:
            failed.append(code)

    out["calls"] = calls
    out["failed"] = failed
    out["success"] = success
    if success == 0:
        out["reason"] = "all_failed"
        logger.warning("수급 수집 성공 0건 — 기존 investor_flow.json 유지")
        return out

    # 현재 watchlist 종목만 남긴다(파일 크기·일관성).
    wl_set = {str(w.get("code") or "").strip() for w in (watchlist_items or []) if isinstance(w, dict)}
    items = {k: v for k, v in items.items() if k in wl_set or k in codes_in_wl}

    doc = build_investor_flow_doc(items, now)
    out["doc"] = doc
    out["reason"] = "ok" if not failed else "partial"
    return out
