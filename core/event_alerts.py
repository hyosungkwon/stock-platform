"""
core/event_alerts.py — 스냅샷 기반 이벤트 감지 (Phase 21 · 쓰론 벤치마킹 1단계).

추가 시세 API 호출 0건 — 이미 커밋된 스냅샷 산출물만으로 감지한다:
  - docs/data/signals.json                (종목별 price_pct_1d · daily.snapshot)
  - docs/data/detail/<code>.json          (daily_snapshot.bb_sma = ma20 · vol_ratio · news)
  - docs/data/charts/<code>.json          (종가 252개 → ma20_today/prev · 20일선 돌파)
  - docs/data/investor_flow.json          (외국인·기관 수급 — 신호로만 결합)
  - docs/data/dart_disclosures.json       (당일 이벤트성 공시 — 있을 때만)
  - watchlist.json                        (국내 KRX 16종목 · surgePct/dropPct)

감지 규칙(1단계):
  1) ma20_cross_up / ma20_cross_down : prev_close <= ma20_prev and close > ma20_today (상향, 경계 포함)
  2) surge / drop                     : price_pct_1d >= surgePct 또는 <= dropPct
  3) vol_surge                        : vol_surge True 또는 vol_ratio >= 1.5 (utils.indicators 기준)
                                        + 노이즈 가드 |price_pct_1d| >= 1.0
  4) dart                             : 당일(rcept_dt) 이벤트성 공시(키워드 판정) — 종목별 1개 이벤트로 묶음

event_id 규칙(결정적·재실행 안정):
  - 일반 : "{market_date}:{code}:{MA20_UP|MA20_DOWN|SURGE|DROP|VOL_SURGE}"
  - DART : "{market_date}:{code}:DART:{rcept_no}"

여기 있는 함수는 전부 네트워크 없는 순수 함수다(단위 테스트 용이).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from datetime import date, datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))

try:  # 기존 지표 기준 재사용 (utils.indicators 는 pandas 의존이라 실패 시 상수 폴백)
    from utils.indicators import VOLUME_SURGE_THRESHOLD as _VOL_SURGE_THRESHOLD  # type: ignore
except Exception:  # noqa: BLE001
    _VOL_SURGE_THRESHOLD = 1.5

VOLUME_SURGE_THRESHOLD = float(_VOL_SURGE_THRESHOLD)
VOL_SURGE_MIN_ABS_PCT = 1.0  # 거래량 급증 노이즈 가드: |등락률| >= 1.0% 일 때만 기록
DEFAULT_SURGE_PCT = 3.0
DEFAULT_DROP_PCT = -2.5
MA20_TODAY_TOLERANCE = 0.01  # detail.bb_sma 와 차트 계산 MA20 교차검증 허용 오차(1%)

KEEP_TRADING_DAYS = 7
MAX_EVENTS = 100
MAX_DOC_BYTES = 190 * 1024  # validate_snapshot 200KB 한도 아래로 안전 마진
MAX_SUMMARY_LINE_CHARS = 120
DART_RECENT_LIMIT = 3
NEWS_LIMIT = 3

EVENT_TYPES = (
    "ma20_cross_up",
    "ma20_cross_down",
    "surge",
    "drop",
    "vol_surge",
    "dart",
)
EVENT_TYPE_LABELS = {
    "ma20_cross_up": "20일선 상향 돌파",
    "ma20_cross_down": "20일선 하향 돌파",
    "surge": "급등",
    "drop": "급락",
    "vol_surge": "거래량 급증",
    "dart": "공시",
}
EVENT_ID_SUFFIX = {
    "ma20_cross_up": "MA20_UP",
    "ma20_cross_down": "MA20_DOWN",
    "surge": "SURGE",
    "drop": "DROP",
    "vol_surge": "VOL_SURGE",
    "dart": "DART",
}

# 이벤트성 공시 판정 키워드(report_nm 부분일치). 1단계: 무료 공시 제목 기반 룰.
EVENT_DISCLOSURE_KEYWORDS = (
    "유상증자",
    "무상증자",
    "전환사채",
    "신주인수권부사채",
    "교환사채",
    "전환청구권",
    "합병",
    "분할",
    "주식교환",
    "포괄적주식교환",
    "최대주주",
    "자기주식",
    "배당",
    "실적",
    "잠정",
    "공급계약",
    "수주",
    "유형자산",
    "타법인주식",
    "출자증권",
    "감자",
    "액면",
    "소각",
    "상장폐지",
    "관리종목",
    "불성실공시",
    "횡령",
    "배임",
    "조회공시",
    "풍문",
    "회생절차",
    "파산",
    "무상감자",
    "옵션부사채",
    "주요사항보고서",
    "증권신고서",
)


def now_kst() -> datetime:
    return datetime.now(KST).replace(microsecond=0)


# ────────────────────────────── helpers ──────────────────────────────

def _num(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _round(val: Any, ndigits: int = 2) -> float | None:
    f = _num(val)
    return round(f, ndigits) if f is not None else None


def _int(val: Any) -> int | None:
    f = _num(val)
    return int(round(f)) if f is not None else None


def _price_bucket(val: Any) -> Any:
    f = _num(val)
    if f is None:
        return "na"
    return round(f, -2) if abs(f) >= 1000 else round(f, 1)


def is_event_disclosure(report_nm: str, rm: str = "") -> bool:
    """공시 제목 키워드로 이벤트성 공시 판정. 철회(rm 에 '철') 공시는 제외."""
    name = str(report_nm or "")
    if "철" in str(rm or ""):
        return False  # 철회 공시는 이벤트 요약에서 제외
    return any(k in name for k in EVENT_DISCLOSURE_KEYWORDS)


def event_id_for(market_date: str, code: str, event_type: str, rcept_no: str | None = None) -> str:
    suffix = EVENT_ID_SUFFIX[event_type]
    if event_type == "dart":
        return f"{market_date}:{code}:DART:{rcept_no or ''}"
    return f"{market_date}:{code}:{suffix}"


def compute_chart_ma20(chart: Any) -> dict | None:
    """차트 종가(c) 252개 → close, prev_close, ma20_today, ma20_prev. 부족하면 None."""
    if not isinstance(chart, dict):
        return None
    raw = chart.get("c")
    if not isinstance(raw, list):
        return None
    closes: list[float] = []
    for v in raw:
        f = _num(v)
        if f is None:
            return None
        closes.append(f)
    if len(closes) < 21:
        return None
    return {
        "close": closes[-1],
        "prev_close": closes[-2],
        "ma20_today": sum(closes[-20:]) / 20.0,
        "ma20_prev": sum(closes[-21:-1]) / 20.0,
    }


def detect_ma20_cross(close: float, prev_close: float, ma20_today: float, ma20_prev: float) -> str | None:
    """20일선 상/하향 돌파 판정(전일 종가 == ma20 경계 포함)."""
    if prev_close <= ma20_prev and close > ma20_today:
        return "ma20_cross_up"
    if prev_close >= ma20_prev and close < ma20_today:
        return "ma20_cross_down"
    return None


def trading_day_cutoff(now_date: date, keep_days: int = KEEP_TRADING_DAYS, holidays: set[str] | None = None) -> date:
    """now_date 부터 거꾸로 세어 keep_days 번째 거래일(당일 포함) 날짜."""
    holidays = holidays or set()
    keep = max(1, int(keep_days))
    d = now_date
    count = 0
    for _ in range(60):
        if d.weekday() < 5 and d.isoformat() not in holidays:
            count += 1
            if count >= keep:
                return d
        d = d - timedelta(days=1)
    return now_date - timedelta(days=keep * 2)


def _flow_signal(investor_flow: Any, code: str) -> dict | None:
    if not isinstance(investor_flow, dict):
        return None
    items = investor_flow.get("items")
    if not isinstance(items, dict):
        return None
    it = items.get(code)
    if not isinstance(it, dict):
        return None
    keys = ("bizdate", "foreign_net", "institution_net", "foreign_5d_net", "institution_5d_net")
    out = {k: it.get(k) for k in keys}
    if all(out.get(k) is None for k in keys[1:]):
        return None
    return out


def _news_signal(detail: Any) -> list[dict]:
    if not isinstance(detail, dict):
        return []
    raw = detail.get("news")
    if not isinstance(raw, list):
        return []
    out = []
    for n in raw[:NEWS_LIMIT]:
        if not isinstance(n, dict):
            continue
        out.append({
            "title": str(n.get("title") or "")[:120],
            "url": str(n.get("url") or ""),
            "source": str(n.get("source") or "")[:32],
            "published": str(n.get("published") or "")[:16],
        })
    return out


def _today_disclosures(dart_doc: Any, code: str, today_yyyymmdd: str) -> list[dict]:
    if not isinstance(dart_doc, dict):
        return []
    items = dart_doc.get("items")
    if not isinstance(items, dict):
        return []
    entry = items.get(code)
    if not isinstance(entry, dict):
        return []
    discs = entry.get("disclosures")
    if not isinstance(discs, list):
        return []
    out = []
    for d in discs:
        if not isinstance(d, dict):
            continue
        if str(d.get("rcept_dt") or "") != today_yyyymmdd:
            continue
        out.append({
            "rcept_no": str(d.get("rcept_no") or ""),
            "report_nm": str(d.get("report_nm") or ""),
            "rcept_dt": str(d.get("rcept_dt") or ""),
            "flr_nm": str(d.get("flr_nm") or "")[:40],
            "url": str(d.get("url") or ""),
            "rm": str(d.get("rm") or ""),
        })
    out.sort(key=lambda x: x.get("rcept_no") or "", reverse=True)
    return out


def _base_event(
    *,
    market_date: str,
    now_iso: str,
    code: str,
    name: str,
    ticker: str,
    event_type: str,
    price: Any,
    price_pct_1d: Any,
    metrics: dict,
    dart_list: list[dict],
    flow: dict | None,
    news: list[dict],
    rcept_no: str | None = None,
) -> dict:
    return {
        "event_id": event_id_for(market_date, code, event_type, rcept_no=rcept_no),
        "code": code,
        "name": name,
        "ticker": ticker,
        "type": event_type,
        "detected_at": now_iso,
        "last_seen_at": now_iso,
        "market_date": market_date,
        "price": _int(price),
        "price_pct_1d": _round(price_pct_1d, 2),
        "metrics": metrics,
        "signals": {
            "dart": dart_list[:DART_RECENT_LIMIT],
            "flow": flow,
            "news": news[:NEWS_LIMIT],
        },
        "summary": None,  # scripts/build_event_alerts.py 가 채운다
    }


def detect_events(
    signals_doc: dict | None,
    watchlist_doc: Any,
    details: dict[str, dict] | None,
    charts: dict[str, dict] | None,
    investor_flow: dict | None = None,
    dart_doc: dict | None = None,
    now: datetime | None = None,
) -> list[dict]:
    """
    순수 이벤트 감지. 감지 대상은 watchlist 종목만.

    - signals_doc: docs/data/signals.json dict
    - watchlist_doc: watchlist.json dict({"watchlist":[...]}) 또는 리스트
    - details: {code: detail_doc}
    - charts: {code: chart_doc}
    """
    now = now or now_kst()
    market_date = now.strftime("%Y-%m-%d")
    today_yyyymmdd = now.strftime("%Y%m%d")
    now_iso = now.isoformat()

    if isinstance(watchlist_doc, dict):
        wl_items = watchlist_doc.get("watchlist") or []
    elif isinstance(watchlist_doc, list):
        wl_items = watchlist_doc
    else:
        wl_items = []
    if not wl_items and isinstance(signals_doc, dict) and isinstance(signals_doc.get("watchlist"), list):
        wl_items = signals_doc["watchlist"]

    signals_doc = signals_doc if isinstance(signals_doc, dict) else {}
    details = details if isinstance(details, dict) else {}
    charts = charts if isinstance(charts, dict) else {}
    sig_by_code = {
        str(s.get("code")): s
        for s in (signals_doc.get("signals") or [])
        if isinstance(s, dict) and s.get("code")
    }

    events: list[dict] = []
    for w in wl_items:
        if not isinstance(w, dict):
            continue
        code = str(w.get("code") or "").strip()
        if not code:
            continue
        sig = sig_by_code.get(code) or {}
        detail = details.get(code) if isinstance(details.get(code), dict) else {}
        chart = charts.get(code)
        name = str(w.get("name") or sig.get("name") or detail.get("name") or code)
        ticker = str(sig.get("ticker") or detail.get("ticker") or (f"{code}.KS" if code.isdigit() and len(code) == 6 else code))
        snap = detail.get("daily_snapshot") if isinstance(detail.get("daily_snapshot"), dict) else {}
        if not snap:
            snap = ((sig.get("daily") or {}).get("snapshot") or {}) if isinstance(sig.get("daily"), dict) else {}

        price = sig.get("price")
        if price is None:
            price = snap.get("price")
        pct = _num(sig.get("price_pct_1d"))
        if pct is None:
            pct = _num(snap.get("price_pct_1d"))
        vol_ratio = _num(snap.get("vol_ratio"))
        if vol_ratio is None:
            vol_ratio = _num(((sig.get("daily") or {}).get("snapshot") or {}).get("vol_ratio"))
        vol_surge_flag = bool(snap.get("vol_surge"))
        rsi = _num(sig.get("rsi"))
        if rsi is None:
            rsi = _num(snap.get("rsi"))
        surge_pct = _num(w.get("surgePct"))
        if surge_pct is None:
            surge_pct = DEFAULT_SURGE_PCT
        drop_pct = _num(w.get("dropPct"))
        if drop_pct is None:
            drop_pct = DEFAULT_DROP_PCT

        flow = _flow_signal(investor_flow, code)
        news = _news_signal(detail)
        today_disc = _today_disclosures(dart_doc, code, today_yyyymmdd)
        event_disc = [d for d in today_disc if is_event_disclosure(d["report_nm"], d.get("rm", ""))]

        # 1) 20일선 돌파 (charts 종가 기준 · detail.bb_sma 교차검증)
        ma = compute_chart_ma20(chart)
        ma20_today = None
        if ma is None:
            logger.warning("차트 종가 데이터 부족 — 20일선 돌파 감지 건너뜀: %s (%s)", code, name)
        else:
            ma20_today = ma["ma20_today"]
            bb_sma = _num(snap.get("bb_sma"))
            if bb_sma is not None and ma["ma20_today"] > 0:
                if abs(bb_sma - ma["ma20_today"]) / ma["ma20_today"] > MA20_TODAY_TOLERANCE:
                    logger.warning(
                        "MA20 교차검증 불일치(%s): 차트 %.2f vs bb_sma %.2f — bb_sma 기준 적용",
                        code,
                        ma["ma20_today"],
                        bb_sma,
                    )
                ma20_today = bb_sma
            cross = detect_ma20_cross(ma["close"], ma["prev_close"], ma20_today, ma["ma20_prev"])
            if cross:
                metrics = {
                    "ma20": _round(ma20_today, 2),
                    "ma20_prev": _round(ma["ma20_prev"], 2),
                    "prev_close": _int(ma["prev_close"]),
                    "close": _int(ma["close"]),
                    "vol_ratio": _round(vol_ratio, 2),
                    "rsi": _round(rsi, 2),
                    "surgePct": _round(surge_pct, 2),
                    "dropPct": _round(drop_pct, 2),
                }
                events.append(_base_event(
                    market_date=market_date, now_iso=now_iso, code=code, name=name, ticker=ticker,
                    event_type=cross, price=price, price_pct_1d=pct, metrics=metrics,
                    dart_list=event_disc or today_disc, flow=flow, news=news,
                ))

        # 2) 급등 / 급락
        if pct is not None:
            if pct >= surge_pct:
                metrics = {
                    "ma20": _round(ma20_today, 2),
                    "vol_ratio": _round(vol_ratio, 2),
                    "rsi": _round(rsi, 2),
                    "surgePct": _round(surge_pct, 2),
                    "dropPct": _round(drop_pct, 2),
                }
                events.append(_base_event(
                    market_date=market_date, now_iso=now_iso, code=code, name=name, ticker=ticker,
                    event_type="surge", price=price, price_pct_1d=pct, metrics=metrics,
                    dart_list=event_disc or today_disc, flow=flow, news=news,
                ))
            elif pct <= drop_pct:
                metrics = {
                    "ma20": _round(ma20_today, 2),
                    "vol_ratio": _round(vol_ratio, 2),
                    "rsi": _round(rsi, 2),
                    "surgePct": _round(surge_pct, 2),
                    "dropPct": _round(drop_pct, 2),
                }
                events.append(_base_event(
                    market_date=market_date, now_iso=now_iso, code=code, name=name, ticker=ticker,
                    event_type="drop", price=price, price_pct_1d=pct, metrics=metrics,
                    dart_list=event_disc or today_disc, flow=flow, news=news,
                ))

        # 3) 거래량 급증 (노이즈 가드: |등락률| >= 1.0%)
        is_vol_surge = vol_surge_flag or (vol_ratio is not None and vol_ratio >= VOLUME_SURGE_THRESHOLD)
        if is_vol_surge and pct is not None and abs(pct) >= VOL_SURGE_MIN_ABS_PCT:
            metrics = {
                "ma20": _round(ma20_today, 2),
                "vol_ratio": _round(vol_ratio, 2),
                "vol_surge": True,
                "rsi": _round(rsi, 2),
                "surgePct": _round(surge_pct, 2),
                "dropPct": _round(drop_pct, 2),
            }
            events.append(_base_event(
                market_date=market_date, now_iso=now_iso, code=code, name=name, ticker=ticker,
                event_type="vol_surge", price=price, price_pct_1d=pct, metrics=metrics,
                dart_list=event_disc or today_disc, flow=flow, news=news,
            ))

        # 4) DART 공시 (종목별 1개 이벤트로 묶음 · 최신 rcept_no 기준)
        if event_disc:
            latest = event_disc[0]
            metrics = {
                "disclosure_count": len(event_disc),
                "ma20": _round(ma20_today, 2),
                "vol_ratio": _round(vol_ratio, 2),
                "rsi": _round(rsi, 2),
                "surgePct": _round(surge_pct, 2),
                "dropPct": _round(drop_pct, 2),
            }
            events.append(_base_event(
                market_date=market_date, now_iso=now_iso, code=code, name=name, ticker=ticker,
                event_type="dart", price=price, price_pct_1d=pct, metrics=metrics,
                dart_list=event_disc, flow=flow, news=news, rcept_no=latest["rcept_no"],
            ))

    events.sort(key=lambda e: (e["code"], EVENT_TYPES.index(e["type"]) if e["type"] in EVENT_TYPES else 99))
    return events


def compute_event_cache_key(event: dict) -> str:
    """이벤트 3줄 요약 캐시 키 — 입력(종목·유형·날짜·가격 버킷·핵심 지표·공시 rcept_no) sha256 앞 24자."""
    code = str(event.get("code") or "")
    etype = str(event.get("type") or "")
    md = str(event.get("market_date") or "")
    pct = _round(event.get("price_pct_1d"), 2)
    pct = pct if pct is not None else 0.0
    m = event.get("metrics") or {}
    ma20_b = _price_bucket(m.get("ma20"))
    vol = _round(m.get("vol_ratio"), 1)
    rcept = ""
    if etype == "dart":
        darts = (event.get("signals") or {}).get("dart") or []
        if darts and isinstance(darts[0], dict):
            rcept = str(darts[0].get("rcept_no") or "")
    raw = "|".join([
        code, etype, md, str(_price_bucket(event.get("price"))), f"{pct:.2f}",
        str(ma20_b), str(vol if vol is not None else "na"), rcept,
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _event_sort_key(ev: dict) -> tuple:
    return (str(ev.get("event_id") or ""))


def merge_dedup(
    existing_events: list[dict] | None,
    new_events: list[dict] | None,
    now: datetime | None = None,
    keep_days: int = KEEP_TRADING_DAYS,
    holidays: set[str] | None = None,
    max_events: int = MAX_EVENTS,
) -> tuple[list[dict], list[dict]]:
    """
    기존 이벤트와 신규 이벤트 병합·중복 제거·보관 정리.

    - 같은 event_id: 기존 항목 유지(요약 재호출 금지) + last_seen_at 만 갱신
    - 신규 event_id: 그대로 추가
    반환: (merged_events, newly_added_events)
    """
    now = now or now_kst()
    now_iso = now.isoformat()

    merged: dict[str, dict] = {}
    for ev in existing_events or []:
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get("event_id") or "").strip()
        if not eid:
            continue
        if eid in merged:
            # 중복 항목은 last_seen_at 이 더 최신인 쪽 유지
            if str(ev.get("last_seen_at") or "") > str(merged[eid].get("last_seen_at") or ""):
                merged[eid] = dict(ev)
            continue
        merged[eid] = dict(ev)

    newly_added: list[dict] = []
    for ev in new_events or []:
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get("event_id") or "").strip()
        if not eid:
            continue
        if eid in merged:
            cur = dict(merged[eid])
            cur["last_seen_at"] = now_iso
            merged[eid] = cur
        else:
            cur = dict(ev)
            cur.setdefault("detected_at", now_iso)
            cur["last_seen_at"] = now_iso
            merged[eid] = cur
            newly_added.append(cur)

    # 보관 기간(최근 keep_days 거래일) 정리 — 오래된 것부터 제거
    cutoff = trading_day_cutoff(now.date(), keep_days, holidays).isoformat()
    kept: list[dict] = []
    for ev in merged.values():
        md = str(ev.get("market_date") or "")
        if md and md < cutoff:
            continue
        kept.append(ev)

    # 정렬: 감지 최신순, 같은 시각이면 event_id 역순 (결정적)
    kept.sort(key=lambda e: (str(e.get("detected_at") or ""), str(e.get("event_id") or "")), reverse=True)

    if len(kept) > max_events:
        kept = kept[:max_events]

    newly_ids = {e["event_id"] for e in newly_added}
    newly_kept = [e for e in kept if e.get("event_id") in newly_ids]
    return kept, newly_kept


def build_alerts_doc(events: list[dict], now: datetime | None = None) -> dict:
    now = now or now_kst()
    return {
        "schema": 1,
        "generated_at": now.isoformat(),
        "market_date": now.strftime("%Y-%m-%d"),
        "events": events,
    }


def validate_events_doc(doc: dict) -> list[str]:
    """쓰기 전 최소 계약 검사 — summary 3줄 · 줄 길이 · event_id 중복."""
    errors: list[str] = []
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        return ["alerts_events doc: schema 1 dict 가 아닙니다"]
    events = doc.get("events")
    if not isinstance(events, list):
        return ["alerts_events doc: events 리스트 없음"]
    seen: set[str] = set()
    for i, ev in enumerate(events):
        if not isinstance(ev, dict):
            errors.append(f"events[{i}] dict 아님")
            continue
        eid = str(ev.get("event_id") or "")
        if not eid:
            errors.append(f"events[{i}] event_id 누락")
        if eid in seen:
            errors.append(f"events[{i}] event_id 중복: {eid}")
        seen.add(eid)
        if ev.get("type") not in EVENT_TYPES:
            errors.append(f"events[{i}] 알 수 없는 type: {ev.get('type')!r}")
        summary = ev.get("summary")
        if not isinstance(summary, dict):
            errors.append(f"events[{i}] ({eid}) summary 누락")
            continue
        lines = summary.get("lines")
        if not isinstance(lines, list) or len(lines) != 3 or any(not str(x).strip() for x in lines):
            errors.append(f"events[{i}] ({eid}) summary.lines 는 정확히 3줄이어야 합니다")
        else:
            for j, line in enumerate(lines):
                if len(str(line)) > MAX_SUMMARY_LINE_CHARS:
                    errors.append(f"events[{i}] summary.lines[{j}] 길이 초과: {len(str(line))} > {MAX_SUMMARY_LINE_CHARS}")
        if summary.get("source") not in ("llm", "rule"):
            errors.append(f"events[{i}] ({eid}) summary.source 는 llm|rule 이어야 합니다: {summary.get('source')!r}")
    return errors


def enforce_size_budget(events: list[dict], now: datetime | None = None, max_bytes: int = MAX_DOC_BYTES) -> list[dict]:
    """직렬화 크기가 max_bytes 를 넘지 않도록 오래된 이벤트부터 제거한 리스트 반환."""
    events = list(events)
    while events:
        doc = build_alerts_doc(events, now)
        try:
            size = len(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8"))
        except (ValueError, TypeError):
            size = max_bytes + 1
        if size <= max_bytes:
            return events
        if len(events) == 1:
            return events
        # detected_at 이 가장 오래된 이벤트 제거
        oldest_idx = min(
            range(len(events)),
            key=lambda i: (str(events[i].get("detected_at") or ""), str(events[i].get("event_id") or "")),
        )
        events.pop(oldest_idx)
    return events
