"""
screener_page.py — 종목 스크리너
기술적·펀더멘털 조건으로 관심 종목을 발굴합니다.
"""
import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
from concurrent.futures import ThreadPoolExecutor, as_completed

from data.favorites import load_favorites, save_favorites
from utils.stock import perform_stock_load


# ── 종목 유니버스 ─────────────────────────────────────────────────

UNIVERSES: dict[str, list[str]] = {
    "S&P500 대형주 (50)": [
        "AAPL","MSFT","NVDA","AMZN","GOOGL","META","TSLA","JPM","V","UNH",
        "XOM","MA","JNJ","PG","HD","AVGO","CVX","MRK","LLY","ABBV",
        "KO","PEP","COST","WMT","MCD","CSCO","ACN","ABT","TMO","NEE",
        "CRM","ADBE","DHR","TXN","WFC","MS","NKE","PM","RTX","AMGN",
        "IBM","ORCL","QCOM","INTC","AMD","NFLX","DIS","GS","SPGI","AXP",
    ],
    "나스닥 기술주 (30)": [
        "AAPL","MSFT","NVDA","AMZN","GOOGL","META","TSLA","AVGO","ADBE","CRM",
        "INTC","AMD","QCOM","NFLX","MU","LRCX","AMAT","ADI","MRVL","PANW",
        "CRWD","ZS","DDOG","SNOW","NET","WDAY","FTNT","CDNS","SNPS","TEAM",
    ],
    "KOSPI 대형주 (20)": [
        "005930.KS","000660.KS","035420.KS","005380.KS","000270.KS",
        "068270.KS","105560.KS","055550.KS","028260.KS","096770.KS",
        "003670.KS","012330.KS","051910.KS","066570.KS","034730.KS",
        "017670.KS","009150.KS","011170.KS","010130.KS","024110.KS",
    ],
    "미국 배당주 (30)": [
        "T","VZ","MO","PM","XOM","CVX","KO","PEP","JNJ","PG",
        "MMM","IBM","ABT","MCD","WMT","HD","NEE","SO","D","DUK",
        "O","VICI","WPC","NNN","ADC","AGNC","MAIN","STAG","LTC","MPW",
    ],
}

PRESETS: dict[str, dict] = {
    "직접 설정":                      {},
    "가치주 (저PER·저PBR)":           {"per_max": 15.0, "pbr_max": 1.5, "roe_min": 8.0},
    "성장주 (고ROE + 모멘텀)":        {"roe_min": 15.0, "ret52_min": 10.0},
    "배당주 (고배당)":                 {"div_min": 3.0},
    "기술적 과매도 (RSI 반등 후보)":   {"rsi_min": 25.0, "rsi_max": 42.0},
    "모멘텀 (52주 상승 + RSI 강세)":  {"ret52_min": 20.0, "rsi_min": 50.0, "rsi_max": 75.0},
}


# ── 데이터 수집 ───────────────────────────────────────────────────

def _fetch_ticker(ticker: str) -> dict:
    try:
        info  = yf.Ticker(ticker).info or {}
        hist  = yf.download(ticker, period="1y", progress=False, auto_adjust=True)
        if hist.empty or len(hist) < 15:
            return {}
        closes = hist["Close"].squeeze().dropna()
        if len(closes) < 15:
            return {}

        delta = closes.diff()
        gain  = delta.clip(lower=0).rolling(14).mean()
        loss  = (-delta.clip(upper=0)).rolling(14).mean()
        rs    = gain / loss.replace(0, np.nan)
        rsi_s = 100 - 100 / (1 + rs)
        rsi   = float(rsi_s.dropna().iloc[-1]) if not rsi_s.dropna().empty else 50.0

        ret52 = (float(closes.iloc[-1]) / float(closes.iloc[0]) - 1) * 100

        return {
            "ticker":     ticker,
            "name":       (info.get("shortName") or ticker)[:24],
            "sector":     info.get("sector") or "—",
            "market_cap": float(info.get("marketCap") or 0),
            "current":    float(info.get("currentPrice") or info.get("regularMarketPrice") or closes.iloc[-1]),
            "per":        float(info.get("trailingPE")    or 0),
            "pbr":        float(info.get("priceToBook")   or 0),
            "roe":        float(info.get("returnOnEquity") or 0) * 100,
            "div_yield":  float(info.get("dividendYield") or 0) * 100,
            "rsi":        round(rsi, 1),
            "ret52":      round(ret52, 1),
        }
    except Exception:
        return {}


