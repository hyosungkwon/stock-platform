"""
alerts_page.py — 조건부 가격 알림 관리 페이지

- 알림 규칙 등록 (목표가·손절가·상승률·하락률)
- 활성 알림 현황 및 관리 (토글·삭제·재활성화)
- 지금 확인 버튼으로 즉시 조건 체크
- 텔레그램 알림 연동 (config에 TOKEN 설정 시)
"""
import streamlit as st
import pandas as pd
import yfinance as yf
from datetime import datetime

from data.price_alerts import (
    load_price_alerts, add_alert, delete_alert,
    toggle_alert, reset_alert, ALERT_TYPE_LABELS,
)
from utils.alert_engine import check_price_alerts, send_telegram_alert
from utils.stock import search_tickers, format_price, is_korean_ticker, get_cached_exchange_rate
from config import TELEGRAM_TOKEN


# ─── 현재가 빠른 조회 ─────────────────────────────────────────────

@st.cache_data(ttl=60, show_spinner=False)
def _quick_price(ticker: str) -> float:
    try:
        fi = yf.Ticker(ticker).fast_info
        p  = getattr(fi, "last_price", None)
        if p and float(p) > 0:
            return float(p)
    except Exception:
        pass
    try:
        info = yf.Ticker(ticker).info
        return float(info.get("currentPrice") or info.get("regularMarketPrice") or 0)
    except Exception:
        return 0.0


@st.cache_data(ttl=300, show_spinner=False)
def _ticker_name(ticker: str) -> str:
    try:
        info = yf.Ticker(ticker).info
        return info.get("shortName") or info.get("longName") or ticker
    except Exception:
        return ticker


# ─── 페이지 ──────────────────────────────────────────────────────

