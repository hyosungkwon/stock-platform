"""
backtest_page.py — 전략 백테스팅 엔진

기존 기술적 지표(RSI·MACD·볼린저밴드·MA 크로스)를 과거 데이터에 벡터화 적용하여
신호 기반 트레이딩 전략의 과거 성과를 검증합니다.

- Buy & Hold 대비 전략 수익률 비교
- 승률·MDD·CAGR·샤프 비율 자동 계산
- 거래별 손익 테이블 및 수익률 분포
"""
import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import plotly.graph_objects as go
import plotly.express as px

from utils.indicators import (
    calculate_rsi, calculate_macd, calculate_bollinger_bands,
    RSI_PERIOD, MACD_SLOW, MACD_FAST, MACD_SMOOTH, BB_WINDOW,
    VOLUME_SURGE_THRESHOLD,
)
from utils.stock import is_korean_ticker


# ─── 데이터 로더 ─────────────────────────────────────────────────

@st.cache_data(ttl=3600, show_spinner=False)
def _load_data(ticker: str, period: str) -> pd.DataFrame:
    df = yf.download(ticker, period=period, progress=False)
    if df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        close  = df["Close"][ticker]
        volume = df["Volume"][ticker]
    else:
        close  = df["Close"]
        volume = df["Volume"]
    return pd.DataFrame({"close": close, "volume": volume}).dropna()


# ─── 신호 계산 (벡터화) ──────────────────────────────────────────

def _compute_signals(df: pd.DataFrame, rsi_buy: int, rsi_sell: int,
                     use_macd: bool, use_bb: bool, use_ma: bool,
                     require_volume: bool) -> pd.DataFrame:
    p  = df["close"]
    v  = df["volume"]

    rsi = calculate_rsi(p)

    macd_line, sig_line, _ = calculate_macd(p)
    ma_cross_up = (macd_line > sig_line) & (macd_line.shift(1) <= sig_line.shift(1))
    ma_cross_dn = (macd_line < sig_line) & (macd_line.shift(1) >= sig_line.shift(1))

    bb_upper, _, bb_lower = calculate_bollinger_bands(p)

    ma5  = p.rolling(5).mean()
    ma20 = p.rolling(20).mean()
    golden = (ma5 > ma20) & (ma5.shift(1) <= ma20.shift(1))
    dead   = (ma5 < ma20) & (ma5.shift(1) >= ma20.shift(1))

    vol_surge = v > (v.rolling(20).mean() * VOLUME_SURGE_THRESHOLD)

    # ── 매수 조건 (OR 조합) ──────────────────────────────────────
    buy = rsi < rsi_buy
    if use_macd: buy = buy | ma_cross_up
    if use_bb:   buy = buy | (p < bb_lower)
    if use_ma:   buy = buy | golden
    if require_volume: buy = buy & vol_surge

    # ── 매도 조건 (OR 조합) ──────────────────────────────────────
    sell = rsi > rsi_sell
    if use_macd: sell = sell | ma_cross_dn
    if use_bb:   sell = sell | (p > bb_upper)
    if use_ma:   sell = sell | dead

    out = df.copy()
    out["rsi"]        = rsi
    out["macd"]       = macd_line
    out["bb_upper"]   = bb_upper
    out["bb_lower"]   = bb_lower
    out["ma5"]        = ma5
    out["ma20"]       = ma20
    out["buy_signal"]  = buy.fillna(False)
    out["sell_signal"] = sell.fillna(False)
    return out


# ─── 백테스트 시뮬레이터 ─────────────────────────────────────────

