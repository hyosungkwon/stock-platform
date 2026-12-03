import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import yfinance as yf
import concurrent.futures
from datetime import timedelta, datetime
from utils.stock import format_price, perform_stock_load, clean_val
from utils.indicators import get_trading_signals
from data.simulation import simulate_gbm, simulate_linear_regression, simulate_monte_carlo_historical

from plotly.subplots import make_subplots
from utils.news import fetch_rss_news
from utils.ai_logic import generate_market_briefing, generate_trading_strategy
from utils.alert_engine import save_alert
from utils.news_fetcher import fetch_news, render_news_card
from config import AI_MODEL


# ── 단일 종목 캐시 함수 ──────────────────────────────────────────

@st.cache_data(ttl=1800, show_spinner=False)
def _stock_ohlcv(ticker: str, period: str) -> pd.DataFrame:
    return yf.download(ticker, period=period, progress=False, auto_adjust=True)


@st.cache_data(ttl=3600, show_spinner=False)
def _stock_info(ticker: str) -> dict:
    try:
        return yf.Ticker(ticker).info
    except Exception:
        return {}


@st.cache_data(ttl=3600, show_spinner=False)
def _stock_rec_summary(ticker: str) -> pd.DataFrame:
    try:
        df = yf.Ticker(ticker).recommendations_summary
        return df if df is not None else pd.DataFrame()
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=1800, show_spinner=False)
def _stock_news_items(ticker: str) -> list:
    return fetch_news(ticker, max_items=12)


# ── 기술 지표 시계열 연산 헬퍼 ─────────────────────────────────────

def _extract_ohlcv(df: pd.DataFrame, ticker: str):
    """MultiIndex / 단일 열 모두 안전하게 OHLCV 추출."""
    if isinstance(df.columns, pd.MultiIndex):
        opens  = df["Open"][ticker].dropna()
        highs  = df["High"][ticker].dropna()
        lows   = df["Low"][ticker].dropna()
        closes = df["Close"][ticker].dropna()
        vols   = df["Volume"][ticker].dropna()
    else:
        opens  = df["Open"].dropna()
        highs  = df["High"].dropna()
        lows   = df["Low"].dropna()
        closes = df["Close"].dropna()
        vols   = df["Volume"].dropna()
    return opens, highs, lows, closes, vols


def _rsi_series(closes: pd.Series, period: int = 14) -> pd.Series:
    delta = closes.diff()
    gain  = delta.clip(lower=0).rolling(period).mean()
    loss  = (-delta.clip(upper=0)).rolling(period).mean()
    rs    = gain / loss.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).rename("RSI")


def _macd_series(closes: pd.Series):
    ema12  = closes.ewm(span=12, adjust=False).mean()
    ema26  = closes.ewm(span=26, adjust=False).mean()
    macd   = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()
    return macd, signal, macd - signal


def _stoch_series(highs: pd.Series, lows: pd.Series,
                  closes: pd.Series, k: int = 14, d: int = 3):
    low_k  = lows.rolling(k).min()
    high_k = highs.rolling(k).max()
    stk    = ((closes - low_k) / (high_k - low_k) * 100).clip(0, 100)
    std    = stk.rolling(d).mean()
    return stk, std

# ── 시장 지표 캐시 함수 (모듈 레벨 — 캐시 안정성 보장) ──────────────────────

@st.cache_data(ttl=600)
def _mkt_index_data():
    """지수 5일 + S&P500 150일 이력 (10분 캐시)"""
    indices = ["^KS11", "^KQ11", "^GSPC", "^IXIC", "USDKRW=X", "^VIX", "^TNX"]
    idx = yf.download(indices, period="5d", progress=False)['Close']
    sp = yf.Ticker("^GSPC").history(period="150d")
    return idx, sp

@st.cache_data(ttl=3600)
def _mkt_history_1y():
    """한-미 1년 수익률 비교용 (1시간 캐시)"""
    return yf.download(["^KS11", "^GSPC"], period="1y", progress=False)['Close']

@st.cache_data(ttl=3600)
def _mkt_valuation():
    """밸류에이션 — .info는 느리므로 1시간 캐시"""
    try:
        spy_pe = yf.Ticker("SPY").info.get('trailingPE', 0) or 0
    except:
        spy_pe = 0
    try:
        info = yf.Ticker("005930.KS").info
        kr_pe = info.get('trailingPE', 0) or 0
        kr_pb = info.get('priceToBook', 0) or 0
    except:
        kr_pe, kr_pb = 0, 0
    return spy_pe, kr_pe, kr_pb

@st.cache_data(ttl=3600)
def _mkt_breadth(market: str):
    """200일선 상회 비율 (1시간 캐시)"""
    tkrs = (["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN"] if market == "US"
            else ["005930.KS", "000660.KS", "373220.KS", "207940.KS", "005380.KS"])
    d = yf.download(tkrs, period="1y", progress=False)['Close']
    above = [d[t].iloc[-1] > d[t].rolling(200).mean().iloc[-1]
             for t in tkrs if t in d.columns]
    return sum(above) / len(above) * 100 if above else 0

@st.cache_data(ttl=1800)
def _mkt_news():
    """한-미 뉴스 병렬 수집 (30분 캐시)"""
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        f_kr = ex.submit(fetch_rss_news,
                         "https://news.google.com/rss/search?q=주식&hl=ko&gl=KR&ceid=KR:ko", 3)
        f_us = ex.submit(fetch_rss_news, "https://finance.yahoo.com/news/rssindex", 3)
        return f_kr.result(), f_us.result()

@st.cache_data(ttl=1800)
def _mkt_briefing(pe_ratio: str, kr_val: str, breadth_kr: str, breadth_us: str,
                   fear_greed: str, news_titles: str) -> str:
    """AI 브리핑 — 입력값이 같으면 30분간 재사용"""
    m_data = {
        "pe_ratio": pe_ratio, "kr_valuation": kr_val,
        "breadth_kr": breadth_kr, "breadth_us": breadth_us,
        "fear_greed": fear_greed, "news_titles": news_titles,
    }
    return generate_market_briefing(AI_MODEL, m_data)

@st.cache_data(ttl=1800)
def _mkt_heatmap(market_choice: str):
    """섹터 히트맵 데이터 (30분 캐시, per-ticker .info 루프 제거)"""
    if "미국" in market_choice:
        stocks = {
            "AAPL": "Tech", "MSFT": "Tech", "NVDA": "Tech", "AVGO": "Tech", "ORCL": "Tech",
            "AMZN": "Cons Disc", "TSLA": "Cons Disc", "HD": "Cons Disc", "MCD": "Cons Disc",
            "META": "Comm", "GOOGL": "Comm", "NFLX": "Comm",
            "BRK-B": "Finance", "JPM": "Finance", "V": "Finance", "MA": "Finance",
            "LLY": "Health", "UNH": "Health", "JNJ": "Health", "ABBV": "Health",
            "XOM": "Energy", "CVX": "Energy", "PG": "Cons Stap", "COST": "Cons Stap",
        }
    else:
        stocks = {
            "005930.KS": "반도체", "000660.KS": "반도체",
            "000270.KS": "자동차", "005380.KS": "자동차",
            "373220.KS": "2차전지", "207940.KS": "바이오", "068270.KS": "바이오",
            "005490.KS": "철강", "051910.KS": "화학",
            "035420.KS": "IT", "035720.KS": "IT",
            "000810.KS": "보험", "055550.KS": "금융", "105560.KS": "금융", "003550.KS": "지주사",
        }
    try:
        tickers = list(stocks.keys())
        data = yf.download(tickers, period="2d", progress=False)
        rows = []
        for t in tickers:
            try:
                p = data['Close'][t].dropna()
                if len(p) >= 2:
                    change = (p.iloc[-1] / p.iloc[-2] - 1) * 100
                    label = t.replace(".KS", "").replace(".KQ", "")
                    rows.append({"Ticker": label, "Sector": stocks[t],
                                 "Change": float(change), "Size": 1})
            except:
                continue
        return pd.DataFrame(rows)
    except:
        return pd.DataFrame()


@st.cache_data(ttl=600, show_spinner=False)
def _sector_etf_perf() -> pd.DataFrame:
    """S&P500 11개 섹터 ETF 일간·주간·월간 수익률 (10분 캐시)."""
    SECTOR_ETFS = {
        "XLK":  "기술",    "XLC":  "통신",    "XLY":  "소비재(임의)",
        "XLP":  "소비재(필수)", "XLV": "헬스케어", "XLF":  "금융",
        "XLI":  "산업재",  "XLB":  "소재",    "XLRE": "부동산",
        "XLU":  "유틸리티","XLE":  "에너지",
    }
    try:
        data = yf.download(list(SECTOR_ETFS.keys()), period="1mo",
                           interval="1d", progress=False, auto_adjust=True)
        closes = data["Close"] if not isinstance(data.columns, pd.MultiIndex) \
                 else data["Close"]
        rows = []
        for sym, name in SECTOR_ETFS.items():
            if sym not in closes.columns:
                continue
            s = closes[sym].dropna()
            if len(s) < 2:
                continue
            curr   = float(s.iloc[-1])
            d1     = (curr / float(s.iloc[-2]) - 1) * 100
            w1     = (curr / float(s.iloc[-6])  - 1) * 100 if len(s) >= 6  else None
            m1     = (curr / float(s.iloc[0])   - 1) * 100 if len(s) >= 20 else None
            rows.append({"sym": sym, "name": name, "price": curr,
                         "d1": round(d1, 2),
                         "w1": round(w1, 2) if w1 is not None else None,
                         "m1": round(m1, 2) if m1 is not None else None})
        return pd.DataFrame(rows)
    except Exception:
        return pd.DataFrame()


