import streamlit as st
import yfinance as yf
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed

from utils.stock import format_price, perform_stock_load, clean_val, search_tickers
from utils.indicators import get_trading_signals
from data.favorites import load_favorites, save_favorites
from views.common_ui import show_stock_detail_dialog


# ── 신호 데이터 병렬 조회 ────────────────────────────────────────

@st.cache_data(ttl=600, show_spinner=False)
def _fav_fetch_signals(tickers: tuple) -> list[dict]:
    """즐겨찾기 종목 신호 일괄 조회 (병렬, 10분 캐시)."""
    def _fetch_one(t: str) -> dict | None:
        try:
            df = yf.download(t, period="1y", progress=False, auto_adjust=True)
            if df.empty or len(df) < 60:
                return None
            if isinstance(df.columns, pd.MultiIndex):
                closes  = df["Close"][t].dropna()
                volumes = df["Volume"][t].dropna()
            else:
                closes  = df["Close"].dropna()
                volumes = df["Volume"].dropna()
            sigs = get_trading_signals(closes, volumes=volumes)
            info = yf.Ticker(t).info
            cp   = float(info.get("currentPrice") or info.get("regularMarketPrice") or closes.iloc[-1])
            chg  = float(info.get("regularMarketChangePercent") or 0)
            name = info.get("shortName") or info.get("longName") or t
            return {
                "ticker":  t,
                "name":    name,
                "price":   cp,
                "chg":     chg,
                "status":  sigs["status"],
                "score":   sigs.get("final_score", sigs.get("score", 0)),
                "rsi":     sigs.get("rsi", 0),
                "color":   sigs["color"],
                "signals": sigs["signals"],
            }
        except Exception:
            return None

    results = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(_fetch_one, t): t for t in tickers}
        for f in as_completed(futs):
            r = f.result()
            if r:
                results.append(r)
    results.sort(key=lambda x: x["score"], reverse=True)
    return results


# ── 신호 배지 HTML ────────────────────────────────────────────────

_VERDICT_STYLE = {
    "적극 매수":  ("#1b5e20", "#c8e6c9"),
    "매수 검토":  ("#33691e", "#dcedc8"),
    "중립":       ("#e65100", "#fff9c4"),
    "매도 검토":  ("#880e4f", "#fce4ec"),
    "적극 매도":  ("#b71c1c", "#ffcdd2"),
}

def _badge(status: str) -> str:
    tc, bg = _VERDICT_STYLE.get(status, ("#555", "#f0f0f0"))
    return (
        f"<span style='background:{bg};color:{tc};border-radius:6px;"
        f"padding:3px 9px;font-size:12px;font-weight:bold'>{status}</span>"
    )


# ── 페이지 ───────────────────────────────────────────────────────

