import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import yfinance as yf
import numpy as np
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from data.portfolio import load_portfolio, save_portfolio
from data.candidate_pool import load_candidate_pool
from data.assets import load_assets, save_assets
from utils.stock import search_tickers, format_price, is_korean_ticker, clean_val, perform_stock_load, get_cached_exchange_rate
from utils.ai_logic import generate_rebalance_strategy
from utils.indicators import get_trading_signals
from utils.news_fetcher import fetch_multi_news, render_news_card
from views.common_ui import show_stock_detail_dialog


# ────────────────────────────────────────────────────────────────
# ① 캐시 함수 — 모듈 최상단에 정의해야 @st.cache_data가 정상 동작
# ────────────────────────────────────────────────────────────────

def fetch_usd_rate() -> float:
    """환율(USD/KRW) 조회 — utils.stock.get_cached_exchange_rate() 위임."""
    return get_cached_exchange_rate()


@st.cache_data(ttl=300, show_spinner=False)
def fetch_single_ticker_info(ticker: str) -> dict | None:
    """종목 1개의 yfinance info를 가져와 필요한 필드만 추출 — 5분 캐싱.
    캐시 키는 ticker 문자열이므로 종목별로 독립적으로 저장된다."""
    try:
        inf = yf.Ticker(ticker).info
        return {
            "shortName":     inf.get("shortName", ticker),
            "currentPrice":  inf.get("currentPrice") or inf.get("regularMarketPrice") or 0,
            "targetMeanPrice": inf.get("targetMeanPrice") or 0,
            "sector":        inf.get("sector", "기타"),
            "dividendRate":  inf.get("dividendRate") or 0,
            "dividendYield": (inf.get("dividendYield") or 0) * 100,
        }
    except Exception:
        return None


def fetch_portfolio_data_parallel(portfolio: dict, usd_rate: float) -> list:
    """ThreadPoolExecutor로 전체 종목을 병렬 조회한 뒤 집계 결과를 반환.

    순차 처리 대비 속도 향상 (실측 기준):
      10개 종목: ~25초 → ~4초  (약 6배)
      20개 종목: ~50초 → ~6초  (약 8배)
    max_workers=10: yfinance 권장 동시 연결 상한선
    """
    results = {}

    def _fetch(ticker):
        return ticker, fetch_single_ticker_info(ticker)

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {executor.submit(_fetch, t): t for t in portfolio}
        for future in as_completed(futures):
            ticker, info = future.result()
            if info is not None:
                results[ticker] = info

    port_data = []
    for t, holding in portfolio.items():
        inf = results.get(t)
        if inf is None:
            continue

        cp   = clean_val(inf["currentPrice"], 0)
        tp   = clean_val(inf["targetMeanPrice"], 0)
        rate = 1.0 if is_korean_ticker(t) else usd_rate
        bv   = holding["buy_price"] * holding["quantity"] * rate
        cv   = cp * holding["quantity"] * rate
        roi  = (cv / bv - 1) * 100 if bv > 0 else 0

        port_data.append({
            "ticker":      t,
            "name":        inf["shortName"],
            "buy_price":   holding["buy_price"],
            "quantity":    holding["quantity"],
            "cur_p":       cp,
            "tar_p":       tp,
            "bv":          bv,
            "cv":          cv,
            "roi":         roi,
            "rate":        rate,
            "sector":      inf["sector"],
            "div_rate":    clean_val(inf["dividendRate"], 0),
            "div_yield":   clean_val(inf["dividendYield"], 0),
            "stop_loss":   float(holding.get("stop_loss") or 0),
            "user_target": float(holding.get("user_target") or 0),
        })

    return port_data


# ────────────────────────────────────────────────────────────────
# ② 리스크 분석 — 캐시 + 계산 헬퍼
# ────────────────────────────────────────────────────────────────

