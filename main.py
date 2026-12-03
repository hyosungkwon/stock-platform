import re
import streamlit as st
from utils.file_io import setup_environment
from utils.stock import perform_stock_load
from utils.krx_tickers import search_krx, get_krx_index, get_cache_timestamp
from data.favorites import load_favorites, save_favorites

from views.analysis_page import macro_dashboard_page, stock_analysis_page
from views.favorites_page import favorites_page
from views.portfolio_page import portfolio_management_page
from views.asset_page import asset_management_page
from views.recommend_page import market_recommendation_page
from views.screener_page import screener_page
from views.simulation_page import simulation_page
from views.ai_trading_page import ai_trading_page
from views.backtest_page import backtest_page
from views.alerts_page import alerts_page
from views.report_page import report_page
from views.data_io_page import data_io_page

# ─── 탭 목록 (7개) ───────────────────────────────────────────────
TABS = [
    "🌐 시장 분석",      # 시장 지표 + 종목 추천
    "📊 주가 분석",
    "⭐ 즐겨찾기",
    "💼 포트폴리오",     # 포트폴리오 + 알림 + 리포트 + 데이터
    "💰 자산관리",
    "🎮 전략 테스트",    # 모의 투자 + 백테스팅
    "🤖 AI 자율 매매",
]


def init_session_state():
    defaults = {
        "favorites":    load_favorites(),
        "ticker_name":  "AAPL",
        "company_name": "Apple Inc.",
        "active_tab":   TABS[0],
        "hist_data":    None,
        "sim_results":  None,
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val
    # 탭 재편 후 저장된 이전 탭 이름이 더 이상 유효하지 않을 경우 초기화
    if st.session_state.active_tab not in TABS:
        st.session_state.active_tab = TABS[0]


def main():
    st.set_page_config(page_title="통합 주식 분석 플랫폼", layout="wide")
    setup_environment()
    init_session_state()

    st.sidebar.title("📈 Stock Platform")
    st.sidebar.markdown(
        "<p style='text-align:center;color:gray;'>V 2.1</p>",
        unsafe_allow_html=True,
    )

    selected = st.sidebar.radio(
        "Navigation", TABS,
        index=TABS.index(st.session_state.active_tab),
    )
    st.session_state.active_tab = selected

    st.sidebar.markdown("---")
    st.sidebar.header("🔍 데이터 로드")
    ticker_input = st.sidebar.text_input(
        "주식 티커 입력", value=st.session_state.ticker_name
    ).upper().strip()
    _valid = bool(ticker_input and re.match(r"^[A-Z0-9.\-]{1,15}$", ticker_input))
    if ticker_input and not _valid:
        st.sidebar.error("유효하지 않은 티커 형식입니다.")

    col_load, col_star = st.sidebar.columns([3, 1])
    if col_load.button("불러오기", use_container_width=True):
        if not _valid:
            st.sidebar.error("올바른 티커를 입력해 주세요.")
        elif perform_stock_load(ticker_input):
            st.sidebar.success("로드 완료!")
            st.rerun()

    if col_star.button("⭐" if ticker_input in st.session_state.favorites else "☆"):
        favs = load_favorites()
        if ticker_input in favs:
            del favs[ticker_input]
        else:
            favs[ticker_input] = st.session_state.get("company_name", ticker_input)
        save_favorites(favs)
        st.session_state.favorites = favs
        st.rerun()

    # ── 국내 종목 검색 ────────────────────────────────────────────
    with st.sidebar.expander("🔍 국내 종목 검색", expanded=False):
        st.caption("회사명 또는 6자리 종목코드로 검색")

        ts = get_cache_timestamp()
        if ts:
            st.caption(f"인덱스: {ts.strftime('%Y-%m-%d %H:%M')} 기준  ({2770} 종목)")
        else:
            st.caption("인덱스 없음 — 아래 갱신 버튼을 눌러주세요.")

        if st.button("🔄 KRX 목록 갱신", use_container_width=True, key="krx_refresh"):
            with st.spinner("KRX 전체 종목 다운로드 중... (약 10~20초)"):
                stocks = get_krx_index(force_refresh=True)
            if stocks:
                st.success(f"{len(stocks)}개 종목 갱신 완료!")
            else:
                st.error("갱신 실패 — 네트워크 연결을 확인해 주세요.")
            st.rerun()

        kr_query = st.text_input(
            "종목명 / 종목코드",
            key="kr_search_input",
            placeholder="예) 삼성전자, 005930, 카카오",
        )

        if kr_query and len(kr_query.strip()) >= 1:
            with st.spinner("검색 중..."):
                kr_results = search_krx(kr_query, max_results=8)

            if kr_results:
                for item in kr_results:
                    rc1, rc2 = st.columns([3, 1])
                    rc1.markdown(
                        f"**{item['name']}**  \n"
                        f"<span style='font-size:11px;color:#888'>"
                        f"`{item['ticker']}` {item['market']}</span>",
                        unsafe_allow_html=True,
                    )
                    if rc2.button("선택", key=f"krsel_{item['ticker']}", use_container_width=True):
                        st.session_state.ticker_name = item["ticker"]
                        if perform_stock_load(item["ticker"]):
                            st.sidebar.success(f"✅ {item['name']} 로드!")
                        st.rerun()
            else:
                st.caption("검색 결과 없음 — 다른 키워드를 입력해보세요.")
        elif not ts:
            st.info("처음 사용 시 '🔄 KRX 목록 갱신'을 눌러 종목 인덱스를 다운로드하세요.")

    # ── 페이지 렌더링 ─────────────────────────────────────────────

    if selected == "🌐 시장 분석":
        t1, t2, t3 = st.tabs(["📊 시장 지표", "🔍 종목 스크리너", "🚀 종목 추천"])
        with t1:
            macro_dashboard_page()
        with t2:
            screener_page()
        with t3:
            market_recommendation_page()

    elif selected == "📊 주가 분석":
        stock_analysis_page()

    elif selected == "⭐ 즐겨찾기":
        favorites_page()

    elif selected == "💼 포트폴리오":
        t1, t2, t3, t4 = st.tabs(["💼 대시보드", "🔔 알림 관리", "📋 주간 리포트", "📂 데이터 관리"])
        with t1:
            portfolio_management_page()
        with t2:
            alerts_page()
        with t3:
            report_page()
        with t4:
            data_io_page()

    elif selected == "💰 자산관리":
        asset_management_page()

    elif selected == "🎮 전략 테스트":
        t1, t2 = st.tabs(["🕹️ 모의 투자", "📉 백테스팅"])
        with t1:
            simulation_page()
        with t2:
            backtest_page()

    elif selected == "🤖 AI 자율 매매":
        ai_trading_page()

    st.sidebar.markdown("---")
    st.sidebar.caption("Made by HyoSung")


if __name__ == "__main__":
    main()
