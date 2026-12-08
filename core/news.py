"""
core/news.py — 종목별 공개 최신 뉴스 헤드라인 수집기 (Phase 13-4, L1 공개 전용).

- Streamlit 의존 0, 추가 패키지 의존 0 (requests + stdlib xml.etree.ElementTree).
- Google News 공개 RSS에서 종목별 최근 3건의 제목·링크·언론사·날짜만 경량 수집해
  `docs/data/detail/<코드>.json`에 싣는다(signals.json 용량 불변).
- 6시간 TTL 캐시(직전 detail/<코드>.json의 news_updated_at 기준)로 30분 스냅샷마다
  불필요한 RSS 요청을 반복하지 않으며, 실패 시 직전 캐시를 유지하거나 빈 배열을 반환한다.
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Optional
from urllib.parse import quote_plus

import requests

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))
NEWS_TTL_HOURS = 6


def parse_rss_items(xml_text: str, limit: int = 3) -> list[dict[str, str]]:
    """Google News RSS XML에서 최대 `limit`건의 {title, url, source, published} 추출."""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    items: list[dict[str, str]] = []
    seen_titles: set[str] = set()
    for node in root.findall(".//item"):
        raw_title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        if not raw_title or not link:
            continue
        source_el = node.find("source")
        source = (source_el.text or "").strip() if source_el is not None else ""
        title = raw_title
        if source and title.endswith(f" - {source}"):
            title = title[: -(len(source) + 3)].strip()
        elif " - " in title and not source:
            parts = title.rsplit(" - ", 1)
            if len(parts[1]) <= 24:
                title, source = parts[0].strip(), parts[1].strip()
        if not title or title in seen_titles:
            continue
        seen_titles.add(title)

        pub_raw = (node.findtext("pubDate") or "").strip()
        pub_str = ""
        if pub_raw:
            try:
                dt = parsedate_to_datetime(pub_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                pub_str = dt.astimezone(KST).strftime("%Y-%m-%d")
            except Exception:
                pub_str = pub_raw[:16]

        items.append({
            "title": title[:110],
            "url": link,
            "source": source[:32],
            "published": pub_str,
        })
        if len(items) >= limit:
            break
    return items


def fetch_stock_news(
    name: str,
    code: str,
    market: str = "KR",
    limit: int = 3,
    timeout: float = 3.0,
) -> list[dict[str, str]]:
    """단일 종목의 공개 뉴스 헤드라인 최대 `limit`건 조회 (실패 시 [])."""
    if market == "KR":
        query = f"{name} 주가"
        url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=ko&gl=KR&ceid=KR:ko"
    else:
        query = f"{code} {name} stock"
        url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-US&gl=US&ceid=US:en"

    try:
        resp = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0 (compatible; StockPlatformSnapshot/1.0)"},
        )
        if resp.status_code != 200:
            return []
        return parse_rss_items(resp.text, limit=limit)
    except Exception as exc:  # noqa: BLE001
        logger.debug("News fetch skipped (%s): %s", code, exc)
        return []


def _is_news_fresh(updated_iso: Optional[str], now: datetime, ttl_hours: int = NEWS_TTL_HOURS) -> bool:
    if not updated_iso:
        return False
    try:
        dt = datetime.fromisoformat(str(updated_iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return (now - dt) < timedelta(hours=ttl_hours)
    except Exception:
        return False


def enrich_details_with_news(
    *,
    detail_files: dict[str, dict[str, Any]],
    priority_codes: list[str],
    sig_by_code: dict[str, dict[str, Any]],
    prev_details_dir: Any = None,
    generated_at: str = "",
    max_fetch: int = 25,
    timeout: float = 3.0,
) -> int:
    """
    우선 종목(감시 + 상위 신호) `detail/<코드>.json`에 `news` 필드를 붙인다.
    기존 캐시가 6시간 이내면 네트워크 호출 없이 재사용하고, 실패 시 직전 캐시를 보존한다.
    반환: 신규 조회한 종목 수.
    """
    from pathlib import Path
    import json

    now = datetime.now(KST)
    prev_dir = Path(prev_details_dir) if prev_details_dir else None

    # 1) 모든 종목에 기존 캐시 뉴스가 있으면 먼저 보존
    cached_by_code: dict[str, tuple[list[dict[str, str]], Optional[str]]] = {}
    if prev_dir and prev_dir.is_dir():
        for code in sig_by_code:
            p = prev_dir / f"{code}.json"
            if not p.exists():
                continue
            try:
                prev = json.loads(p.read_text(encoding="utf-8"))
                news = prev.get("news")
                if isinstance(news, list) and news:
                    cached_by_code[code] = (news[:3], prev.get("news_updated_at"))
            except Exception:
                continue

    for code, (news, ts) in cached_by_code.items():
        key = f"detail/{code}.json"
        if key in detail_files:
            detail_files[key]["news"] = news
            if ts:
                detail_files[key]["news_updated_at"] = ts

    # 2) 우선 종목 중 캐시 만료분만 병렬 수집 (최대 max_fetch개)
    to_fetch: list[tuple[str, str, str]] = []
    seen_codes: set[str] = set()
    for code in priority_codes:
        code_s = str(code)
        if not code_s or code_s in seen_codes:
            continue
        seen_codes.add(code_s)
        if f"detail/{code_s}.json" not in detail_files:
            continue
        cached = cached_by_code.get(code_s)
        if cached and _is_news_fresh(cached[1], now):
            continue
        sig = sig_by_code.get(code_s)
        if not sig:
            continue
        to_fetch.append((code_s, str(sig.get("name") or code_s), str(sig.get("market") or "KR")))
        if len(to_fetch) >= max_fetch:
            break

    if not to_fetch:
        return 0

    fetched = 0
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {
            pool.submit(fetch_stock_news, name, code, market, 3, timeout): code
            for code, name, market in to_fetch
        }
        for fut in as_completed(futs):
            code = futs[fut]
            try:
                items = fut.result()
            except Exception:
                items = []
            if items:
                detail_files[f"detail/{code}.json"]["news"] = items
                detail_files[f"detail/{code}.json"]["news_updated_at"] = generated_at or now.isoformat(timespec="seconds")
                fetched += 1
    return fetched