def _run_backtest(df: pd.DataFrame, capital: float,
                  stop_loss: float, take_profit: float,
                  max_hold: int) -> dict:
    prices  = df["close"].values
    dates   = df.index
    buys    = df["buy_signal"].values
    sells   = df["sell_signal"].values

    cash        = capital
    position    = 0.0
    entry_price = 0.0
    entry_idx   = -1

    equity_curve: list[dict] = []
    trades:       list[dict] = []

    for i, (price, date) in enumerate(zip(prices, dates)):
        if position == 0:
            if buys[i] and cash > 0:
                position    = cash / price
                entry_price = price
                entry_idx   = i
                cash        = 0.0
        else:
            pnl_pct   = (price / entry_price - 1) * 100
            hold_days = i - entry_idx

            if (sells[i]
                    or pnl_pct <= -stop_loss
                    or pnl_pct >= take_profit
                    or hold_days >= max_hold):

                if pnl_pct <= -stop_loss:       reason = "손절"
                elif pnl_pct >= take_profit:    reason = "익절"
                elif hold_days >= max_hold:     reason = f"기간만료({max_hold}일)"
                else:                           reason = "신호"

                cash = position * price
                trades.append({
                    "매수일":    dates[entry_idx].strftime("%Y-%m-%d"),
                    "매도일":    date.strftime("%Y-%m-%d"),
                    "매수가":    round(entry_price, 2),
                    "매도가":    round(price, 2),
                    "수익률(%)": round(pnl_pct, 2),
                    "손익(₩/$)": round(cash - position * entry_price, 0),
                    "청산":      reason,
                    "보유일":    hold_days,
                })
                position = 0.0

        equity_curve.append({"date": date, "equity": cash + position * price})

    # 기간 종료 시 미청산 포지션 처리
    if position > 0:
        price = prices[-1]
        pnl   = (price / entry_price - 1) * 100
        cash  = position * price
        trades.append({
            "매수일":    dates[entry_idx].strftime("%Y-%m-%d"),
            "매도일":    dates[-1].strftime("%Y-%m-%d"),
            "매수가":    round(entry_price, 2),
            "매도가":    round(price, 2),
            "수익률(%)": round(pnl, 2),
            "손익(₩/$)": round(cash - position * entry_price, 0),
            "청산":      "기간종료",
            "보유일":    len(prices) - 1 - entry_idx,
        })

    equity_df = pd.DataFrame(equity_curve).set_index("date")
    trades_df = pd.DataFrame(trades) if trades else pd.DataFrame()

    total_return = (cash / capital - 1) * 100
    n_years      = max(len(equity_df) / 252, 0.01)
    cagr         = ((cash / capital) ** (1 / n_years) - 1) * 100

    rolling_max = equity_df["equity"].cummax()
    drawdown    = (equity_df["equity"] - rolling_max) / rolling_max * 100
    mdd         = float(drawdown.min())

    daily_ret = equity_df["equity"].pct_change().dropna()
    sharpe    = (daily_ret.mean() / daily_ret.std() * np.sqrt(252)
                 if daily_ret.std() > 0 else 0.0)

    if not trades_df.empty:
        rets        = trades_df["수익률(%)"]
        wins        = rets[rets > 0]
        losses      = rets[rets <= 0]
        win_rate    = len(wins) / len(rets) * 100
        avg_win     = float(wins.mean())  if len(wins) > 0  else 0.0
        avg_loss    = float(losses.mean()) if len(losses) > 0 else 0.0
        pf_denom    = abs(losses.sum())
        profit_factor = (wins.sum() / pf_denom) if pf_denom > 0 else float("inf")
    else:
        win_rate = avg_win = avg_loss = profit_factor = 0.0

    return {
        "final_capital": cash,
        "total_return":  total_return,
        "cagr":          cagr,
        "mdd":           mdd,
        "sharpe":        sharpe,
        "win_rate":      win_rate,
        "avg_win":       avg_win,
        "avg_loss":      avg_loss,
        "profit_factor": profit_factor,
        "n_trades":      len(trades_df),
        "equity_df":     equity_df,
        "drawdown":      drawdown,
        "trades_df":     trades_df,
    }


# ─── 페이지 ──────────────────────────────────────────────────────