def macro_dashboard_page():
    col_title, col_refresh = st.columns([5, 1])
    col_title.subheader("🌐 글로벌 & 국내 시장 거시 종합 지표")
    if col_refresh.button("🔄 새로고침", use_container_width=True,
                           help="캐시를 초기화하고 모든 데이터를 다시 로드합니다"):
        for fn in [_mkt_index_data, _mkt_valuation, _mkt_breadth,
                   _mkt_news, _mkt_briefing, _mkt_history_1y, _mkt_heatmap]:
            fn.clear()
        st.rerun()

    st.caption("지수/F&G: 10분 캐시 | 밸류에이션/건강도: 1시간 캐시 | 뉴스/AI 브리핑: 30분 캐시")

    # ── 데이터 로딩 (캐시 적용 — 첫 실행 이후 빠름) ──────────────────
    with st.spinner("시장 데이터 로딩 중... (첫 실행 시 약 30초 소요, 이후 캐시)"):
        try:
            idx_data, sp500_h = _mkt_index_data()
            spy_pe, kr_pe, kr_pb = _mkt_valuation()
            br_us = _mkt_breadth("US")
            br_kr = _mkt_breadth("KR")
            news_kr, news_us = _mkt_news()
        except Exception as e:
            st.error(f"데이터 수집 중 오류: {e}")
            return

    # Fear & Greed 계산
    vix_val = float(idx_data["^VIX"].dropna().iloc[-1]) if "^VIX" in idx_data.columns else 20.0
    curr_sp = float(sp500_h['Close'].iloc[-1])
    sma125 = float(sp500_h['Close'].rolling(125).mean().iloc[-1])
    momentum = (curr_sp / sma125 - 1) * 100
    total_score = int(
        min(max((momentum + 10) * 2.5, 0), 50) + min(max((40 - vix_val) / 30 * 50, 0), 50)
    )
    fg_status = ("Extreme Fear" if total_score < 25 else "Fear" if total_score < 45
                 else "Neutral" if total_score < 55 else "Greed" if total_score < 75
                 else "Extreme Greed")
    fg_color = ("#d32f2f" if total_score < 25 else "#f57c00" if total_score < 45
                else "#fbc02d" if total_score < 55 else "#388e3c" if total_score < 75
                else "#1b5e20")

    # ── 핵심 지표 요약 바 ────────────────────────────────────────
    st.markdown("#### 📊 핵심 시장 지표")
    kpi_map = {
        "KOSPI": "^KS11", "KOSDAQ": "^KQ11", "S&P 500": "^GSPC",
        "NASDAQ": "^IXIC", "USD/KRW": "USDKRW=X", "VIX": "^VIX", "US 10Y(%)": "^TNX",
    }
    kpi_cols = st.columns(len(kpi_map))
    for i, (name, ticker) in enumerate(kpi_map.items()):
        if ticker in idx_data.columns:
            prices = idx_data[ticker].dropna()
            if len(prices) >= 2:
                curr, prev = float(prices.iloc[-1]), float(prices.iloc[-2])
                pct = (curr - prev) / prev * 100
                kpi_cols[i].metric(name, f"{curr:,.2f}", f"{pct:+.2f}%")

    st.divider()

    # ── 지수 상세 탭 ────────────────────────────────────────────
    st.markdown("#### 📈 시장별 상세 지수")
    categories = {
        "🇰🇷 국내 지수": {"KOSPI": "^KS11", "KOSDAQ": "^KQ11", "삼성전자": "005930.KS"},
        "🇺🇸 해외 지수": {"S&P 500": "^GSPC", "NASDAQ": "^IXIC", "NVDA": "NVDA"},
        "💰 환율 & 금리": {"USD/KRW": "USDKRW=X", "US 10Y": "^TNX", "VIX": "^VIX"},
    }
    tabs_cat = st.tabs(list(categories.keys()))
    for i, (cat_name, cat_indices) in enumerate(categories.items()):
        with tabs_cat[i]:
            cols = st.columns(len(cat_indices))
            for j, (name, ticker) in enumerate(cat_indices.items()):
                try:
                    prices = (idx_data[ticker].dropna() if ticker in idx_data.columns
                              else yf.download(ticker, period="5d", progress=False)['Close'])
                    if not prices.empty and len(prices) >= 2:
                        curr, prev = float(prices.iloc[-1]), float(prices.iloc[-2])
                        diff, pct = curr - prev, (curr - prev) / prev * 100
                        color = "#c62828" if diff >= 0 else "#1565c0"
                        arrow = "▲" if diff >= 0 else "▼"
                        with cols[j].container(border=True):
                            st.markdown(
                                f"<p style='font-size:12px;color:gray;margin-bottom:4px'>{name}</p>"
                                f"<h2 style='margin:0;font-size:24px;font-weight:700'>{curr:,.2f}</h2>"
                                f"<p style='color:{color};font-size:13px;margin:2px 0 0 0'>"
                                f"{arrow} {abs(diff):,.2f} ({pct:+.2f}%)</p>",
                                unsafe_allow_html=True,
                            )
                except:
                    pass

    st.divider()

    # ── 메인 2컬럼 레이아웃 ──────────────────────────────────────
    col_left, col_right = st.columns([2, 1])

    with col_left:
        st.markdown("#### ⚖️ 한-미 주요 지수 수익률 비교 (1년)")
        hist_1y = _mkt_history_1y()
        if not hist_1y.empty:
            fig = go.Figure()
            for ticker, name, color in [("^KS11", "KOSPI", "#1976d2"), ("^GSPC", "S&P 500", "#e53935")]:
                if ticker in hist_1y.columns:
                    p = hist_1y[ticker].dropna()
                    norm = (p / p.iloc[0] - 1) * 100
                    fig.add_trace(go.Scatter(x=norm.index, y=norm, name=name,
                                             line=dict(width=2, color=color)))
            fig.update_layout(
                template="plotly_white", height=280,
                margin=dict(l=0, r=0, t=10, b=0),
                legend=dict(orientation="h", y=1.1),
                yaxis_title="수익률 (%)", hovermode="x unified",
            )
            st.plotly_chart(fig, use_container_width=True)

        st.markdown("#### 📊 양국 시장 건강도 (200일선 상회 비율)")
        b_c1, b_c2 = st.columns(2)
        for col_b, label, val in [(b_c1, "🇺🇸 미국 시장", br_us), (b_c2, "🇰🇷 한국 시장", br_kr)]:
            status = "🟢 건강" if val >= 60 else "🟡 주의" if val >= 40 else "🔴 위험"
            with col_b.container(border=True):
                st.metric(label, f"{val:.1f}%", status)
                st.progress(int(val))

    with col_right:
        st.markdown("#### 😱 Fear & Greed Index")
        fig_g = go.Figure(go.Indicator(
            mode="gauge+number",
            value=total_score,
            title={"text": f"<b>{fg_status}</b>", "font": {"size": 14, "color": fg_color}},
            gauge={
                "axis": {"range": [0, 100], "tickwidth": 1},
                "steps": [
                    {"range": [0, 25], "color": "#ffcdd2"},
                    {"range": [25, 45], "color": "#ffe0b2"},
                    {"range": [45, 55], "color": "#fff9c4"},
                    {"range": [55, 75], "color": "#c8e6c9"},
                    {"range": [75, 100], "color": "#a5d6a7"},
                ],
                "bar": {"color": fg_color, "thickness": 0.3},
            },
        ))
        fig_g.update_layout(height=230, margin=dict(l=10, r=10, t=40, b=10))
        st.plotly_chart(fig_g, use_container_width=True)

        st.markdown("#### ⚖️ 밸류에이션 체크")
        with st.container(border=True):
            if spy_pe > 0:
                pe_lbl = "🟢 적정" if spy_pe < 20 else "🟡 주의" if spy_pe < 25 else "🔴 과열"
                st.metric("🇺🇸 S&P 500 P/E", f"{spy_pe:.1f}배", pe_lbl)
            else:
                st.write("🇺🇸 S&P 500 P/E: N/A")
            if kr_pe > 0:
                kr_lbl = "🟢 저평가" if kr_pe < 10 else "🟡 적정" if kr_pe < 15 else "🔴 고평가"
                st.metric("🇰🇷 KOSPI P/E (삼성)", f"{kr_pe:.1f}배", kr_lbl)
                if kr_pb > 0:
                    st.markdown(f"🇰🇷 **P/B (삼성)**: {kr_pb:.2f}배")
            else:
                st.write("🇰🇷 KOSPI: N/A")
            st.caption("※ 국장은 삼성전자 지표를 대표치로 활용")

        st.markdown("#### 📰 최근 뉴스")
        all_news = news_kr + news_us
        if all_news:
            for n in all_news[:5]:
                title = n['title'][:40] + "..." if len(n['title']) > 40 else n['title']
                st.markdown(f"- [{title}]({n['link']})")
        else:
            st.caption("뉴스를 불러올 수 없습니다.")

    st.divider()

    # ── 섹터 히트맵 ──────────────────────────────────────────────
    st.markdown("#### 🗺️ S&P500 섹터별 성과")

    sec_df = _sector_etf_perf()
    if not sec_df.empty:
        period_opt = st.radio("기간", ["일간", "주간", "월간"],
                              horizontal=True, key="sector_period")
        col_key = {"일간": "d1", "주간": "w1", "월간": "m1"}[period_opt]

        # 섹터 타일 (색상 강도로 등락 표현)
        n_cols = 4
        tile_rows = [sec_df.iloc[i:i+n_cols] for i in range(0, len(sec_df), n_cols)]
        for tile_row in tile_rows:
            cols = st.columns(n_cols)
            for col, (_, row) in zip(cols, tile_row.iterrows()):
                val = row.get(col_key)
                if val is None:
                    col.markdown(
                        f"<div style='background:#f5f5f5;border-radius:8px;padding:10px;"
                        f"text-align:center'><b>{row['name']}</b><br>"
                        f"<span style='font-size:11px;color:#aaa'>데이터 없음</span></div>",
                        unsafe_allow_html=True)
                    continue
                intensity = min(abs(val) / 3.0, 1.0)   # 3% 등락을 최대 채도로
                if val >= 0:
                    r_val = int(200 - intensity * 80)
                    g_val = int(220 - intensity * 30)
                    bg = f"rgb({r_val},{g_val},180)"
                    tc = "#1b5e20" if intensity > 0.4 else "#2e7d32"
                else:
                    r_val = int(220 - intensity * 30)
                    g_val = int(200 - intensity * 80)
                    bg = f"rgb({r_val},{g_val},180)"
                    tc = "#b71c1c" if intensity > 0.4 else "#c62828"
                arrow = "▲" if val >= 0 else "▼"
                col.markdown(
                    f"<div style='background:{bg};border-radius:8px;padding:10px 6px;"
                    f"text-align:center;margin:2px'>"
                    f"<p style='margin:0;font-size:11px;color:#555'>{row['sym']}</p>"
                    f"<p style='margin:2px 0;font-size:12px;font-weight:bold'>{row['name']}</p>"
                    f"<p style='margin:0;font-size:14px;font-weight:bold;color:{tc}'>"
                    f"{arrow} {abs(val):.2f}%</p></div>",
                    unsafe_allow_html=True)

        # 섹터 순위 바 차트
        valid = sec_df[sec_df[col_key].notna()].copy()
        if not valid.empty:
            valid = valid.sort_values(col_key)
            bar_colors = ["#e53935" if v >= 0 else "#1e88e5" for v in valid[col_key]]
            fig_bar = go.Figure(go.Bar(
                x=valid[col_key], y=valid["name"],
                orientation="h",
                marker_color=bar_colors,
                text=[f"{v:+.2f}%" for v in valid[col_key]],
                textposition="outside",
            ))
            fig_bar.update_layout(
                height=300, margin=dict(l=0, r=40, t=10, b=0),
                xaxis_title=f"{period_opt} 수익률 (%)",
                xaxis=dict(zeroline=True, zerolinewidth=1.5, zerolinecolor="#aaa"),
                yaxis=dict(tickfont=dict(size=11)),
                template="plotly_white",
            )
            st.plotly_chart(fig_bar, use_container_width=True)
    else:
        st.info("섹터 데이터를 불러올 수 없습니다.")

    # 개별 종목 트리맵
    with st.expander("🔍 종목별 트리맵 (섹터 내 개별 종목 상세)", expanded=False):
        heatmap_market = st.radio(
            "시장 선택",
            ["🇺🇸 미국 (S&P 500 주요주)", "🇰🇷 한국 (KOSPI 주요주)"],
            horizontal=True, key="hm_market",
        )
        with st.spinner("데이터 로딩 중..."):
            df_hm = _mkt_heatmap(heatmap_market)
        if not df_hm.empty:
            fig_hm = px.treemap(
                df_hm,
                path=[px.Constant("Market"), "Sector", "Ticker"],
                values="Size", color="Change",
                color_continuous_scale="RdBu_r", color_continuous_midpoint=0,
                hover_data={"Change": ":.2f%"},
            )
            fig_hm.update_layout(margin=dict(t=10, l=10, r=10, b=10), height=430)
            st.plotly_chart(fig_hm, use_container_width=True)
            st.caption("색상: 빨강=상승 / 파랑=하락")
        else:
            st.info("트리맵 데이터를 불러올 수 없습니다.")

    st.divider()

    # ── AI Market Briefing (캐시 — 페이지 최하단 로드) ───────────────
    with st.container(border=True):
        col_ai_hdr, col_ai_btn = st.columns([4, 1])
        col_ai_hdr.markdown("##### 🤖 AI Market Briefing (한-미 종합 인사이트)")
        if col_ai_btn.button("🔄 재생성", key="ai_refresh", help="AI 브리핑 캐시를 초기화합니다"):
            _mkt_briefing.clear()

        pe_str = f"{spy_pe:.1f}" if spy_pe > 0 else "N/A"
        kr_str = f"PER {kr_pe:.1f} / PBR {kr_pb:.2f}" if kr_pe > 0 else "N/A"
        fg_str = f"{total_score} ({fg_status})"
        news_str = ", ".join(n['title'] for n in (news_kr + news_us))

        with st.spinner("AI 브리핑 생성 중... (Ollama 미설치 시 즉시 완료)"):
            briefing = _mkt_briefing(
                pe_str, kr_str, f"{br_kr:.1f}%", f"{br_us:.1f}%", fg_str, news_str,
            )
        st.info(briefing)


def stock_analysis_page():
    st.title("📈 주가 분석 및 종목 비교")

    # 📢 알림 확인 섹션
    from utils.alert_engine import get_recent_alerts
    alerts = get_recent_alerts()
    if alerts:
        with st.expander(f"🔔 최근 매매 알림 ({len(alerts)}건)"):
            for alert in reversed(alerts[-5:]):
                st.write(f"- [{alert['timestamp']}] **{alert['ticker']}**: {alert['status']} ({alert['message']})")

    # 🚀 자동 감시 모드 설정 (세션 상태 초기화)
    if 'auto_scan_fav' not in st.session_state: st.session_state.auto_scan_fav = False
    if 'auto_scan_port' not in st.session_state: st.session_state.auto_scan_port = False

    st.markdown("---")
    st.markdown("#### 🚀 종목 일괄 스캐너 및 자동 감시")

    # 스캐너 로직 (캐싱 + 대기 시간 포함)
    @st.cache_data(ttl=3600)
    def get_stock_data_cached(ticker):
        df = yf.download(ticker, period="1y", progress=False)
        return df

    def run_scanner(ticker_list, title):
        if not ticker_list:
            st.warning(f"{title} 목록이 없습니다.")
            return []

        results = []
        with st.spinner(f"{title} 분석 중..."):
            for ticker in ticker_list:
                try:
                    df = get_stock_data_cached(ticker)
                    if df.empty: continue
                    prices = df['Close'][ticker] if isinstance(df.columns, pd.MultiIndex) else df['Close']
                    volumes = df['Volume'][ticker] if isinstance(df.columns, pd.MultiIndex) else df['Volume']

                    sig = get_trading_signals(prices, volumes=volumes)
                    if sig['status'] != "관망 (중립)":
                        results.append({"티커": ticker, "상태": sig['status'], "점수": sig['score']})

                except:
                    continue
        return results

    c_scan1, c_scan2 = st.columns(2)

    with c_scan1:
        st.session_state.auto_scan_fav = st.toggle("관심 종목 자동 감시", st.session_state.auto_scan_fav)
    with c_scan2:
        st.session_state.auto_scan_port = st.toggle("보유 종목 자동 감시", st.session_state.auto_scan_port)

    # 자동 감시 (페이지 재방문 시 30분 이상 경과했으면 재스캔)
    if st.session_state.auto_scan_fav or st.session_state.auto_scan_port:
        from data.favorites import load_favorites
        from data.portfolio import load_portfolio

        scan_list = []
        if st.session_state.auto_scan_fav: scan_list.extend(load_favorites())
        if st.session_state.auto_scan_port: scan_list.extend(list(load_portfolio().keys()))
        scan_list = list(set(scan_list))

        now = datetime.now()
        last_scan = st.session_state.get('last_auto_scan_time')
        need_scan = last_scan is None or (now - last_scan).total_seconds() >= 1800

        if need_scan:
            st.session_state.last_auto_scan_time = now
            results = run_scanner(scan_list, "종합")
            if results:
                st.success("자동 분석 완료! 신호 발생 종목:")
                st.table(pd.DataFrame(results))
                st.toast("매매 신호가 포착되었습니다!")
            else:
                st.info("자동 감시: 현재 매매 신호 없음")
        else:
            next_scan = last_scan + timedelta(seconds=1800)
            remaining = max(0, int((next_scan - now).total_seconds() / 60))
            st.info(f"자동 감시 활성화 — 마지막 스캔: {last_scan.strftime('%H:%M')} | 다음 스캔까지 약 {remaining}분")

    # 수동 스캔 버튼
    c_btn1, c_btn2 = st.columns(2)
    with c_btn1:
        if st.button("🔍 관심 종목 즉시 스캔"):
            from data.favorites import load_favorites
            res = run_scanner(load_favorites(), "관심 종목")
            if res: st.table(pd.DataFrame(res))
            else: st.info("신호 없음")
    with c_btn2:
        if st.button("💼 보유 종목 즉시 스캔"):
            from data.portfolio import load_portfolio
            res = run_scanner(list(load_portfolio().keys()), "보유 종목")
            if res: st.table(pd.DataFrame(res))
            else: st.info("신호 없음")

    st.markdown("---")
    # ... (이하 동일)

    tab_single, tab_compare = st.tabs(["🔍 단일 종목 분석", "⚔️ 종목 1:1 비교"])

    with tab_single:
        if st.session_state.get('hist_data') is None:
            st.info("👈 사이드바에서 티커를 입력하고 '불러오기' 버튼을 먼저 눌러주세요.")
        else:
            render_single_analysis()

    with tab_compare:
        render_comparison_analysis()

