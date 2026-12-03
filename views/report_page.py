"""
report_page.py — AI 주간 포트폴리오 리포트
"""
import streamlit as st
import yfinance as yf
import plotly.graph_objects as go
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

from data.portfolio import load_portfolio
from utils.stock import get_cached_exchange_rate, is_korean_ticker, format_price
from utils.ai_logic import generate_weekly_report, OLLAMA_AVAILABLE
from config import AI_MODEL


# ─── 데이터 수집 ─────────────────────────────────────────────────

@st.cache_data(ttl=1800, show_spinner=False)
def _fetch_week_data(ticker: str) -> dict:
    try:
        hist = yf.download(
            ticker, period="5d", interval="1d",
            progress=False, auto_adjust=True,
        )
        if hist.empty or len(hist) < 2:
            return {}
        closes = hist["Close"].squeeze()
        start  = float(closes.iloc[0])
        end    = float(closes.iloc[-1])
        vols   = hist["Volume"].squeeze()
        avg_v  = float(vols.mean())
        return {
            "current":     end,
            "week_return": round((end / start - 1) * 100, 2),
            "week_high":   float(hist["High"].max()),
            "week_low":    float(hist["Low"].min()),
            "vol_ratio":   round(float(vols.iloc[-1]) / avg_v, 2) if avg_v > 0 else 1.0,
            "closes":      closes.tolist(),
        }
    except Exception:
        return {}


@st.cache_data(ttl=1800, show_spinner=False)
def _fetch_benchmarks() -> dict:
    result = {}
    for sym in ["SPY", "QQQ", "^VIX"]:
        try:
            h = yf.download(sym, period="5d", interval="1d", progress=False, auto_adjust=True)
            if len(h) >= 2:
                closes = h["Close"].squeeze()
                result[sym] = {
                    "return": round((float(closes.iloc[-1]) / float(closes.iloc[0]) - 1) * 100, 2),
                    "price":  round(float(closes.iloc[-1]), 2),
                }
        except Exception:
            pass
    return result


# ─── 스파크라인 ──────────────────────────────────────────────────