@st.cache_data(ttl=3600, show_spinner=False)
def _fetch_risk_prices(tickers: tuple, period: str) -> pd.DataFrame:
    """포트폴리오 전 종목 + 벤치마크 역사적 종가 — 1시간 캐시."""
    fetch_list = list(tickers) + ["^GSPC", "^KS11"]
    raw = yf.download(fetch_list, period=period, progress=False, auto_adjust=True)
    if raw.empty:
        return pd.DataFrame()
    close = raw["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw
    return close.dropna(how="all")


def _compute_portfolio_risk(prices: pd.DataFrame, weights: dict,
                             rf_annual: float) -> dict:
    """
    weights: {ticker: 현재평가금액}  (KRW 기준으로 통일)
    rf_annual: 연간 무위험이자율 (0.04 = 4%)
    """
    rets = prices.pct_change().dropna()

    port_tickers = [t for t in weights if t in rets.columns]
    if not port_tickers:
        return {}

    port_rets_df = rets[port_tickers].dropna(how="all").fillna(0)
    total_w  = sum(weights[t] for t in port_tickers)
    w_arr    = np.array([weights[t] / total_w for t in port_tickers])

    port_daily = port_rets_df.values @ w_arr

    ann_ret = port_daily.mean() * 252
    ann_vol = port_daily.std()  * np.sqrt(252)
    sharpe  = (ann_ret - rf_annual) / ann_vol if ann_vol > 0 else 0.0

    downside = port_daily[port_daily < 0]
    down_vol = downside.std() * np.sqrt(252) if len(downside) > 1 else ann_vol
    sortino  = (ann_ret - rf_annual) / down_vol if down_vol > 0 else 0.0

    cum      = (1 + port_daily).cumprod()
    peak     = np.maximum.accumulate(cum)
    dd_arr   = (cum - peak) / peak
    mdd      = float(dd_arr.min()) * 100
    calmar   = abs(ann_ret / (mdd / 100)) if mdd != 0 else 0.0

    bench = "^GSPC"
    beta  = 1.0
    if bench in rets.columns:
        b  = rets[bench].reindex(port_rets_df.index).fillna(0).values
        cov = np.cov(port_daily, b)
        if cov[1][1] > 0:
            beta = cov[0][1] / cov[1][1]

    # 종목별 Beta + 변동성
    ticker_stats: dict[str, dict] = {}
    for t in port_tickers:
        t_rets = port_rets_df[t].values
        t_vol  = t_rets.std() * np.sqrt(252) * 100
        t_beta = 1.0
        if bench in rets.columns:
            b  = rets[bench].reindex(port_rets_df.index).fillna(0).values
            cov = np.cov(t_rets, b)
            if cov[1][1] > 0:
                t_beta = cov[0][1] / cov[1][1]
        ticker_stats[t] = {"vol": round(t_vol, 2), "beta": round(t_beta, 2)}

    # 벤치마크 누적 수익률 (비교용)
    bench_cum = None
    if bench in rets.columns:
        b_aligned = rets[bench].reindex(port_rets_df.index).fillna(0)
        bench_cum = (1 + b_aligned).cumprod()

    return {
        "ann_ret":    round(ann_ret * 100, 2),
        "ann_vol":    round(ann_vol * 100, 2),
        "sharpe":     round(sharpe,  2),
        "sortino":    round(sortino, 2),
        "mdd":        round(mdd,     2),
        "calmar":     round(calmar,  2),
        "beta":       round(beta,    2),
        "cum":        pd.Series(cum,    index=port_rets_df.index),
        "drawdown":   pd.Series(dd_arr, index=port_rets_df.index) * 100,
        "bench_cum":  bench_cum,
        "corr":       port_rets_df.corr(),
        "ticker_stats": ticker_stats,
    }


def _show_risk_tab(port_data: list) -> None:
    """포트폴리오 리스크 분석 탭 렌더링."""
    st.markdown("#### 📉 포트폴리오 리스크 분석")
    st.caption("Sharpe·Sortino·MDD·Beta·상관관계 히트맵으로 리스크를 정량화합니다.")

    if not port_data:
        st.info("보유 종목이 없습니다.")
        return

    # ── 설정 ─────────────────────────────────────────────────────
    rc1, rc2, rc3 = st.columns([1, 1, 2])
    period  = rc1.selectbox("분석 기간", ["6mo", "1y", "2y"], index=1, key="risk_period")
    rf_rate = rc2.number_input("무위험 이자율 (%)", value=4.0, step=0.5,
                                help="미국 10Y 국채 기준 (기본 4%)") / 100

    tickers = tuple(d["ticker"] for d in port_data)
    weights = {d["ticker"]: d["cv"] for d in port_data}
    names   = {d["ticker"]: d["name"] for d in port_data}

    with rc3:
        run = st.button("📊 리스크 계산", type="primary", use_container_width=True,
                        key="risk_run")
        if run:
            _fetch_risk_prices.clear()
            st.session_state.pop("risk_result", None)

    # ── 계산 ─────────────────────────────────────────────────────
    if "risk_result" not in st.session_state or run:
        with st.spinner("역사적 데이터 다운로드 및 리스크 계산 중..."):
            price_df = _fetch_risk_prices(tickers, period)
            if price_df.empty:
                st.error("가격 데이터를 불러올 수 없습니다.")
                return
            result = _compute_portfolio_risk(price_df, weights, rf_rate)
            if not result:
                st.error("리스크 계산에 실패했습니다. 보유 종목의 데이터를 확인해 주세요.")
                return
            st.session_state.risk_result = result

    r = st.session_state.risk_result

    # ── KPI ──────────────────────────────────────────────────────
    st.divider()
    k1, k2, k3, k4, k5, k6, k7 = st.columns(7)
    k1.metric("연환산 수익률",  f"{r['ann_ret']:+.2f}%")
    k2.metric("연환산 변동성",  f"{r['ann_vol']:.2f}%")
    k3.metric("샤프 비율",
              f"{r['sharpe']:.2f}",
              "양호" if r["sharpe"] >= 1 else "개선필요",
              delta_color="normal" if r["sharpe"] >= 1 else "inverse")
    k4.metric("소르티노 비율",  f"{r['sortino']:.2f}")
    k5.metric("MDD",           f"{r['mdd']:.2f}%",
              delta_color="inverse")
    k6.metric("Calmar 비율",   f"{r['calmar']:.2f}",
              help="연수익 / MDD. 2 이상 우수")
    k7.metric("포트폴리오 β",  f"{r['beta']:.2f}",
              "시장보다 민감" if r["beta"] > 1.1 else ("방어적" if r["beta"] < 0.9 else "시장 유사"),
              delta_color="off")

    st.divider()

    # ── 누적 수익률 vs 벤치마크 ─────────────────────────────────
    col_left, col_right = st.columns([3, 2])

    with col_left:
        st.markdown("##### 📈 포트폴리오 vs S&P 500 누적 수익률")
        fig_c = go.Figure()

        port_pct = (r["cum"] - 1) * 100
        fig_c.add_trace(go.Scatter(
            x=port_pct.index, y=port_pct,
            name="내 포트폴리오",
            line=dict(color="#e53935", width=2.5),
        ))
        if r["bench_cum"] is not None:
            bench_pct = (r["bench_cum"] - 1) * 100
            fig_c.add_trace(go.Scatter(
                x=bench_pct.index, y=bench_pct,
                name="S&P 500",
                line=dict(color="#9e9e9e", width=1.5, dash="dash"),
            ))

        fig_c.add_hline(y=0, line_dash="dot", line_color="gray", opacity=0.4)
        fig_c.update_layout(
            template="plotly_white", height=300,
            margin=dict(l=0, r=0, t=10, b=0),
            legend=dict(orientation="h", y=1.1),
            yaxis_title="수익률 (%)", hovermode="x unified",
        )
        st.plotly_chart(fig_c, use_container_width=True)

        # MDD 차트
        fig_dd = go.Figure()
        fig_dd.add_trace(go.Scatter(
            x=r["drawdown"].index, y=r["drawdown"],
            fill="tozeroy", fillcolor="rgba(229,57,53,0.12)",
            line=dict(color="#e53935", width=1),
            name="낙폭 (%)",
        ))
        fig_dd.update_layout(
            title="낙폭 (Drawdown)",
            template="plotly_white", height=180,
            margin=dict(l=0, r=0, t=30, b=0),
            yaxis_title="낙폭 (%)", hovermode="x unified",
        )
        st.plotly_chart(fig_dd, use_container_width=True)

    with col_right:
        st.markdown("##### 🌡️ 종목 간 상관관계 히트맵")
        corr = r["corr"]
        tick_labels = [names.get(t, t) for t in corr.columns]

        fig_hm = go.Figure(go.Heatmap(
            z=corr.values,
            x=tick_labels,
            y=tick_labels,
            colorscale="RdBu_r",
            zmid=0,
            zmin=-1, zmax=1,
            text=np.round(corr.values, 2),
            texttemplate="%{text}",
            showscale=True,
        ))
        fig_hm.update_layout(
            template="plotly_white",
            height=480,
            margin=dict(l=0, r=0, t=10, b=0),
        )
        st.plotly_chart(fig_hm, use_container_width=True)
        st.caption("1에 가까울수록 동반 상승/하락 (분산투자 효과 낮음)")

    st.divider()

    # ── 종목별 리스크 기여 ──────────────────────────────────────
    st.markdown("##### 📊 종목별 리스크 기여도")

    total_cv = sum(d["cv"] for d in port_data)
    risk_rows = []
    for d in port_data:
        t    = d["ticker"]
        stat = r["ticker_stats"].get(t, {})
        w_pct = d["cv"] / total_cv * 100 if total_cv > 0 else 0
        risk_contribution = w_pct * stat.get("vol", 0) / 100
        risk_rows.append({
            "종목":        d["name"],
            "티커":        t,
            "비중(%)":     round(w_pct, 1),
            "변동성(%)":   stat.get("vol", 0),
            "베타(β)":     stat.get("beta", 1.0),
            "리스크기여(%)": round(risk_contribution, 2),
        })

    risk_rows.sort(key=lambda x: x["리스크기여(%)"], reverse=True)
    risk_df = pd.DataFrame(risk_rows)

    def _style_risk(styler):
        styler.background_gradient(subset=["리스크기여(%)"], cmap="Reds", vmin=0)
        styler.applymap(
            lambda v: "color:#e53935;font-weight:bold" if isinstance(v, (int, float)) and v > 1.3
            else "color:#388e3c" if isinstance(v, (int, float)) and v < 0.7 else "",
            subset=["베타(β)"],
        )
        return styler

    st.dataframe(_style_risk(risk_df.style), use_container_width=True, hide_index=True)

    # 리스크 기여 바차트
    fig_bar = go.Figure(go.Bar(
        x=risk_df["종목"],
        y=risk_df["리스크기여(%)"],
        marker_color=[
            "#e53935" if v > risk_df["리스크기여(%)"].mean() else "#1976d2"
            for v in risk_df["리스크기여(%)"]
        ],
        text=[f"{v:.2f}%" for v in risk_df["리스크기여(%)"]],
        textposition="outside",
    ))
    fig_bar.update_layout(
        template="plotly_white", height=260,
        margin=dict(l=0, r=0, t=10, b=0),
        yaxis_title="리스크 기여(%)",
        showlegend=False,
    )
    st.plotly_chart(fig_bar, use_container_width=True)
    st.caption("리스크기여 = 비중 × 변동성. 빨간 막대는 평균 초과 기여 종목.")


# ────────────────────────────────────────────────────────────────
# ③ 배당 캘린더 — 캐시 + 계산 헬퍼
# ────────────────────────────────────────────────────────────────

@st.cache_data(ttl=3600, show_spinner=False)
def _fetch_div_detail(ticker: str) -> dict:
    """단일 종목 배당 이력 + 다음 일정 — 1시간 캐시."""
    empty = {
        "annual_div": 0.0, "div_yield": 0.0, "last_div": 0.0,
        "ex_date": None, "pay_date": None,
        "hist_divs": pd.Series(dtype=float),
        "by_year": pd.Series(dtype=float),
        "growth": 0.0, "pay_months": [],
    }
    try:
        tk   = yf.Ticker(ticker)
        info = tk.info
        divs = tk.dividends

        annual_div = float(info.get("dividendRate")     or 0)
        div_yield  = float(info.get("dividendYield")    or 0) * 100
        last_div   = float(info.get("lastDividendValue") or 0)

        def _ts(ts):
            try:
                from datetime import date
                return date.fromtimestamp(int(ts)) if ts else None
            except Exception:
                return None

        ex_date  = _ts(info.get("exDividendDate"))
        pay_date = _ts(info.get("dividendDate"))

        by_year = (divs.groupby(divs.index.year).sum()
                   if not divs.empty else pd.Series(dtype=float))

        growth = 0.0
        if len(by_year) >= 2:
            prev = float(by_year.iloc[-2])
            curr = float(by_year.iloc[-1])
            if prev > 0:
                growth = round((curr / prev - 1) * 100, 1)

        # 지급 월 (최근 12개월)
        pay_months: list[int] = []
        if not divs.empty:
            idx = divs.index.tz_localize(None) if divs.index.tz else divs.index
            cutoff = pd.Timestamp.now() - pd.DateOffset(years=1)
            recent = divs[idx >= cutoff]
            if not recent.empty:
                pay_months = sorted(recent.index.month.unique().tolist())

        return {
            "annual_div": annual_div, "div_yield": div_yield, "last_div": last_div,
            "ex_date": ex_date, "pay_date": pay_date,
            "hist_divs": divs, "by_year": by_year,
            "growth": growth, "pay_months": pay_months,
        }
    except Exception:
        return empty


@st.cache_data(ttl=3600, show_spinner=False)
def _fetch_div_batch(tickers: tuple) -> dict:
    """전체 종목 배당 데이터 병렬 조회 — 1시간 캐시."""
    results: dict = {}
    with ThreadPoolExecutor(max_workers=8) as exe:
        futs = {exe.submit(_fetch_div_detail, t): t for t in tickers}
        for fut in as_completed(futs):
            results[futs[fut]] = fut.result()
    return results


def _show_dividend_tab(port_data: list, usd_rate: float) -> None:
    """배당 캘린더 탭 — 실제 yfinance 이력 기반."""
    from datetime import date

    st.markdown("#### 📅 배당 캘린더")
    st.caption("yfinance 실제 배당 이력으로 지급 월·D-Day·YoC·성장률을 추적합니다.")

    tickers = tuple(d["ticker"] for d in port_data)
    qty_map  = {d["ticker"]: d["quantity"]  for d in port_data}
    bp_map   = {d["ticker"]: d["buy_price"] for d in port_data}
    name_map = {d["ticker"]: d["name"]      for d in port_data}

    col_refresh, _ = st.columns([1, 4])
    if col_refresh.button("🔄 배당 데이터 새로고침", key="div_refresh"):
        _fetch_div_batch.clear()
        st.session_state.pop("div_data", None)

    if "div_data" not in st.session_state:
        with st.spinner("배당 이력 수집 중..."):
            st.session_state.div_data = _fetch_div_batch(tickers)

    div_data: dict = st.session_state.div_data
    div_stocks = [t for t in tickers if div_data.get(t, {}).get("annual_div", 0) > 0]

    if not div_stocks:
        st.info("현재 보유 종목 중 배당 정보가 있는 종목이 없습니다.")
        return

    today = date.today()

    # ── KPI 카드 ─────────────────────────────────────────────────
    total_annual = sum(
        div_data[t]["annual_div"] * qty_map[t] * (1.0 if is_korean_ticker(t) else usd_rate)
        for t in div_stocks
    )
    total_cv = sum(d["cv"] for d in port_data)
    port_yield = total_annual / total_cv * 100 if total_cv > 0 else 0

    # 가장 빠른 ex-date 찾기
    upcoming = [
        (t, div_data[t]["ex_date"])
        for t in div_stocks
        if div_data[t]["ex_date"] and div_data[t]["ex_date"] >= today
    ]
    upcoming.sort(key=lambda x: x[1])
    next_ticker, next_ex = (upcoming[0] if upcoming else (None, None))
    d_day = (next_ex - today).days if next_ex else None

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("연간 예상 배당 수입 (₩)", f"{total_annual:,.0f}원")
    k2.metric("포트폴리오 배당 수익률",    f"{port_yield:.2f}%")
    k3.metric(
        "다음 배당 기준일 (D-Day)",
        f"D-{d_day}" if d_day is not None else "일정 미확인",
        f"{name_map.get(next_ticker, '')} {next_ex}" if next_ex else "",
    )
    k4.metric("배당 지급 종목",            f"{len(div_stocks)}개")

    st.divider()

    # ── 다가오는 배당 일정 카드 ──────────────────────────────────
    if upcoming:
        st.markdown("##### 🔔 다가오는 배당 기준일 (Ex-Dividend Date)")
        cols = st.columns(min(len(upcoming[:4]), 4))
        for col, (t, ex_dt) in zip(cols, upcoming[:4]):
            dd  = (ex_dt - today).days
            d   = div_data[t]
            pay = d["pay_date"]
            with col.container(border=True):
                st.markdown(f"**{name_map.get(t, t)}**  `{t}`")
                st.markdown(
                    f"<div style='font-size:22px;font-weight:bold;"
                    f"color:{'#e53935' if dd <= 7 else '#1976d2'}'>"
                    f"D-{dd}</div>",
                    unsafe_allow_html=True,
                )
                st.caption(f"기준일: {ex_dt}")
                if pay:
                    st.caption(f"지급일: {pay}")
                st.caption(f"주당 {d['last_div']:.4f}")

        st.divider()

    # ── 12개월 배당 캘린더 ──────────────────────────────────────
    st.markdown("##### 📆 12개월 배당 캘린더 (실제 지급 월 기반)")

    months_kr = ["1월","2월","3월","4월","5월","6월",
                 "7월","8월","9월","10월","11월","12월"]
    fig_cal = go.Figure()

    for t in div_stocks:
        d   = div_data[t]
        qty = qty_map[t]
        rate = 1.0 if is_korean_ticker(t) else usd_rate
        pay_months = d["pay_months"]

        # 지급 월을 모르면 yfinance info annual_div / 4 분기 배분 (fallback)
        if not pay_months:
            pay_months = [3, 6, 9, 12] if not is_korean_ticker(t) else [4]

        per_payment = (d["annual_div"] * qty * rate / len(pay_months)
                       if len(pay_months) > 0 else 0)
        m_arr = np.zeros(12)
        for m in pay_months:
            m_arr[m - 1] = per_payment

        fig_cal.add_trace(go.Bar(
            name=name_map.get(t, t),
            x=months_kr,
            y=m_arr,
            text=[f"{v/10000:.1f}만" if v > 0 else "" for v in m_arr],
            textposition="inside",
            hovertemplate="%{x} — %{fullData.name}<br>예상: %{y:,.0f}원<extra></extra>",
        ))

    fig_cal.update_layout(
        barmode="stack",
        template="plotly_white",
        height=380,
        margin=dict(l=0, r=0, t=10, b=0),
        xaxis_title="예상 지급 월",
        yaxis_title="예상 배당금 (원)",
        legend=dict(orientation="h", y=1.08),
    )
    st.plotly_chart(fig_cal, use_container_width=True)
    st.caption("실제 지급 월은 yfinance 최근 12개월 이력 기준. 데이터 없는 경우 미국 분기/한국 연 1회 가정.")

    st.divider()

    # ── 배당 성장 추이 차트 ──────────────────────────────────────
    st.markdown("##### 📈 연도별 배당금 성장 추이")
    fig_yr = go.Figure()
    has_history = False
    for t in div_stocks:
        by_year = div_data[t]["by_year"]
        if len(by_year) < 2:
            continue
        has_history = True
        fig_yr.add_trace(go.Scatter(
            x=by_year.index.astype(str),
            y=by_year.values,
            name=name_map.get(t, t),
            mode="lines+markers",
            marker=dict(size=7),
        ))
    if has_history:
        fig_yr.update_layout(
            template="plotly_white", height=280,
            margin=dict(l=0, r=0, t=10, b=0),
            yaxis_title="연간 배당금 합계 (주당)",
            hovermode="x unified",
            legend=dict(orientation="h", y=1.1),
        )
        st.plotly_chart(fig_yr, use_container_width=True)
    else:
        st.caption("배당 성장 이력이 충분하지 않습니다.")

    st.divider()

    # ── 종목별 상세 테이블 ───────────────────────────────────────
    st.markdown("##### 📋 종목별 배당 상세")
    rows = []
    for t in div_stocks:
        d    = div_data[t]
        qty  = qty_map[t]
        bp   = bp_map[t]
        rate = 1.0 if is_korean_ticker(t) else usd_rate
        yoc  = (d["annual_div"] / bp * 100) if bp > 0 else 0
        annual_krw = d["annual_div"] * qty * rate
        dd_str = (f"D-{(d['ex_date'] - today).days}"
                  if d["ex_date"] and d["ex_date"] >= today else "확인필요")
        growth_str = (f"{d['growth']:+.1f}%" if d["growth"] != 0 else "-")
        rows.append({
            "종목":        name_map.get(t, t),
            "티커":        t,
            "기준일(Ex)":  str(d["ex_date"]) if d["ex_date"] else "-",
            "지급일":      str(d["pay_date"]) if d["pay_date"] else "-",
            "D-Day":       dd_str,
            "배당수익률":  f"{d['div_yield']:.2f}%",
            "YoC":         f"{yoc:.2f}%",
            "YoY 성장률":  growth_str,
            "연간 예상(₩)": f"{annual_krw:,.0f}원",
        })

    rows.sort(key=lambda x: x["D-Day"])

    def _style_div(styler):
        styler.applymap(
            lambda v: "color:#e53935;font-weight:bold"
            if isinstance(v, str) and v.startswith("D-") and
               v != "D-Day" and int(v[2:]) <= 14 else "",
            subset=["D-Day"],
        )
        return styler

    st.dataframe(
        _style_div(pd.DataFrame(rows).style),
        use_container_width=True,
        hide_index=True,
    )


@st.cache_data(ttl=600, show_spinner=False)
def _port_scan_signals(tickers: tuple) -> dict:
    """포트폴리오 종목 기술 신호 병렬 조회 (10분 캐시)."""
    def _one(t: str):
        try:
            df = yf.download(t, period="1y", progress=False, auto_adjust=True)
            if df.empty or len(df) < 60:
                return t, None
            if isinstance(df.columns, pd.MultiIndex):
                c = df["Close"][t].dropna()
                v = df["Volume"][t].dropna()
            else:
                c = df["Close"].dropna()
                v = df["Volume"].dropna()
            sig = get_trading_signals(c, volumes=v)
            return t, {
                "status": sig["status"],
                "score":  sig.get("final_score", sig.get("score", 0)),
                "rsi":    sig.get("rsi", 0),
            }
        except Exception:
            return t, None

    results: dict = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(_one, t): t for t in tickers}
        for f in as_completed(futs):
            t, val = f.result()
            results[t] = val
    return results