def _render_diagnosis_card(
    ticker: str, curr_p: float, signals: dict, fund_ana: dict,
):
    """기술+펀더멘털 종합 매수 진단 카드."""
    sc_map     = {"buy": 2, "buy_weak": 1, "neutral": 0, "sell_weak": -1, "sell": -2}
    tech_score = signals.get("final_score", signals.get("score", 0))
    fund_key   = fund_ana["overall"][1]
    fund_score = sc_map.get(fund_key, 0)
    rsi        = signals.get("rsi", 50)

    reasons, risks = [], []

    # 기술 신호
    if tech_score >= 8:
        reasons.append(f"📈 기술 신호 강세 (점수 {tech_score:+}) — 일봉·주봉 매수 일치")
    elif tech_score >= 3:
        reasons.append(f"📈 기술 신호 긍정적 (점수 {tech_score:+})")
    elif tech_score >= -2:
        risks.append(f"📊 기술 신호 중립 (점수 {tech_score:+})")
    else:
        risks.append(f"📉 기술 신호 약세 (점수 {tech_score:+}) — 추세 주의")

    # 펀더멘털 종합
    flabel = fund_ana["overall"][0]
    if fund_key in ("buy", "buy_weak"):
        reasons.append(f"💰 {flabel} — {fund_ana['overall'][3]}")
    elif fund_key == "neutral":
        risks.append(f"💰 {flabel}")
    else:
        risks.append(f"💰 {flabel} — 펀더멘털 점검 필요")

    # 밸류에이션
    val = fund_ana["valuation"]
    if val[1] == "buy":
        reasons.append(f"⚖️ {val[2]}")
    elif val[1] in ("sell_weak", "sell"):
        risks.append(f"⚖️ {val[2]}")

    # RSI
    if rsi < 30:
        reasons.append(f"📉 RSI {rsi:.0f} — 과매도 구간, 반등 가능성")
    elif rsi > 70:
        risks.append(f"⚠️ RSI {rsi:.0f} — 과매수 구간, 단기 조정 주의")

    # 목표가 괴리
    up = fund_ana["upside"]
    if up[1] == "buy":
        reasons.append(f"🎯 {up[2]}")
    elif up[1] in ("sell_weak", "sell"):
        risks.append(f"🎯 {up[2]}")

    # 수익성 상세
    prof = fund_ana["profitability"]
    if prof[1] == "buy":
        reasons.append(f"📊 {prof[2]}")
    elif prof[1] == "sell":
        risks.append(f"📊 {prof[2]}")

    # 종합 판정 (기술 60% + 펀더멘털 40%)
    tech_norm = max(-2.0, min(2.0, tech_score / 7.5))
    combined  = tech_norm * 0.6 + fund_score * 0.4

    if combined >= 1.0 and tech_score > 0 and fund_score >= 0:
        verdict, vcolor, bg = "매수 고려",    "#1b5e20", "#c8e6c9"
        icon, vsub = "✅", "기술·펀더멘털 모두 긍정적"
    elif combined >= 0.3 or (tech_score > 0 and fund_score >= 0):
        verdict, vcolor, bg = "조건부 매수",  "#33691e", "#dcedc8"
        icon, vsub = "🟢", "일부 긍정 신호 — 리스크 관리 필수"
    elif combined >= -0.3:
        verdict, vcolor, bg = "관망 (보류)",  "#e65100", "#fff9c4"
        icon, vsub = "🟡", "뚜렷한 신호 없음 — 추가 확인 필요"
    else:
        verdict, vcolor, bg = "매수 회피",    "#b71c1c", "#ffcdd2"
        icon, vsub = "❌", "약세 신호 우세 — 진입 시기 재고"

    with st.container(border=True):
        st.markdown(
            f"<div style='background:{bg};border-radius:10px;padding:14px 20px;"
            f"border-left:6px solid {vcolor};margin-bottom:4px'>"
            f"<span style='font-size:21px;font-weight:bold;color:{vcolor}'>"
            f"{icon} 종합 진단: {verdict}</span>"
            f"&nbsp;&nbsp;<span style='font-size:12px;color:#555'>{vsub}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
        dc1, dc2 = st.columns(2)
        with dc1:
            st.markdown("**긍정 요인**")
            for r in (reasons or ["뚜렷한 긍정 요인 없음"]):
                st.markdown(f"- {r}")
        with dc2:
            st.markdown("**주의 사항**")
            for r in (risks or ["특이 리스크 없음"]):
                st.markdown(f"- {r}")


def render_single_analysis():
    ticker  = st.session_state.ticker_name
    company = st.session_state.company_name

    # ── 헤더 요약 바 ────────────────────────────────────────────
    info   = _stock_info(ticker)
    curr_p = float(info.get("currentPrice") or info.get("regularMarketPrice") or 0)
    if curr_p == 0:
        df_tmp = _stock_ohlcv(ticker, "1mo")
        if not df_tmp.empty:
            _, _, _, cl, _ = _extract_ohlcv(df_tmp, ticker)
            curr_p = float(cl.iloc[-1]) if not cl.empty else 0

    prev_p  = float(info.get("regularMarketPreviousClose") or info.get("previousClose") or 0)
    w52_h   = float(info.get("fiftyTwoWeekHigh") or 0)
    w52_l   = float(info.get("fiftyTwoWeekLow") or 0)
    mktcap  = info.get("marketCap") or 0
    day_chg = (curr_p / prev_p - 1) * 100 if prev_p and curr_p else None

    st.subheader(f"{company} ({ticker})")
    h1, h2, h3, h4, h5 = st.columns(5)
    h1.metric("현재가",   format_price(curr_p, ticker) if curr_p else "N/A")
    h2.metric("전일 대비", f"{day_chg:+.2f}%" if day_chg is not None else "N/A",
              delta=f"{day_chg:+.2f}%" if day_chg is not None else None)
    h3.metric("52주 최고", format_price(w52_h, ticker) if w52_h else "N/A")
    h4.metric("52주 최저", format_price(w52_l, ticker) if w52_l else "N/A")
    if mktcap > 1e12:
        h5.metric("시가총액", f"{mktcap/1e12:.2f}조")
    elif mktcap > 1e9:
        h5.metric("시가총액", f"{mktcap/1e9:.1f}B")
    else:
        h5.metric("시가총액", "N/A")

    st.divider()

    # ── 종합 진단 카드 ─────────────────────────────────────────
    df_diag = _stock_ohlcv(ticker, "1y")
    if not df_diag.empty:
        _, _h, _l, _c, _v = _extract_ohlcv(df_diag, ticker)
        _sigs_diag = get_trading_signals(_c.dropna(), volumes=_v.dropna())
        _fund_diag = _analyze_fundamental_signals(info, curr_p)
        _render_diagnosis_card(ticker, curr_p, _sigs_diag, _fund_diag)

    st.divider()

    # ── 서브탭 ─────────────────────────────────────────────────
    t_chart, t_tech, t_fund, t_signal, t_pred, t_news = st.tabs([
        "📈 차트",
        "📊 기술 지표",
        "💰 펀더멘털",
        "🔔 매매 신호",
        "🔮 가격 예측",
        "📰 뉴스",
    ])

    with t_chart:
        _render_chart_tab(ticker)

    with t_tech:
        _render_technical_tab(ticker)

    with t_fund:
        _render_fundamental_tab(ticker, curr_p, info)

    with t_signal:
        df_sig = _stock_ohlcv(ticker, "1y")
        if not df_sig.empty:
            _, highs_s, lows_s, closes, volumes = _extract_ohlcv(df_sig, ticker)
            _render_signals_tab(
                ticker, closes.dropna(), volumes.dropna(), curr_p,
                highs_s.dropna(), lows_s.dropna(), info,
            )
        else:
            st.error("신호 분석용 데이터를 가져올 수 없습니다.")

    with t_pred:
        df_pred = _stock_ohlcv(ticker, "1y")
        if not df_pred.empty:
            _, _, _, closes, _ = _extract_ohlcv(df_pred, ticker)
            _render_prediction_tab(ticker, closes.dropna(), curr_p)
        else:
            st.error("예측 모델용 데이터를 가져올 수 없습니다.")

    with t_news:
        _render_news_tab(ticker)


# ─────────────────────────────────────────────────────────────────
# 서브탭 렌더러
# ─────────────────────────────────────────────────────────────────

def _signal_card(col, title: str, label: str, stype: str, detail: str):
    """컬러 신호 카드 렌더링. stype: buy / buy_weak / neutral / sell_weak / sell"""
    _S = {
        "buy":       ("#c8e6c9", "#1b5e20", "🟢"),
        "buy_weak":  ("#dcedc8", "#33691e", "🟢"),
        "neutral":   ("#fff9c4", "#f57f17", "🟡"),
        "sell_weak": ("#fce4ec", "#880e4f", "🔴"),
        "sell":      ("#ffcdd2", "#b71c1c", "🔴"),
    }
    bg, tc, em = _S.get(stype, _S["neutral"])
    col.markdown(
        f"<div style='background:{bg};border-radius:8px;padding:10px 8px;"
        f"text-align:center;min-height:95px'>"
        f"<p style='margin:0 0 3px;font-size:11px;color:gray;font-weight:600'>{title}</p>"
        f"<p style='margin:0 0 4px;font-weight:bold;color:{tc};font-size:14px'>{em} {label}</p>"
        f"<p style='margin:0;font-size:10px;color:#555;line-height:1.4'>{detail}</p>"
        f"</div>",
        unsafe_allow_html=True,
    )


def _analyze_chart_signals(closes: pd.Series, opens: pd.Series,
                             highs: pd.Series, lows: pd.Series,
                             vols: pd.Series) -> dict:
    """차트 기반 4개 신호 분석 → dict."""
    curr  = float(closes.iloc[-1])
    ma20  = closes.rolling(20).mean()
    ma60  = closes.rolling(60).mean()
    ma20v = float(ma20.dropna().iloc[-1]) if not ma20.dropna().empty else 0
    ma60v = float(ma60.dropna().iloc[-1]) if not ma60.dropna().empty else 0
    slope = (float(ma20.dropna().iloc[-1]) - float(ma20.dropna().iloc[-5])) > 0 \
            if len(ma20.dropna()) >= 6 else False

    if curr > ma20v > 0 and curr > ma60v > 0 and slope:
        trend = ("상승 추세", "buy",
                 f"현재가가 MA20·MA60 위 + 이평선 우상향 → 추세 매수 유효")
    elif curr > ma20v > 0 and curr < ma60v:
        trend = ("단기 반등", "neutral",
                 f"MA20 돌파했지만 MA60({ma60v:,.0f}) 저항선 잔존 → 돌파 여부 확인 필요")
    elif curr < ma20v and curr < ma60v:
        trend = ("하락 추세", "sell",
                 "현재가가 MA20·MA60 아래 → 추세 매도 신호, 반등 시 분할 매도 검토")
    else:
        trend = ("눌림목", "neutral",
                 "이평선 사이 등락 → 돌파 방향 확인 후 진입 권장")

    bb_m  = closes.rolling(20).mean()
    bb_s  = closes.rolling(20).std()
    bb_u  = (bb_m + 2 * bb_s).iloc[-1]
    bb_l  = (bb_m - 2 * bb_s).iloc[-1]
    bb_pos = float((curr - bb_l) / (bb_u - bb_l) * 100) if bb_u != bb_l else 50.0
    bb_pos = max(0.0, min(100.0, bb_pos))

    if bb_pos > 80:
        bb = ("BB 상단 초과", "sell",
              f"상단({float(bb_u):,.0f}) 근접({bb_pos:.0f}%) → 단기 조정 주의, 과열")
    elif bb_pos < 20:
        bb = ("BB 하단 이탈", "buy",
              f"하단({float(bb_l):,.0f}) 근접({bb_pos:.0f}%) → 반등 가능성, 분할 매수 검토")
    elif bb_pos > 60:
        bb = ("BB 상반부", "buy_weak",
              f"밴드 상반부 ({bb_pos:.0f}%) → 상승 모멘텀 유지 중")
    else:
        bb = ("BB 중간", "neutral",
              f"정상 범위 내 ({bb_pos:.0f}%) → 특이 신호 없음")

    rsi   = _rsi_series(closes)
    rval  = float(rsi.dropna().iloc[-1]) if not rsi.dropna().empty else 50.0
    if rval > 70:
        rsi_s = ("과매수", "sell",
                 f"RSI {rval:.0f} — 단기 고점 가능성, 신규 매수 자제")
    elif rval < 30:
        rsi_s = ("과매도", "buy",
                 f"RSI {rval:.0f} — 반등 기대 구간, 매수 타이밍 고려")
    elif rval >= 50:
        rsi_s = ("강세 중립", "buy_weak",
                 f"RSI {rval:.0f} — 상승 모멘텀 유지 중")
    else:
        rsi_s = ("약세 중립", "sell_weak",
                 f"RSI {rval:.0f} — 약세 모멘텀 지속, 추가 하락 주의")

    avg_v = float(vols.rolling(20).mean().iloc[-1]) if len(vols) >= 20 else float(vols.mean())
    curr_v = float(vols.iloc[-1])
    vr    = curr_v / avg_v if avg_v > 0 else 1.0
    up    = float(closes.iloc[-1]) >= float(opens.iloc[-1])

    if vr >= 2.0 and up:
        vol_s = ("매수 급증", "buy",
                 f"평균 대비 {vr:.1f}배 + 양봉 → 강한 매수 수급 유입")
    elif vr >= 2.0 and not up:
        vol_s = ("매도 급증", "sell",
                 f"평균 대비 {vr:.1f}배 + 음봉 → 강한 매도 압력")
    elif vr >= 1.5:
        vol_s = ("거래량 증가", "neutral",
                 f"평균 대비 {vr:.1f}배 → 관심 증가, 방향 확인 필요")
    else:
        vol_s = ("거래량 보통", "neutral",
                 f"평균 대비 {vr:.1f}배 → 특이 수급 없음")

    sc = {"buy": 2, "buy_weak": 1, "neutral": 0, "sell_weak": -1, "sell": -2}
    tot = sum(sc.get(x[1], 0) for x in [trend, bb, rsi_s, vol_s])

    if   tot >=  5: ov = ("강한 매수 우위", "buy",       "#c8e6c9")
    elif tot >=  2: ov = ("매수 우위",      "buy_weak",  "#dcedc8")
    elif tot >= -1: ov = ("중립 / 관망",    "neutral",   "#fff9c4")
    elif tot >= -4: ov = ("매도 우위",      "sell_weak", "#fce4ec")
    else:           ov = ("강한 매도 우위", "sell",      "#ffcdd2")

    return {"trend": trend, "bb": bb, "rsi": rsi_s, "volume": vol_s, "overall": ov}


def _analyze_tech_signals(closes: pd.Series, highs: pd.Series,
                            lows: pd.Series, vols: pd.Series) -> dict:
    """기술 지표 5개 신호 분석 → dict."""
    # RSI
    rsi  = _rsi_series(closes)
    rv   = float(rsi.dropna().iloc[-1]) if not rsi.dropna().empty else 50.0
    if rv > 70:
        rsi_s = ("과매수", "sell",  f"RSI {rv:.0f} — 고점 과열, 신규 매수 자제")
    elif rv < 30:
        rsi_s = ("과매도", "buy",   f"RSI {rv:.0f} — 반등 구간, 매수 기회")
    elif rv >= 50:
        rsi_s = ("상승 모멘텀", "buy_weak",  f"RSI {rv:.0f} — 강세 지속")
    else:
        rsi_s = ("하락 모멘텀", "sell_weak", f"RSI {rv:.0f} — 약세 지속")

    # MACD
    ml, sl, hl = _macd_series(closes)
    mv  = float(ml.dropna().iloc[-1])  if not ml.dropna().empty  else 0.0
    sv  = float(sl.dropna().iloc[-1])  if not sl.dropna().empty  else 0.0
    hv  = float(hl.dropna().iloc[-1])  if not hl.dropna().empty  else 0.0
    hpv = float(hl.dropna().iloc[-2])  if len(hl.dropna()) >= 2  else hv

    if mv > sv and hv > 0 and hv > hpv:
        macd_s = ("골든크로스↑", "buy",
                  "MACD > Signal + 히스토그램 확대 → 강한 상승 신호")
    elif mv > sv and hv > 0:
        macd_s = ("골든크로스",  "buy_weak",
                  "MACD > Signal → 상승 신호 유효, 모멘텀 확인 필요")
    elif mv > sv and hv <= 0:
        macd_s = ("크로스 약화", "neutral",
                  "골든크로스이나 히스토그램 감소 → 모멘텀 둔화 주의")
    elif mv <= sv and hv < hpv:
        macd_s = ("데드크로스↓", "sell",
                  "MACD < Signal + 히스토그램 축소 → 강한 하락 신호")
    else:
        macd_s = ("데드크로스",  "sell_weak",
                  "MACD < Signal → 하락 신호, 추가 하락 가능")

    # 스토캐스틱
    stk, std_ = _stoch_series(highs, lows, closes)
    kv = float(stk.dropna().iloc[-1])  if not stk.dropna().empty  else 50.0
    dv = float(std_.dropna().iloc[-1]) if not std_.dropna().empty else 50.0

    if kv > 80:
        stch_s = ("과매수", "sell",
                  f"%K={kv:.0f} — 과매수 구간, 매도 타이밍 검토")
    elif kv < 20:
        stch_s = ("과매도", "buy",
                  f"%K={kv:.0f} — 과매도 구간, 반등 매수 기회")
    elif kv > dv and kv > 50:
        stch_s = ("상승 교차", "buy_weak",
                  f"%K({kv:.0f}) > %D({dv:.0f}), 50선 위 → 매수 우위")
    elif kv < dv and kv < 50:
        stch_s = ("하락 교차", "sell_weak",
                  f"%K({kv:.0f}) < %D({dv:.0f}), 50선 아래 → 매도 우위")
    else:
        stch_s = ("중립", "neutral",
                  f"%K={kv:.0f} — 명확한 방향 없음, 관망 권장")

    # 볼린저밴드
    bb_m  = closes.rolling(20).mean()
    bb_s  = closes.rolling(20).std()
    bu    = (bb_m + 2 * bb_s).iloc[-1]
    bl    = (bb_m - 2 * bb_s).iloc[-1]
    curr  = float(closes.iloc[-1])
    pos   = float((curr - bl) / (bu - bl) * 100) if bu != bl else 50.0
    pos   = max(0.0, min(100.0, pos))
    bw    = float((bu - bl) / bb_m.iloc[-1] * 100) if bb_m.iloc[-1] != 0 else 0
    bwp   = float((bb_m.iloc[-10] + 2*bb_s.iloc[-10] - (bb_m.iloc[-10] - 2*bb_s.iloc[-10]))
                  / bb_m.iloc[-10] * 100) if len(bb_m.dropna()) >= 10 and bb_m.iloc[-10] != 0 else bw

    if pos > 80:
        bb_sig = ("상단 초과", "sell",   f"밴드 상단 돌파({pos:.0f}%) → 과매수, 조정 주의")
    elif pos < 20:
        bb_sig = ("하단 이탈", "buy",    f"밴드 하단 이탈({pos:.0f}%) → 반등 가능")
    elif bw < bwp * 0.8:
        bb_sig = ("밴드 스퀴즈", "neutral",
                  "밴드 폭 급격히 수축 → 곧 큰 가격 변동 예고")
    else:
        bb_sig = ("밴드 내", "neutral",  f"정상 범위({pos:.0f}%) → 특이 신호 없음")

    # 거래량
    avg_v  = float(vols.rolling(20).mean().iloc[-1]) if len(vols) >= 20 else float(vols.mean())
    curr_v = float(vols.iloc[-1])
    vr     = curr_v / avg_v if avg_v > 0 else 1.0

    if vr >= 2.0:
        vol_s = ("거래량 급등", "buy",
                 f"평균 {vr:.1f}배 → 세력 개입 가능, 방향 확인 시 강한 신호")
    elif vr >= 1.5:
        vol_s = ("거래량 증가", "buy_weak", f"평균 {vr:.1f}배 → 수급 개선 중")
    elif vr < 0.5:
        vol_s = ("거래량 고갈", "sell_weak", f"평균 {vr:.1f}배 → 관심 감소, 추세 약화 주의")
    else:
        vol_s = ("거래량 보통", "neutral",  f"평균 {vr:.1f}배 → 특이 수급 없음")

    sc  = {"buy": 2, "buy_weak": 1, "neutral": 0, "sell_weak": -1, "sell": -2}
    tot = sum(sc.get(x[1], 0) for x in [rsi_s, macd_s, stch_s, bb_sig, vol_s])

    if   tot >=  6: ov = ("강한 매수",    "buy",       "#c8e6c9", "🟢")
    elif tot >=  2: ov = ("매수 우위",    "buy_weak",  "#dcedc8", "🟢")
    elif tot >= -1: ov = ("중립 / 관망",  "neutral",   "#fff9c4", "🟡")
    elif tot >= -5: ov = ("매도 우위",    "sell_weak", "#fce4ec", "🔴")
    else:           ov = ("강한 매도",    "sell",      "#ffcdd2", "🔴")

    return {"rsi": rsi_s, "macd": macd_s, "stoch": stch_s,
            "bb": bb_sig, "volume": vol_s, "overall": ov}


def _render_chart_tab(ticker: str):
    """캔들스틱 + 이동평균 + 볼린저밴드 + 거래량 복합 차트."""
    ctrl1, ctrl2, ctrl3 = st.columns([2, 3, 3])
    period    = ctrl1.select_slider("기간", ["1mo","3mo","6mo","1y","2y"], value="6mo", key="ca_period")
    chart_tp  = ctrl2.radio("차트 유형", ["캔들스틱", "라인"], horizontal=True, key="ca_type")
    ma_opts   = ctrl3.multiselect("이동평균선", ["MA5","MA20","MA60","MA120"],
                                   default=["MA20","MA60"], key="ca_ma")

    ov1, ov2 = st.columns(2)
    show_bb  = ov1.checkbox("볼린저밴드 (20, 2σ)", value=True, key="ca_bb")
    show_vol = ov2.checkbox("거래량 서브차트", value=True, key="ca_vol")

    df = _stock_ohlcv(ticker, period)
    if df.empty:
        st.error("데이터를 가져올 수 없습니다.")
        return

    opens, highs, lows, closes, vols = _extract_ohlcv(df, ticker)

    rows = 3 if show_vol else 2
    row_h = [0.65, 0.18, 0.17] if show_vol else [0.75, 0.25]
    fig = make_subplots(
        rows=rows, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.02,
        row_heights=row_h,
        subplot_titles=["", "RSI (14)", "거래량"] if show_vol else ["", "RSI (14)"],
    )

    # ─ 캔들 or 라인
    if chart_tp == "캔들스틱":
        fig.add_trace(go.Candlestick(
            x=closes.index, open=opens, high=highs, low=lows, close=closes,
            name="OHLC",
            increasing_line_color="#ef5350",
            decreasing_line_color="#26a69a",
            showlegend=False,
        ), row=1, col=1)
    else:
        fig.add_trace(go.Scatter(x=closes.index, y=closes,
                                  name="종가", line=dict(color="#1565c0", width=1.8)),
                      row=1, col=1)

    # ─ 이동평균선
    _MA = {"MA5": (5, "#ff9800"), "MA20": (20, "#e91e63"),
           "MA60": (60, "#4caf50"), "MA120": (120, "#9c27b0")}
    for ma in ma_opts:
        n, color = _MA[ma]
        if len(closes) >= n:
            ma_s = closes.rolling(n).mean()
            fig.add_trace(go.Scatter(x=ma_s.index, y=ma_s, name=ma,
                                      line=dict(color=color, width=1.2, dash="dot")),
                          row=1, col=1)

    # ─ 볼린저밴드
    if show_bb:
        bb_m = closes.rolling(20).mean()
        bb_s = closes.rolling(20).std()
        bb_u = bb_m + 2 * bb_s
        bb_l = bb_m - 2 * bb_s
        fig.add_trace(go.Scatter(x=bb_u.index, y=bb_u, name="BB 상단",
                                  line=dict(color="rgba(33,150,243,0.5)", width=1, dash="dash"),
                                  showlegend=True), row=1, col=1)
        fig.add_trace(go.Scatter(x=bb_l.index, y=bb_l, name="BB 하단",
                                  line=dict(color="rgba(33,150,243,0.5)", width=1, dash="dash"),
                                  fill="tonexty", fillcolor="rgba(33,150,243,0.04)",
                                  showlegend=False), row=1, col=1)

    # ─ RSI (서브차트 row 2)
    rsi = _rsi_series(closes)
    fig.add_trace(go.Scatter(x=rsi.index, y=rsi, name="RSI",
                              line=dict(color="#7b1fa2", width=1.5), showlegend=False),
                  row=2, col=1)
    fig.add_hline(y=70, line_dash="dot", line_color="red",   row=2, col=1)
    fig.add_hline(y=30, line_dash="dot", line_color="blue",  row=2, col=1)
    fig.update_yaxes(range=[0, 100], row=2, col=1)

    # ─ 거래량 (row 3 if enabled)
    if show_vol:
        vol_colors = ["#ef5350" if float(c) >= float(o) else "#26a69a"
                       for c, o in zip(closes.tolist(), opens.tolist())]
        fig.add_trace(go.Bar(x=vols.index, y=vols,
                              marker_color=vol_colors, name="거래량", showlegend=False),
                      row=3, col=1)
        vol_ma20 = vols.rolling(20).mean()
        fig.add_trace(go.Scatter(x=vol_ma20.index, y=vol_ma20, name="거래량 MA20",
                                  line=dict(color="orange", width=1), showlegend=False),
                      row=3, col=1)

    total_h = 620 if show_vol else 520
    fig.update_layout(
        template="plotly_white", height=total_h,
        margin=dict(l=10, r=10, t=10, b=10),
        xaxis=dict(rangeslider=dict(visible=False)),
        legend=dict(orientation="h", y=1.01, x=0, font_size=11),
        hovermode="x unified",
    )
    st.plotly_chart(fig, use_container_width=True)

    # ── 차트 분석 요약 ──────────────────────────────────────────
    st.divider()
    st.markdown("#### 📋 차트 분석 요약")
    st.caption("현재 차트 패턴을 바탕으로 매수·매도·관망 신호를 자동 해석합니다.")

    ana = _analyze_chart_signals(closes, opens, highs, lows, vols)
    ca1, ca2, ca3, ca4 = st.columns(4)
    _signal_card(ca1, "📈 추세 (이동평균)",
                 ana["trend"][0], ana["trend"][1], ana["trend"][2])
    _signal_card(ca2, "〰️ 볼린저밴드",
                 ana["bb"][0],    ana["bb"][1],    ana["bb"][2])
    _signal_card(ca3, "📊 RSI (14)",
                 ana["rsi"][0],   ana["rsi"][1],   ana["rsi"][2])
    _signal_card(ca4, "📦 거래량",
                 ana["volume"][0], ana["volume"][1], ana["volume"][2])

    st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)
    ov_label, ov_type, ov_bg = ana["overall"]
    ov_colors = {"buy": "#1b5e20", "buy_weak": "#33691e",
                 "neutral": "#f57f17", "sell_weak": "#880e4f", "sell": "#b71c1c"}
    ov_tc = ov_colors.get(ov_type, "#333")
    st.markdown(
        f"<div style='background:{ov_bg};border-radius:10px;padding:14px 20px;"
        f"border-left:5px solid {ov_tc}'>"
        f"<span style='font-weight:bold;font-size:16px;color:{ov_tc}'>종합 판단: {ov_label}</span>"
        f"<span style='font-size:12px;color:#555;margin-left:16px'>"
        f"※ 참고용 자동 분석입니다. 투자 결정은 반드시 직접 검토하세요.</span>"
        f"</div>",
        unsafe_allow_html=True,
    )


