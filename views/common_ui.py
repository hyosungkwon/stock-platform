import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime


@st.cache_data(ttl=300)
def _get_usd_rate() -> float:
    try:
        data = yf.Ticker("USDKRW=X").history(period="1d")
        if not data.empty:
            return float(data["Close"].iloc[-1])
    except Exception:
        pass
    return 1400.0

try:
    import ollama
    OLLAMA_AVAILABLE = True
except ImportError:
    ollama = None
    OLLAMA_AVAILABLE = False
from utils.stock import format_price, perform_stock_load, is_korean_ticker, clean_val
from data.ai import save_ai_analysis, load_ai_history
from data.simulation import load_simulation, save_simulation

def fmt_big(n):
    """큰 숫자를 읽기 쉬운 단위(B, T, 억)로 포맷팅"""
    if n is None or (isinstance(n, float) and np.isnan(n)): return "N/A"
    if n >= 1e12: return f"{n/1e12:.2f}T"
    if n >= 1e9: return f"{n/1e9:.2f}B"
    if n >= 1e8: return f"{n/1e8:,.1f}억"
    return f"{n:,.0f}"

@st.dialog("📊 종목 상세 심층 분석", width="large")
def show_stock_detail_dialog(ticker):
    """종목의 투자지표, 실적, 재무건전성, AI분석, 뉴스를 포함한 종합 분석 팝업"""
    with st.spinner(f"🔍 {ticker} 심층 분석 데이터 수집 중..."):
        try:
            tk = yf.Ticker(ticker)
            inf = tk.info
            
            # 0. 데이터 판단 유틸리티
            def get_judgment(key, val):
                if val is None or (isinstance(val, (float, int)) and np.isnan(val)): return "-", "#888"
                if key in ['trailingPE', 'forwardPE']:
                    if val < 10: return "저평가 (낮음)", "green"
                    if val < 20: return "적정", "#333"
                    return "고평가 주의", "orange"
                elif key == 'returnOnEquity':
                    if val > 0.15: return "수익성 우수", "green"
                    return "보통", "#333"
                elif key == 'debtToEquity':
                    if val < 100: return "재무 건전", "green"
                    return "부채 높음", "red"
                return "-", "#333"

            def get_v(key, fmt="{:.2f}", mul=1, unit=""):
                val = inf.get(key)
                if val is None or (isinstance(val, float) and np.isnan(val)): 
                    return "N/A", "-", "#888"
                judgment, color = get_judgment(key, val)
                return f"{fmt.format(val * mul)}{unit}", judgment, color

            # 1. 헤더 (현재가 및 52주 범위)
            name = inf.get('longName') or inf.get('shortName') or ticker
            curr = clean_val(inf.get('currentPrice') or inf.get('regularMarketPrice'), 0)
            low_52 = inf.get('fiftyTwoWeekLow', 0)
            high_52 = inf.get('fiftyTwoWeekHigh', 0)
            
            st.title(f"{name} ({ticker})")
            st.markdown(f"### {format_price(curr, ticker)}")
            
            if low_52 > 0 and high_52 > low_52:
                pos = (curr - low_52) / (high_52 - low_52)
                st.progress(max(0.0, min(1.0, pos)), text=f"52주 주가 위치: {pos*100:.1f}%")
            
            st.divider()

            # 2. 3대 상세 분석 탭
            tab_m, tab_f, tab_t = st.tabs(["🎯 투자 지표", "💰 재무 및 실적", "⚙️ 기술/건전성"])
            
            with tab_m:
                v_keys = [
                    ("PER (Trailing)", "trailingPE", "{:.2f}"),
                    ("PBR", "priceToBook", "{:.2f}"),
                    ("ROE", "returnOnEquity", "{:.2f}%", 100),
                    ("영업이익률", "operatingMargins", "{:.2f}%", 100),
                    ("배당수익률", "dividendYield", "{:.2f}%", 100)
                ]
                rows = []
                for label, key, *args in v_keys:
                    fmt = args[0] if args else "{:.2f}"
                    mul = args[1] if len(args) > 1 else 1
                    val_str, judgment, _ = get_v(key, fmt, mul)
                    rows.append({"지표": label, "수치": val_str, "판단": judgment})
                st.table(pd.DataFrame(rows))

            with tab_f:
                f_c1, f_c2 = st.columns(2)
                f_c1.write(f"**시가총액:** {fmt_big(inf.get('marketCap'))}")
                f_c1.write(f"**총 매출액:** {fmt_big(inf.get('totalRevenue'))}")
                rev_g, _, _ = get_v('revenueGrowth', '{:+.2f}%', 100)
                f_c2.write(f"**매출 성장률:** {rev_g}")
                f_c2.write(f"**잉여현금흐름:** {fmt_big(inf.get('freeCashflow'))}")

            with tab_t:
                t_c1, t_c2 = st.columns(2)
                ma50 = inf.get('fiftyDayAverage', 0)
                t_c1.write(f"**50일 평균가:** {format_price(ma50, ticker)}")
                t_c2.write(f"**부채비율(D/E):** {get_v('debtToEquity')[0]}")
                t_c2.write(f"**유동비율:** {get_v('currentRatio')[0]}")

            st.divider()

            # 3. AI 실시간 분석 섹션
            st.markdown("#### 🤖 AI 실시간 심층 분석 리포트")
            ollama_model = st.selectbox("분석에 사용할 AI 모델", ["phi3", "llama3", "mistral"], key=f"ai_sel_{ticker}")
            if st.button("🪄 AI 분석 리포트 생성", use_container_width=True, type="primary"):
                if not OLLAMA_AVAILABLE:
                    st.error("ollama 패키지가 설치되어 있지 않습니다. `pip install ollama` 후 재시작하세요.")
                else:
                    with st.spinner("🧠 데이터를 분석하여 리포트를 작성 중..."):
                        context = f"종목:{name}, 현재가:{curr}, PER:{inf.get('trailingPE')}, ROE:{inf.get('returnOnEquity')}, 의견:{inf.get('recommendationKey')}"
                        prompt = f"당신은 전문 분석가입니다. {name}에 대해 '가치평가, 전망, 결론' 순으로 한국어로 상세히 분석해 주세요. 데이터: {context}"
                        response = ollama.generate(model=ollama_model, prompt=prompt)
                        ans = response['response']
                        st.info(ans)
                        save_ai_analysis("report", ticker, name, ans)

            st.divider()

            # 4. 실시간 뉴스
            st.markdown("#### 📰 최신 관련 뉴스")
            try:
                news = tk.news[:3]
                if news:
                    for n in news:
                        with st.container(border=True):
                            st.markdown(f"**[{n['title']}]({n['link']})**")
                            st.caption(f"출처: {n.get('publisher', '알 수 없음')}")
                else: st.info("관련 뉴스가 없습니다.")
            except: pass

            # 5. 모의 투자 매수 섹션
            st.divider()
            st.markdown("#### 🕹️ 즉시 모의 매수")
            sim_data = load_simulation()
            st.write(f"가용 현금: **{sim_data['cash']:,.0f}원**")
            buy_qty = st.number_input("매수 수량", min_value=1, value=10, key=f"buy_q_{ticker}")
            if st.button(f"🚀 {name} 매수 실행", use_container_width=True):
                rate = 1.0 if is_korean_ticker(ticker) else _get_usd_rate()
                cost = curr * buy_qty * rate
                if cost > sim_data['cash']: st.error("잔액이 부족합니다.")
                else:
                    sim_data['cash'] -= cost
                    h = sim_data['holdings']
                    if ticker in h:
                        old_q, old_p = h[ticker]['quantity'], h[ticker]['buy_price']
                        h[ticker]['buy_price'] = (old_p * old_q + curr * buy_qty) / (old_q + buy_qty)
                        h[ticker]['quantity'] += buy_qty
                    else:
                        h[ticker] = {'name': name, 'quantity': buy_qty, 'buy_price': curr}
                    save_simulation(sim_data); st.success("매수 완료!"); st.rerun()

        except Exception as e:
            st.error(f"데이터 로드 오류: {e}")

@st.dialog("📜 AI 분석 및 랭킹 이력", width="large")
def show_ai_history_dialog():
    """저장된 AI 분석 리포트, 랭킹, 리밸런싱 이력 팝업"""
    history = load_ai_history()
    if not history:
        st.info("기록된 이력이 없습니다.")
        return
    
    tab_rep, tab_rank, tab_rb = st.tabs(["📄 분석 리포트", "🏆 TOP 10 랭킹", "⚖️ 리밸런싱 지침"])
    
    with tab_rep:
        reports = [h for h in history if h['type'] == 'report']
        for item in reports:
            with st.expander(f"[{item['timestamp']}] {item['name']} ({item['ticker']})"):
                st.write(item['content'])
    
    with tab_rank:
        rankings = [h for h in history if h['type'] == 'ranking']
        for item in rankings:
            with st.expander(f"[{item['timestamp']}] AI 실시간 랭킹 스냅샷"):
                st.write(item['content'])

    with tab_rb:
        rebalances = [h for h in history if h['type'] == 'rebalance']
        for item in rebalances:
            with st.expander(f"[{item['timestamp']}] 포트폴리오 최적화 지침"):
                st.markdown(item['content'].replace('\n', '<br>'), unsafe_allow_html=True)