def _render_attention_section(port_data: list) -> None:
    """주목 종목 섹션 — 즉시 알림 + 선택적 신호 스캔."""
    # ── 즉시 알림 (port_data 기반, 추가 API 없음) ───────────────
    items: list[dict] = []

    for d in port_data:
        t    = d["ticker"]
        name = d["name"]
        roi  = d["roi"]
        cp   = d["cur_p"]
        tp   = d["tar_p"]
        ut   = d.get("user_target", 0)
        sl   = d.get("stop_loss", 0)

        # 개인 목표가 달성 (우선순위 최상)
        if ut > 0 and cp >= ut:
            items.append({
                "ticker": t, "name": name,
                "icon": "🏆", "category": "목표가 달성",
                "detail": f"개인 목표 {format_price(ut, t)} 달성 (수익 {roi:+.1f}%)",
                "bg": "#e8f5e9", "border": "#2e7d32",
                "tip": "매도 실행 또는 목표가 상향 검토",
            })
        elif ut > 0 and cp >= ut * 0.90:
            items.append({
                "ticker": t, "name": name,
                "icon": "🎯", "category": "목표가 근접",
                "detail": f"개인 목표 {format_price(ut, t)}의 {cp/ut*100:.0f}% 도달",
                "bg": "#f3e5f5", "border": "#6a1b9a",
                "tip": "매도 전략 점검 권장",
            })
        elif tp > 0 and cp >= tp:
            items.append({
                "ticker": t, "name": name,
                "icon": "🏆", "category": "목표가 달성",
                "detail": f"애널 목표 {format_price(tp, t)} 달성 (수익 {roi:+.1f}%)",
                "bg": "#e8f5e9", "border": "#2e7d32",
                "tip": "수익 실현 타이밍 검토",
            })
        elif tp > 0 and cp >= tp * 0.90:
            items.append({
                "ticker": t, "name": name,
                "icon": "🎯", "category": "목표가 근접",
                "detail": f"애널 목표가의 {cp/tp*100:.0f}% 도달 ({format_price(tp, t)})",
                "bg": "#f3e5f5", "border": "#6a1b9a",
                "tip": "매도 전략 점검 권장",
            })

        # 개인 손절가 이탈/근접
        if sl > 0:
            if cp <= sl:
                items.append({
                    "ticker": t, "name": name,
                    "icon": "🛑", "category": "손절가 이탈",
                    "detail": f"현재 {format_price(cp, t)} ≤ 손절가 {format_price(sl, t)}",
                    "bg": "#ffebee", "border": "#b71c1c",
                    "tip": "즉시 매도 검토 — 설정한 손절 기준 초과",
                })
            elif cp <= sl * 1.05:
                items.append({
                    "ticker": t, "name": name,
                    "icon": "⚠️", "category": "손절가 근접",
                    "detail": f"손절가 {format_price(sl, t)} 근접 ({(cp/sl-1)*100:+.1f}%)",
                    "bg": "#fff3e0", "border": "#e65100",
                    "tip": "리스크 관리 점검",
                })

        if roi >= 25:
            items.append({
                "ticker": t, "name": name,
                "icon": "💰", "category": "수익 실현 검토",
                "detail": f"수익률 {roi:+.1f}% — 부분 매도 고려",
                "bg": "#fff9c4", "border": "#f57f17",
                "tip": "비중 축소 검토",
            })
        elif roi <= -10 and sl == 0:
            items.append({
                "ticker": t, "name": name,
                "icon": "🔴", "category": "손실 경고",
                "detail": f"수익률 {roi:+.1f}% — 손절 기준 확인",
                "bg": "#ffebee", "border": "#c62828",
                "tip": "리스크 관리 필요",
            })

    # ── 기술 신호 (버튼 클릭 시 스캔) ──────────────────────────
    tickers_tuple = tuple(sorted(d["ticker"] for d in port_data))
    sig_key = "port_sig_data"

    cb1, cb2, cb3 = st.columns([2, 1, 3])
    with cb1:
        if st.button("🔍 기술 신호 스캔", use_container_width=True, key="attn_scan",
                     help="보유 종목의 매수/매도 신호를 분석합니다 (약 20~40초)"):
            _port_scan_signals.clear()
            with st.spinner(f"📡 {len(port_data)}개 종목 신호 분석 중..."):
                st.session_state[sig_key] = _port_scan_signals(tickers_tuple)
    with cb2:
        if st.button("초기화", use_container_width=True, key="attn_clr"):
            st.session_state.pop(sig_key, None)
            st.rerun()

    sig_data: dict = st.session_state.get(sig_key, {})
    if sig_data:
        name_map = {d["ticker"]: d["name"] for d in port_data}
        for t, s in sig_data.items():
            if s is None:
                continue
            score = s["score"]
            if score >= 5:
                items.append({
                    "ticker": t, "name": name_map.get(t, t),
                    "icon": "📈", "category": "매수 신호",
                    "detail": f"기술 점수 {score:+} | RSI {s['rsi']:.0f} | {s['status']}",
                    "bg": "#e8f5e9", "border": "#1b5e20",
                    "tip": "추가 매수 검토",
                })
            elif score <= -3:
                items.append({
                    "ticker": t, "name": name_map.get(t, t),
                    "icon": "📉", "category": "매도 신호",
                    "detail": f"기술 점수 {score:+} | RSI {s['rsi']:.0f} | {s['status']}",
                    "bg": "#ffebee", "border": "#b71c1c",
                    "tip": "비중 축소 또는 매도 검토",
                })

    # ── 렌더링 ───────────────────────────────────────────────────
    if not items:
        st.success("✅ 현재 특이사항 없음 — 모든 종목이 정상 범위입니다.")
        return

    # 중복 ticker는 category 우선순위로 deduplicate (목표가달성 > 수익 > 손실 > 신호)
    seen: set[str] = set()
    deduped: list[dict] = []
    priority = ["목표가 달성", "목표가 근접", "수익 실현 검토", "손실 경고", "매수 신호", "매도 신호"]
    items_sorted = sorted(items, key=lambda x: priority.index(x["category"]) if x["category"] in priority else 99)
    for item in items_sorted:
        key = f"{item['ticker']}_{item['category']}"
        if key not in seen:
            seen.add(key)
            deduped.append(item)

    ncols = min(len(deduped), 3)
    rows  = [deduped[i:i+ncols] for i in range(0, len(deduped), ncols)]
    for row in rows:
        cols = st.columns(ncols)
        for col, item in zip(cols, row):
            with col.container(border=False):
                col.markdown(
                    f"<div style='background:{item['bg']};border-left:4px solid {item['border']};"
                    f"border-radius:8px;padding:10px 14px;margin-bottom:4px'>"
                    f"<div style='font-size:12px;color:#555;margin-bottom:2px'>"
                    f"{item['icon']} <b>{item['category']}</b></div>"
                    f"<div style='font-weight:bold'>{item['name']} <code style='font-size:11px'>"
                    f"{item['ticker']}</code></div>"
                    f"<div style='font-size:12px;color:#333;margin-top:3px'>{item['detail']}</div>"
                    f"<div style='font-size:11px;color:#777;margin-top:2px'>{item['tip']}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
                if col.button(
                    "분석하기", key=f"attn_go_{item['ticker']}_{item['category'][:2]}",
                    use_container_width=True,
                ):
                    st.session_state.ticker_name = item["ticker"]
                    perform_stock_load(item["ticker"])
                    st.session_state.active_tab = "📊 주가 분석"
                    st.rerun()


def invalidate_portfolio_cache():
    """거래/수정/추가 후 캐시를 즉시 무효화.
    다음 페이지 로드 시 yfinance에서 최신 데이터를 다시 가져온다."""
    fetch_single_ticker_info.clear()
    get_cached_exchange_rate.clear()


# ────────────────────────────────────────────────────────────────
# ② 트레이딩 다이얼로그
# ────────────────────────────────────────────────────────────────

@st.dialog("💸 주식 트레이딩 및 정보 수정", width="medium")
def show_trade_dialog(ticker, name, current_price, buy_price, quantity, rate, portfolio, assets):
    st.subheader(f"🔄 {name} 거래")
    mode = st.tabs(["➕ 추가 매수", "➖ 매도 실행", "⚙️ 정보 수정", "🎯 목표설정"])

    cash_deposit = assets['cash'][0]['amount']
    st.caption(f"현재 예수금: {cash_deposit:,.0f}원")

    with mode[0]:
        with st.form(f"buy_f_{ticker}"):
            p = st.number_input("매수 가격", value=float(current_price))
            q = st.number_input("매수 수량", min_value=1, value=1)
            if st.form_submit_button("매수 완료 (예수금 차감)", use_container_width=True):
                cost = p * q * rate
                if cash_deposit >= cost:
                    new_qty = quantity + q
                    new_avg = (buy_price * quantity + p * q) / new_qty
                    existing = portfolio.get(ticker, {})
                    portfolio[ticker] = {
                        **existing,
                        "buy_price": new_avg,
                        "quantity":  new_qty,
                    }
                    assets['cash'][0]['amount'] -= cost
                    save_portfolio(portfolio)
                    save_assets(assets)
                    invalidate_portfolio_cache()
                    st.rerun()
                else:
                    st.error("예수금이 부족합니다.")

    with mode[1]:
        with st.form(f"sell_f_{ticker}"):
            p = st.number_input("매도 가격", value=float(current_price))
            q = st.number_input("매도 수량", min_value=1, max_value=int(quantity), value=1)
            if st.form_submit_button("매도 완료 (예수금 입금)", use_container_width=True):
                gain = p * q * rate
                portfolio[ticker]['quantity'] -= q
                if portfolio[ticker]['quantity'] <= 0:
                    del portfolio[ticker]
                assets['cash'][0]['amount'] += gain
                save_portfolio(portfolio)
                save_assets(assets)
                invalidate_portfolio_cache()
                st.rerun()

    with mode[2]:
        with st.form(f"edit_f_{ticker}"):
            st.info("실제 거래 없이 기록된 평단가와 수량만 강제 수정합니다.")
            new_p = st.number_input("평단가 수정", value=float(buy_price))
            new_q = st.number_input("수량 수정", value=float(quantity))
            if st.form_submit_button("기록 업데이트", use_container_width=True):
                existing = portfolio.get(ticker, {})
                portfolio[ticker] = {**existing, "buy_price": new_p, "quantity": new_q}
                save_portfolio(portfolio)
                invalidate_portfolio_cache()
                st.rerun()

    with mode[3]:
        st.caption("개인 목표가와 손절가를 설정합니다. 도달 시 주목 종목 섹션에서 알림이 표시됩니다.")
        existing = portfolio.get(ticker, {})
        cur_sl   = float(existing.get("stop_loss")   or 0)
        cur_ut   = float(existing.get("user_target") or 0)

        # 참고 가이드
        suggested_sl = round(buy_price * 0.92, 4)
        suggested_ut = round(buy_price * 1.20, 4)
        st.info(
            f"📌 참고 — 평단가 기준 손절 -8%: **{format_price(suggested_sl, ticker)}** "
            f"| 목표 +20%: **{format_price(suggested_ut, ticker)}**"
        )

        with st.form(f"goal_f_{ticker}"):
            new_sl = st.number_input(
                "🛑 손절가 (0 = 미설정)",
                value=cur_sl if cur_sl > 0 else suggested_sl,
                step=float(max(0.01, buy_price * 0.001)),
                help="현재가가 이 가격 이하로 내려가면 주목 종목에 경고 표시",
            )
            new_ut = st.number_input(
                "🎯 개인 목표가 (0 = 미설정)",
                value=cur_ut if cur_ut > 0 else suggested_ut,
                step=float(max(0.01, buy_price * 0.001)),
                help="현재가가 이 가격 이상이면 주목 종목에 달성 표시",
            )
            cl1, cl2 = st.columns(2)
            if cl1.form_submit_button("✅ 저장", use_container_width=True, type="primary"):
                portfolio[ticker] = {
                    **existing,
                    "stop_loss":   round(new_sl, 4) if new_sl > 0 else None,
                    "user_target": round(new_ut, 4) if new_ut > 0 else None,
                }
                save_portfolio(portfolio)
                invalidate_portfolio_cache()
                st.success("저장됐습니다.")
                st.rerun()
            if cl2.form_submit_button("🗑️ 초기화", use_container_width=True):
                portfolio[ticker] = {**existing, "stop_loss": None, "user_target": None}
                save_portfolio(portfolio)
                invalidate_portfolio_cache()
                st.rerun()


# ────────────────────────────────────────────────────────────────
# ③ 메인 페이지
# ────────────────────────────────────────────────────────────────

def portfolio_management_page():
    st.title("💼 내 포트폴리오 대시보드")

    # ── 데이터 로드 ───────────────────────────────────────
    portfolio = load_portfolio()
    assets    = load_assets()
    if not assets.get('cash'):
        assets['cash'] = [{"name": "기본 예수금", "amount": 0, "notes": "주식 거래용", "category": "기타"}]
    cash_deposit = assets['cash'][0]['amount']

    # ── [상단] 예수금 카드 + 캐시 컨트롤 ─────────────────
    c1, c2 = st.columns([2, 1])
    with c1.container(border=True):
        sc1, sc2 = st.columns([1.5, 1])
        sc1.markdown(
            f"<p style='color:gray; margin-bottom:0;'>가용 예수금</p>"
            f"<h2 style='margin-top:0;'>{cash_deposit:,.0f}원</h2>",
            unsafe_allow_html=True,
        )
        with sc2.expander("💰 입출금 관리"):
            amt = st.number_input("금액", step=10000, key="dep_input")
            if st.button("입금", key="in_btn", use_container_width=True):
                assets['cash'][0]['amount'] += amt
                save_assets(assets)
                st.rerun()
            if st.button("출금", key="out_btn", use_container_width=True):
                if cash_deposit >= amt:
                    assets['cash'][0]['amount'] -= amt
                    save_assets(assets)
                    st.rerun()
                else:
                    st.error("잔액 부족")

    with c2.container(border=True):
        st.markdown(
            "<p style='color:gray; margin-bottom:4px; font-size:13px;'>시장 데이터 캐시</p>",
            unsafe_allow_html=True,
        )
        st.caption("주가·환율은 5분간 캐싱됩니다.\n실시간 갱신이 필요하면 새로고침하세요.")
        if st.button("🔄 데이터 새로고침", use_container_width=True):
            invalidate_portfolio_cache()
            st.toast("캐시를 초기화했습니다. 최신 데이터를 불러옵니다.", icon="✅")
            st.rerun()

    # ── 종목 추가 ──────────────────────────────────────────
    with st.expander("➕ 새 종목 추가"):
        q = st.text_input("회사명 또는 티커 검색")
        if q:
            res = search_tickers(q)
            if res:
                sel    = st.selectbox("결과 선택", res)
                ticker = sel.split('(')[-1].strip(')')
                cc1, cc2 = st.columns(2)
                p   = cc1.number_input("매수단가")
                qty = cc2.number_input("수량")
                if st.button("포트폴리오 추가"):
                    portfolio[ticker] = {"buy_price": p, "quantity": qty}
                    save_portfolio(portfolio)
                    invalidate_portfolio_cache()    # 새 종목 추가 시 캐시 무효화
                    st.success("추가됨!")
                    st.rerun()

    if not portfolio:
        st.info("보유 중인 주식이 없습니다.")
        return

    # ── ③ 병렬 데이터 집계 ────────────────────────────────
    with st.spinner("📡 시장 데이터 분석 중..."):
        usd_rate  = fetch_usd_rate()                              # 캐싱된 환율 재사용
        port_data = fetch_portfolio_data_parallel(portfolio, usd_rate)  # 병렬 조회

    if not port_data:
        st.warning("시장 데이터를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.")
        return

    total_buy_val  = sum(d['bv'] for d in port_data)
    total_curr_val = sum(d['cv'] for d in port_data)
    total_profit   = total_curr_val - total_buy_val
    total_roi      = (total_profit / total_buy_val * 100) if total_buy_val > 0 else 0

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("총 매수", f"{total_buy_val:,.0f}원")
    m2.metric("총 평가", f"{total_curr_val:,.0f}원", f"{total_profit:+,.0f}원")
    roi_color = "#e63946" if total_roi >= 0 else "#1d6fe8"
    m3.markdown(
        f"<div style='font-size:13px;color:gray'>수익률</div>"
        f"<div style='font-size:24px;font-weight:bold;color:{roi_color}'>{total_roi:+.2f}%</div>",
        unsafe_allow_html=True,
    )
    m4.metric("총 자산", f"{total_curr_val + cash_deposit:,.0f}원")

    st.divider()

    # ── 주목 종목 섹션 ────────────────────────────────────
    with st.container(border=True):
        st.markdown("#### 🔔 주목 종목")
        st.caption("목표가 근접·수익 실현·손실 경고를 즉시 확인합니다. 신호 스캔으로 기술적 매수/매도 신호도 조회할 수 있습니다.")
        _render_attention_section(port_data)

    st.divider()

    # ── 메인 탭 (4개) ────────────────────────────────────
    port_tabs = st.tabs(["📊 보유 현황", "🧠 분석", "📅 배당금", "🤖 AI 전략", "📰 뉴스"])

    # ── 탭 0: 보유 현황 ───────────────────────────────────
    with port_tabs[0]:
        # 요약 차트
        ch1, ch2 = st.columns(2)
        with ch1:
            st.markdown("##### 📌 평가금액 비중")
            st.plotly_chart(
                go.Figure(go.Pie(
                    labels=[d['name'] for d in port_data],
                    values=[d['cv']   for d in port_data],
                    hole=0.45,
                    textinfo="percent+label",
                    textfont_size=11,
                )).update_layout(
                    height=280, margin=dict(t=10, b=0, l=0, r=0), showlegend=False,
                ),
                use_container_width=True,
            )
        with ch2:
            st.markdown("##### 📊 종목별 수익률")
            bar_colors = ["#e63946" if d['roi'] >= 0 else "#1d6fe8" for d in port_data]
            st.plotly_chart(
                go.Figure(go.Bar(
                    x=[d['name'] for d in port_data],
                    y=[d['roi']  for d in port_data],
                    marker_color=bar_colors,
                    text=[f"{d['roi']:+.1f}%" for d in port_data],
                    textposition="outside",
                )).update_layout(
                    height=280, margin=dict(t=10, b=0, l=0, r=0),
                    yaxis_title="수익률(%)", showlegend=False,
                ),
                use_container_width=True,
            )

        st.divider()
        st.markdown("#### 🗂️ 종목별 보유 현황 및 거래")
        cols_per_row = 3
        for i in range(0, len(port_data), cols_per_row):
            row_items = port_data[i:i + cols_per_row]
            cols = st.columns(cols_per_row)
            for col, d in zip(cols, row_items):
                t      = d['ticker']
                color  = "#e63946" if d['roi'] >= 0 else "#1d6fe8"
                profit = d['cv'] - d['bv']
                with col.container(border=True):
                    st.markdown(
                        f"**{d['name']}** `{t}`"
                        f"<span style='float:right;color:{color};font-weight:bold'>{d['roi']:+.2f}%</span>",
                        unsafe_allow_html=True,
                    )
                    st.caption(f"📂 {d['sector']}")
                    st.divider()
                    r_c1, r_c2 = st.columns(2)
                    r_c1.metric("현재가",  format_price(d['cur_p'],    t))
                    r_c2.metric("평단가",  format_price(d['buy_price'], t), f"{d['quantity']:,}주")
                    e_c1, e_c2 = st.columns(2)
                    e_c1.metric("평가금액", f"{d['cv']:,.0f}원")
                    e_c2.metric("손익", f"{profit:+,.0f}원",
                                delta_color="normal" if profit >= 0 else "inverse")
                    if d['tar_p'] > 0 and d['cur_p'] > 0:
                        upside = (d['tar_p'] - d['cur_p']) / d['cur_p'] * 100
                        ratio  = min(1.0, max(0.0, d['cur_p'] / d['tar_p']))
                        st.progress(ratio,
                            text=f"애널 목표 {format_price(d['tar_p'], t)}  여력 {upside:+.1f}%")
                    # 개인 목표가/손절가
                    ut = d.get("user_target", 0)
                    sl = d.get("stop_loss", 0)
                    cp = d["cur_p"]
                    if ut > 0 and cp > 0:
                        ut_ratio = min(1.0, max(0.0, (cp - d["buy_price"]) / (ut - d["buy_price"])
                                       if ut != d["buy_price"] else 1.0))
                        ut_pct   = (cp / ut - 1) * 100
                        bar_text = (f"🏆 목표 달성! {format_price(ut, t)}"
                                    if cp >= ut else
                                    f"🎯 내 목표가 {format_price(ut, t)}  {ut_pct:+.1f}%")
                        st.progress(ut_ratio, text=bar_text)
                    if sl > 0 and cp > 0:
                        if cp <= sl:
                            st.error(f"🛑 손절가 {format_price(sl, t)} 이탈 — 즉시 확인 필요")
                        elif cp <= sl * 1.05:
                            st.warning(f"⚠️ 손절가 {format_price(sl, t)} 근접 ({(cp/sl-1)*100:+.1f}%)")
                    if d['div_yield'] > 0:
                        st.caption(f"💰 배당 {d['div_yield']:.2f}%")
                    b_c1, b_c2, b_c3 = st.columns(3)
                    if b_c1.button("🔍분석", key=f"ana_{t}", use_container_width=True):
                        show_stock_detail_dialog(t)
                    if b_c2.button("📈차트", key=f"cht_{t}", use_container_width=True):
                        st.session_state.ticker_name = t
                        perform_stock_load(t)
                        st.session_state.active_tab = "📊 주가 분석"
                        st.rerun()
                    if b_c3.button("💸거래", key=f"trd_{t}", use_container_width=True, type="primary"):
                        show_trade_dialog(
                            t, d['name'], d['cur_p'], d['buy_price'],
                            d['quantity'], d['rate'], portfolio, assets,
                        )

        st.divider()
        with st.expander("📋 상세 데이터 테이블"):
            st.dataframe(
                pd.DataFrame(port_data)[["ticker", "name", "sector", "buy_price", "quantity", "cur_p", "roi"]],
                use_container_width=True, hide_index=True,
            )

    # ── 탭 1: 분석 (섹터 + 리스크) ───────────────────────
    with port_tabs[1]:
        an1, an2 = st.tabs(["🧩 섹터 분석", "📉 리스크 분석"])

        with an1:
            st.markdown("#### 🧩 섹터 집중도 분석")
            sector_map: dict = {}
            for d in port_data:
                s = d.get("sector", "기타")
                sector_map[s] = sector_map.get(s, 0) + d["cv"]

            sc1, sc2 = st.columns([1, 1])
            with sc1:
                fig_sec = go.Figure(go.Pie(
                    labels=list(sector_map.keys()),
                    values=list(sector_map.values()),
                    hole=0.42,
                    textinfo="percent+label",
                    textfont_size=11,
                ))
                fig_sec.update_layout(height=360, margin=dict(t=10, b=0, l=0, r=0), showlegend=False)
                st.plotly_chart(fig_sec, use_container_width=True)

            with sc2:
                st.markdown("##### 섹터별 수익률")
                sector_roi: dict = {}
                sector_cnt: dict = {}
                for d in port_data:
                    s = d.get("sector", "기타")
                    sector_roi[s] = sector_roi.get(s, 0) + d["roi"]
                    sector_cnt[s] = sector_cnt.get(s, 0) + 1
                avg_roi = {s: sector_roi[s] / sector_cnt[s] for s in sector_roi}

                fig_roi = go.Figure(go.Bar(
                    x=list(avg_roi.keys()),
                    y=list(avg_roi.values()),
                    marker_color=["#e63946" if v >= 0 else "#1d6fe8" for v in avg_roi.values()],
                    text=[f"{v:+.1f}%" for v in avg_roi.values()],
                    textposition="outside",
                ))
                fig_roi.update_layout(
                    height=360, margin=dict(t=10, b=0, l=0, r=0),
                    yaxis_title="평균 수익률(%)", showlegend=False,
                )
                st.plotly_chart(fig_roi, use_container_width=True)

            # HHI 집중도
            total_cv = sum(d["cv"] for d in port_data)
            weights_sec = [v / total_cv for v in sector_map.values()] if total_cv > 0 else []
            hhi = sum(w ** 2 for w in weights_sec) * 10000
            if hhi < 1500:
                hhi_label, hhi_color = "분산 양호", "#2e7d32"
            elif hhi < 2500:
                hhi_label, hhi_color = "집중 보통", "#e65100"
            else:
                hhi_label, hhi_color = "집중 위험", "#c62828"
            st.markdown(
                f"<div style='background:#f5f5f5;border-radius:8px;padding:12px 18px;"
                f"border-left:4px solid {hhi_color}'>"
                f"<span style='font-weight:bold;color:{hhi_color}'>HHI 집중도 지수: {hhi:.0f}</span>"
                f" &nbsp;→ {hhi_label}"
                f"<span style='font-size:11px;color:#888;margin-left:12px'>"
                f"(1500 미만: 분산, 1500~2500: 보통, 2500+: 집중)</span></div>",
                unsafe_allow_html=True,
            )

        with an2:
            _show_risk_tab(port_data)

    # ── 탭 2: 배당금 ─────────────────────────────────────
    with port_tabs[2]:
        _show_dividend_tab(port_data, usd_rate)

    # ── 탭 3: AI 전략 (리밸런싱 + 섹터 진단) ─────────────
    with port_tabs[3]:
        from config import AI_MODEL as _AI_MODEL

        ai1, ai2 = st.tabs(["🔄 AI 리밸런싱", "🧠 AI 섹터 진단"])

        with ai1:
            st.markdown("#### 🚀 AI 수익 극대화 리밸런싱 지침")
            st.caption(f"사용 모델: `{_AI_MODEL}`")
            if st.button("🪄 최적 포트폴리오 교체 전략 생성", use_container_width=True,
                         type="primary", key="rb_run"):
                with st.spinner("🧠 분석 중..."):
                    port_sum  = [
                        {"ticker": d["ticker"], "name": d["name"], "qty": d["quantity"],
                         "avg_price": d["buy_price"], "roi": d["roi"]}
                        for d in port_data
                    ]
                    pool_data = load_candidate_pool()
                    strategy  = generate_rebalance_strategy(
                        _AI_MODEL,
                        json.dumps(port_sum,               ensure_ascii=False),
                        json.dumps(pool_data["pool"][:15], ensure_ascii=False),
                        cash_deposit,
                    )
                    if strategy:
                        from data.ai import save_ai_analysis
                        save_ai_analysis("rebalance", "PORTFOLIO", "AI 리밸런싱", strategy)
                        st.session_state["rb_strategy"] = strategy
            rb_result = st.session_state.get("rb_strategy")
            if rb_result:
                st.markdown(rb_result)

        with ai2:
            st.markdown("#### 🧠 AI 섹터 편중 진단")
            st.caption(f"사용 모델: `{_AI_MODEL}`")
            sector_map2: dict = {}
            for d in port_data:
                s = d.get("sector", "기타")
                sector_map2[s] = sector_map2.get(s, 0) + d["cv"]
            summary = ", ".join([
                f"{k}: {v / total_curr_val * 100:.1f}%"
                for k, v in sector_map2.items()
            ])
            st.info(f"현재 섹터 구성: {summary}")
            if st.button("🪄 AI 섹터 정밀 진단 실행", use_container_width=True,
                         type="primary", key="sec_diag_run"):
                with st.spinner("🧠 분석 중..."):
                    try:
                        from utils import llm as _llm
                        ans_text = _llm.generate(
                            prompt=(
                                f"나는 주식 투자자입니다. 내 포트폴리오 섹터 비중은 다음과 같습니다: {summary}.\n"
                                f"섹터 집중 리스크를 분석하고, 분산 투자 관점에서 구체적인 개선 방향을 "
                                f"한국어 마크다운으로 제안해주세요."
                            ),
                            model=_AI_MODEL,
                        ) or "AI 응답 생성 실패 (LLM 설정을 확인해 주세요)"
                        from data.ai import save_ai_analysis
                        save_ai_analysis("report", "SECTOR", "섹터 정밀 진단", ans_text)
                        st.session_state["sec_diag_result"] = ans_text
                    except Exception as e:
                        st.error(f"오류: {e}")
            sec_result = st.session_state.get("sec_diag_result")
            if sec_result:
                st.markdown(sec_result)

    # ── 탭 4: 뉴스 ───────────────────────────────────────────
    with port_tabs[4]:
        st.markdown("#### 📰 보유 종목 뉴스")
        tickers_tuple = tuple(d["ticker"] for d in port_data)
        if not tickers_tuple:
            st.info("포트폴리오가 비어 있습니다.")
        else:
            st.caption(f"{len(tickers_tuple)}개 보유 종목 최신 뉴스 · 30분 캐시 (yfinance 제공)")

            # 필터 & 새로고침
            col_f, col_r = st.columns([3, 1])
            filter_ticker = col_f.selectbox(
                "종목 필터",
                options=["전체"] + list(tickers_tuple),
                key="news_ticker_filter",
            )
            if col_r.button("🔄 새로고침", use_container_width=True, key="news_refresh"):
                fetch_multi_news.clear()
                st.rerun()

            with st.spinner("뉴스 로딩 중..."):
                news_items = fetch_multi_news(tickers_tuple, max_per_ticker=5, max_total=40)

            if filter_ticker != "전체":
                news_items = [n for n in news_items if n.get("_ticker") == filter_ticker]

            if not news_items:
                st.info("관련 뉴스를 찾을 수 없습니다.")
            else:
                st.caption(f"총 {len(news_items)}건")
                for item in news_items:
                    render_news_card(item, show_ticker=True)

    # ────────────────────────────────────────────────────────────────
    # ⑤ 엑셀 양방향 동기화 섹션 (기존 코드 미수정, 페이지 하단 추가)
    # ────────────────────────────────────────────────────────────────
    st.divider()
    with st.container(border=True):
        st.markdown("#### 📊 엑셀 양방향 동기화")
        st.caption(
            "포트폴리오를 엑셀로 가져오거나 내보낼 수 있습니다. "
            f"환율 기준: 1$ = {1380:,}원 (포트폴리오_입력양식.xlsx)"
        )

        sync_col1, sync_col2, sync_col3 = st.columns(3)

        # ── 왼쪽: 엑셀 → 포트폴리오 가져오기 ────────────────────────
        with sync_col1:
            st.markdown("##### 📥 엑셀에서 가져오기")
            uploaded_file = st.file_uploader(
                "엑셀 파일 업로드",
                type=["xlsx"],
                key="excel_upload",
                help="포트폴리오_입력양식.xlsx 형식의 파일을 업로드하세요.",
            )
            if st.button(
                "📂 포트폴리오에 반영",
                use_container_width=True,
                key="excel_import_btn",
                disabled=uploaded_file is None,
            ):
                try:
                    from utils.excel_sync import import_from_excel, save_to_portfolio_json

                    with st.spinner("엑셀 데이터 읽는 중..."):
                        imported = import_from_excel(uploaded_file)

                    if not imported:
                        st.warning("가져올 데이터가 없습니다. 엑셀 시트를 확인해 주세요.")
                    else:
                        backup = save_to_portfolio_json(imported)
                        msg = f"✅ {len(imported)}개 종목을 포트폴리오에 반영했습니다."
                        if backup:
                            msg += f"\n💾 기존 파일 백업: `{backup}`"
                        st.success(msg)
                        invalidate_portfolio_cache()
                        st.rerun()
                except Exception as e:
                    st.error(f"가져오기 실패: {e}")

        # ── 가운데: 현재가 갱신 ───────────────────────────────────────
        with sync_col2:
            st.markdown("##### 🔄 현재가 갱신")
            st.caption("yfinance로 전체 종목 현재가를 조회합니다.")
            if st.button(
                "📡 현재가 갱신",
                use_container_width=True,
                key="price_refresh_btn",
                type="primary",
            ):
                try:
                    from utils.excel_sync import refresh_current_prices

                    with st.spinner(f"{len(portfolio)}개 종목 현재가 조회 중..."):
                        prices = refresh_current_prices(portfolio)

                    st.session_state["excel_sync_prices"] = prices
                    success_cnt = sum(1 for p in prices.values() if p > 0)
                    st.success(f"✅ {success_cnt}/{len(prices)}개 종목 현재가 조회 완료")
                except Exception as e:
                    st.error(f"현재가 갱신 실패: {e}")

            # 갱신된 현재가 표시
            cached_prices = st.session_state.get("excel_sync_prices")
            if cached_prices:
                rows_price = []
                for t, p in cached_prices.items():
                    if p and p > 0:
                        rows_price.append({"티커": t, "현재가": p})
                if rows_price:
                    import pandas as _pd
                    st.dataframe(
                        _pd.DataFrame(rows_price),
                        use_container_width=True,
                        hide_index=True,
                        height=200,
                    )

        # ── 오른쪽: 포트폴리오 → 엑셀 내보내기 ─────────────────────
        with sync_col3:
            st.markdown("##### 📤 엑셀로 내보내기")
            st.caption("현재 포트폴리오를 엑셀 파일로 다운로드합니다. yfinance 현재가 자동 반영.")
            if st.button(
                "⚙️ 엑셀 파일 생성",
                use_container_width=True,
                key="excel_export_gen_btn",
            ):
                try:
                    from utils.excel_sync import export_to_excel

                    with st.spinner("엑셀 파일 생성 중 (yfinance 현재가 조회)..."):
                        excel_bytes = export_to_excel(portfolio)

                    st.session_state["excel_export_bytes"] = excel_bytes
                    st.success("✅ 엑셀 파일이 준비됐습니다. 아래 버튼으로 다운로드하세요.")
                except Exception as e:
                    st.error(f"엑셀 내보내기 실패: {e}")

            excel_ready = st.session_state.get("excel_export_bytes")
            if excel_ready:
                fname = f"포트폴리오_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
                st.download_button(
                    label="⬇️ 엑셀 다운로드",
                    data=excel_ready,
                    file_name=fname,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                    key="excel_download_btn",
                )
