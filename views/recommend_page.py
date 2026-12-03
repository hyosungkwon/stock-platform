"""
recommend_page.py — AI 시장 추천 페이지 (v3)

단일 페이지 구조 (내부 탭 제거):
  ① 시장 지수 요약 바 (S&P500/KOSPI/KOSDAQ/VIX)
  ② 후보군 선택 + 미리보기 (분석 전 종목 확인 가능)
  ③ 점수 기준 + 분석 실행
  ④ 결과:
      - 추천 TOP 카드 (점수 통과 종목)
      - 전체 분석 결과 테이블 (모든 종목 점수 확인)
      - 종목별 신호 상세
  ⑤ 하단 expander: 뉴스 & AI 감성 | 시장 현황 | 종목 관리
"""
import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import json
import os
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

from config import RECOMMENDED_TICKERS, DEFAULT_CANDIDATES
from data.candidate_pool import load_candidate_pool
from utils.stock import format_price, clean_val, get_cached_exchange_rate
from utils.news import fetch_rss_news
from utils.ai_logic import analyze_news_sentiment
from utils.indicators import get_trading_signals
from views.common_ui import show_stock_detail_dialog

try:
    import ollama as _ollama
    OLLAMA_AVAILABLE = True
except ImportError:
    _ollama = None
    OLLAMA_AVAILABLE = False

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CUSTOM_RECOMMEND_FILE = os.path.join(BASE_DIR, "custom_recommend.json")
MAX_WORKERS = 8

SCREENER_OPTIONS = {
    "가장 많이 거래된 (Most Active)":   "most_actives",
    "오늘의 급등주 (Day Gainers)":      "day_gainers",
    "저평가 대형주":                     "undervalued_large_caps",
    "저평가 성장주":                     "undervalued_growth_stocks",
    "기술주 성장":                       "growth_technology_stocks",
    "소형 급등주":                       "small_cap_gainers",
}


# ── 점수 → 레이블 ────────────────────────────────────────────────

def _signal_label(score: int) -> tuple[str, str]:
    if score >= 8:  return "🔴 적극 매수",  "#e53935"
    if score >= 5:  return "🟠 매수 검토",  "#fb8c00"
    if score >= 3:  return "🟡 관망+",      "#f9a825"
    if score <= -5: return "🔵 매도 검토",  "#1e88e5"
    return "⚪ 중립/미약", "#757575"


def _score_bg(score: int) -> str:
    if score >= 8:  return "#ffebee"
    if score >= 5:  return "#fff3e0"
    if score >= 3:  return "#fffde7"
    if score <= -5: return "#e3f2fd"
    return "#fafafa"


def _build_reason(r: dict) -> str:
    parts = []
    rsi = r.get("rsi", 50)
    if rsi <= 30:   parts.append(f"RSI {rsi:.0f} 강한 과매도")
    elif rsi <= 40: parts.append(f"RSI {rsi:.0f} 과매도 구간")
    if r.get("breakout_52w"): parts.append("52주 신고가 돌파")
    if r.get("vol_surge"):    parts.append(f"거래량 {r.get('vol_ratio', 1):.1f}x 급등")
    if r.get("bullish_align"):parts.append("이평 정배열")
    upside = r.get("upside")
    if upside and upside >= 15: parts.append(f"목표가 +{upside:.0f}% 여력")
    tf = r.get("tf_agreement", "")
    if tf and len(tf) > 1: parts.append(f"멀티TF {tf}")
    if not parts:
        for sig in r.get("signals", [])[:2]:
            for p in ("[기술] ", "[OBV] ", "[거래량] ", "[멀티TF] "):
                sig = sig.replace(p, "")
            parts.append(sig[:24])
    return " · ".join(parts[:3]) if parts else "복합 신호 발생"


# ── 커스텀 종목 I/O ──────────────────────────────────────────────