def _render_technical_tab(ticker: str):
    """RSI·MACD·스토캐스틱·ATR 수치 + 시계열 차트."""
    df = _stock_ohlcv(ticker, "1y")
    if df.empty:
        st.error("데이터를 가져올 수 없습니다.")
        return

    opens, highs, lows, closes, vols = _extract_ohlcv(df, ticker)

    rsi               = _rsi_series(closes)
    macd_l, sig_l, hist_l = _macd_series(closes)
    stk, std          = _stoch_series(highs, lows, closes)

    bb_m = closes.rolling(20).mean()
    bb_s = closes.rolling(20).std()
    bb_u = bb_m + 2 * bb_s
    bb_l = bb_m - 2 * bb_s
    bb_pos = ((closes - bb_l) / (bb_u - bb_l) * 100).clip(0, 100)

    # ATR
    tr = pd.concat([
        (highs - lows),
        (highs - closes.shift()).abs(),
        (lows  - closes.shift()).abs(),
    ], axis=1).max(axis=1)
    atr = tr.rolling(14).mean()

    curr_rsi    = float(rsi.dropna().iloc[-1])
    curr_macd   = float(macd_l.dropna().iloc[-1])
    curr_sig    = float(sig_l.dropna().iloc[-1])
    curr_hist   = float(hist_l.dropna().iloc[-1])
    curr_stk    = float(stk.dropna().iloc[-1])
    curr_bb_pos = float(bb_pos.dropna().iloc[-1])
    curr_atr    = float(atr.dropna().iloc[-1])
    curr_vol    = float(vols.iloc[-1])
    avg_vol20   = float(vols.rolling(20).mean().iloc[-1])
    vol_ratio   = curr_vol / avg_vol20 if avg_vol20 > 0 else 1.0

    # ── 종합 매매 판단 (상단 배너) ────────────────────────────────
    tech_ana = _analyze_tech_signals(closes, highs, lows, vols)
    ov = tech_ana["overall"]
    ov_colors = {"buy": "#1b5e20", "buy_weak": "#33691e",
                 "neutral": "#f57f17", "sell_weak": "#880e4f", "sell": "#b71c1c"}
    ov_tc = ov_colors.get(ov[1], "#333")
    st.markdown(
        f"<div style='background:{ov[2]};border-radius:10px;padding:12px 18px;"
        f"border-left:6px solid {ov_tc};margin-bottom:8px'>"
        f"<span style='font-weight:bold;font-size:17px;color:{ov_tc}'>"
        f"{ov[3]} 기술 지표 종합: {ov[0]}</span>"
        f"<span style='font-size:11px;color:#666;margin-left:16px'>5개 지표 분석 결과</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    tc1, tc2, tc3, tc4, tc5 = st.columns(5)
    _signal_card(tc1, "RSI (14)",     tech_ana["rsi"][0],    tech_ana["rsi"][1],    tech_ana["rsi"][2])
    _signal_card(tc2, "MACD",         tech_ana["macd"][0],   tech_ana["macd"][1],   tech_ana["macd"][2])
    _signal_card(tc3, "스토캐스틱",   tech_ana["stoch"][0],  tech_ana["stoch"][1],  tech_ana["stoch"][2])
    _signal_card(tc4, "볼린저밴드",   tech_ana["bb"][0],     tech_ana["bb"][1],     tech_ana["bb"][2])
    _signal_card(tc5, "거래량",       tech_ana["volume"][0], tech_ana["volume"][1], tech_ana["volume"][2])

    st.divider()

    # ── KPI 카드 ──────────────────────────────────────────────
    st.markdown("##### 📍 현재 지표 스냅샷")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("RSI (14)", f"{curr_rsi:.1f}",
              "🔴 과매수" if curr_rsi > 70 else "🟢 과매도" if curr_rsi < 30 else "🟡 중립")
    macd_state = "🟢 골든크로스" if curr_macd > curr_sig else "🔴 데드크로스"
    k2.metric("MACD", f"{curr_macd:.3f}", macd_state)
    k3.metric("스토캐스틱 %K", f"{curr_stk:.1f}",
              "🔴 과매수" if curr_stk > 80 else "🟢 과매도" if curr_stk < 20 else "🟡 중립")
    k4.metric("BB 위치", f"{curr_bb_pos:.0f}%",
              "🔴 상단 근접" if curr_bb_pos > 80 else "🟢 하단 근접" if curr_bb_pos < 20 else "🟡 중간")

    k5, k6, k7, k8 = st.columns(4)
    k5.metric("MACD 히스토그램", f"{curr_hist:+.3f}",
              "🟢 확대(매수)" if curr_hist > 0 else "🔴 수축(매도)")
    k6.metric("ATR (14)",  f"{curr_atr:.2f}", help="Average True Range — 일간 변동성 기준")
    k7.metric("거래량",    f"{curr_vol:,.0f}")
    k8.metric("거래량 배율", f"{vol_ratio:.2f}x",
              "🔥 급등" if vol_ratio >= 2 else "↑ 증가" if vol_ratio >= 1.5 else "→ 보통")

    st.divider()

    TRIM = 120  # 최근 120 거래일만 표시

    # ── RSI ──────────────────────────────────────────────────
    rsi_t = rsi.dropna().tail(TRIM)
    fig_r = go.Figure()
    fig_r.add_traces([
        go.Scatter(x=rsi_t.index, y=rsi_t, name="RSI",
                   line=dict(color="#7b1fa2", width=2)),
        go.Scatter(x=rsi_t.index, y=[70]*len(rsi_t), name="과매수(70)",
                   line=dict(color="red", width=1, dash="dash"), showlegend=False),
        go.Scatter(x=rsi_t.index, y=[30]*len(rsi_t), name="과매도(30)",
                   line=dict(color="blue", width=1, dash="dash"), showlegend=False),
    ])
    fig_r.add_hrect(y0=30, y1=70, fillcolor="rgba(200,200,0,0.05)", line_width=0)
    fig_r.update_layout(title="RSI (14)", template="plotly_white", height=220,
                        margin=dict(l=10,r=10,t=35,b=10),
                        yaxis=dict(range=[0,100]), showlegend=False,
                        hovermode="x unified")
    st.plotly_chart(fig_r, use_container_width=True)

    # ── MACD ─────────────────────────────────────────────────
    ml = macd_l.dropna().tail(TRIM)
    sl = sig_l.dropna().tail(TRIM)
    hl = hist_l.dropna().tail(TRIM)
    hist_colors = ["#ef5350" if v >= 0 else "#26a69a" for v in hl]
    fig_m = go.Figure()
    fig_m.add_traces([
        go.Bar(x=hl.index, y=hl, marker_color=hist_colors, name="Histogram"),
        go.Scatter(x=ml.index, y=ml, name="MACD", line=dict(color="#1565c0", width=1.5)),
        go.Scatter(x=sl.index, y=sl, name="Signal", line=dict(color="#f57c00", width=1.5)),
    ])
    fig_m.update_layout(title="MACD (12/26/9)", template="plotly_white", height=220,
                        margin=dict(l=10,r=10,t=35,b=10),
                        legend=dict(orientation="h", y=1.15),
                        hovermode="x unified")
    st.plotly_chart(fig_m, use_container_width=True)

    # ── 스토캐스틱 ────────────────────────────────────────────
    stk_t = stk.dropna().tail(TRIM)
    std_t = std.dropna().tail(TRIM)
    fig_s = go.Figure()
    fig_s.add_traces([
        go.Scatter(x=stk_t.index, y=stk_t, name="%K",
                   line=dict(color="#1565c0", width=1.8)),
        go.Scatter(x=std_t.index, y=std_t, name="%D",
                   line=dict(color="#f57c00", width=1.8)),
        go.Scatter(x=stk_t.index, y=[80]*len(stk_t), name="과매수(80)",
                   line=dict(color="red",  width=1, dash="dash"), showlegend=False),
        go.Scatter(x=stk_t.index, y=[20]*len(stk_t), name="과매도(20)",
                   line=dict(color="blue", width=1, dash="dash"), showlegend=False),
    ])
    fig_s.update_layout(title="스토캐스틱 (14, 3)", template="plotly_white", height=220,
                        margin=dict(l=10,r=10,t=35,b=10),
                        yaxis=dict(range=[0,100]),
                        legend=dict(orientation="h", y=1.15),
                        hovermode="x unified")
    st.plotly_chart(fig_s, use_container_width=True)

    # ── ATR 추세 ──────────────────────────────────────────────
    with st.expander("📐 ATR (변동성) 추세"):
        atr_t = atr.dropna().tail(TRIM)
        fig_a = go.Figure(go.Scatter(x=atr_t.index, y=atr_t,
                                      line=dict(color="#00897b", width=1.5),
                                      fill="tozeroy", fillcolor="rgba(0,137,123,0.08)"))
        fig_a.update_layout(title="ATR (14)", template="plotly_white", height=180,
                            margin=dict(l=10,r=10,t=35,b=10), showlegend=False)
        st.plotly_chart(fig_a, use_container_width=True)
        st.caption("ATR: 일일 가격 변동폭의 14일 평균. 클수록 변동성이 높고 리스크도 큼.")


def _analyze_fundamental_signals(info: dict, curr_p: float) -> dict:
    """펀더멘털 5개 영역 신호 분석 → dict."""

    # ── 1. 밸류에이션 ──────────────────────────────────────────
    per  = float(info.get("trailingPE")  or 0)
    fper = float(info.get("forwardPE")   or 0)
    pbr  = float(info.get("priceToBook") or 0)

    vs, vd = 0, []
    if per > 0:
        if   per < 15:  vs += 2; vd.append(f"PER {per:.1f} — 저평가")
        elif per < 25:  vs += 0; vd.append(f"PER {per:.1f} — 적정")
        else:           vs -= 1; vd.append(f"PER {per:.1f} — 고평가 주의")
    if pbr > 0:
        if   pbr < 1:   vs += 2; vd.append(f"PBR {pbr:.2f} — 자산가치 이하")
        elif pbr < 3:   vs += 0; vd.append(f"PBR {pbr:.2f} — 적정")
        else:           vs -= 1; vd.append(f"PBR {pbr:.2f} — 고평가")
    if fper > 0 and per > 0 and fper < per:
        vs += 1; vd.append("Forward PER < TTM — 이익 성장 기대")

    if   vs >= 3: val_s = ("저평가 구간", "buy",       ", ".join(vd[:2]) or "저평가 판단")
    elif vs >= 0: val_s = ("적정 가치",   "neutral",   ", ".join(vd[:2]) or "적정 가치")
    else:         val_s = ("고평가 주의", "sell_weak", ", ".join(vd[:2]) or "고평가 판단")

    # ── 2. 수익성 ──────────────────────────────────────────────
    roe   = float(info.get("returnOnEquity")  or 0) * 100
    npm   = float(info.get("profitMargins")   or 0) * 100
    rev_g = float(info.get("revenueGrowth")   or 0) * 100

    ps, pd_ = 0, []
    if roe != 0:
        if   roe > 15: ps += 2; pd_.append(f"ROE {roe:.0f}% 우수")
        elif roe > 8:  ps += 1; pd_.append(f"ROE {roe:.0f}% 양호")
        elif roe > 0:  ps += 0; pd_.append(f"ROE {roe:.0f}% 낮음")
        else:          ps -= 2; pd_.append(f"ROE {roe:.0f}% 적자")
    if npm != 0:
        if   npm > 15: ps += 2; pd_.append(f"순이익률 {npm:.0f}% 우수")
        elif npm > 5:  ps += 1; pd_.append(f"순이익률 {npm:.0f}% 양호")
        elif npm > 0:  ps += 0; pd_.append(f"순이익률 {npm:.0f}% 낮음")
        else:          ps -= 2; pd_.append(f"순이익률 {npm:.0f}% 적자")
    if rev_g > 20:  ps += 2; pd_.append(f"매출 성장 +{rev_g:.0f}% 고성장")
    elif rev_g > 0: ps += 1
    elif rev_g < 0: ps -= 1; pd_.append(f"매출 역성장 {rev_g:.0f}%")

    if   ps >= 5: prof_s = ("수익성 우수", "buy",       ", ".join(pd_[:2]) or "고수익성")
    elif ps >= 2: prof_s = ("수익성 양호", "buy_weak",  ", ".join(pd_[:2]) or "양호")
    elif ps >= 0: prof_s = ("수익성 보통", "neutral",   ", ".join(pd_[:2]) or "보통")
    else:         prof_s = ("수익성 취약", "sell",      ", ".join(pd_[:2]) or "수익 악화")

    # ── 3. 재무 건전성 ─────────────────────────────────────────
    de  = float(info.get("debtToEquity") or 0)
    cr  = float(info.get("currentRatio") or 0)
    fcf = float(info.get("freeCashflow") or 0)

    hs, hd = 0, []
    if de > 0:
        if   de < 50:  hs += 2; hd.append(f"D/E {de:.0f}% 안전")
        elif de < 100: hs += 1; hd.append(f"D/E {de:.0f}% 양호")
        elif de < 200: hs -= 1; hd.append(f"D/E {de:.0f}% 주의")
        else:          hs -= 2; hd.append(f"D/E {de:.0f}% 위험")
    if cr > 0:
        if   cr >= 2: hs += 2; hd.append(f"유동비율 {cr:.1f} 안전")
        elif cr >= 1: hs += 0; hd.append(f"유동비율 {cr:.1f} 보통")
        else:         hs -= 2; hd.append(f"유동비율 {cr:.1f} 위험")
    if   fcf > 0: hs += 1; hd.append("잉여현금흐름 +(+)")
    elif fcf < 0: hs -= 1; hd.append("잉여현금흐름 적자")

    if   hs >= 4: hlth_s = ("재무 안전",  "buy",       ", ".join(hd[:2]) or "재무 건전")
    elif hs >= 1: hlth_s = ("재무 양호",  "buy_weak",  ", ".join(hd[:2]) or "재무 양호")
    elif hs >= -1:hlth_s = ("재무 보통",  "neutral",   ", ".join(hd[:2]) or "보통")
    else:         hlth_s = ("재무 위험",  "sell",      ", ".join(hd[:2]) or "재무 위험")

    # ── 4. 목표주가 괴리율 ─────────────────────────────────────
    t_mean = float(info.get("targetMeanPrice") or 0)
    if t_mean and curr_p:
        up = (t_mean / curr_p - 1) * 100
        if   up > 20:  up_s = ("상승 여력 큼",   "buy",       f"목표가 평균 +{up:.1f}% 상승 여력")
        elif up > 5:   up_s = ("소폭 상승 여력", "buy_weak",  f"목표가 평균 +{up:.1f}% 여력")
        elif up > -5:  up_s = ("목표가 도달",    "neutral",   f"현재가 목표가 근접 ({up:+.1f}%)")
        else:          up_s = ("하락 가능성",    "sell_weak", f"목표가 대비 {up:.1f}% — 하락 우려")
    else:
        up_s = ("데이터 없음", "neutral", "애널리스트 목표가 없음")

    # ── 5. 애널리스트 컨센서스 ──────────────────────────────────
    rec  = (info.get("recommendationKey") or "").lower().replace("_", "")
    rmean = float(info.get("recommendationMean") or 3.0)

    if   rec in ("strongbuy",) or rmean < 1.5: ana_s = ("강력 매수", "buy",       f"컨센서스 Strong Buy (점수 {rmean:.1f}/5)")
    elif rec == "buy"          or rmean < 2.5: ana_s = ("매수 추천", "buy_weak",  f"컨센서스 Buy (점수 {rmean:.1f}/5)")
    elif rec == "hold"         or rmean < 3.5: ana_s = ("보유 의견", "neutral",   f"컨센서스 Hold (점수 {rmean:.1f}/5)")
    else:                                      ana_s = ("매도 의견", "sell_weak", f"컨센서스 Sell (점수 {rmean:.1f}/5)")

    # ── 종합 ───────────────────────────────────────────────────
    sc  = {"buy": 2, "buy_weak": 1, "neutral": 0, "sell_weak": -1, "sell": -2}
    sigs = [val_s, prof_s, hlth_s, up_s, ana_s]
    tot  = sum(sc.get(s[1], 0) for s in sigs)

    if   tot >= 6:  ov = ("펀더멘털 우수",  "buy",       "#c8e6c9", "🟢")
    elif tot >= 2:  ov = ("펀더멘털 양호",  "buy_weak",  "#dcedc8", "🟢")
    elif tot >= -1: ov = ("펀더멘털 보통",  "neutral",   "#fff9c4", "🟡")
    elif tot >= -5: ov = ("펀더멘털 취약",  "sell_weak", "#fce4ec", "🔴")
    else:           ov = ("펀더멘털 위험",  "sell",      "#ffcdd2", "🔴")

    return {"valuation": val_s, "profitability": prof_s, "health": hlth_s,
            "upside": up_s, "analyst": ana_s, "overall": ov}


def _render_fundamental_tab(ticker: str, curr_p: float, info: dict):
    """밸류에이션·수익성·재무건전성·애널리스트 컨센서스."""

    # 0) 기업 개요
    sector   = info.get("sector",   "N/A")
    industry = info.get("industry", "N/A")
    emp      = info.get("fullTimeEmployees")
    st.markdown(
        f"**섹터:** {sector} &nbsp;|&nbsp; **업종:** {industry}"
        + (f" &nbsp;|&nbsp; **직원 수:** {emp:,}명" if emp else "")
    )
    st.divider()

    # ── 펀더멘털 종합 판단 (상단 배너 + 5개 신호 카드) ─────────────────
    fund_ana = _analyze_fundamental_signals(info, curr_p)
    ov = fund_ana["overall"]
    ov_colors = {"buy": "#1b5e20", "buy_weak": "#33691e",
                 "neutral": "#f57f17", "sell_weak": "#880e4f", "sell": "#b71c1c"}
    ov_tc = ov_colors.get(ov[1], "#333")
    st.markdown(
        f"<div style='background:{ov[2]};border-radius:10px;padding:12px 18px;"
        f"border-left:6px solid {ov_tc};margin-bottom:8px'>"
        f"<span style='font-weight:bold;font-size:17px;color:{ov_tc}'>"
        f"{ov[3]} 펀더멘털 종합: {ov[0]}</span>"
        f"<span style='font-size:11px;color:#666;margin-left:16px'>5개 영역 분석 결과</span>"
        f"</div>",
        unsafe_allow_html=True,
    )
    fc1, fc2, fc3, fc4, fc5 = st.columns(5)
    _signal_card(fc1, "⚖️ 밸류에이션",  fund_ana["valuation"][0],    fund_ana["valuation"][1],    fund_ana["valuation"][2])
    _signal_card(fc2, "📈 수익성",       fund_ana["profitability"][0], fund_ana["profitability"][1], fund_ana["profitability"][2])
    _signal_card(fc3, "🏦 재무건전성",   fund_ana["health"][0],        fund_ana["health"][1],        fund_ana["health"][2])
    _signal_card(fc4, "🎯 목표주가",     fund_ana["upside"][0],        fund_ana["upside"][1],        fund_ana["upside"][2])
    _signal_card(fc5, "📊 애널리스트",   fund_ana["analyst"][0],       fund_ana["analyst"][1],       fund_ana["analyst"][2])

    st.divider()

    # 1) 밸류에이션
    st.markdown("##### ⚖️ 밸류에이션")
    v1, v2, v3, v4, v5 = st.columns(5)
    def _vm(col, label, val, fmt=".1f"):
        col.metric(label, f"{val:{fmt}}배" if val else "N/A")

    _vm(v1, "PER (TTM)",     info.get("trailingPE") or 0)
    _vm(v2, "PER (Forward)", info.get("forwardPE")  or 0)
    _vm(v3, "PBR",           info.get("priceToBook") or 0, ".2f")
    _vm(v4, "PSR",           info.get("priceToSalesTrailingTwelveMonths") or 0, ".2f")
    _vm(v5, "EV/EBITDA",     info.get("enterpriseToEbitda") or 0)

    st.divider()

    # 2) 수익성
    st.markdown("##### 📈 수익성")
    p1, p2, p3, p4, p5 = st.columns(5)
    def _pct(v): return round(v * 100, 1) if v else 0

    roe  = _pct(info.get("returnOnEquity"))
    roa  = _pct(info.get("returnOnAssets"))
    npm  = _pct(info.get("profitMargins"))
    opm  = _pct(info.get("operatingMargins"))
    gpm  = _pct(info.get("grossMargins"))

    p1.metric("ROE",    f"{roe:.1f}%"  if roe else "N/A")
    p2.metric("ROA",    f"{roa:.1f}%"  if roa else "N/A")
    p3.metric("순이익률",  f"{npm:.1f}%" if npm else "N/A")
    p4.metric("영업이익률", f"{opm:.1f}%" if opm else "N/A")
    p5.metric("매출총이익률",f"{gpm:.1f}%" if gpm else "N/A")

    g1, g2 = st.columns(2)
    rev_g = _pct(info.get("revenueGrowth"))
    eps_g = _pct(info.get("earningsGrowth"))
    g1.metric("매출 성장률 (YoY)", f"{rev_g:+.1f}%" if rev_g else "N/A")
    g2.metric("EPS 성장률 (YoY)",  f"{eps_g:+.1f}%" if eps_g else "N/A")

    st.divider()

    # 3) 재무 건전성
    st.markdown("##### 🏦 재무 건전성")
    f1, f2, f3, f4 = st.columns(4)
    de  = info.get("debtToEquity")  or 0
    cr  = info.get("currentRatio")  or 0
    qr  = info.get("quickRatio")    or 0
    fcf = info.get("freeCashflow")  or 0

    f1.metric("부채비율 (D/E)", f"{de:.0f}%" if de else "N/A",
              "🟢 양호" if de and de < 100 else "🔴 주의" if de and de > 200 else None)
    f2.metric("유동비율", f"{cr:.2f}" if cr else "N/A",
              "🟢 양호" if cr >= 2 else "🟡 보통" if cr >= 1 else ("🔴 주의" if cr > 0 else None))
    f3.metric("당좌비율", f"{qr:.2f}" if qr else "N/A",
              "🟢 양호" if qr >= 1 else ("🔴 주의" if qr > 0 else None))
    if fcf > 1e12:
        f4.metric("잉여현금흐름", f"{fcf/1e12:.2f}조")
    elif fcf > 1e9:
        f4.metric("잉여현금흐름", f"{fcf/1e9:.1f}B")
    elif fcf > 1e6:
        f4.metric("잉여현금흐름", f"{fcf/1e6:.0f}M")
    else:
        f4.metric("잉여현금흐름", "N/A")

    st.divider()

    # 4) 애널리스트 컨센서스
    st.markdown("##### 📊 애널리스트 컨센서스")
    col_pie, col_target = st.columns(2)

    with col_pie:
        recs = _stock_rec_summary(ticker)
        rec_key  = (info.get("recommendationKey") or "").upper()
        rec_mean = info.get("recommendationMean") or 0
        n_ana    = info.get("numberOfAnalystOpinions") or 0

        drawn = False
        if not recs.empty:
            try:
                row = recs[recs["period"] == "0m"].iloc[0] if "0m" in recs["period"].values else recs.iloc[0]
                sb, b, h, s, ss = (int(row.get(k, 0)) for k in
                                   ["strongBuy","buy","hold","sell","strongSell"])
                total = sb + b + h + s + ss
                if total > 0:
                    fig_pie = go.Figure(go.Pie(
                        labels=["강력매수","매수","보유","매도","강력매도"],
                        values=[sb, b, h, s, ss],
                        hole=0.52,
                        marker_colors=["#1b5e20","#4caf50","#ffc107","#f44336","#b71c1c"],
                        textinfo="percent+label",
                        textfont_size=11,
                    ))
                    fig_pie.add_annotation(
                        text=f"<b>{rec_key}</b><br>{n_ana}명",
                        x=0.5, y=0.5, font_size=13, showarrow=False,
                    )
                    fig_pie.update_layout(
                        height=280, margin=dict(l=0,r=0,t=20,b=0), showlegend=False,
                    )
                    st.plotly_chart(fig_pie, use_container_width=True)
                    drawn = True
            except Exception:
                pass

        if not drawn:
            _color = {"BUY":"green","STRONG_BUY":"darkgreen","HOLD":"orange",
                      "SELL":"red","STRONG_SELL":"darkred"}.get(rec_key, "gray")
            st.markdown(
                f"<div style='text-align:center;padding:24px;border-radius:8px;"
                f"border:2px solid {_color}'>"
                f"<h2 style='color:{_color};margin:0'>{rec_key or 'N/A'}</h2>"
                f"<p style='color:gray;margin:8px 0 0 0'>평균점수 {rec_mean:.2f} / 5 &nbsp;|&nbsp; {n_ana}명 분석</p>"
                f"</div>",
                unsafe_allow_html=True,
            )

    with col_target:
        st.markdown("###### 🎯 목표 주가")
        t_mean = info.get("targetMeanPrice")   or 0
        t_high = info.get("targetHighPrice")   or 0
        t_low  = info.get("targetLowPrice")    or 0

        if t_mean and curr_p:
            up_mean = (t_mean / curr_p - 1) * 100
            st.metric("평균 목표가",  format_price(t_mean, ticker), f"{up_mean:+.1f}%")
        if t_high and curr_p:
            st.metric("최고 목표가",  format_price(t_high, ticker),
                      f"{(t_high/curr_p-1)*100:+.1f}%")
        if t_low and curr_p:
            st.metric("최저 목표가",  format_price(t_low, ticker),
                      f"{(t_low/curr_p-1)*100:+.1f}%")

        if t_high and t_low and curr_p and t_high > t_low:
            pos = max(0.0, min(1.0, (curr_p - t_low) / (t_high - t_low)))
            st.caption(f"현재가가 목표 범위 내 {pos*100:.0f}% 위치")
            st.progress(float(pos))
        elif not t_mean:
            st.info("목표 주가 데이터가 없습니다.")

    # 5) 52주 가격 범위
    w52_h = info.get("fiftyTwoWeekHigh") or 0
    w52_l = info.get("fiftyTwoWeekLow")  or 0
    if w52_h and w52_l and curr_p:
        st.divider()
        st.markdown("##### 📏 52주 가격 범위")
        pos52 = max(0.0, min(1.0, (curr_p - w52_l) / (w52_h - w52_l)))
        r1, r2, r3 = st.columns([1, 5, 1])
        r1.caption(f"52주 저가\n{format_price(w52_l, ticker)}")
        r2.progress(float(pos52), text=f"현재 {format_price(curr_p, ticker)} ({pos52*100:.0f}%)")
        r3.caption(f"52주 고가\n{format_price(w52_h, ticker)}")


def _calc_trade_levels(
    closes: pd.Series, highs: pd.Series, lows: pd.Series,
    curr_p: float, info: dict,
) -> dict:
    """ATR 기반 매매 레벨 계산 (진입/손절/목표1/목표2)."""
    n = min(len(closes), len(highs), len(lows), 14)
    if n < 5:
        return {}

    h = highs.iloc[-n:]
    l = lows.iloc[-n:]
    c = closes.iloc[-n:]

    tr = pd.concat([
        h - l,
        (h - c.shift(1)).abs(),
        (l - c.shift(1)).abs(),
    ], axis=1).max(axis=1)
    atr = float(tr.mean())

    if atr <= 0 or curr_p <= 0:
        return {}

    entry     = curr_p
    stop_loss = round(entry - 2.0 * atr, 4)
    risk      = entry - stop_loss

    t_mean = info.get("targetMeanPrice") or 0
    target2 = round(t_mean, 4) if t_mean and t_mean > entry * 1.05 else round(entry + 2.5 * risk, 4)
    target1 = round(entry + 1.5 * risk, 4)

    rr1 = (target1 - entry) / risk if risk > 0 else 0
    rr2 = (target2 - entry) / risk if risk > 0 else 0

    return {
        "atr":       round(atr, 4),
        "entry":     round(entry, 4),
        "stop_loss": stop_loss,
        "target1":   target1,
        "target2":   target2,
        "rr1":       round(rr1, 2),
        "rr2":       round(rr2, 2),
        "risk_pct":  round(risk / entry * 100, 2),
    }


def _render_signals_tab(
    ticker: str, prices: pd.Series, volumes: pd.Series, curr_p: float,
    highs: pd.Series | None = None, lows: pd.Series | None = None,
    info: dict | None = None,
):
    """기술적 매매 신호 종합 + 거래 레벨 + AI 전략."""
    signals = get_trading_signals(prices, volumes=volumes)

    if "데이터 부족" in signals["status"]:
        st.warning(signals.get("details", "데이터가 부족합니다."))
        return

    if "적극" in signals["status"]:
        save_alert(ticker, f"{signals['status']} 신호 발생",
                   signals["score"], signals["status"])

    # ── 1) 종합 신호 게이지 ──────────────────────────────────────────
    col_gauge, col_list = st.columns([1, 2])

    with col_gauge:
        score_val = signals.get("final_score", signals.get("score", 0))
        gauge_min, gauge_max = -15, 15
        fig_g = go.Figure(go.Indicator(
            mode="gauge+number",
            value=score_val,
            title={"text": f"<b>{signals['status']}</b>", "font": {"size": 13}},
            number={"font": {"size": 36}},
            gauge={
                "axis": {"range": [gauge_min, gauge_max], "tickwidth": 1},
                "steps": [
                    {"range": [gauge_min, -3], "color": "#ffcdd2"},
                    {"range": [-3, 3],         "color": "#fff9c4"},
                    {"range": [3, gauge_max],  "color": "#c8e6c9"},
                ],
                "bar": {"color": signals["color"], "thickness": 0.35},
                "threshold": {"line": {"color": "black", "width": 2},
                              "thickness": 0.75, "value": score_val},
            },
        ))
        fig_g.update_layout(height=240, margin=dict(l=10,r=10,t=40,b=10))
        st.plotly_chart(fig_g, use_container_width=True)

    with col_list:
        st.markdown("##### 📢 발동 신호")
        if signals["signals"]:
            for sig in signals["signals"]:
                st.markdown(f"✅ {sig}")
        else:
            st.info("현재 특이 신호 없음 — 추세 유지 중")

    st.divider()

    # ── 2) 지표 수치 요약 ────────────────────────────────────────────
    st.markdown("##### 🔢 지표 수치 요약")
    m1, m2, m3, m4, m5 = st.columns(5)
    rsi_v = signals.get("rsi", 0)
    m1.metric("RSI (14)",  f"{rsi_v:.1f}",
              "과매수" if rsi_v > 70 else "과매도" if rsi_v < 30 else "보통")
    m2.metric("MACD",      f"{signals.get('macd',0):.3f}")
    m3.metric("BB 상단",   format_price(signals.get("bb_upper", 0), ticker))
    m4.metric("BB 하단",   format_price(signals.get("bb_lower", 0), ticker))
    m5.metric("거래량 신호", "급등" if signals.get("volume_surge") else "보통")

    # ── 3) ATR 거래 레벨 카드 ────────────────────────────────────────
    if highs is not None and lows is not None:
        lvl = _calc_trade_levels(prices, highs, lows, curr_p, info or {})
        if lvl:
            st.divider()
            st.markdown("##### 📐 ATR 기반 거래 레벨")
            st.caption(f"ATR(14) = {format_price(lvl['atr'], ticker)} | 위험 노출: {lvl['risk_pct']}%")

            lc1, lc2, lc3, lc4 = st.columns(4)
            with lc1:
                st.markdown(
                    f"<div style='background:#e3f2fd;border-radius:10px;padding:14px;text-align:center;"
                    f"border-top:4px solid #1565c0'>"
                    f"<div style='font-size:12px;color:#555'>🎯 진입가</div>"
                    f"<div style='font-size:20px;font-weight:bold;color:#1565c0'>"
                    f"{format_price(lvl['entry'], ticker)}</div>"
                    f"<div style='font-size:11px;color:#888'>현재가 기준</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            with lc2:
                st.markdown(
                    f"<div style='background:#fce4ec;border-radius:10px;padding:14px;text-align:center;"
                    f"border-top:4px solid #c62828'>"
                    f"<div style='font-size:12px;color:#555'>🛑 손절가</div>"
                    f"<div style='font-size:20px;font-weight:bold;color:#c62828'>"
                    f"{format_price(lvl['stop_loss'], ticker)}</div>"
                    f"<div style='font-size:11px;color:#888'>2×ATR 하단</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            with lc3:
                st.markdown(
                    f"<div style='background:#e8f5e9;border-radius:10px;padding:14px;text-align:center;"
                    f"border-top:4px solid #2e7d32'>"
                    f"<div style='font-size:12px;color:#555'>🎯 목표1</div>"
                    f"<div style='font-size:20px;font-weight:bold;color:#2e7d32'>"
                    f"{format_price(lvl['target1'], ticker)}</div>"
                    f"<div style='font-size:11px;color:#888'>R/R = 1:{lvl['rr1']:.1f}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            with lc4:
                st.markdown(
                    f"<div style='background:#f3e5f5;border-radius:10px;padding:14px;text-align:center;"
                    f"border-top:4px solid #6a1b9a'>"
                    f"<div style='font-size:12px;color:#555'>🚀 목표2</div>"
                    f"<div style='font-size:20px;font-weight:bold;color:#6a1b9a'>"
                    f"{format_price(lvl['target2'], ticker)}</div>"
                    f"<div style='font-size:11px;color:#888'>R/R = 1:{lvl['rr2']:.1f}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )

    # ── 4) AI 매매 전략 (버튼 클릭 시 실행) ─────────────────────────
    st.divider()
    st.markdown("##### 🤖 AI 매매 전략 분석")

    ai_key = f"ai_strategy_{ticker}"
    col_btn, col_clr = st.columns([3, 1])
    if col_btn.button("🤖 AI 전략 분석 실행", type="primary", use_container_width=True, key=f"ai_run_{ticker}"):
        with st.spinner("AI가 지표를 종합 분석 중..."):
            st.session_state[ai_key] = generate_trading_strategy(AI_MODEL, ticker, curr_p, signals)
    if col_clr.button("초기화", use_container_width=True, key=f"ai_clr_{ticker}"):
        st.session_state.pop(ai_key, None)
        st.rerun()

    strategy = st.session_state.get(ai_key)
    if strategy:
        st.markdown(
            f"<div style='background:#f9f9f9;border-radius:10px;padding:18px 22px;"
            f"border-left:5px solid #6c8ebf;margin-top:8px'>"
            f"{strategy.replace(chr(10), '<br>')}"
            f"</div>",
            unsafe_allow_html=True,
        )
    else:
        st.info("위 버튼을 눌러 AI 분석을 실행하세요. Ollama 로컬 모델이 지표를 종합해 매매 전략을 제안합니다.")


def _render_prediction_tab(ticker: str, prices: pd.Series, curr_p: float):
    """GBM / Monte Carlo / 선형 예측 모델."""
    st.markdown("#### 🔮 미래 주가 예측 모델")

    c1, c2, c3 = st.columns(3)
    model_type      = c1.selectbox(
        "예측 모델", ["GBM (기하 브라운 운동)", "Monte Carlo (과거 수익률)", "선형 회귀"],
        key="pred_model",
    )
    days_to_predict = c2.slider("예측 기간 (일)", 10, 252, 60, key="pred_days")
    n_sims          = c3.slider("시뮬레이션 횟수", 10, 500, 100, key="pred_sims")

    if st.button("🚀 예측 실행", type="primary", use_container_width=True, key="pred_run"):
        with st.spinner(f"{model_type} 모델 계산 중..."):
            if "GBM" in model_type:
                t_yr = days_to_predict / 252
                st.session_state.sim_results = simulate_gbm(
                    float(prices.iloc[-1]),
                    st.session_state.get("mu", 0.1),
                    st.session_state.get("sigma", 0.2),
                    t_yr, days_to_predict, n_sims,
                )
            elif "Monte Carlo" in model_type:
                st.session_state.sim_results = simulate_monte_carlo_historical(
                    prices, days_to_predict, n_sims,
                )
            else:
                st.session_state.sim_results = simulate_linear_regression(
                    prices, days_to_predict,
                )
            st.session_state.last_model = model_type

    r = st.session_state.get("sim_results")
    if r is not None:
        last_date    = prices.index[-1]
        future_dates = [last_date + timedelta(days=i) for i in range(len(r))]

        fig2 = go.Figure()
        for i in range(min(r.shape[1] if r.ndim > 1 else 1, 50)):
            col_data = r[:, i] if r.ndim > 1 else r
            fig2.add_trace(go.Scatter(x=future_dates, y=col_data, mode="lines",
                                       line=dict(width=0.5), opacity=0.15, showlegend=False))

        if r.ndim > 1:
            med = np.median(r, axis=1)
            p90 = np.percentile(r, 90, axis=1)
            p10 = np.percentile(r, 10, axis=1)
        else:
            med = r; p90 = r; p10 = r

        fig2.add_trace(go.Scatter(x=future_dates, y=med, name="중앙값",
                                   line=dict(color="red", width=2.5)))
        if r.ndim > 1:
            fig2.add_trace(go.Scatter(x=future_dates, y=p90, name="낙관(90%)",
                                       line=dict(color="rgba(0,180,0,0.4)", width=1)))
            fig2.add_trace(go.Scatter(x=future_dates, y=p10, name="비관(10%)",
                                       line=dict(color="rgba(200,0,0,0.4)", width=1),
                                       fill="tonexty", fillcolor="rgba(200,200,200,0.1)"))

        fig2.update_layout(template="plotly_white", height=380,
                           margin=dict(l=10,r=10,t=20,b=10),
                           legend=dict(orientation="h", y=1.05),
                           yaxis_title="가격")
        st.plotly_chart(fig2, use_container_width=True)

        finals = r[-1, :] if r.ndim > 1 else np.array([r[-1]])
        sc1, sc2, sc3 = st.columns(3)
        sc1.metric("예상가 (중앙값)", format_price(float(np.median(finals)), ticker))
        if r.ndim > 1:
            sc2.metric("최상 시나리오", format_price(float(np.percentile(finals, 90)), ticker))
            sc3.metric("최악 시나리오", format_price(float(np.percentile(finals, 10)), ticker))
    else:
        st.info("'예측 실행' 버튼을 눌러 시뮬레이션을 시작하세요.")

    with st.expander("📖 모델 설명"):
        st.markdown("""
| 모델 | 원리 | 특성 |
|---|---|---|
| **GBM** | 기하 브라운 운동 — 과거 μ·σ로 확률 경로 생성 | 금융 표준 모델, 정규 분포 가정 |
| **Monte Carlo** | 과거 일간 수익률을 랜덤 샘플링 | 실제 수익률 분포(두꺼운 꼬리) 반영 |
| **선형 회귀** | 과거 추세의 직선 외삽 | 단기 추세 유지 시 참고용 |
""")


def _render_news_tab(ticker: str):
    """yfinance 종목별 뉴스 표시."""
    news = _stock_news_items(ticker)
    if not news:
        st.info("관련 뉴스를 찾을 수 없습니다.")
        return

    st.caption(f"최근 뉴스 {len(news)}건 · 30분 캐시 (yfinance 제공)")
    for item in news:
        render_news_card(item)

def _cmp_cell(val_str: str, is_winner: bool | None) -> str:
    """비교표 셀 HTML — 승자 초록, 패자 빨강, 동등 회색."""
    if is_winner is True:
        return f"<td style='background:#e8f5e9;color:#1b5e20;font-weight:bold;padding:6px 10px'>{val_str} ✓</td>"
    if is_winner is False:
        return f"<td style='background:#ffebee;color:#b71c1c;padding:6px 10px'>{val_str}</td>"
    return f"<td style='padding:6px 10px'>{val_str}</td>"


def _cmp_table_html(rows: list[tuple], tickers: list[str]) -> str:
    """rows = [(label, [val_str, ...], [win_idx or None, ...], higher_better)]"""
    ths = "".join(f"<th style='padding:6px 10px;border-bottom:2px solid #ddd'>{t}</th>" for t in ["지표"] + tickers)
    body = ""
    for label, vals, wins in rows:
        cells = f"<td style='padding:6px 10px;font-weight:500;color:#333'>{label}</td>"
        for i, (v, w) in enumerate(zip(vals, wins)):
            cells += _cmp_cell(v, w)
        body += f"<tr style='border-bottom:1px solid #f0f0f0'>{cells}</tr>"
    return (
        f"<table style='width:100%;border-collapse:collapse;font-size:14px'>"
        f"<thead><tr style='background:#f5f5f5'>{ths}</tr></thead>"
        f"<tbody>{body}</tbody></table>"
    )


def _winner_flags(vals_raw: list[float | None], higher_better: bool) -> list[bool | None]:
    """주어진 수치 리스트에서 승자/패자 플래그 반환."""
    valid = [(i, v) for i, v in enumerate(vals_raw) if v is not None and v != 0]
    if len(valid) < 2:
        return [None] * len(vals_raw)
    best_i = max(valid, key=lambda x: x[1] if higher_better else -x[1])[0]
    worst_i = min(valid, key=lambda x: x[1] if higher_better else -x[1])[0]
    flags: list[bool | None] = [None] * len(vals_raw)
    if best_i != worst_i:
        flags[best_i]  = True
        flags[worst_i] = False
    return flags


def render_comparison_analysis():
    st.subheader("⚔️ 종목 비교 분석")
    st.caption("최대 3개 종목을 나란히 비교합니다. 초록 ✓ = 해당 지표 우위, 빨강 = 열위.")

    ci1, ci2, ci3 = st.columns(3)
    t1 = ci1.text_input("종목 1", value=st.session_state.get("ticker_name", "AAPL")).upper().strip()
    t2 = ci2.text_input("종목 2", value="MSFT").upper().strip()
    t3 = ci3.text_input("종목 3 (선택)", value="").upper().strip()
    tickers = [t for t in [t1, t2, t3] if t]

    if len(tickers) < 2:
        st.info("종목 1과 종목 2를 모두 입력해 주세요.")
        return

    if not st.button("⚖️ 비교 시작", use_container_width=True, type="primary", key="cmp_run"):
        return

    with st.spinner(f"{len(tickers)}개 종목 데이터 수집 중..."):
        try:
            infos  = {t: yf.Ticker(t).info for t in tickers}
            hists  = {t: yf.download(t, period="1y", progress=False, auto_adjust=True) for t in tickers}
        except Exception as e:
            st.error(f"데이터 수집 실패: {e}")
            return

    if any(hists[t].empty for t in tickers):
        st.error("일부 종목의 데이터를 불러올 수 없습니다. 티커를 확인해 주세요.")
        return

    # OHLCV 추출
    prices = {}
    sigs   = {}
    for t in tickers:
        df = hists[t]
        if isinstance(df.columns, pd.MultiIndex):
            c = df["Close"][t].dropna()
            v = df["Volume"][t].dropna()
        else:
            c = df["Close"].dropna()
            v = df["Volume"].dropna()
        prices[t] = c
        sigs[t]   = get_trading_signals(c, volumes=v)

    # ── 1) 종합 우위 카드 ────────────────────────────────────────
    st.markdown("#### 🏆 종합 우위")
    scores = {}
    for t in tickers:
        tech = sigs[t].get("final_score", sigs[t].get("score", 0))
        fund = _analyze_fundamental_signals(infos[t], float(infos[t].get("currentPrice") or prices[t].iloc[-1]))
        sc_map = {"buy": 2, "buy_weak": 1, "neutral": 0, "sell_weak": -1, "sell": -2}
        fsc = sc_map.get(fund["overall"][1], 0)
        tech_norm = max(-2.0, min(2.0, tech / 7.5))
        scores[t] = {"tech": tech, "fund": fsc, "combined": tech_norm * 0.6 + fsc * 0.4, "fund_ana": fund}

    winner_t = max(tickers, key=lambda t: scores[t]["combined"])
    ov_cols  = st.columns(len(tickers))
    for i, t in enumerate(tickers):
        sc   = scores[t]
        is_w = (t == winner_t)
        bg   = "#c8e6c9" if is_w else "#f5f5f5"
        bd   = "#2e7d32" if is_w else "#bbb"
        crown = " 👑" if is_w else ""
        fund_label = sc["fund_ana"]["overall"][0]
        ov_cols[i].markdown(
            f"<div style='background:{bg};border:2px solid {bd};border-radius:10px;"
            f"padding:14px;text-align:center'>"
            f"<div style='font-size:18px;font-weight:bold'>{t}{crown}</div>"
            f"<div style='font-size:13px;color:#555;margin-top:4px'>기술 점수 {sc['tech']:+}</div>"
            f"<div style='font-size:12px;color:#777'>{fund_label}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )

    st.divider()

    # ── 2) 1년 수익률 차트 ──────────────────────────────────────
    st.markdown("#### 📈 최근 1년 수익률 비교")
    COLORS = ["#1f77b4", "#d62728", "#2ca02c"]
    fig = go.Figure()
    for i, t in enumerate(tickers):
        p = prices[t]
        ret = (p / p.iloc[0] - 1) * 100
        fig.add_trace(go.Scatter(
            x=ret.index, y=ret, name=t,
            line=dict(width=2, color=COLORS[i % 3]),
        ))
    fig.update_layout(
        template="plotly_white", height=340,
        yaxis_title="수익률 (%)", hovermode="x unified",
        margin=dict(l=10, r=10, t=20, b=10),
        legend=dict(orientation="h", y=1.08),
    )
    st.plotly_chart(fig, use_container_width=True)

    # ── 3) 기술적 신호 비교 ─────────────────────────────────────
    st.markdown("#### 🔔 기술적 신호 비교")
    sig_cols = st.columns(len(tickers))
    for i, t in enumerate(tickers):
        s = sigs[t]
        score_v = s.get("final_score", s.get("score", 0))
        rsi_v   = s.get("rsi", 0)
        scolor  = "#2e7d32" if score_v > 3 else "#b71c1c" if score_v < -2 else "#e65100"
        rcolor  = "#b71c1c" if rsi_v > 70 else "#1565c0" if rsi_v < 30 else "#555"
        with sig_cols[i]:
            st.markdown(
                f"<div style='border:1px solid #ddd;border-radius:8px;padding:12px'>"
                f"<div style='font-weight:bold;font-size:15px'>{t}</div>"
                f"<div style='color:{scolor};font-size:22px;font-weight:bold'>{score_v:+}</div>"
                f"<div style='font-size:12px;color:#555'>{s['status']}</div>"
                f"<div style='font-size:12px;color:{rcolor};margin-top:4px'>RSI {rsi_v:.1f}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

    st.divider()

    # ── 4) 펀더멘털 비교 표 ─────────────────────────────────────
    st.markdown("#### 📊 펀더멘털 지표 비교")

    def gf(info, key, default=0.0):
        try: return float(info.get(key) or default)
        except: return default

    metrics_def = [
        ("PER (Trailing)",  [gf(infos[t], "trailingPE")    for t in tickers], False,
         lambda v: f"{v:.1f}x"  if v else "N/A"),
        ("PER (Forward)",   [gf(infos[t], "forwardPE")     for t in tickers], False,
         lambda v: f"{v:.1f}x"  if v else "N/A"),
        ("PBR",             [gf(infos[t], "priceToBook")   for t in tickers], False,
         lambda v: f"{v:.2f}x"  if v else "N/A"),
        ("ROE",             [gf(infos[t], "returnOnEquity") * 100 for t in tickers], True,
         lambda v: f"{v:.1f}%"  if v else "N/A"),
        ("순이익률",        [gf(infos[t], "profitMargins") * 100  for t in tickers], True,
         lambda v: f"{v:.1f}%"  if v else "N/A"),
        ("부채비율 (D/E)",  [gf(infos[t], "debtToEquity")  for t in tickers], False,
         lambda v: f"{v:.0f}%"  if v else "N/A"),
        ("배당수익률",      [gf(infos[t], "dividendYield") * 100  for t in tickers], True,
         lambda v: f"{v:.2f}%"  if v else "-"),
        ("목표가 상승여력", [(gf(infos[t], "targetMeanPrice") / gf(infos[t], "currentPrice") - 1) * 100
                            if gf(infos[t], "targetMeanPrice") and gf(infos[t], "currentPrice")
                            else 0.0 for t in tickers], True,
         lambda v: f"{v:+.1f}%" if v else "N/A"),
        ("1년 수익률",      [(float(prices[t].iloc[-1]) / float(prices[t].iloc[0]) - 1) * 100 for t in tickers], True,
         lambda v: f"{v:+.1f}%"),
    ]

    rows = []
    for label, raw_vals, higher_better, fmt in metrics_def:
        flags    = _winner_flags(raw_vals, higher_better)
        val_strs = [fmt(v) for v in raw_vals]
        rows.append((label, val_strs, flags))

    st.markdown(_cmp_table_html(rows, tickers), unsafe_allow_html=True)

    st.divider()

    # ── 5) 애널리스트 컨센서스 ──────────────────────────────────
    st.markdown("#### 🎯 애널리스트 컨센서스")
    ac_cols = st.columns(len(tickers))
    for i, t in enumerate(tickers):
        info = infos[t]
        rec  = (info.get("recommendationKey") or "N/A").upper().replace("_", " ")
        rmean = gf(info, "recommendationMean", 3.0)
        n_ana = int(info.get("numberOfAnalystOpinions") or 0)
        t_mean = gf(info, "targetMeanPrice")
        cp     = gf(info, "currentPrice") or float(prices[t].iloc[-1])
        upside = (t_mean / cp - 1) * 100 if t_mean and cp else None
        rcolor = {"STRONG BUY": "#1b5e20", "BUY": "#388e3c", "HOLD": "#e65100",
                  "SELL": "#c62828", "STRONG SELL": "#b71c1c"}.get(rec, "#555")
        with ac_cols[i]:
            st.markdown(
                f"<div style='border:1px solid #ddd;border-radius:8px;padding:12px'>"
                f"<div style='font-weight:bold'>{t}</div>"
                f"<div style='color:{rcolor};font-size:18px;font-weight:bold'>{rec}</div>"
                f"<div style='font-size:12px;color:#555'>{n_ana}명 | 점수 {rmean:.1f}/5</div>"
                + (f"<div style='font-size:12px;margin-top:4px'>목표가 상승여력 "
                   f"<b>{upside:+.1f}%</b></div>" if upside is not None else "")
                + "</div>",
                unsafe_allow_html=True,
            )