@st.cache_data(ttl=3600, show_spinner=False)
def _run_screener(tickers: tuple) -> list[dict]:
    """유니버스 전체 병렬 수집 (1시간 캐시)."""
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(_fetch_ticker, t): t for t in tickers}
        for fut in as_completed(futs):
            r = fut.result()
            if r:
                results.append(r)
    return results


# ── 필터 ─────────────────────────────────────────────────────────

def _apply_filters(
    data: list[dict],
    per_max: float, pbr_max: float,
    roe_min: float, div_min: float,
    rsi_min: float, rsi_max: float,
    ret52_min: float,
) -> list[dict]:
    out = []
    for r in data:
        if per_max  > 0   and (r["per"] <= 0 or r["per"] > per_max):   continue
        if pbr_max  > 0   and (r["pbr"] <= 0 or r["pbr"] > pbr_max):   continue
        if roe_min  > 0   and r["roe"]      < roe_min:                  continue
        if div_min  > 0   and r["div_yield"] < div_min:                 continue
        if r["rsi"] < rsi_min or r["rsi"] > rsi_max:                    continue
        if ret52_min > -100 and r["ret52"] < ret52_min:                 continue
        out.append(r)
    return out


# ── 페이지 ────────────────────────────────────────────────────────

def screener_page():
    st.title("🔍 종목 스크리너")
    st.caption(
        "기술적·펀더멘털 조건으로 관심 종목을 발굴합니다. "
        "첫 실행 시 데이터 수집에 30~60초 소요되며, 이후 1시간 동안 캐싱됩니다."
    )

    # ── 유니버스 + 프리셋 ──────────────────────────────────────────
    col_u, col_p = st.columns(2)
    universe_key = col_u.selectbox("📌 종목 유니버스", list(UNIVERSES.keys()), key="sc_universe")
    preset_key   = col_p.selectbox("⚡ 빠른 설정",    list(PRESETS.keys()),   key="sc_preset")
    preset = PRESETS[preset_key]

    # 프리셋 설명
    _PRESET_DESC = {
        "직접 설정":                      "모든 조건을 직접 입력합니다.",
        "가치주 (저PER·저PBR)":           "PER 15 이하, PBR 1.5 이하, ROE 8% 이상 — 이익 대비 주가가 싸고 수익성 있는 종목",
        "성장주 (고ROE + 모멘텀)":        "ROE 15% 이상, 52주 수익률 +10% 이상 — 수익성 높고 이미 상승 중인 종목",
        "배당주 (고배당)":                 "배당수익률 3% 이상 — 은행 이자보다 높은 배당 수익을 기대할 수 있는 종목",
        "기술적 과매도 (RSI 반등 후보)":   "RSI 25~42 — 단기 급락으로 과매도 구간에 진입, 반등 가능성이 있는 종목",
        "모멘텀 (52주 상승 + RSI 강세)":  "52주 +20% 이상, RSI 50~75 — 강한 상승 추세를 유지 중인 종목",
    }
    if preset_key != "직접 설정":
        st.info(f"💡 **{preset_key}** — {_PRESET_DESC[preset_key]}")

    with st.expander("➕ 커스텀 티커 추가 (선택)", expanded=False):
        custom_raw = st.text_input(
            "티커 입력 (쉼표 구분)", placeholder="예: TSLA, 005930.KS, NVDA", key="sc_custom"
        )
        custom = [t.strip().upper() for t in custom_raw.split(",") if t.strip()]

    base    = UNIVERSES[universe_key]
    tickers = base + [t for t in custom if t not in base]
    st.caption(f"대상 종목 수: {len(tickers)}개")

    # ── 지표 가이드 ───────────────────────────────────────────────
    with st.expander("📖 지표 가이드 — 각 수치의 의미와 좋은 기준값", expanded=False):
        st.markdown("""
| 지표 | 의미 | 🟢 좋음 (매수 우위) | 🟡 보통 | 🔴 주의 |
|------|------|---------------------|---------|---------|
| **PER** (주가수익비율) | 주가 ÷ 주당순이익. **낮을수록** 이익 대비 주가가 저렴 | **15 이하** | 15~25 | 25 초과 (성장주 제외) |
| **PBR** (주가순자산비율) | 주가 ÷ 주당순자산. **1 미만**이면 청산가치보다 싸게 거래 중 | **1 이하** | 1~3 | 3 초과 |
| **ROE** (자기자본이익률) | 순이익 ÷ 자기자본 × 100. **높을수록** 돈을 잘 버는 회사 | **15% 이상** | 8~15% | 8% 미만 |
| **배당수익률** | 연간 배당금 ÷ 주가 × 100. 한국 예금 금리 ~3.5%와 비교 | **4% 이상** | 2~4% | 1% 미만 |
| **RSI** (상대강도지수) | 0~100. 최근 상승/하락 강도를 수치화 | **30~50** (과매도 반등 기대) | 50~70 | **70 초과** (과매수·조정 위험) |
| **52주 수익률** | 1년간 주가 변동률. 시장 평균(S&P500)은 연 ~10% | **+20% 이상** | 0~20% | 음수 (하락 추세) |
""")
        st.caption(
            "⚠️ 위 기준은 일반적 가이드라인입니다. 업종·성장단계에 따라 다를 수 있습니다. "
            "예: 테크 성장주는 PER 50 이상도 정상, 금융주는 PBR 1 이하가 흔합니다."
        )

    # ── 필터 조건 ─────────────────────────────────────────────────
    st.markdown("#### 🎯 필터 조건")
    st.caption("최대값 0 = 제한 없음 (PER·PBR)  |  최소값 0 = 제한 없음 (ROE·배당)  |  RSI 0→100 = 제한 없음")

    fc1, fc2, fc3, fc4 = st.columns(4)
    per_max  = fc1.number_input(
        "PER 최대", 0.0, 999.0, float(preset.get("per_max", 0)), 1.0, "%.0f", key="sc_per",
        help="주가수익비율. 낮을수록 저평가.\n🟢 좋음: 15 이하\n🟡 보통: 15~25\n🔴 주의: 25 초과\n(0 = 제한 없음)"
    )
    pbr_max  = fc2.number_input(
        "PBR 최대", 0.0, 100.0, float(preset.get("pbr_max", 0)), 0.5, "%.1f", key="sc_pbr",
        help="주가순자산비율. 낮을수록 자산 대비 저평가.\n🟢 좋음: 1 이하\n🟡 보통: 1~3\n🔴 주의: 3 초과\n(0 = 제한 없음)"
    )
    roe_min  = fc3.number_input(
        "ROE 최소 (%)", 0.0, 200.0, float(preset.get("roe_min", 0)), 1.0, "%.0f", key="sc_roe",
        help="자기자본이익률. 높을수록 돈을 잘 버는 회사.\n🟢 우수: 15% 이상\n🟡 양호: 8~15%\n🔴 주의: 8% 미만\n(0 = 제한 없음)"
    )
    div_min  = fc4.number_input(
        "배당수익률 최소 (%)", 0.0, 30.0, float(preset.get("div_min", 0)), 0.5, "%.1f", key="sc_div",
        help="연간 배당금 ÷ 주가. 은행 금리(~3.5%)와 비교.\n🟢 고배당: 4% 이상\n🟡 보통: 2~4%\n🔴 낮음: 1% 미만\n(0 = 제한 없음)"
    )

    rc1, rc2, rc3 = st.columns(3)
    rsi_min   = rc1.number_input(
        "RSI 최소", 0.0, 100.0, float(preset.get("rsi_min", 0)), 5.0, "%.0f", key="sc_rsi_min",
        help="RSI 하한값. 이 값 이상인 종목만 표시.\n과매도 반등 후보: 최소 25~30\n중립 이상: 최소 50\n(0 = 제한 없음)"
    )
    rsi_max   = rc2.number_input(
        "RSI 최대", 0.0, 100.0, float(preset.get("rsi_max", 100)), 5.0, "%.0f", key="sc_rsi_max",
        help="RSI 상한값. 이 값 이하인 종목만 표시.\n과매수 제외: 최대 70\n과매도만: 최대 35~40\n(100 = 제한 없음)"
    )
    ret52_min = rc3.number_input(
        "52주수익률 최소 (%)", -100.0, 500.0, float(preset.get("ret52_min", -100)), 5.0, "%.0f", key="sc_ret52",
        help="지난 1년간 주가 상승률 하한.\n상승 종목만: 0 이상\n강한 모멘텀: 20 이상\n(-100 = 제한 없음, 하락 종목도 포함)"
    )

    # ── 실행 버튼 ─────────────────────────────────────────────────
    load_btn = st.button("🔍 스크리닝 실행", type="primary", use_container_width=True, key="sc_run")

    if load_btn:
        with st.spinner(f"{len(tickers)}개 종목 데이터 수집 중... (첫 실행 시 30~60초 소요)"):
            raw = _run_screener(tuple(tickers))
        st.session_state["screener_raw"]      = raw
        st.session_state["screener_universe"] = universe_key

    raw: list[dict]  = st.session_state.get("screener_raw", [])
    loaded_univ: str = st.session_state.get("screener_universe", "")

    if not raw:
        st.info("조건을 설정한 후 '스크리닝 실행'을 눌러 결과를 확인하세요.")
        return

    if loaded_univ != universe_key:
        st.info("유니버스가 변경되었습니다. '스크리닝 실행'을 다시 눌러 데이터를 갱신하세요.")
        return

    # ── 필터 적용 (매 렌더 — 실시간 반영) ────────────────────────
    filtered = _apply_filters(raw, per_max, pbr_max, roe_min, div_min,
                               rsi_min, rsi_max, ret52_min)
    filtered.sort(key=lambda x: x["market_cap"], reverse=True)

    st.divider()
    st.markdown(f"#### 📋 결과: {len(raw)}개 종목 중 **{len(filtered)}개** 조건 충족")

    if not filtered:
        st.info("조건을 만족하는 종목이 없습니다. 조건을 완화해 보세요.")
        return

    # ── 결과 테이블 ───────────────────────────────────────────────
    df = pd.DataFrame([
        {
            "티커":          r["ticker"],
            "종목명":        r["name"],
            "섹터":          r["sector"],
            "시총(B)":       round(r["market_cap"] / 1e9, 1) if r["market_cap"] > 1e8 else None,
            "PER":           round(r["per"],  1) if r["per"]  > 0 else None,
            "PBR":           round(r["pbr"],  2) if r["pbr"]  > 0 else None,
            "ROE(%)":        round(r["roe"],  1),
            "배당(%)":       round(r["div_yield"], 2),
            "RSI":           r["rsi"],
            "52주수익률(%)": r["ret52"],
        }
        for r in filtered
    ])

    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "RSI":           st.column_config.ProgressColumn(
                                 "RSI", min_value=0, max_value=100, format="%.1f"),
            "52주수익률(%)": st.column_config.NumberColumn("52주수익률(%)", format="%.1f"),
            "PER":           st.column_config.NumberColumn("PER",   format="%.1f"),
            "PBR":           st.column_config.NumberColumn("PBR",   format="%.2f"),
            "ROE(%)":        st.column_config.NumberColumn("ROE(%)", format="%.1f"),
            "배당(%)":       st.column_config.NumberColumn("배당(%)", format="%.2f"),
            "시총(B)":       st.column_config.NumberColumn("시총(B)", format="%.1f"),
        },
    )

    st.divider()

    # ── 액션 ─────────────────────────────────────────────────────
    st.markdown("#### 🚀 액션")
    ticker_map = {r["ticker"]: r["name"] for r in filtered}

    sel = st.selectbox(
        "종목 선택",
        [r["ticker"] for r in filtered],
        format_func=lambda t: f"{t}  —  {ticker_map.get(t, t)}",
        key="sc_sel",
    )

    a1, a2, a3 = st.columns(3)
    favs   = load_favorites()
    in_fav = sel in favs

    if a1.button("📊 분석하기", use_container_width=True, key="sc_analyze"):
        perform_stock_load(sel)
        st.session_state.ticker_name  = sel
        st.session_state.company_name = ticker_map.get(sel, sel)
        st.session_state.active_tab   = "📊 주가 분석"
        st.rerun()

    fav_label = "⭐ 즐겨찾기 해제" if in_fav else "☆ 즐겨찾기 추가"
    if a2.button(fav_label, use_container_width=True, key="sc_fav_one"):
        if in_fav:
            del favs[sel]
        else:
            favs[sel] = ticker_map.get(sel, sel)
        save_favorites(favs)
        st.session_state.favorites = favs
        st.rerun()

    if a3.button(f"⭐ 전체 {len(filtered)}개 즐겨찾기 추가",
                 use_container_width=True, key="sc_fav_all"):
        for r in filtered:
            favs[r["ticker"]] = r["name"]
        save_favorites(favs)
        st.session_state.favorites = favs
        st.success(f"{len(filtered)}개 종목을 즐겨찾기에 추가했습니다.")
        st.rerun()
