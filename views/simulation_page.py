import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import yfinance as yf
from datetime import datetime
import random
import json

from data.simulation import load_simulation, save_simulation, load_sim_history, save_sim_history
from utils.stock import is_korean_ticker, format_price, clean_val, get_cached_exchange_rate
from utils.common import get_friday_of_week
from config import AI_STRATEGY_PICKS, RECOMMENDED_TICKERS, DEFAULT_CANDIDATES

def simulation_page():
    st.title("🕹️ 모의 투자 시뮬레이션")
    
    # 세션 상태에 데이터 로드
    sim = load_simulation()
    cash = sim['cash']
    holdings = sim['holdings']
    
    # ── [상단] 실시간 자산 가치 평가 ──────────────────────────
    total_stock_val = 0.0
    holding_details = []
    usd_rate = get_cached_exchange_rate()

    with st.spinner("📊 실시간 자산 가치 평가 중..."):
        for t, info in list(holdings.items()):
            try:
                tk = yf.Ticker(t)
                inf = tk.info
                cur_p = clean_val(inf.get('currentPrice') or inf.get('regularMarketPrice'), 0)
                
                is_kr = is_korean_ticker(t)
                rate = 1.0 if is_kr else usd_rate
                
                val_krw = cur_p * info['quantity'] * rate
                buy_val_krw = info['buy_price'] * info['quantity'] * rate
                
                total_stock_val += val_krw
                roi = ((cur_p / info['buy_price']) - 1) * 100 if info['buy_price'] > 0 else 0
                
                holding_details.append({
                    'ticker': t, 'name': info.get('name', t), 'quantity': info['quantity'],
                    'buy_price': info['buy_price'], 'cur_price': cur_p, 'val_krw': val_krw,
                    'roi': roi, 'is_kr': is_kr
                })
            except: pass
    
    total_assets = cash + total_stock_val
    sim_hist = load_sim_history()
    initial_cash = sim_hist[0].get('initial_cash', 10000000) if sim_hist else 10000000
    total_roi = ((total_assets / initial_cash) - 1) * 100
    
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("💰 총 자산", f"{total_assets:,.0f}원")
    m2.metric("💵 가용 현금", f"{cash:,.0f}원")
    m3.metric("📈 주식 평가액", f"{total_stock_val:,.0f}원")
    m4.metric("📊 누적 수익률", f"{total_roi:+.2f}%", f"{total_assets - initial_cash:+,.0f}원")
    
    st.divider()
    
    # ── [중단] 자산 비중 및 AI 전략 ──────────────────────────
    c_left, c_right = st.columns([1, 1])
    with c_left:
        st.markdown("#### 📌 자산 구성 비중")
        if total_assets > 0:
            labels = ["현금"] + [d['name'] for d in holding_details]
            values = [cash] + [d['val_krw'] for d in holding_details]
            fig = go.Figure(go.Pie(labels=labels, values=values, hole=0.4))
            fig.update_layout(height=300, margin=dict(l=0, r=0, t=20, b=0))
            st.plotly_chart(fig, use_container_width=True)
            
    with c_right:
        st.markdown("#### 🤖 AI 전략 투자")
        if st.button("🚀 AI 전략 자동 투자 실행", type="primary", use_container_width=True):
            with st.spinner("AI가 최적의 포트폴리오를 구성 중..."):
                new_sim = {"cash": 10000000, "holdings": {}}
                all_pool = list(set(DEFAULT_CANDIDATES + AI_STRATEGY_PICKS))
                auto_picks = random.sample(all_pool, 6)
                budget_per = 1600000
                
                for ticker in auto_picks:
                    try:
                        inf = yf.Ticker(ticker).info
                        cp = clean_val(inf.get('currentPrice') or inf.get('regularMarketPrice'), 0)
                        if cp > 0:
                            rate = 1.0 if is_korean_ticker(ticker) else usd_rate
                            qty = int(budget_per // (cp * rate))
                            if qty > 0:
                                new_sim['cash'] -= qty * cp * rate
                                new_sim['holdings'][ticker] = {'name': inf.get('shortName', ticker), 'quantity': qty, 'buy_price': cp}
                    except: continue
                
                # 히스토리 기록
                history_entry = {"start_date": datetime.now().strftime('%Y-%m-%d %H:%M'), "end_date": get_friday_of_week(datetime.now()), "holdings": new_sim['holdings'], "initial_cash": 10000000, "usd_rate": usd_rate}
                h_list = load_sim_history()
                h_list.insert(0, history_entry)
                save_sim_history(h_list[:20])
                save_simulation(new_sim)
                st.success("🤖 AI 전략 포트폴리오 구성 완료!"); st.rerun()

        if st.button("⚠️ 시뮬레이션 초기화", type="secondary", use_container_width=True):
            save_simulation({"cash": 10000000, "holdings": {}}); st.rerun()

    st.divider()
    
    # ── [하단] 보유 종목 상세 및 매도 ──────────────────────────
    st.markdown("#### 🗂️ 보유 종목 현황")
    if not holding_details:
        st.info("보유 종목이 없습니다. 추천 종목에서 매수해 보세요!")
    else:
        for d in holding_details:
            with st.container(border=True):
                r1, r2, r3, r4 = st.columns([2, 1.5, 1.5, 1.2])
                r1.markdown(f"**{d['name']}** ({d['ticker']})")
                r2.write(f"수량: {d['quantity']:,}주\n평가액: {d['val_krw']:,.0f}원")
                
                color = "red" if d['roi'] >= 0 else "blue"
                r3.markdown(f"수익률: <span style='color:{color}; font-weight:700'>{d['roi']:+.2f}%</span>", unsafe_allow_html=True)
                r3.write(f"현재가: {format_price(d['cur_price'], d['ticker'])}")
                
                # 매도 로직 (전량/일부)
                if r4.button("전량 매도", key=f"sim_sell_all_{d['ticker']}", use_container_width=True):
                    sim['cash'] += d['val_krw']
                    del sim['holdings'][d['ticker']]
                    save_simulation(sim); st.rerun()
                
                s_qty = r4.number_input("수량", min_value=1, max_value=int(d['quantity']), value=1, key=f"s_qty_{d['ticker']}")
                if r4.button("일부 매도", key=f"sim_sell_p_{d['ticker']}", use_container_width=True):
                    rate = 1.0 if d['is_kr'] else usd_rate
                    sim['cash'] += (d['cur_price'] * s_qty * rate)
                    sim['holdings'][d['ticker']]['quantity'] -= s_qty
                    if sim['holdings'][d['ticker']]['quantity'] <= 0: del sim['holdings'][d['ticker']]
                    save_simulation(sim); st.rerun()

    st.divider()
    
    # ── [추가] 직접 종목 매수 섹션 ────────────────────────────
    st.markdown("#### ➕ 직접 종목 매수")
    with st.expander("원하는 종목 직접 매수하기"):
        mb1, mb2, mb3 = st.columns([2, 1, 1])
        m_ticker = mb1.text_input("티커 입력 (예: AAPL, 005930.KS)").upper().strip()
        m_qty = mb2.number_input("매수 수량", min_value=1, value=1)
        if mb3.button("매수 실행", use_container_width=True):
            if m_ticker:
                try:
                    tk = yf.Ticker(m_ticker)
                    cp = clean_val(tk.info.get('currentPrice') or tk.info.get('regularMarketPrice'), 0)
                    if cp > 0:
                        rate = 1.0 if is_korean_ticker(m_ticker) else usd_rate
                        cost = cp * m_qty * rate
                        if cost > sim['cash']: st.error("잔액 부족!")
                        else:
                            sim['cash'] -= cost
                            if m_ticker in sim['holdings']:
                                old_q = sim['holdings'][m_ticker]['quantity']
                                old_p = sim['holdings'][m_ticker]['buy_price']
                                sim['holdings'][m_ticker]['buy_price'] = (old_p * old_q + cp * m_qty) / (old_q + m_qty)
                                sim['holdings'][m_ticker]['quantity'] += m_qty
                            else:
                                sim['holdings'][m_ticker] = {'name': tk.info.get('shortName', m_ticker), 'quantity': m_qty, 'buy_price': cp}
                            save_simulation(sim); st.success("매수 완료!"); st.rerun()
                    else: st.error("시세를 가져올 수 없습니다.")
                except: st.error("티커를 확인해 주세요.")

    # ── [최종] AI 투자 히스토리 & 수익률 검증 ──────────────────────
    st.divider()
    with st.expander("📈 AI 투자 히스토리 & 수익률 검증 리포트"):
        history = load_sim_history()
        if not history: st.info("기록된 이력이 없습니다.")
        else:
            for i, h in enumerate(history):
                st.markdown(f"**Session {len(history)-i}: {h['start_date']} 시작**")
                h_cols = st.columns(len(h['holdings']))
                curr_total = 0
                for idx, (t, info) in enumerate(h['holdings'].items()):
                    try:
                        tk = yf.Ticker(t)
                        cp = clean_val(tk.info.get('currentPrice') or tk.info.get('regularMarketPrice'), info['buy_price'])
                        roi = (cp / info['buy_price'] - 1) * 100
                        rate = 1.0 if is_korean_ticker(t) else h['usd_rate']
                        curr_total += (cp * info['quantity'] * rate)
                        with h_cols[idx]:
                            st.caption(info['name'])
                            col = "red" if roi >= 0 else "blue"
                            st.markdown(f"<span style='color:{col}'>{roi:+.2f}%</span>", unsafe_allow_html=True)
                    except: pass
                st.divider()