def backtest_page():
    st.title("📉 전략 백테스팅 엔진")
    st.caption("RSI·MACD·볼린저밴드·MA 크로스를 과거 데이터에 적용해 전략 성과를 검증합니다.")

    # ── 설정 패널 ───────────────────────────────────────────────
    with st.expander("⚙️ 백테스트 설정", expanded=True):
        r1c1, r1c2, r1c3 = st.columns(3)

        with r1c1:
            st.markdown("**📌 종목 및 기간**")
            ticker = st.text_input(
                "종목 티커",
                value=st.session_state.get("ticker_name", "AAPL"),
            ).upper().strip()
            period = st.selectbox("데이터 기간", ["2y", "3y", "5y"])
            capital = st.number_input(
                "초기 자본",
                value=10_000_000,
                step=1_000_000,
                help="한국 종목은 원화, 미국 종목은 달러 단위",
            )

        with r1c2:
            st.markdown("**📈 매수 신호 조건 (OR 조합)**")
            rsi_buy = st.slider("RSI 매수 임계값 (이하 시 신호)", 15, 50, 30)
            use_macd = st.checkbox("MACD 골든크로스", value=True)
            use_bb   = st.checkbox("볼린저 하단 터치", value=True)
            use_ma   = st.checkbox("MA(5/20) 골든크로스", value=False)
            req_vol  = st.checkbox("거래량 급등 필수 조건", value=True,
                                   help="20일 평균 거래량 1.5배 이상만 진입")

        with r1c3:
            st.markdown("**🛡️ 리스크 관리**")
            rsi_sell    = st.slider("RSI 매도 임계값 (이상 시 신호)", 50, 90, 70)
            stop_loss   = st.slider("손절선 (%)", 1, 20, 5)
            take_profit = st.slider("익절선 (%)", 5, 50, 15)
            max_hold    = st.slider("최대 보유 기간 (거래일)", 5, 60, 20)

    run_btn = st.button("🚀 백테스트 실행", type="primary", use_container_width=True)

    if not run_btn:
        with st.container(border=True):
            st.markdown("""
**💡 사용 방법**
1. 종목 티커와 분석 기간을 설정합니다.
2. 매수/매도 신호 조건을 선택합니다 (여러 조건은 OR로 결합됩니다).
3. 손절·익절·최대 보유 기간으로 리스크를 관리합니다.
4. 실행 후 Buy & Hold 대비 전략 성과를 비교합니다.

**📌 신호 조건 설명**
- **RSI 임계값**: 과매도 구간 진입 신호 (낮을수록 엄격)
- **MACD 골든크로스**: MACD선이 시그널선 위로 교차
- **볼린저 하단**: 가격이 볼린저 하단 밴드 아래로 진입
- **거래량 급등 필수**: 허위 신호 필터링 (권장)
""")
        return

    if not ticker:
        st.error("종목 티커를 입력해 주세요.")
        return

    # ── 실행 ───────────────────────────────────────────────────
    with st.spinner(f"{ticker} 백테스트 실행 중..."):
        raw = _load_data(ticker, period)
        if raw.empty or len(raw) < 60:
            st.error("데이터 부족 또는 잘못된 티커입니다.")
            return

        sig_df = _compute_signals(raw, rsi_buy, rsi_sell,
                                  use_macd, use_bb, use_ma, req_vol)
        result = _run_backtest(sig_df, float(capital),
                               stop_loss, take_profit, max_hold)

    if result["n_trades"] == 0:
        st.warning("선택한 조건에서 매매 신호가 발생하지 않았습니다. "
                   "RSI 임계값을 높이거나 거래량 필수 조건을 해제해 보세요.")
        return

    # ── KPI 카드 ────────────────────────────────────────────────
    st.divider()
    st.subheader("📊 성과 요약")

    is_kr = is_korean_ticker(ticker)
    unit  = "원" if is_kr else "$"

    col_a, col_b, col_c, col_d = st.columns(4)
    tr = result["total_return"]
    col_a.metric("총 수익률",        f"{tr:+.2f}%",
                 f"최종 {result['final_capital']:,.0f}{unit}")
    col_b.metric("연환산 수익률(CAGR)", f"{result['cagr']:+.2f}%")
    col_c.metric("최대낙폭 (MDD)",   f"{result['mdd']:.2f}%")
    col_d.metric("샤프 비율",        f"{result['sharpe']:.2f}",
                 "1.0 이상 양호" if result["sharpe"] >= 1 else "개선 필요")

    col_e, col_f, col_g, col_h = st.columns(4)
    col_e.metric("총 거래 횟수",  f"{result['n_trades']}회")
    col_f.metric("승률",          f"{result['win_rate']:.1f}%")
    col_g.metric("평균 수익 (승)", f"{result['avg_win']:+.2f}%")
    col_h.metric("평균 손실 (패)", f"{result['avg_loss']:.2f}%")

    st.divider()

    # ── 에쿼티 커브 + MDD ───────────────────────────────────────
    equity_df = result["equity_df"]
    bh_curve  = (raw["close"] / raw["close"].iloc[0]) * capital

    fig_eq = go.Figure()
    fig_eq.add_trace(go.Scatter(
        x=bh_curve.index, y=bh_curve,
        name="Buy & Hold",
        line=dict(color="#9e9e9e", width=1.5, dash="dash"),
    ))
    eq_color = "#e53935" if tr >= 0 else "#1565c0"
    fig_eq.add_trace(go.Scatter(
        x=equity_df.index, y=equity_df["equity"],
        name="전략 수익",
        line=dict(color=eq_color, width=2.5),
    ))
    fig_eq.update_layout(
        title="자산 곡선 (Equity Curve) vs Buy & Hold",
        template="plotly_white", height=340,
        margin=dict(l=0, r=0, t=40, b=0),
        legend=dict(orientation="h", y=1.12),
        yaxis_title=f"자산가치 ({unit})",
        hovermode="x unified",
    )
    st.plotly_chart(fig_eq, use_container_width=True)

    fig_dd = go.Figure()
    fig_dd.add_trace(go.Scatter(
        x=result["drawdown"].index, y=result["drawdown"],
        fill="tozeroy", fillcolor="rgba(229,57,53,0.12)",
        line=dict(color="#e53935", width=1),
        name="낙폭 (%)",
    ))
    fig_dd.update_layout(
        title="낙폭 (Drawdown)",
        template="plotly_white", height=200,
        margin=dict(l=0, r=0, t=30, b=0),
        yaxis_title="낙폭 (%)",
        hovermode="x unified",
    )
    st.plotly_chart(fig_dd, use_container_width=True)

    st.divider()

    # ── 매매 신호 차트 (최근 1년만 표시) ──────────────────────
    st.subheader("🔍 매매 신호 발생 위치")
    recent = sig_df.last("252D")

    fig_sig = go.Figure()
    fig_sig.add_trace(go.Scatter(
        x=recent.index, y=recent["close"],
        name="종가", line=dict(color="#1f77b4", width=1.5),
    ))
    fig_sig.add_trace(go.Scatter(
        x=recent.index, y=recent["bb_upper"],
        name="BB 상단", line=dict(color="#ff7043", width=1, dash="dot"),
    ))
    fig_sig.add_trace(go.Scatter(
        x=recent.index, y=recent["bb_lower"],
        name="BB 하단", line=dict(color="#42a5f5", width=1, dash="dot"),
    ))
    buy_pts  = recent[recent["buy_signal"]]
    sell_pts = recent[recent["sell_signal"]]
    fig_sig.add_trace(go.Scatter(
        x=buy_pts.index, y=buy_pts["close"],
        mode="markers", name="매수 신호",
        marker=dict(symbol="triangle-up", color="#e53935", size=12),
    ))
    fig_sig.add_trace(go.Scatter(
        x=sell_pts.index, y=sell_pts["close"],
        mode="markers", name="매도 신호",
        marker=dict(symbol="triangle-down", color="#1565c0", size=12),
    ))
    fig_sig.update_layout(
        template="plotly_white", height=380,
        margin=dict(l=0, r=0, t=10, b=0),
        legend=dict(orientation="h", y=1.08),
        hovermode="x unified",
    )
    st.plotly_chart(fig_sig, use_container_width=True)

    st.divider()

    # ── 거래 내역 ───────────────────────────────────────────────
    st.subheader(f"📋 거래 내역 (총 {result['n_trades']}건)")
    tdf = result["trades_df"]

    def _style(styler):
        styler.applymap(
            lambda v: ("color:#e53935;font-weight:bold" if isinstance(v, (int, float)) and v > 0
                       else "color:#1565c0" if isinstance(v, (int, float)) and v < 0
                       else ""),
            subset=["수익률(%)"],
        )
        return styler

    st.dataframe(_style(tdf.style), use_container_width=True, hide_index=True)

    col_hist, col_stat = st.columns([2, 1])
    with col_hist:
        fig_h = px.histogram(
            tdf, x="수익률(%)", nbins=20,
            color_discrete_sequence=["#1976d2"],
            title="수익률 분포",
        )
        fig_h.add_vline(x=0, line_dash="dash", line_color="red", opacity=0.5)
        fig_h.update_layout(template="plotly_white", height=280,
                            margin=dict(l=0, r=0, t=30, b=0))
        st.plotly_chart(fig_h, use_container_width=True)

    with col_stat:
        st.markdown("**청산 사유별 비율**")
        reason_counts = tdf["청산"].value_counts()
        fig_pie = px.pie(
            values=reason_counts.values,
            names=reason_counts.index,
            color_discrete_sequence=px.colors.qualitative.Set2,
        )
        fig_pie.update_layout(height=280, margin=dict(l=0, r=0, t=10, b=0),
                              showlegend=True)
        st.plotly_chart(fig_pie, use_container_width=True)