def favorites_page():
    st.title("⭐ 즐겨찾기")

    favs = load_favorites()

    # 종목 퀵 추가
    with st.expander("🔍 종목 검색 및 추가", expanded=False):
        c_search, _ = st.columns([3, 1])
        q = c_search.text_input("회사명 또는 티커 입력", key="fav_quick_search")
        if q:
            results = search_tickers(q)
            if results:
                sel = st.selectbox("검색 결과 선택", results, key="fav_quick_sel")
                if st.button("즐겨찾기에 추가", use_container_width=True):
                    ticker_add = sel.split("(")[-1].strip(")")
                    name_add   = sel.split(" (")[0]
                    favs[ticker_add] = name_add
                    save_favorites(favs)
                    st.success(f"'{name_add}' 추가 완료!")
                    st.rerun()

    if not favs:
        st.info("즐겨찾기한 종목이 없습니다. 위 검색창이나 사이드바에서 종목을 추가해 보세요!")
        return

    tab_list, tab_monitor = st.tabs(["📋 목록", "🔔 신호 모니터"])

    # ── 탭 1: 기존 목록 ──────────────────────────────────────────
    with tab_list:
        col_ref, col_clear, _ = st.columns([1, 1, 2])
        if col_ref.button("🔄 시세 새로고침", use_container_width=True):
            st.rerun()
        if col_clear.button("🗑️ 전체 삭제", use_container_width=True):
            save_favorites({})
            st.rerun()

        st.divider()

        h1, h2, h3, h4, h5, h6 = st.columns([1.5, 1.2, 1, 1, 1, 0.8])
        for col, head in zip(
            [h1, h2, h3, h4, h5, h6],
            ["**종목명(티커)**", "**현재가(등락)**", "**목표가**", "**상승여력**", "**분석/차트**", "**관리**"],
        ):
            col.markdown(head)
        st.divider()

        with st.spinner("📡 최신 시장 데이터 동기화 중..."):
            for ticker, name in list(favs.items()):
                try:
                    tk  = yf.Ticker(ticker)
                    inf = tk.info
                    cp  = clean_val(inf.get("currentPrice") or inf.get("regularMarketPrice"), 0)
                    tp  = clean_val(inf.get("targetMeanPrice"), 0)
                    chg = clean_val(inf.get("regularMarketChangePercent"), 0)

                    r1, r2, r3, r4, r5, r6 = st.columns([1.5, 1.2, 1, 1, 1, 0.8])
                    r1.write(f"**{name}**\n({ticker})")
                    color = "red" if chg >= 0 else "blue"
                    r2.markdown(
                        f"{format_price(cp, ticker)}<br>"
                        f"<span style='color:{color};font-size:12px'>({chg:+.2f}%)</span>",
                        unsafe_allow_html=True,
                    )
                    if tp > 0 and cp > 0:
                        r3.write(format_price(tp, ticker))
                        upside  = (tp / cp - 1) * 100
                        u_color = "red" if upside > 0 else "blue"
                        r4.markdown(
                            f"<span style='color:{u_color};font-weight:700'>{upside:+.1f}%</span>",
                            unsafe_allow_html=True,
                        )
                    else:
                        r3.write("-"); r4.write("-")

                    b1, b2 = r5.columns(2)
                    if b1.button("🔍", key=f"f_ana_{ticker}", help="심층 분석"):
                        show_stock_detail_dialog(ticker)
                    if b2.button("📈", key=f"f_chart_{ticker}", help="주가 분석 페이지로 이동"):
                        st.session_state.ticker_name = ticker
                        perform_stock_load(ticker)
                        st.session_state.active_tab = "📊 주가 분석"
                        st.rerun()

                    if r6.button("🗑️", key=f"f_del_{ticker}", use_container_width=True):
                        del favs[ticker]
                        save_favorites(favs)
                        st.rerun()

                    st.markdown(
                        "<hr style='margin:10px 0;border:0.5px solid #f0f0f0'>",
                        unsafe_allow_html=True,
                    )
                except Exception:
                    st.error(f"{ticker} 데이터를 불러올 수 없습니다.")

        st.caption("💡 🔍 심층 분석 | 📈 주가 분석 페이지로 이동")

    # ── 탭 2: 신호 모니터 ─────────────────────────────────────────
    with tab_monitor:
        st.caption("즐겨찾기 종목의 기술적 매매 신호를 한눈에 확인합니다. 점수 높은 순으로 정렬됩니다.")

        col_run, col_clr, _ = st.columns([2, 1, 3])
        run = col_run.button(
            "🔍 신호 스캔 실행", type="primary", use_container_width=True, key="mon_run"
        )
        if col_clr.button("캐시 초기화", use_container_width=True, key="mon_clr"):
            _fav_fetch_signals.clear()
            st.rerun()

        if not run and "fav_monitor_data" not in st.session_state:
            st.info(f"즐겨찾기 {len(favs)}개 종목의 신호를 스캔하려면 위 버튼을 눌러주세요.")
            st.caption("분석에 약 10~30초 소요됩니다 (종목 수에 따라 변동).")
            return

        if run:
            with st.spinner(f"📡 {len(favs)}개 종목 신호 분석 중... (병렬 처리)"):
                data = _fav_fetch_signals(tuple(sorted(favs.keys())))
            st.session_state["fav_monitor_data"] = data

        data = st.session_state.get("fav_monitor_data", [])
        if not data:
            st.warning("신호 데이터를 가져올 수 없습니다. 캐시를 초기화하고 다시 시도해 보세요.")
            return

        # 요약 카운터
        cnt_buy  = sum(1 for d in data if d["score"] >= 8)
        cnt_wbuy = sum(1 for d in data if 3 <= d["score"] < 8)
        cnt_neut = sum(1 for d in data if -2 <= d["score"] < 3)
        cnt_sell = sum(1 for d in data if d["score"] < -2)

        sm1, sm2, sm3, sm4 = st.columns(4)
        sm1.metric("🟢 적극 매수",  cnt_buy,  help="점수 ≥ 8")
        sm2.metric("🟡 매수 검토",  cnt_wbuy, help="점수 3~7")
        sm3.metric("⚪ 중립",       cnt_neut, help="점수 -2~2")
        sm4.metric("🔴 매도 구간",  cnt_sell, help="점수 < -3")

        st.divider()

        # 신호 필터
        flt = st.radio(
            "필터",
            ["전체", "매수 신호만", "주의 종목만"],
            horizontal=True, key="mon_filter",
        )
        if flt == "매수 신호만":
            data = [d for d in data if d["score"] >= 3]
        elif flt == "주의 종목만":
            data = [d for d in data if d["score"] < -2]

        if not data:
            st.info("해당 조건의 종목이 없습니다.")
            return

        # 헤더
        hc = st.columns([0.8, 1.5, 1.0, 0.8, 0.7, 0.7, 1.2])
        for col, lbl in zip(hc, ["**신호**", "**종목**", "**현재가**", "**점수**", "**RSI**", "**등락**", "**액션**"]):
            col.markdown(lbl)
        st.divider()

        for d in data:
            rc = st.columns([0.8, 1.5, 1.0, 0.8, 0.7, 0.7, 1.2])
            rc[0].markdown(_badge(d["status"]), unsafe_allow_html=True)
            rc[1].markdown(f"**{d['name']}**  \n`{d['ticker']}`")
            rc[2].write(format_price(d["price"], d["ticker"]))
            score_color = "#2e7d32" if d["score"] > 0 else "#c62828" if d["score"] < 0 else "#555"
            rc[3].markdown(
                f"<span style='color:{score_color};font-weight:bold;font-size:16px'>"
                f"{d['score']:+}</span>",
                unsafe_allow_html=True,
            )
            rsi_color = "#c62828" if d["rsi"] > 70 else "#1565c0" if d["rsi"] < 30 else "#555"
            rc[4].markdown(
                f"<span style='color:{rsi_color}'>{d['rsi']:.0f}</span>",
                unsafe_allow_html=True,
            )
            chg_color = "red" if d["chg"] >= 0 else "blue"
            rc[5].markdown(
                f"<span style='color:{chg_color};font-size:12px'>{d['chg']:+.1f}%</span>",
                unsafe_allow_html=True,
            )
            a1, a2 = rc[6].columns(2)
            if a1.button("분석", key=f"mon_ana_{d['ticker']}", use_container_width=True):
                st.session_state.ticker_name = d["ticker"]
                perform_stock_load(d["ticker"])
                st.session_state.active_tab = "📊 주가 분석"
                st.rerun()
            if a2.button("🔍", key=f"mon_det_{d['ticker']}", use_container_width=True, help="상세 팝업"):
                show_stock_detail_dialog(d["ticker"])

            if d["signals"]:
                with st.expander(f"↳ 발동 신호 ({len(d['signals'])}개)", expanded=False):
                    for sig in d["signals"]:
                        st.markdown(f"- {sig}")

            st.markdown(
                "<hr style='margin:6px 0;border:0.5px solid #f0f0f0'>",
                unsafe_allow_html=True,
            )