def _sparkline(closes: list, positive: bool) -> go.Figure:
    color = "#00c853" if positive else "#ff1744"
    fill  = "rgba(0,200,83,0.08)" if positive else "rgba(255,23,68,0.08)"
    fig = go.Figure(go.Scatter(
        y=closes, mode="lines",
        line=dict(color=color, width=1.5),
        fill="tozeroy", fillcolor=fill,
    ))
    fig.update_layout(
        margin=dict(l=0, r=0, t=0, b=0),
        height=50,
        showlegend=False,
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


# ─── 내부 헬퍼 ───────────────────────────────────────────────────

def _build_rows(portfolio: dict, data_map: dict, usd_rate: float) -> list[dict]:
    rows = []
    for t, info in portfolio.items():
        d      = data_map.get(t, {})
        qty    = info.get("quantity", 0)
        avg    = info.get("avg_price", 0)
        cur    = d.get("current", 0)
        rate   = 1.0 if is_korean_ticker(t) else usd_rate
        mval   = cur * qty * rate if cur > 0 else 0
        cval   = avg * qty * rate if avg > 0 else 0
        pnl_pct = (cur / avg - 1) * 100 if avg > 0 and cur > 0 else 0
        rows.append({
            "ticker":      t,
            "name":        info.get("name", t),
            "qty":         qty,
            "avg":         avg,
            "current":     cur,
            "week_return": d.get("week_return", 0.0),
            "pnl_pct":     round(pnl_pct, 2),
            "market_val":  mval,
            "cost_val":    cval,
            "vol_ratio":   d.get("vol_ratio", 1.0),
            "closes":      d.get("closes", []),
        })
    return rows


def _build_ai_context(rows: list[dict], benchmarks: dict) -> str:
    lines = []
    for r in rows:
        lines.append(
            f"- {r['name']} ({r['ticker']}): "
            f"주간수익률={r['week_return']:+.1f}%, "
            f"총손익={r['pnl_pct']:+.1f}%, "
            f"평가금액={r['market_val']:,.0f}원, "
            f"거래량비율={r['vol_ratio']:.1f}x"
        )
    spy_ret = benchmarks.get("SPY", {}).get("return", 0)
    vix     = benchmarks.get("^VIX", {}).get("price", 0)
    lines.append(f"\n[시장] SPY 주간: {spy_ret:+.1f}%, VIX: {vix:.1f}")
    return "\n".join(lines)


# ─── 페이지 ──────────────────────────────────────────────────────

def report_page():
    st.title("📋 AI 주간 리포트")

    portfolio = load_portfolio()
    if not portfolio:
        st.info("포트폴리오에 종목이 없습니다. '내 포트폴리오' 탭에서 종목을 추가해 주세요.")
        return

    usd_rate = get_cached_exchange_rate()

    # 헤더 행: 마지막 생성 시각 + 생성 버튼
    hcol1, hcol2 = st.columns([3, 1])
    last_at: datetime | None = st.session_state.get("report_generated_at")
    if last_at:
        hcol1.caption(f"마지막 생성: {last_at.strftime('%Y-%m-%d %H:%M')}")
    gen_clicked = hcol2.button("🔄 리포트 생성", type="primary", use_container_width=True)

    # 데이터 수집 조건: 최초 or 버튼 클릭
    if gen_clicked or "report_data" not in st.session_state:
        tickers = list(portfolio.keys())

        with st.spinner("가격 데이터 수집 중..."):
            data_map: dict[str, dict] = {}
            with ThreadPoolExecutor(max_workers=6) as ex:
                futs = {ex.submit(_fetch_week_data, t): t for t in tickers}
                for fut in as_completed(futs):
                    data_map[futs[fut]] = fut.result()
            benchmarks = _fetch_benchmarks()

        rows = _build_rows(portfolio, data_map, usd_rate)

        ai_text: str | None = None
        if OLLAMA_AVAILABLE:
            ctx = _build_ai_context(rows, benchmarks)
            with st.spinner("AI 분석 중 (약 30~60초)..."):
                ai_text = generate_weekly_report(AI_MODEL, ctx)

        st.session_state["report_data"] = {
            "rows":       rows,
            "benchmarks": benchmarks,
            "ai_text":    ai_text,
        }
        st.session_state["report_generated_at"] = datetime.now()
        st.rerun()

    rpt = st.session_state.get("report_data")
    if not rpt:
        st.info("'리포트 생성' 버튼을 눌러 분석을 시작하세요.")
        return

    rows:       list[dict] = rpt["rows"]
    benchmarks: dict       = rpt["benchmarks"]
    ai_text:    str | None = rpt["ai_text"]

    # ── 시장 벤치마크 ────────────────────────────────────────────
    st.markdown("#### 📊 시장 지표 (주간)")
    bm_cols = st.columns(3)
    for i, (sym, label) in enumerate([
        ("SPY",  "S&P 500 ETF"),
        ("QQQ",  "Nasdaq ETF"),
        ("^VIX", "VIX 공포지수"),
    ]):
        bm    = benchmarks.get(sym, {})
        price = bm.get("price", 0)
        ret   = bm.get("return", 0)
        delta = f"{ret:+.2f}%" if sym != "^VIX" else None
        bm_cols[i].metric(f"{sym} ({label})", f"{price:,.2f}", delta)

    st.divider()

    # ── KPI 카드 ─────────────────────────────────────────────────
    total_val  = sum(r["market_val"] for r in rows)
    total_pnl  = sum(r["market_val"] - r["cost_val"] for r in rows)
    best       = max(rows, key=lambda r: r["week_return"])
    worst      = min(rows, key=lambda r: r["week_return"])

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("총 평가금액", f"{total_val:,.0f}원")
    k2.metric("총 손익",    f"{total_pnl:+,.0f}원")
    k3.metric(
        "주간 최고",
        best["name"],
        f"{best['week_return']:+.2f}%",
    )
    k4.metric(
        "주간 최저",
        worst["name"],
        f"{worst['week_return']:+.2f}%",
        delta_color="inverse",
    )

    st.divider()

    # ── 종목별 카드 (수익률 내림차순) ────────────────────────────
    st.markdown("#### 💼 보유 종목 주간 성과")
    for r in sorted(rows, key=lambda x: x["week_return"], reverse=True):
        wr      = r["week_return"]
        closes  = r["closes"]
        cur_str = format_price(r["current"], r["ticker"]) if r["current"] > 0 else "—"
        vol_flag = " 🔥" if r["vol_ratio"] >= 1.5 else ""

        with st.container(border=True):
            c1, c2, c3, c4, c5 = st.columns([3, 1.8, 1.8, 1.8, 1.5])
            c1.markdown(
                f"**{r['name']}** `{r['ticker']}`{vol_flag}  "
                f"<span style='font-size:11px;color:gray'>거래량 {r['vol_ratio']:.1f}x</span>",
                unsafe_allow_html=True,
            )
            c2.metric("현재가",    cur_str)
            c3.metric("주간수익률", f"{wr:+.2f}%")
            c4.metric("총손익",    f"{r['pnl_pct']:+.2f}%")
            if closes and len(closes) >= 2:
                c5.plotly_chart(
                    _sparkline(closes, wr >= 0),
                    use_container_width=False,
                    config={"displayModeBar": False},
                )

    st.divider()

    # ── AI 분석 ──────────────────────────────────────────────────
    st.markdown("#### 🤖 AI 종합 분석")
    if ai_text:
        st.markdown(ai_text)
    elif not OLLAMA_AVAILABLE:
        st.info(
            "Ollama가 설치되지 않았습니다. "
            "`pip install ollama` 후 로컬 LLM을 실행하면 AI 분석이 활성화됩니다."
        )
    else:
        st.warning(
            f"AI 모델 `{AI_MODEL}`을 사용할 수 없습니다. "
            "Ollama 서버가 실행 중인지 확인하고 리포트를 다시 생성해 주세요."
        )