def _load_custom() -> dict:
    if os.path.exists(CUSTOM_RECOMMEND_FILE):
        try:
            with open(CUSTOM_RECOMMEND_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {k: list(v) for k, v in RECOMMENDED_TICKERS.items()}


def _save_custom(data: dict):
    try:
        with open(CUSTOM_RECOMMEND_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        st.error(f"저장 실패: {e}")


# ── 캐시 함수 ────────────────────────────────────────────────────

@st.cache_data(ttl=300, show_spinner=False)
def _fetch_market_summary() -> dict:
    targets = [("S&P500","^GSPC"), ("KOSPI","^KS11"), ("KOSDAQ","^KQ11"), ("VIX","^VIX")]
    result  = {}
    for name, sym in targets:
        try:
            h = yf.download(sym, period="2d", interval="1d", progress=False, auto_adjust=True)
            if h.empty: continue
            c    = h["Close"].squeeze().dropna()
            curr = float(c.iloc[-1])
            chg  = (curr / float(c.iloc[-2]) - 1) * 100 if len(c) >= 2 else 0.0
            result[name] = {"price": curr, "chg": chg}
        except Exception:
            pass
    return result


@st.cache_data(ttl=3600, show_spinner=False)
def _get_screener_tickers(screen_name: str) -> list[str]:
    tickers = []
    try:
        s = yf.Screener()
        s.set_predefined_body(screen_name)
        tickers = [q["symbol"] for q in s.response.get("quotes", [])[:30]
                   if q.get("symbol") and "." not in q["symbol"]]
    except Exception:
        pass
    if not tickers:
        fallback = {
            "most_actives":             ["NVDA","TSLA","AAPL","AMD","AMZN","META","MSFT","GOOGL","PLTR","MSTR"],
            "day_gainers":              ["SMCI","ARM","COIN","MARA","RIOT","HOOD","RBLX","SNAP","LYFT","UBER"],
            "undervalued_large_caps":   ["BRK-B","JPM","BAC","WFC","C","XOM","CVX","JNJ","PFE","T"],
            "undervalued_growth_stocks":["META","GOOGL","AMZN","CRM","ADBE","NOW","SNOW","MDB","DDOG","CRWD"],
            "growth_technology_stocks": ["NVDA","TSLA","PLTR","ARM","AVGO","ORCL","MSFT","AMAT","LRCX","KLAC"],
            "small_cap_gainers":        ["SMCI","IONQ","RXRX","AEHR","CLOV","HOOD","RIVN","LCID","WKHS","NKLA"],
        }
        tickers = fallback.get(screen_name, [])
    return tickers


@st.cache_data(ttl=1800, show_spinner=False)
def _analyze_ticker(ticker: str) -> dict | None:
    """단일 종목 기술적 신호 분석. 점수 0 이상 종목은 모두 반환."""
    try:
        df = yf.download(ticker, period="2y", progress=False)
        if df.empty or len(df) < 60:
            return None
        prices  = df["Close"][ticker] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
        volumes = df["Volume"][ticker] if isinstance(df.columns, pd.MultiIndex) else df["Volume"]
        sig   = get_trading_signals(prices, volumes=volumes, spy_prices=None, ticker=ticker)
        score = sig.get("final_score", 0)
        if score < 0:   # 매도 우세는 추천 대상에서 제외, 중립(0) 이상은 유지
            return None
        snap   = sig.get("daily", {}).get("snapshot", {})
        inf    = yf.Ticker(ticker).info
        price  = float(prices.iloc[-1])
        target = clean_val(inf.get("targetMeanPrice"), 0)
        upside = (target / price - 1) * 100 if target > 0 and price > 0 else None
        return {
            "ticker":       ticker,
            "name":         (inf.get("shortName") or inf.get("longName") or ticker)[:20],
            "score":        score,
            "signals":      sig.get("signals", []),
            "price":        price,
            "rsi":          snap.get("rsi", 0),
            "vol_surge":    snap.get("vol_surge", False),
            "vol_ratio":    snap.get("vol_ratio", 1.0),
            "breakout_52w": snap.get("breakout_52w", False),
            "bullish_align":snap.get("bullish_align", False),
            "tf_agreement": sig.get("tf_agreement", ""),
            "market_trend": sig.get("market_filter", {}).get("trend", ""),
            "market_desc":  sig.get("market_filter", {}).get("description", ""),
            "analyst_rec":  str(inf.get("recommendationKey", "")).upper(),
            "upside":       upside,
        }
    except Exception:
        return None


@st.cache_data(ttl=300, show_spinner=False)
def _fetch_news_cached(url: str, count: int = 8) -> list:
    return fetch_rss_news(url, count)


@st.cache_data(ttl=600, show_spinner=False)
def _fetch_market_batch(tickers: tuple) -> list:
    def _one(t):
        try:
            inf = yf.Ticker(t).info
            cp  = clean_val(inf.get("currentPrice") or inf.get("regularMarketPrice"), 0)
            if cp <= 0: return None
            tgt = clean_val(inf.get("targetMeanPrice"), 0)
            return {
                "ticker": t,
                "name":   (inf.get("shortName") or t)[:20],
                "price":  cp,
                "chg":    clean_val(inf.get("regularMarketChangePercent"), 0),
                "target": tgt,
                "rec":    str(inf.get("recommendationKey", "N/A")).upper(),
            }
        except Exception:
            return None
    results = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as exe:
        for fut in as_completed({exe.submit(_one, t): t for t in tickers}):
            r = fut.result()
            if r: results.append(r)
    order = {t: i for i, t in enumerate(tickers)}
    return sorted(results, key=lambda x: order.get(x["ticker"], 999))


@st.cache_data(ttl=600, show_spinner=False)
def _fetch_all_markets(snapshot: tuple) -> dict:
    return {name: _fetch_market_batch(tickers) for name, tickers in snapshot}


# ── 시장 요약 바 ─────────────────────────────────────────────────

def _render_market_strip():
    mkt = _fetch_market_summary()
    if not mkt:
        return
    icons = {"S&P500": "🇺🇸", "KOSPI": "🇰🇷", "KOSDAQ": "🇰🇷", "VIX": "😱"}
    cols  = st.columns(len(mkt) + 1)
    for col, (name, d) in zip(cols, mkt.items()):
        if name == "VIX":
            note = "공포" if d["price"] > 30 else "경계" if d["price"] > 20 else "안정"
            col.metric(f"{icons[name]} {name}", f"{d['price']:.2f}", note)
        else:
            col.metric(f"{icons[name]} {name}", f"{d['price']:,.2f}",
                       f"{d['chg']:+.2f}%", delta_color="normal")
    cols[-1].caption(
        f"기준: {datetime.now().strftime('%H:%M')}\n"
        f"USD/KRW {get_cached_exchange_rate():,.0f}원"
    )
    st.divider()


# ── 메인 페이지 ──────────────────────────────────────────────────

def market_recommendation_page():
    st.title("🚀 종목 추천")
    _render_market_strip()

    # ── ① 후보군 선택 ─────────────────────────────────────────────
    st.subheader("① 분석 후보군 선택")
    source_mode = st.radio(
        "종목 출처",
        ["🔭 야후 스크리너", "⭐ 관심 종목", "🗂️ 커스텀 목록", "📋 AI 후보군", "✏️ 직접 입력"],
        horizontal=True,
        key="rec_source",
    )

    candidates: list[str] = []
    screen_name = ""

    if source_mode == "🔭 야후 스크리너":
        c1, c2 = st.columns([3, 1])
        screen_label = c1.selectbox("스크리너 유형", list(SCREENER_OPTIONS.keys()), key="rec_screen")
        screen_name  = SCREENER_OPTIONS[screen_label]
        add_kr = c2.checkbox("국내 포함", value=True, key="rec_kr")
        with st.spinner("후보 목록 수집 중..."):
            us_t = _get_screener_tickers(screen_name)
        kr_t = (["005930.KS","000660.KS","373220.KS","207940.KS","005380.KS",
                 "035420.KS","068270.KS","247540.KQ","086520.KQ","012450.KS"]
                if add_kr else [])
        candidates = us_t + kr_t

    elif source_mode == "⭐ 관심 종목":
        from data.favorites import load_favorites
        candidates = list(load_favorites() or [])
        if not candidates:
            st.warning("등록된 관심 종목이 없습니다.")
            return

    elif source_mode == "🗂️ 커스텀 목록":
        custom = _load_custom()
        if not custom:
            st.warning("저장된 커스텀 목록이 없습니다. 하단 '⚙️ 종목 관리'에서 추가하세요.")
            return
        market_sel = st.selectbox("시장 선택", list(custom.keys()), key="rec_custom_mkt")
        candidates = custom.get(market_sel, [])

    elif source_mode == "📋 AI 후보군":
        candidates = load_candidate_pool().get("pool", [])
        st.caption("시간 소요: 약 2~4분")

    else:
        raw = st.text_input("종목 코드 (쉼표 구분)", placeholder="NVDA, AAPL, 005930.KS", key="rec_manual")
        candidates = [t.strip().upper() for t in raw.split(",") if t.strip()]

    if not candidates:
        st.info("후보 종목이 없습니다.")
        return

    # ── ② 후보군 미리보기 ─────────────────────────────────────────
    with st.expander(f"📋 분석 대상 종목 미리보기 — {len(candidates)}개", expanded=False):
        st.caption("아래 종목들을 대상으로 신호 분석을 실행합니다.")
        # 8개씩 행 나눠서 pill 형태로 표시
        chunk = 10
        for i in range(0, len(candidates), chunk):
            cols = st.columns(chunk)
            for j, t in enumerate(candidates[i:i+chunk]):
                cols[j].code(t)

    # ── ③ 점수 기준 ────────────────────────────────────────────────
    st.subheader("② 점수 기준 설정")
    sc1, sc2 = st.columns([3, 2])
    min_score = sc1.slider(
        "최소 추천 점수 (이 점수 이상만 '추천'으로 표시)",
        min_value=1, max_value=10, value=5,
    )
    with sc2:
        with st.expander("💡 점수 기준이란?", expanded=False):
            st.markdown("""
| 점수 | 의미 | 조건 예시 |
|------|------|-----------|
| **8+** | 🔴 적극 매수 | RSI 과매도 + 거래량 급등 + 52주 돌파 동시 |
| **5~7** | 🟠 매수 검토 | RSI 과매도 + MACD 골든크로스 |
| **3~4** | 🟡 관망+ | 약한 신호 1~2개 |
| **1~2** | ⚪ 미약 | 참고만, 단독 매수 근거 부족 |
""")

    # ── ④ 분석 실행 ───────────────────────────────────────────────
    st.subheader("③ 분석 실행")
    run_btn   = st.button("🔍 신호 분석 실행", type="primary", use_container_width=True, key="rec_run")
    cache_key = f"rec_v3_{source_mode}_{screen_name}_{len(candidates)}"

    if run_btn:
        st.session_state.pop(cache_key, None)

    if cache_key not in st.session_state:
        if not run_btn:
            st.info("후보군을 선택하고 '신호 분석 실행' 버튼을 눌러주세요.")
            _render_bottom_sections()
            return
        total = len(candidates)
        prog  = st.progress(0, text=f"0 / {total} 분석 중...")
        all_res: list = []
        for i in range(0, total, MAX_WORKERS):
            batch = candidates[i:i + MAX_WORKERS]
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as exe:
                for fut in as_completed({exe.submit(_analyze_ticker, t): t for t in batch}):
                    r = fut.result()
                    if r: all_res.append(r)
            prog.progress(min((i + MAX_WORKERS) / total, 1.0),
                          text=f"{min(i + MAX_WORKERS, total)} / {total} 완료")
        prog.empty()
        st.session_state[cache_key] = sorted(all_res, key=lambda x: x["score"], reverse=True)

    all_results: list = st.session_state.get(cache_key, [])

    if not all_results:
        st.warning("분석된 종목이 없습니다. 데이터 수집에 실패했거나 후보군이 너무 작습니다.")
        _render_bottom_sections()
        return

    qualified = [r for r in all_results if r["score"] >= min_score]

    # ── ⑤ 결과 요약 ───────────────────────────────────────────────
    st.divider()
    st.subheader("④ 분석 결과")

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("분석 완료",    f"{len(all_results)}개")
    s2.metric("추천 조건 충족", f"{len(qualified)}개",
              f"점수 {min_score}점 이상")
    s3.metric("🔴 적극 매수",  f"{sum(1 for r in qualified if r['score'] >= 8)}개")
    s4.metric("🟠 매수 검토",  f"{sum(1 for r in qualified if 5 <= r['score'] < 8)}개")

    st.divider()

    # ── ⑥ 추천 TOP 카드 ───────────────────────────────────────────
    if qualified:
        st.markdown(f"#### 🏆 추천 종목 (점수 {min_score}점 이상)")
        for r in qualified[:5]:
            label, lcolor = _signal_label(r["score"])
            reason = _build_reason(r)
            bg = _score_bg(r["score"])
            st.markdown(
                f"<div style='background:{bg};border-radius:10px;padding:12px 16px;"
                f"border-left:5px solid {lcolor};margin-bottom:8px'>"
                f"<span style='font-weight:bold;font-size:16px;color:{lcolor}'>"
                f"{r['score']:+d}점 {label}</span>"
                f"&nbsp;&nbsp;<span style='font-size:13px;font-weight:bold'>"
                f"{r['name']} <code>{r['ticker']}</code></span>"
                f"<br><span style='font-size:12px;color:#555;margin-top:4px;display:block'>"
                f"📌 {reason}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )
        if len(qualified) > 5:
            st.caption(f"+ {len(qualified) - 5}개 더 있습니다 (아래 전체 테이블 참조)")
    else:
        st.info(f"점수 {min_score}점 이상 종목이 없습니다. 점수 기준을 낮춰보세요.")
        near = [r for r in all_results if 1 <= r["score"] < min_score]
        if near:
            st.markdown("##### 📌 가장 근접한 종목 (점수 미달)")
            nc = st.columns(min(3, len(near)))
            for col, r in zip(nc, near[:3]):
                with col:
                    with st.container(border=True):
                        st.markdown(f"**{r['name']}** `{r['ticker']}`")
                        st.caption(f"현재 점수: {r['score']}점 / 기준: {min_score}점")
                        st.caption(f"📌 {_build_reason(r)}")
                        if st.button("🔍 상세", key=f"near_{r['ticker']}", use_container_width=True):
                            show_stock_detail_dialog(r["ticker"])

    st.divider()

    # ── ⑦ 전체 분석 결과 테이블 ───────────────────────────────────
    st.markdown("#### 📊 전체 분석 결과 — 분석된 모든 종목 점수")
    st.caption(
        f"분석된 {len(all_results)}개 종목 전체 표시 (점수 0 이상). "
        f"점수 미달 종목도 확인 가능. 후보군 중 데이터 부족 등으로 제외된 종목은 표시되지 않습니다."
    )

    rows = []
    for r in all_results:
        label, _ = _signal_label(r["score"])
        rows.append({
            "점수":        r["score"],
            "판단":        label,
            "종목명":      r["name"],
            "티커":        r["ticker"],
            "현재가":      format_price(r["price"], r["ticker"]),
            "RSI":         round(r["rsi"], 1),
            "거래량배율":  round(r.get("vol_ratio", 1.0), 1),
            "목표상승(%)": f"{r['upside']:+.1f}%" if r["upside"] is not None else "—",
            "추천 이유":   _build_reason(r),
        })

    df = pd.DataFrame(rows)

    def _style_all(styler):
        def _score_color(v):
            if not isinstance(v, (int, float)): return ""
            if v >= 8:  return "color:#e53935;font-weight:bold"
            if v >= 5:  return "color:#fb8c00;font-weight:bold"
            if v >= 3:  return "color:#f9a825"
            return "color:#aaa"
        def _rsi_color(v):
            if not isinstance(v, (int, float)): return ""
            if v < 30: return "color:#e53935"
            if v < 50: return "color:#fb8c00"
            return ""
        styler.applymap(_score_color, subset=["점수"])
        styler.applymap(_rsi_color,   subset=["RSI"])
        return styler

    st.dataframe(_style_all(df.style), use_container_width=True, hide_index=True)

    st.divider()

    # ── ⑧ 상세 신호 expander (추천 종목 대상) ─────────────────────
    if qualified:
        st.markdown("#### 🔎 추천 종목 신호 상세")
        for r in qualified[:15]:
            label, lcolor = _signal_label(r["score"])
            with st.expander(
                f"**{r['name']}** ({r['ticker']}) — {label} | {r['score']:+d}점 | {_build_reason(r)}",
                expanded=False,
            ):
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("점수",        f"{r['score']:+d}점")
                c2.metric("RSI",         f"{r['rsi']:.1f}",
                          "🔴 과매수" if r["rsi"] > 70 else "🟢 과매도" if r["rsi"] < 30 else "🟡 중립")
                c3.metric("거래량 배율", f"{r.get('vol_ratio', 1):.1f}x",
                          "🔥 급등" if r.get("vol_surge") else None)
                c4.metric("TF 합의",     r.get("tf_agreement", "—"))

                if r["signals"]:
                    st.markdown("**📌 감지된 신호:**")
                    for sig in r["signals"]:
                        icon = ("🟢" if any(k in sig for k in ("매수","골든","과매도","돌파","반등"))
                                else "🔴" if any(k in sig for k in ("매도","데드","과매수"))
                                else "📊")
                        st.markdown(f"{icon} {sig}")

                st.markdown(f"**🌍 시장 환경:** {r.get('market_desc','—')}")

                b1, b2, b3, b4 = st.columns(4)
                b1.success("✅ 거래량 급등")  if r.get("vol_surge")    else b1.info("거래량 보통")
                b2.success("✅ 52주 신고가")  if r.get("breakout_52w") else b2.info("52주 고점 미돌파")
                b3.success("✅ 이평 정배열")  if r.get("bullish_align")else b3.warning("이평 역배열")
                if r["upside"] is not None:
                    b4.metric("목표 상승여력", f"{r['upside']:+.1f}%")
                if st.button(f"🔍 {r['ticker']} 심층 분석", key=f"det_{r['ticker']}"):
                    show_stock_detail_dialog(r["ticker"])

    _render_bottom_sections()


# ── 하단 공통 섹션 (뉴스 · 시장 현황 · 종목 관리) ─────────────────

def _render_bottom_sections():
    st.divider()

    # 뉴스 & AI 감성 ─────────────────────────────────────────────
    with st.expander("📰 뉴스 & AI 감성 분석", expanded=False):
        n1, n2 = st.columns(2)
        g_news = _fetch_news_cached("https://news.google.com/rss/search?q=stock+market+news&hl=en-US")
        d_news = _fetch_news_cached("https://news.google.com/rss/search?q=주식+시황&hl=ko")
        with n1:
            st.markdown("**🌐 글로벌 금융 뉴스**")
            for nw in g_news: st.markdown(f"- [{nw['title']}]({nw['link']})")
        with n2:
            st.markdown("**🇰🇷 국내 증시 시황**")
            for nw in d_news: st.markdown(f"- [{nw['title']}]({nw['link']})")

        st.markdown("---")
        if not OLLAMA_AVAILABLE:
            st.info("Ollama 미설치 — `pip install ollama` 후 로컬 LLM 실행 시 AI 감성 분석 활성화됩니다.")
        else:
            mc, bc = st.columns([2, 1])
            model = mc.selectbox("AI 모델", ["phi3","llama3","mistral"], key="news_model")
            if bc.button("🪄 감성 분석", type="primary", key="news_analyze", use_container_width=True):
                all_t = [n["title"] for n in g_news + d_news]
                with st.spinner("분석 중..."):
                    rpt = analyze_news_sentiment(model, all_t)
                st.markdown(rpt if rpt else "분석 실패")

    # 시장별 종목 현황 ────────────────────────────────────────────
    with st.expander("📋 시장별 대표 종목 현황 (참고용)", expanded=False):
        custom = _load_custom()
        snap   = tuple((n, tuple(t)) for n, t in custom.items())
        if st.button("🔄 동기화", key="mkt_sync"):
            _fetch_all_markets.clear()
            _fetch_market_batch.clear()
        for mkt_name, info_list in _fetch_all_markets(snap).items():
            st.markdown(f"**{mkt_name}**")
            rows = []
            for info in info_list:
                up = ((info["target"] / info["price"] - 1) * 100
                      if info.get("target", 0) > 0 and info["price"] > 0 else None)
                rows.append({
                    "종목":   info["name"], "티커": info["ticker"],
                    "현재가": format_price(info["price"], info["ticker"]),
                    "등락(%)":round(info["chg"], 2),
                    "목표상승":f"{up:+.1f}%" if up else "—",
                    "추천":   info["rec"],
                })
            if rows:
                st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    # 종목 관리 ──────────────────────────────────────────────────
    with st.expander("⚙️ 커스텀 종목 관리", expanded=False):
        custom = _load_custom()
        cr, ca = st.columns([1, 2])
        if cr.button("↩️ 기본값 복원", key="tm_reset"):
            if os.path.exists(CUSTOM_RECOMMEND_FILE): os.remove(CUSTOM_RECOMMEND_FILE)
            _fetch_all_markets.clear()
            st.success("복원 완료")
            st.rerun()
        with ca:
            nm = st.text_input("새 시장 이름", placeholder="예: 🇯🇵 일본 (TSE)", key="tm_new")
            if st.button("추가", key="tm_add") and nm.strip():
                custom[nm.strip()] = []
                _save_custom(custom)
                st.rerun()
        st.markdown("---")
        for mkt in list(custom.keys()):
            with st.expander(f"**{mkt}** — {len(custom[mkt])}개", expanded=False):
                edited = st.text_area("종목 코드 (쉼표·줄바꿈 구분)",
                                      ", ".join(custom[mkt]), height=70, key=f"tm_e_{mkt}")
                b1, b2 = st.columns(2)
                if b1.button("💾 저장", key=f"tm_s_{mkt}", type="primary"):
                    updated = [t.strip().upper() for t in edited.replace("\n",",").split(",") if t.strip()]
                    custom[mkt] = updated
                    _save_custom(custom)
                    _fetch_all_markets.clear()
                    st.success(f"저장 완료 ({len(updated)}개)")
                    st.rerun()
                if b2.button("🗑️ 삭제", key=f"tm_d_{mkt}"):
                    del custom[mkt]
                    _save_custom(custom)
                    _fetch_all_markets.clear()
                    st.rerun()
