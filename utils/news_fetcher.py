"""
뉴스 피드 유틸리티 — yfinance 기반, 30분 캐시
yfinance 신/구 응답 포맷 모두 지원
"""
import streamlit as st
import yfinance as yf
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor


def _normalize(item: dict) -> dict:
    """yfinance 구/신 응답 포맷 모두 정규화."""
    c = item.get("content", {})
    if c:
        url_obj = c.get("clickThroughUrl") or c.get("canonicalUrl") or {}
        url = url_obj.get("url", "")

        thumb = ""
        for r in (c.get("thumbnail") or {}).get("resolutions", []):
            if r.get("tag") == "170x128":
                thumb = r["url"]
                break
        if not thumb:
            res = (c.get("thumbnail") or {}).get("resolutions", [])
            if res:
                thumb = res[0].get("url", "")

        ts = 0
        pub_date = c.get("pubDate", "")
        if pub_date:
            try:
                ts = int(datetime.fromisoformat(pub_date.replace("Z", "+00:00")).timestamp())
            except Exception:
                pass

        return {
            "title":               c.get("title", "").strip(),
            "summary":             c.get("summary", "").strip(),
            "link":                url,
            "publisher":           (c.get("provider") or {}).get("displayName", ""),
            "providerPublishTime": ts,
            "thumbnail":           thumb,
        }
    else:
        thumb = ""
        if item.get("thumbnail"):
            res = item["thumbnail"].get("resolutions", [])
            if res:
                thumb = res[0].get("url", "")
        return {
            "title":               item.get("title", "").strip(),
            "summary":             item.get("summary", "").strip(),
            "link":                item.get("link", ""),
            "publisher":           item.get("publisher", ""),
            "providerPublishTime": item.get("providerPublishTime", 0),
            "thumbnail":           thumb,
        }


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_news(ticker: str, max_items: int = 10) -> list[dict]:
    """단일 종목 뉴스 조회 및 정규화 (30분 캐시)."""
    try:
        raw = yf.Ticker(ticker).news or []
        return [_normalize(r) for r in raw[:max_items] if r]
    except Exception:
        return []


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_multi_news(tickers: tuple, max_per_ticker: int = 5, max_total: int = 40) -> list[dict]:
    """
    여러 종목 뉴스 병렬 수집 → 날짜 역순 정렬 + 중복 제거.
    tickers: tuple (캐시 키 고정을 위해 tuple)
    Returns: [{"title","summary","link","publisher","providerPublishTime","thumbnail","_ticker"}, ...]
    """
    def _one(t: str) -> list[dict]:
        items = fetch_news(t, max_per_ticker)
        for it in items:
            it["_ticker"] = t
        return items

    all_items: list[dict] = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for result in ex.map(_one, tickers):
            all_items.extend(result)

    all_items.sort(key=lambda x: x["providerPublishTime"], reverse=True)

    seen: set[str] = set()
    deduped: list[dict] = []
    for it in all_items:
        key = it["title"].strip().lower()
        if key and key not in seen:
            seen.add(key)
            deduped.append(it)
        if len(deduped) >= max_total:
            break
    return deduped


def render_news_card(item: dict, show_ticker: bool = False) -> None:
    """뉴스 카드 1건 렌더링. show_ticker=True면 관련 종목 태그 표시."""
    title     = item.get("title", "")
    summary   = item.get("summary", "")
    link      = item.get("link", "")
    publisher = item.get("publisher", "")
    ts        = item.get("providerPublishTime", 0)
    thumb     = item.get("thumbnail", "")
    ticker    = item.get("_ticker", "")

    time_str = ""
    if ts:
        try:
            time_str = datetime.fromtimestamp(ts).strftime("%m-%d %H:%M")
        except Exception:
            pass

    with st.container(border=True):
        if thumb:
            col_img, col_txt = st.columns([1, 4])
            with col_img:
                st.image(thumb, use_container_width=True)
            with col_txt:
                _render_news_text(title, summary, link, publisher, time_str, ticker, show_ticker)
        else:
            _render_news_text(title, summary, link, publisher, time_str, ticker, show_ticker)


def _render_news_text(title, summary, link, publisher, time_str, ticker, show_ticker):
    if link:
        st.markdown(f"**[{title}]({link})**")
    else:
        st.markdown(f"**{title}**")
    if summary:
        st.caption(summary[:160] + ("…" if len(summary) > 160 else ""))
    meta = []
    if publisher:
        meta.append(publisher)
    if time_str:
        meta.append(time_str)
    if show_ticker and ticker:
        meta.append(f"`{ticker}`")
    if meta:
        st.caption("  ·  ".join(meta))