def alerts_page():
    st.title("🔔 조건부 가격 알림")

    tg_ok = bool(TELEGRAM_TOKEN)
    if tg_ok:
        st.caption("✅ 텔레그램 연동 활성화 — 조건 충족 시 메시지가 전송됩니다.")
    else:
        st.caption("⚠️ 텔레그램 미연동 — `.env`에 `TELEGRAM_TOKEN` / `TELEGRAM_CHAT_ID`를 설정하면 알림을 받을 수 있습니다.")

    tab_add, tab_active, tab_history = st.tabs(
        ["➕ 알림 등록", "🟢 활성 알림", "📋 트리거 이력"]
    )

    # ── TAB 1: 알림 등록 ────────────────────────────────────────
    with tab_add:
        st.subheader("새 알림 규칙 등록")

        with st.form("add_alert_form", clear_on_submit=True):
            c1, c2 = st.columns([1, 1])

            with c1:
                raw_query = st.text_input(
                    "종목 검색 (이름 또는 티커)",
                    placeholder="예: 삼성전자, AAPL, NVDA",
                )
                ticker_input = ""
                name_input   = ""

                if raw_query:
                    suggestions = search_tickers(raw_query)
                    if suggestions:
                        chosen = st.selectbox("검색 결과", suggestions, key="alert_ticker_sel")
                        ticker_input = chosen.split("(")[-1].strip(")")
                        name_input   = chosen.split("(")[0].strip()
                    else:
                        ticker_input = raw_query.upper().strip()
                        name_input   = ticker_input

            with c2:
                alert_type = st.selectbox(
                    "알림 조건 유형",
                    list(ALERT_TYPE_LABELS.keys()),
                    format_func=lambda k: ALERT_TYPE_LABELS[k],
                )
                notify_tg = st.checkbox(
                    "텔레그램 알림 전송",
                    value=tg_ok,
                    disabled=not tg_ok,
                    help="토큰 미설정 시 비활성화",
                )

            st.divider()

            # 조건값 입력 (유형별 분기)
            vc1, vc2, vc3 = st.columns(3)

            if alert_type in ("target_price", "stop_loss"):
                alert_value = vc1.number_input(
                    "목표/손절 가격",
                    min_value=0.0, value=0.0, step=0.01,
                    help="한국 주식은 원화, 미국 주식은 달러 단위",
                )
                ref_price = 0.0
                if ticker_input:
                    cur = _quick_price(ticker_input)
                    if cur > 0:
                        pct = (alert_value / cur - 1) * 100 if alert_value > 0 and cur > 0 else 0
                        vc2.metric("현재가", f"{cur:,.4f}",
                                   f"{pct:+.1f}%" if alert_value > 0 else "")

            else:  # pct_up / pct_down
                ref_price = vc1.number_input(
                    "기준 매수가",
                    min_value=0.0, value=0.0, step=0.01,
                    help="이 가격 기준으로 등락률 계산",
                )
                label = "상승률 (%)" if alert_type == "pct_up" else "하락률 (%)"
                alert_value = vc2.number_input(
                    label, min_value=0.1, value=5.0, step=0.5,
                )
                if ref_price > 0:
                    target = ref_price * (1 + alert_value / 100) if alert_type == "pct_up" \
                             else ref_price * (1 - alert_value / 100)
                    vc3.metric("목표 가격", f"{target:,.4f}")

            submitted = st.form_submit_button(
                "🔔 알림 등록", type="primary", use_container_width=True
            )

        if submitted:
            if not ticker_input:
                st.error("종목을 선택해 주세요.")
            elif alert_value <= 0:
                st.error("알림 조건값을 입력해 주세요.")
            elif alert_type in ("pct_up", "pct_down") and ref_price <= 0:
                st.error("기준 매수가를 입력해 주세요.")
            else:
                if not name_input:
                    name_input = _ticker_name(ticker_input)
                add_alert(ticker_input, name_input, alert_type,
                          alert_value, ref_price, notify_tg)
                st.success(f"✅ **{name_input} ({ticker_input})** 알림이 등록되었습니다.")
                st.rerun()

        # ── 설명 카드 ─────────────────────────────────────────
        with st.expander("📖 알림 조건 유형 설명"):
            st.markdown("""
| 유형 | 발동 조건 | 활용 예 |
|---|---|---|
| 🎯 목표가 도달 | 현재가 ≥ 설정값 | "AAPL $220 돌파 시" |
| 🛑 손절가 도달 | 현재가 ≤ 설정값 | "삼성전자 60,000원 이하 시" |
| 📈 상승률 달성 | 현재가 ≥ 매수가 × (1 + %) | "매수가 대비 +10% 달성 시" |
| 📉 하락률 도달 | 현재가 ≤ 매수가 × (1 − %) | "매수가 대비 −5% 손절 시" |
""")

    # ── TAB 2: 활성 알림 ────────────────────────────────────────
    with tab_active:
        alerts = load_price_alerts()
        active_alerts = [a for a in alerts if a.get("enabled") and not a.get("triggered")]
        paused_alerts = [a for a in alerts if not a.get("enabled") and not a.get("triggered")]

        # 지금 확인 버튼
        col_check, col_info = st.columns([1, 3])
        check_now = col_check.button(
            "🔍 지금 전체 확인", type="primary", use_container_width=True
        )
        col_info.caption(
            f"활성 {len(active_alerts)}개 | 일시중지 {len(paused_alerts)}개  "
            "— 버튼을 누르면 모든 활성 알림 조건을 즉시 체크합니다."
        )

        if check_now:
            with st.spinner("조건 체크 중..."):
                triggered = check_price_alerts()
            if triggered:
                for t in triggered:
                    st.toast(
                        f"🔔 {t['name']} ({t['ticker']}) — {ALERT_TYPE_LABELS[t['type']]}",
                        icon="🚨",
                    )
                st.success(f"{len(triggered)}개 알림이 발동되었습니다!")
            else:
                st.info("발동된 알림이 없습니다.")
            st.rerun()

        st.divider()

        if not active_alerts and not paused_alerts:
            st.info("등록된 알림 규칙이 없습니다. '알림 등록' 탭에서 추가해 주세요.")
        else:
            # ── 현재가 실시간 표시 ──────────────────────────
            all_rules = active_alerts + paused_alerts
            tickers_needed = list({a["ticker"] for a in all_rules})
            cur_prices = {t: _quick_price(t) for t in tickers_needed}
            rate = get_cached_exchange_rate()

            def _progress_val(alert: dict, current: float) -> float | None:
                """조건 달성률 (0~1) 계산"""
                atype = alert["type"]
                val   = float(alert["value"])
                ref   = float(alert.get("ref_price") or 0)
                if current <= 0:
                    return None
                if atype == "target_price":
                    start = ref if ref > 0 else current * 0.9
                    return min(max((current - start) / (val - start), 0), 1) if val != start else 1.0
                if atype == "stop_loss":
                    start = ref if ref > 0 else current * 1.1
                    return min(max((start - current) / (start - val), 0), 1) if val != start else 1.0
                if atype == "pct_up" and ref > 0:
                    target = ref * (1 + val / 100)
                    return min(max((current - ref) / (target - ref), 0), 1)
                if atype == "pct_down" and ref > 0:
                    target = ref * (1 - val / 100)
                    return min(max((ref - current) / (ref - target), 0), 1)
                return None

            for section_title, section_list in [
                ("🟢 활성 알림", active_alerts),
                ("⏸️ 일시중지", paused_alerts),
            ]:
                if not section_list:
                    continue
                st.markdown(f"##### {section_title}")

                for a in section_list:
                    t       = a["ticker"]
                    current = cur_prices.get(t, 0.0)
                    is_kr   = is_korean_ticker(t)
                    cur_str = format_price(current, t) if current > 0 else "조회실패"
                    prog    = _progress_val(a, current)

                    with st.container(border=True):
                        h1, h2, h3 = st.columns([3, 2, 2])

                        h1.markdown(
                            f"**{a['name']}** `{t}`  "
                            f"<span style='font-size:11px;color:gray'>"
                            f"ID: {a['id']} | 등록: {a['created_at']}</span>",
                            unsafe_allow_html=True,
                        )
                        h2.metric("현재가", cur_str)

                        # 조건 설명
                        atype = a["type"]
                        val   = a["value"]
                        ref   = a.get("ref_price", 0)
                        if atype in ("target_price", "stop_loss"):
                            cond_str = f"{ALERT_TYPE_LABELS[atype].split('(')[0].strip()} → {val:,.4f}"
                        else:
                            cond_str = f"{ALERT_TYPE_LABELS[atype].split('(')[0].strip()} → {val:+.1f}% (기준 {ref:,.4f})"
                        h3.caption(cond_str)

                        # 달성률 프로그레스바
                        if prog is not None:
                            pct_label = f"조건까지 {prog*100:.0f}%"
                            color = "green" if prog >= 0.8 else "orange" if prog >= 0.5 else "gray"
                            st.progress(float(prog), text=pct_label)

                        # 버튼
                        b1, b2, b3, _ = st.columns([1, 1, 1, 3])
                        if b1.button(
                            "⏸️ 중지" if a.get("enabled") else "▶️ 활성화",
                            key=f"tog_{a['id']}", use_container_width=True,
                        ):
                            toggle_alert(a["id"])
                            st.rerun()

                        if b2.button("🗑️ 삭제", key=f"del_{a['id']}", use_container_width=True):
                            delete_alert(a["id"])
                            st.rerun()

                        tg_icon = "📱 텔레그램" if a.get("notify_telegram") else "🔕 앱만"
                        b3.caption(tg_icon)

    # ── TAB 3: 트리거 이력 ──────────────────────────────────────
    with tab_history:
        st.subheader("📋 발동된 알림 이력")

        alerts = load_price_alerts()
        triggered_list = [a for a in alerts if a.get("triggered")]

        if not triggered_list:
            st.info("아직 발동된 알림이 없습니다.")
        else:
            triggered_list.sort(
                key=lambda x: x.get("triggered_at") or "", reverse=True
            )

            rows = []
            for a in triggered_list:
                atype = a["type"]
                val   = a["value"]
                ref   = a.get("ref_price", 0)
                if atype in ("target_price", "stop_loss"):
                    cond = f"{val:,.4f}"
                else:
                    cond = f"{val:+.1f}% (기준 {ref:,.4f})"
                rows.append({
                    "종목":       a["name"],
                    "티커":       a["ticker"],
                    "유형":       ALERT_TYPE_LABELS[atype].split("(")[0].strip(),
                    "조건값":     cond,
                    "발동가":     f"{a.get('triggered_price', 0):,.4f}",
                    "발동시각":   a.get("triggered_at", "-"),
                    "텔레그램":   "✅" if a.get("notify_telegram") else "—",
                })

            st.dataframe(
                pd.DataFrame(rows),
                use_container_width=True,
                hide_index=True,
            )

            st.divider()
            st.markdown("##### 개별 재활성화")
            for a in triggered_list[:10]:
                c1, c2 = st.columns([4, 1])
                c1.markdown(
                    f"**{a['name']}** `{a['ticker']}` — {a.get('triggered_at','')} "
                    f"@ {a.get('triggered_price', 0):,.4f}"
                )
                if c2.button("🔄 재활성화", key=f"reset_{a['id']}", use_container_width=True):
                    reset_alert(a["id"])
                    st.rerun()

            if st.button("🗑️ 발동 이력 전체 삭제", type="secondary"):
                from data.price_alerts import save_price_alerts
                save_price_alerts([a for a in alerts if not a.get("triggered")])
                st.rerun()
