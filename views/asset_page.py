import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime
import json
import yfinance as yf
import ollama

from data.assets import (
    load_assets, save_assets, load_asset_history, save_asset_history,
    load_asset_goal, save_asset_goal, record_asset_snapshot
)
from data.portfolio import get_total_stock_value, load_portfolio
from data.income import load_income, save_income
from data.candidate_pool import load_candidate_pool

def asset_management_page():
    st.title("💰 통합 자산 관리 센터")
    
    # ── 데이터 로드 ───────────────────────────────────────
    assets = load_assets()
    history = load_asset_history()
    goal_data = load_asset_goal()
    
    with st.spinner("📊 실시간 자산 평가 중..."):
        stock_val = get_total_stock_value()
        savings_total = sum(item.get('amount', 0) for item in assets.get('savings', []))
        cash_total = sum(item.get('amount', 0) for item in assets.get('cash', []))
        total_assets = stock_val + savings_total + cash_total

    # ── [상단] 자산 목표 및 만기 알림 ──────────────────────────
    top_c1, top_c2 = st.columns([2, 1])
    
    with top_c1:
        goal_val = goal_data.get('total_goal', 0)
        if goal_val > 0:
            progress = min(total_assets / goal_val, 1.0)
            st.markdown(f"**🎯 순자산 목표 달성률: {progress*100:.1f}%** ({total_assets:,.0f} / {goal_val:,.0f}원)")
            st.progress(progress)
        else:
            st.info("💡 '목표 설정' 탭에서 '순자산 목표'를 설정해 보세요.")
        
        from views.common_ui import show_ai_history_dialog
        if st.button("📜 AI 분석 및 이력 전체보기", use_container_width=True):
            show_ai_history_dialog()

    with top_c2:
        approaching_maturity = []
        for s in assets.get('savings', []):
            try:
                expire_dt = datetime.strptime(s['expire_date'], '%Y-%m-%d')
                days_left = (expire_dt - datetime.now()).days
                if 0 <= days_left <= 30:
                    approaching_maturity.append(f"{s['name']} (D-{days_left})")
            except: pass
        if approaching_maturity:
            st.warning(f"🔔 **만기 임박 (30일 내):** {', '.join(approaching_maturity)}")

    st.divider()

    # ── [메인] 요약 메트릭 ───────────────────────────────
    last_record = history[-1] if history else None
    delta_total = (total_assets - last_record['total']) if last_record else 0

    m_col1, m_col2, m_col3, m_col4, m_col5 = st.columns([1.5, 1, 1, 1, 1])
    m_col1.metric("💎 총 자산", f"{total_assets:,.0f}원", f"{delta_total:+,.0f}원" if last_record else None)
    m_col2.metric("📈 주식", f"{stock_val:,.0f}원")
    m_col3.metric("🏦 예적금", f"{savings_total:,.0f}원")
    m_col4.metric("💵 현금/기타", f"{cash_total:,.0f}원")
    
    if m_col5.button("💾 이력 저장", use_container_width=True, type="primary"):
        record_asset_snapshot(stock_val, assets['savings'], assets['cash'])
        st.success("저장 완료!"); st.rerun()

    # ── [중단] 4대 분석 탭 (리밸런싱 제외) ──────────────────────────
    tab_trend, tab_alloc, tab_income, tab_goal = st.tabs(["📈 자산 추이", "📊 포트폴리오 배분", "💰 수입 및 배당", "⚙️ 목표 설정"])
    
    with tab_trend:
        if history:
            df_hist = pd.DataFrame(history)
            fig_trend = go.Figure()
            fig_trend.add_trace(go.Scatter(x=df_hist['timestamp'], y=df_hist['total'], mode='lines+markers', name='총 자산', line=dict(color='#0066cc', width=3)))
            fig_trend.update_layout(height=350, template="plotly_white", margin=dict(l=10, r=10, t=10, b=10))
            st.plotly_chart(fig_trend, use_container_width=True)
        else: st.info("이력을 저장하면 추이 그래프가 나타납니다.")

    with tab_alloc:
        c_alloc1, c_alloc2 = st.columns(2)
        target_ratios = goal_data.get('target_ratios', {"stock": 40, "savings": 40, "cash": 20})
        with c_alloc1:
            if total_assets > 0:
                fig_pie = go.Figure(go.Pie(labels=["주식", "예적금", "현금/기타"], values=[stock_val, savings_total, cash_total], hole=0.4))
                fig_pie.update_layout(height=300, margin=dict(l=0, r=0, t=0, b=0), showlegend=False)
                st.plotly_chart(fig_pie, use_container_width=True)
        with c_alloc2:
            current_ratios = {"stock": (stock_val / total_assets * 100) if total_assets > 0 else 0, "savings": (savings_total / total_assets * 100) if total_assets > 0 else 0, "cash": (cash_total / total_assets * 100) if total_assets > 0 else 0}
            categories = ["주식", "예적금", "현금/기타"]
            fig_compare = go.Figure(data=[go.Bar(name='현재', x=categories, y=[current_ratios['stock'], current_ratios['savings'], current_ratios['cash']], marker_color='#0066cc'), go.Bar(name='목표', x=categories, y=[target_ratios['stock'], target_ratios['savings'], target_ratios['cash']], marker_color='#cccccc')])
            fig_compare.update_layout(barmode='group', height=300, margin=dict(l=10, r=10, t=10, b=10), yaxis_title="(%)")
            st.plotly_chart(fig_compare, use_container_width=True)

    with tab_income:
        income_data = load_income()
        c_inc1, c_inc2 = st.columns([1, 2])
        with c_inc1:
            st.markdown("#### ➕ 내역 추가")
            with st.form("add_income_form", clear_on_submit=True):
                i_date = st.date_input("날짜", value=datetime.now())
                i_cat = st.selectbox("분류", ["월급", "배당", "보너스", "기타"])
                i_source = st.text_input("출처", placeholder="예: 삼성전자, 월급 등")
                i_amt = st.number_input("금액 (원)", min_value=0, step=10000)
                i_memo = st.text_input("메모")
                if st.form_submit_button("기록하기", use_container_width=True):
                    if i_source and i_amt > 0:
                        new_inc = {"date": i_date.strftime('%Y-%m-%d'), "category": i_cat, "source": i_source, "amount": i_amt, "memo": i_memo}
                        income_data.append(new_inc)
                        income_data = sorted(income_data, key=lambda x: x['date'], reverse=True)
                        save_income(income_data); st.success("기록 완료!"); st.rerun()
        with c_inc2:
            st.markdown("#### 📊 월별 수입 추이")
            if income_data:
                df_inc = pd.DataFrame(income_data)
                df_inc['date'] = pd.to_datetime(df_inc['date'])
                df_inc['month'] = df_inc['date'].dt.strftime('%Y-%m')
                month_summary = df_inc.groupby(['month', 'category'])['amount'].sum().reset_index()
                fig_inc = go.Figure()
                for cat in ["월급", "배당", "보너스", "기타"]:
                    cat_data = month_summary[month_summary['category'] == cat]
                    if not cat_data.empty: fig_inc.add_trace(go.Bar(name=cat, x=cat_data['month'], y=cat_data['amount']))
                fig_inc.update_layout(barmode='stack', height=300, template="plotly_white", margin=dict(l=10, r=10, t=10, b=10))
                st.plotly_chart(fig_inc, use_container_width=True)
            else: st.info("내역을 입력하면 차트가 표시됩니다.")
        
        st.divider()
        st.markdown("#### 📜 내역 관리 (수정 및 삭제)")
        if income_data:
            df_inc_edit = pd.DataFrame(income_data)
            edited_inc_df = st.data_editor(df_inc_edit, num_rows="dynamic", use_container_width=True, key="income_editor")
            if st.button("💾 수입 변경사항 저장", use_container_width=True):
                new_inc_list = edited_inc_df.dropna(subset=['date']).to_dict('records')
                save_income(new_inc_list); st.success("수정 완료!"); st.rerun()

    with tab_goal:
        with st.form("goal_setting_form"):
            new_goal = st.number_input("순자산 목표 금액 (원)", value=goal_data.get('total_goal', 0), step=1000000)
            st.markdown("**자산 배분 목표 (%)**")
            g_c1, g_c2, g_c3 = st.columns(3)
            target_s = g_c1.number_input("주식 (%)", value=target_ratios['stock'], min_value=0, max_value=100)
            target_v = g_c2.number_input("예적금 (%)", value=target_ratios['savings'], min_value=0, max_value=100)
            target_c = g_c3.number_input("현금/기타 (%)", value=target_ratios['cash'], min_value=0, max_value=100)
            if st.form_submit_button("목표 저장"):
                if target_s + target_v + target_c != 100: st.error("합이 100%여야 합니다.")
                else:
                    save_asset_goal({"total_goal": new_goal, "target_ratios": {"stock": target_s, "savings": target_v, "cash": target_c}})
                    st.success("목표가 설정되었습니다!"); st.rerun()

    # ── [하단] 자산 목록 및 이력 관리 ─────────────────────────────
    st.divider()
    exp_assets, exp_history = st.tabs(["📂 현재 자산 목록", "📜 이력 및 스냅샷 관리"])
    
    with exp_assets:
        with st.expander("➕ 새 자산 항목 추가", expanded=False):
            with st.form("add_asset_form", clear_on_submit=True):
                c1, c2, c3 = st.columns([1, 2, 1])
                a_type = c1.selectbox("분류", ["🏦 예적금", "💵 현금 및 기타"])
                a_name = c2.text_input("자산명")
                a_amt = c3.number_input("금액 (원)", min_value=0, step=10000)
                a_notes = st.text_input("비고 (메모)")
                if a_type == "🏦 예적금":
                    d1, d2, d3 = st.columns(3)
                    a_open = d1.date_input("개설일")
                    a_expire = d2.date_input("만기일")
                    a_exp = d3.number_input("예상 수령액", min_value=0)
                if st.form_submit_button("자산 추가"):
                    if a_name and a_amt > 0:
                        if "예적금" in a_type: assets["savings"].append({"name": a_name, "amount": a_amt, "notes": a_notes, "open_date": a_open.strftime('%Y-%m-%d'), "expire_date": a_expire.strftime('%Y-%m-%d'), "expected_amount": a_exp})
                        else: assets["cash"].append({"name": a_name, "amount": a_amt, "notes": a_notes, "category": "기타"})
                        save_assets(assets); st.rerun()

        st.markdown("**🏦 예적금 내역**")
        if not assets.get('savings'): st.info("등록된 예적금이 없습니다.")
        for i, s in enumerate(assets.get('savings', [])):
            with st.container(border=True):
                r1, r2, r3 = st.columns([3, 2, 0.5])
                r1.write(f"**{s['name']}**")
                r2.write(f"{s['amount']:,.0f}원")
                if r3.button("🗑️", key=f"del_s_{i}"):
                    assets['savings'].pop(i); save_assets(assets); st.rerun()
                if s.get('expire_date'): st.caption(f"🏁 만기: {s['expire_date']} | 메모: {s.get('notes', '')}")
        
        st.markdown("**💵 현금 및 기타**")
        if not assets.get('cash'): st.info("등록된 현금성 자산이 없습니다.")
        for i, c in enumerate(assets.get('cash', [])):
            with st.container(border=True):
                r1, r2, r3 = st.columns([3, 2, 0.5])
                r1.write(f"**{c['name']}**")
                r2.write(f"{c['amount']:,.0f}원")
                if r3.button("🗑️", key=f"del_c_{i}"):
                    assets['cash'].pop(i); save_assets(assets); st.rerun()

    with exp_history:
        if history:
            df_hist = pd.DataFrame(history)
            st.write("🔍 **과거 스냅샷 상세 수정**")
            sel_ts = st.selectbox("기록 일시 선택", df_hist['timestamp'].tolist()[::-1])
            h_idx = next((i for i, h in enumerate(history) if h['timestamp'] == sel_ts), None)
            if h_idx is not None:
                h_item = history[h_idx]
                col_h1, col_h2 = st.columns(2)
                with col_h1:
                    st.caption("🏦 예적금 상세")
                    new_s_det = st.data_editor(pd.DataFrame(h_item.get('savings_detail', [])), num_rows="dynamic", key=f"edit_s_{sel_ts}", use_container_width=True)
                with col_h2:
                    st.caption("💵 현금/기타 상세")
                    new_c_det = st.data_editor(pd.DataFrame(h_item.get('cash_detail', [])), num_rows="dynamic", key=f"edit_c_{sel_ts}", use_container_width=True)
                if st.button("스냅샷 수정 내용 저장"):
                    history[h_idx]['savings_detail'] = new_s_det.to_dict('records')
                    history[h_idx]['cash_detail'] = new_c_det.to_dict('records')
                    save_asset_history(history); st.success("수정 완료!"); st.rerun()
            if st.button("⚠️ 전체 이력 초기화", type="secondary"): save_asset_history([]); st.rerun()
        else: st.info("기록된 이력이 없습니다.")
