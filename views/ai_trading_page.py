import streamlit as st
import pandas as pd
import json
import os
import numpy as np
import yfinance as yf
import time
from datetime import datetime, timedelta
import plotly.graph_objects as go
from utils.indicators import get_trading_signals
from utils.ai_logic import generate_trade_rationale, check_buy_safety_with_news
from utils.stock import get_cached_exchange_rate
from utils.alert_engine import send_telegram_alert
from data.favorites import load_favorites
from config import AI_MODEL

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AI_PORTFOLIO_FILE       = os.path.join(BASE_DIR, "ai_portfolio.json")
AI_TRADING_HISTORY_FILE = os.path.join(BASE_DIR, "ai_trading_history.json")
AI_ARCHIVE_FILE         = os.path.join(BASE_DIR, "ai_trading_archive.json")
DAEMON_STATUS_FILE      = os.path.join(BASE_DIR, "daemon_status.json")

INITIAL_BALANCE    = 10_000_000.0
TICKER_GROUPS_FILE = os.path.join(BASE_DIR, "ticker_groups.json")


# ─── 파일 I/O ─────────────────────────────────────────────────────────────────

def load_ai_data(file_path, default_type="list"):
    from utils.file_lock_util import load_json_safe
    return load_json_safe(file_path, default_type)


def save_ai_data(file_path, data):
    from utils.file_lock_util import save_json_safe
    if not save_json_safe(file_path, data):
        st.error(f"파일 저장 실패: {file_path}")


# ─── 종목 그룹 I/O ────────────────────────────────────────────────────────────

def load_ticker_groups() -> dict:
    """ticker_groups.json 로드. 없으면 빈 dict."""
    try:
        if os.path.exists(TICKER_GROUPS_FILE):
            with open(TICKER_GROUPS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def save_ticker_groups(groups: dict):
    try:
        with open(TICKER_GROUPS_FILE, "w", encoding="utf-8") as f:
            json.dump(groups, f, ensure_ascii=False, indent=2)
    except Exception as e:
        st.error(f"그룹 저장 실패: {e}")


def _get_daemon_tickers() -> list:
    """데몬 운용 종목 = 현재 보유 종목 + 관심 종목 합집합."""
    portfolio = load_ai_data(AI_PORTFOLIO_FILE, "dict")
    holdings  = list(portfolio.get("holdings", {}).keys())
    try:
        favs = list(load_favorites() or [])
    except Exception:
        favs = []
    merged = list(dict.fromkeys(holdings + favs))
    return merged


# ─── 환율 ─────────────────────────────────────────────────────────────────────

def get_exchange_rate() -> float:
    """환율(USD/KRW) 조회 — utils.stock.get_cached_exchange_rate() 위임."""
    return get_cached_exchange_rate()


# ─── 보조 함수 ────────────────────────────────────────────────────────────────

def _show_daemon_status():
    """daemon_status.json을 읽어 데몬 상태 표시."""
    status_data = load_ai_data(DAEMON_STATUS_FILE, "dict")
    if not status_data or "status" not in status_data:
        st.caption("ℹ️ 백그라운드 데몬 상태 확인 불가 (데몬이 실행 중이지 않을 수 있습니다)")
        return
    status  = status_data.get("status", "unknown")
    updated = status_data.get("last_updated", "")
    icons   = {"running": "🟢", "scanning": "🔄", "idle": "⏸️", "error": "🔴"}
    icon    = icons.get(status, "⚪")
    st.caption(f"{icon} 데몬 상태: **{status}** | 마지막 업데이트: {updated}")


def _calc_holdings_value(holdings: dict, rate: float) -> float:
    total = 0.0
    for ticker, data in holdings.items():
        try:
            shares = data.get("shares", 0) if isinstance(data, dict) else int(data)
            if shares <= 0:
                continue
            hist = yf.Ticker(ticker).history(period="1d")
            if not hist.empty:
                pr = float(hist["Close"].iloc[-1])
                price_krw = pr if (ticker.upper().endswith(".KS") or ticker.upper().endswith(".KQ")) else pr * rate
                total += price_krw * shares
        except Exception:
            continue
    return total

# ─── 실현/미실현 손익 계산 ────────────────────────────────────────────────────

def _avg_buy_price(history: list, ticker: str) -> float:
    """history에서 ticker 매수 기록의 가중평균 매수단가 계산."""
    total_cost   = 0.0
    total_shares = 0
    for r in history:
        if r.get("ticker") == ticker and r.get("action") == "BUY":
            price  = r.get("price_krw", 0) or 0
            shares = r.get("shares", 0) or 0
            total_cost   += price * shares
            total_shares += shares
    return total_cost / total_shares if total_shares > 0 else 0.0


def _calc_realized_pnl(history: list) -> float:
    """매도 기록에서 실현 손익 합산."""
    total = 0.0
    for r in history:
        if r.get("action") != "SELL":
            continue
        ticker     = r.get("ticker", "")
        sell_price = r.get("price_krw", 0) or 0
        shares     = r.get("shares", 0) or 0
        # 해당 종목 매수 평단가로 손익 계산
        buy_price = _avg_buy_price(history, ticker)
        if buy_price > 0:
            total += (sell_price - buy_price) * shares
    return total


def _get_realized_rows(history: list) -> list:
    """실현 손익 내역 rows — SELL 기록 기준."""
    rows = []
    for r in sorted(history, key=lambda x: x.get("timestamp",""), reverse=True):
        if r.get("action") != "SELL":
            continue
        ticker     = r.get("ticker", "")
        sell_price = r.get("price_krw", 0) or 0
        shares     = r.get("shares", 0) or 0
        buy_price  = _avg_buy_price(history, ticker)
        pnl        = (sell_price - buy_price) * shares
        pnl_pct    = (sell_price - buy_price) / buy_price * 100 if buy_price > 0 else 0.0
        rows.append({
            "매도일시":  r.get("timestamp", ""),
            "종목":      ticker,
            "수량":      shares,
            "매수가(원)": round(buy_price, 0),
            "매도가(원)": round(sell_price, 0),
            "손익(원)":   round(pnl, 0),
            "수익률(%)":  round(pnl_pct, 2),
            "매도 사유":  r.get("reason", "")[:40] if r.get("reason") else "",
        })
    return rows


def _calc_holdings_detail(holdings: dict, history: list, rate: float):
    """
    보유 종목별 미실현 손익 계산.
    반환: (holding_rows, total_stock_value, total_unrealized_pnl, total_buy_amount)
    """
    rows                 = []
    total_stock_value    = 0.0
    total_unrealized_pnl = 0.0
    total_buy_amount     = 0.0

    for ticker, data in holdings.items():
        try:
            shares = data.get("shares", 0) if isinstance(data, dict) else int(data)
            if shares <= 0:
                continue
            buy_time_str = data.get("first_buy_time", "") if isinstance(data, dict) else ""
            max_p        = data.get("max_price_krw", 0) if isinstance(data, dict) else 0

            # 현재가
            hist = yf.Ticker(ticker).history(period="1d")
            price_krw = 0.0
            if not hist.empty:
                pr = float(hist["Close"].iloc[-1])
                price_krw = pr if (ticker.upper().endswith(".KS") or ticker.upper().endswith(".KQ")) else pr * rate

            # 평균 매수단가 (history 기반)
            avg_price = _avg_buy_price(history, ticker)
            buy_amount  = avg_price * shares
            eval_amount = price_krw * shares
            unrealized  = (price_krw - avg_price) * shares if avg_price > 0 else 0.0
            pnl_pct     = (price_krw - avg_price) / avg_price * 100 if avg_price > 0 else 0.0
            drawdown    = (price_krw - max_p) / max_p * 100 if max_p > 0 and price_krw > 0 else 0.0

            days_held = "-"
            if buy_time_str:
                dt = datetime.strptime(buy_time_str, "%Y-%m-%d %H:%M:%S")
                days_held = f"{(datetime.now() - dt).days}일"

            total_stock_value    += eval_amount
            total_unrealized_pnl += unrealized
            total_buy_amount     += buy_amount

            rows.append({
                "종목":           ticker,
                "수량":           shares,
                "매수단가(원)":   round(avg_price, 0),
                "현재가(원)":     round(price_krw, 0),
                "매수금액(원)":   round(buy_amount, 0),
                "평가액(원)":     round(eval_amount, 0),
                "미실현손익(원)": round(unrealized, 0),
                "수익률(%)":      round(pnl_pct, 2),
                "고점대비(%)":    round(drawdown, 2),
                "보유기간":       days_held,
            })
        except Exception:
            rows.append({
                "종목": ticker, "수량": "?",
                "매수단가(원)": None, "현재가(원)": None,
                "매수금액(원)": None, "평가액(원)": None,
                "미실현손익(원)": None, "수익률(%)": None,
                "고점대비(%)": None, "보유기간": "-",
            })

    return rows, total_stock_value, total_unrealized_pnl, total_buy_amount


def _run_immediate_analysis(portfolio: dict, history: list, rate: float):
    favs = load_favorites()
    if not favs:
        st.warning("관심 종목이 없습니다. 먼저 관심 종목을 등록해주세요.")
        return

    progress = st.progress(0, text="AI가 지표를 분석 중입니다...")
    results  = []

    for i, ticker in enumerate(favs):
        progress.progress((i + 1) / len(favs), text=f"분석 중: {ticker}")
        try:
            df = yf.download(ticker, period="2y", progress=False)
            if df.empty:
                continue

            prices  = df["Close"][ticker] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
            volumes = df["Volume"][ticker] if isinstance(df.columns, pd.MultiIndex) else df["Volume"]
            sig     = get_trading_signals(prices, volumes=volumes)

            if "적극" not in sig.get("status", ""):
                time.sleep(0.5)
                continue

            price_usd = float(prices.iloc[-1])
            price_krw = price_usd * rate
            action    = "BUY" if "매수" in sig["status"] else "SELL"
            score     = sig.get("final_score", 0)

            if action == "BUY":
                st.write(f"🔍 {ticker} 관련 최신 뉴스 분석 중...")
                raw_news = yf.Ticker(ticker).news
                is_safe, news_reason = check_buy_safety_with_news(AI_MODEL, ticker, raw_news)
                if not is_safe:
                    st.warning(f"🚫 {ticker} 매수 취소: {news_reason}")
                    send_telegram_alert(f"⚠️ *수동 매수 취소*\n\n*종목*: {ticker}\n*이유*: {news_reason}")
                    continue

            holdings = portfolio.get("holdings", {})
            balance  = portfolio.get("balance", INITIAL_BALANCE)
            executed = False
            shares_executed = 0

            if action == "BUY":
                ratio         = 1.0 if score >= 10 else (0.8 if score >= 9 else 0.5)
                target_val    = 1_000_000 * ratio
                cur_data      = holdings.get(ticker, {"shares": 0})
                cur_shares    = cur_data.get("shares", 0) if isinstance(cur_data, dict) else int(cur_data)
                needed_val    = target_val - cur_shares * price_krw
                shares_to_buy = int(min(needed_val, balance) // price_krw)
                if shares_to_buy > 0:
                    balance -= shares_to_buy * price_krw
                    if ticker not in holdings or not isinstance(holdings[ticker], dict):
                        holdings[ticker] = {
                            "shares": shares_to_buy,
                            "buy_price_krw": price_krw,
                            "max_price_krw": price_krw,
                            "first_buy_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        }
                    else:
                        holdings[ticker]["shares"] += shares_to_buy
                        holdings[ticker]["max_price_krw"] = max(
                            holdings[ticker].get("max_price_krw", price_krw), price_krw
                        )
                    executed = True
                    shares_executed = shares_to_buy

            elif action == "SELL":
                cur_data       = holdings.get(ticker, {"shares": 0})
                shares_to_sell = cur_data.get("shares", 0) if isinstance(cur_data, dict) else int(cur_data)
                if shares_to_sell > 0:
                    balance += shares_to_sell * price_krw
                    del holdings[ticker]
                    executed = True
                    shares_executed = shares_to_sell

            if executed:
                portfolio["balance"]  = balance
                portfolio["holdings"] = holdings
                save_ai_data(AI_PORTFOLIO_FILE, portfolio)

                sig_summary  = "; ".join(sig.get("signals", []))
                ai_rationale = generate_trade_rationale(AI_MODEL, ticker, action, sig_summary, "unknown")

                history.append({
                    "timestamp":    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "ticker":       ticker,
                    "action":       action,
                    "price_krw":    round(price_krw, 0),
                    "shares":       shares_executed,
                    "ai_rationale": ai_rationale,
                    "reason":       sig_summary,
                })
                results.append(f"✅ {ticker} **{action}** ({shares_executed}주, 잔액: {balance:,.0f}원)")
                send_telegram_alert(
                    f"🚀 *수동 매매 실행 리포트*\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"📈 *종목*: {ticker}\n"
                    f"⚡ *동작*: {'🔵 매수(BUY)' if action == 'BUY' else '🔴 매도(SELL)'}\n"
                    f"💵 *체결가*: {price_krw:,.0f}원\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"💡 *AI 투자 근거*:\n_{ai_rationale}_\n\n"
                    f"📊 *기술적 판단*:\n`{sig_summary}`\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"💰 *계좌 잔액*: {balance:,.0f}원"
                )
            time.sleep(1)

        except Exception as e:
            st.warning(f"⚠️ {ticker} 분석 중 오류: {e}")
            continue

    progress.empty()
    if results:
        save_ai_data(AI_TRADING_HISTORY_FILE, history)
        st.success("분석 및 매매 결정 완료!")
        for r in results:
            st.write(r)
        st.rerun()
    else:
        st.info("현재 적극 매수/매도 신호가 감지된 종목이 없습니다.")


def _show_archive(archive: list):
    if not archive:
        return
    with st.expander(f"📂 이전 AI 결과 조회 ({len(archive)}건)"):
        for arch in reversed(archive):
            final_bal = arch.get("final_balance", 0)
            profit    = (final_bal - INITIAL_BALANCE) / INITIAL_BALANCE * 100
            st.write(
                f"**기간:** {arch.get('date','알 수 없음')} | "
                f"**최종 잔액:** {final_bal:,.0f}원 | "
                f"**수익률:** {profit:+.2f}%"
            )
            if arch.get("history"):
                st.dataframe(pd.DataFrame(arch["history"]), use_container_width=True, hide_index=True)
            st.divider()


def _reset_section(history: list, portfolio: dict):
    st.write("**새 AI 자율 매매 시작 (초기화)**")
    st.warning("⚠️ 초기화하면 현재 매매 기록이 아카이브로 이동하고 잔액이 1,000만원으로 리셋됩니다.")
    confirm = st.checkbox("위 내용을 확인했으며, 초기화를 진행합니다.")
    if confirm and st.button("🔄 초기화 실행", type="secondary"):
        current_archive = load_ai_data(AI_ARCHIVE_FILE, "list")
        current_archive.append({
            "date":          datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "history":       history,
            "final_balance": portfolio.get("balance", INITIAL_BALANCE),
        })
        save_ai_data(AI_ARCHIVE_FILE, current_archive)
        save_ai_data(AI_PORTFOLIO_FILE, {"balance": INITIAL_BALANCE, "holdings": {}})
        save_ai_data(AI_TRADING_HISTORY_FILE, [])
        st.cache_data.clear()
        st.success("초기화 완료! 새 매매 세션을 시작합니다.")
        st.rerun()


# ─── 메인 페이지 ──────────────────────────────────────────────────────────────

def ai_trading_page():
    st.title("🤖 AI 자율 매매 시스템")
    _show_daemon_status()

    portfolio = load_ai_data(AI_PORTFOLIO_FILE, "dict")
    history   = load_ai_data(AI_TRADING_HISTORY_FILE, "list")
    archive   = load_ai_data(AI_ARCHIVE_FILE, "list")
    rate      = get_exchange_rate()

    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "📊 현황 모니터링", "📋 매매 일지", "📈 성과 분석 & 백테스트", "📁 종목 그룹 관리", "⚡ 단타 신호",
    ])

    # ── TAB 1: 현황 모니터링 ──────────────────────────────────────────────────
    with tab1:
        balance  = portfolio.get("balance", INITIAL_BALANCE)
        holdings = portfolio.get("holdings", {})

        realized_pnl = _calc_realized_pnl(history)
        holding_rows, total_stock_value, total_unrealized_pnl, total_buy_amount = \
            _calc_holdings_detail(holdings, history, rate)

        total_value = balance + total_stock_value
        total_pnl   = realized_pnl + total_unrealized_pnl
        profit_rate = (total_value - INITIAL_BALANCE) / INITIAL_BALANCE * 100

        # ── 자산 요약 카드
        st.subheader("💰 현재 자산 현황")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("예수금(현금)",  f"{balance:,.0f}원")
        c2.metric("주식 평가액",   f"{total_stock_value:,.0f}원",
                  delta=f"미실현 {total_unrealized_pnl:+,.0f}원",
                  delta_color="normal" if total_unrealized_pnl >= 0 else "inverse")
        c3.metric("총 평가 자산",  f"{total_value:,.0f}원",
                  delta=f"{profit_rate:+.2f}%",
                  delta_color="normal" if profit_rate >= 0 else "inverse")
        c4.metric("실현 손익",     f"{realized_pnl:+,.0f}원",
                  delta_color="normal" if realized_pnl >= 0 else "inverse")

        # ── 손익 요약 3칸
        col_r, col_u, col_t = st.columns(3)
        col_r.info(f"✅ **실현 손익** {realized_pnl:+,.0f}원")
        col_u.info(f"📊 **미실현 손익** {total_unrealized_pnl:+,.0f}원")
        col_t.info(f"{'🟢' if total_pnl >= 0 else '🔴'} **총 손익** {total_pnl:+,.0f}원")

        # ── 보유 종목 미실현 손익 테이블
        if holding_rows:
            st.subheader("📦 보유 종목 — 미실현 손익")
            df_hold = pd.DataFrame(holding_rows)
            def _style_hold(styler):
                for col in ["미실현손익(원)", "수익률(%)"]:
                    if col in df_hold.columns:
                        styler.applymap(
                            lambda v: f"color: {'#4CAF50' if isinstance(v,(int,float)) and v > 0 else '#f44336'}"
                            if isinstance(v,(int,float)) else "", subset=[col]
                        )
                styler.format({
                    "매수단가(원)":   "{:,.0f}",
                    "현재가(원)":     "{:,.0f}",
                    "평가액(원)":     "{:,.0f}",
                    "매수금액(원)":   "{:,.0f}",
                    "미실현손익(원)": "{:+,.0f}",
                    "수익률(%)":      "{:+.2f}",
                }, na_rep="-")
                return styler
            st.dataframe(_style_hold(df_hold.style), use_container_width=True, hide_index=True)

        # ── 실현 손익 내역 테이블
        realized_rows = _get_realized_rows(history)
        if realized_rows:
            st.subheader("💸 실현 손익 내역")
            df_real = pd.DataFrame(realized_rows)
            def _style_real(styler):
                for col in ["손익(원)", "수익률(%)"]:
                    if col in df_real.columns:
                        styler.applymap(
                            lambda v: f"color: {'#4CAF50' if isinstance(v,(int,float)) and v > 0 else '#f44336'}"
                            if isinstance(v,(int,float)) else "", subset=[col]
                        )
                styler.format({
                    "매수가(원)": "{:,.0f}",
                    "매도가(원)": "{:,.0f}",
                    "손익(원)":   "{:+,.0f}",
                    "수익률(%)":  "{:+.2f}",
                }, na_rep="-")
                return styler
            st.dataframe(_style_real(df_real.style), use_container_width=True, hide_index=True)
        else:
            st.caption("아직 매도 완료된 종목이 없습니다.")

        st.divider()
        st.subheader("⚡ AI 실시간 매매 실행")
        if st.button("지금 바로 분석 및 매매 결정", type="primary"):
            _run_immediate_analysis(portfolio, history, rate)

        st.divider()
        st.subheader("⚙️ 관리")
        _show_archive(archive)
        _reset_section(history, portfolio)

    # ── TAB 2: 매매 일지 ──────────────────────────────────────────────────────
    with tab2:
        st.subheader("📋 AI 매매 일지")
        if history:
            df_hist = pd.DataFrame(history).sort_values("timestamp", ascending=False)
            display_cols = {
                "timestamp": "시간", "ticker": "종목", "action": "매매",
                "price_krw": "가격(원)", "shares": "수량",
                "ai_rationale": "AI 투자 근거",
                "result_7d": "7일 성과", "result_30d": "30일 성과",
            }
            for col in display_cols:
                if col not in df_hist.columns:
                    df_hist[col] = None
            df_display = df_hist[list(display_cols.keys())].copy()
            df_display.rename(columns=display_cols, inplace=True)

            def _style_df(styler):
                styler.applymap(
                    lambda v: "color: #1f77b4" if v == "BUY" else "color: #d62728",
                    subset=["매매"]
                )
                for col_name in ["7일 성과", "30일 성과"]:
                    if col_name in df_display.columns:
                        styler.applymap(
                            lambda v: f"color: {'#1f77b4' if isinstance(v, (int, float)) and v > 0 else '#d62728'}" if pd.notnull(v) else "",
                            subset=[col_name]
                        )
                        styler.format("{:+.2f}%", subset=[col_name], na_rep="-")
                return styler
            st.dataframe(_style_df(df_display.style), use_container_width=True, hide_index=True)
        else:
            st.info("아직 매매 기록이 없습니다.")

    # ── TAB 3: 성과 분석 & 백테스트 ──────────────────────────────────────────
    with tab3:
        _show_analysis_and_backtest(history, rate)

    # ── TAB 4: 종목 그룹 관리 ─────────────────────────────────────────────────
    with tab4:
        _show_group_manager()

    # ── TAB 5: 단타 신호 ──────────────────────────────────────────────────────
    with tab5:
        _show_scalping_tab()


# ─── 성과 분석 & 백테스트 ─────────────────────────────────────────────────────

def _show_analysis_and_backtest(history: list, rate: float):
    inner1, inner2 = st.tabs(["📊 실거래 성과 분석", "🔬 전략 백테스트"])
    with inner1:
        _show_real_performance(history)
    with inner2:
        _show_backtest_ui(rate)


def _show_real_performance(history: list):
    if not history:
        st.info("매매 기록이 없습니다. 데몬이 거래를 실행하면 자동으로 분석됩니다.")
        return

    df = pd.DataFrame(history)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df["week"]      = df["timestamp"].dt.to_period("W")

    st.subheader("📌 전체 요약")
    res7  = df[df["result_7d"].notnull()].copy()  if "result_7d"  in df.columns else pd.DataFrame()
    res30 = df[df["result_30d"].notnull()].copy() if "result_30d" in df.columns else pd.DataFrame()

    buy_cnt  = len(df[df["action"] == "BUY"])
    sell_cnt = len(df[df["action"] == "SELL"])
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("총 거래 횟수", f"{len(df)}회", f"매수 {buy_cnt} / 매도 {sell_cnt}")

    if not res7.empty:
        wr7 = (res7["result_7d"] > 0).mean() * 100
        av7 = res7["result_7d"].mean() * 100
        c2.metric("7일 승률", f"{wr7:.1f}%", f"평균 {av7:+.2f}%")
    else:
        c2.metric("7일 승률", "-", "데이터 부족")

    if not res30.empty:
        wr30 = (res30["result_30d"] > 0).mean() * 100
        av30 = res30["result_30d"].mean() * 100
        c3.metric("30일 승률", f"{wr30:.1f}%", f"평균 {av30:+.2f}%")
    else:
        c3.metric("30일 승률", "-", "데이터 부족")

    if not res7.empty:
        best  = res7.loc[res7["result_7d"].idxmax()]
        worst = res7.loc[res7["result_7d"].idxmin()]
        c4.metric("최고 7일 성과", f"{best['result_7d']*100:+.2f}%",  best["ticker"])
        c5.metric("최저 7일 성과", f"{worst['result_7d']*100:+.2f}%", worst["ticker"])

    st.divider()
    st.subheader("📅 주간 평균 수익률 (7일 기준) vs 목표 5%")
    if not res7.empty:
        weekly = res7.groupby("week")["result_7d"].mean().reset_index()
        weekly["week_str"]   = weekly["week"].astype(str)
        weekly["profit_pct"] = weekly["result_7d"] * 100
        weekly["color"]      = weekly["profit_pct"].apply(
            lambda x: "#2196F3" if x >= 5 else ("#4CAF50" if x >= 0 else "#f44336")
        )
        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=weekly["week_str"], y=weekly["profit_pct"],
            marker_color=weekly["color"],
            text=[f"{v:+.2f}%" for v in weekly["profit_pct"]],
            textposition="outside", name="주간 평균 수익률"
        ))
        fig.add_hline(y=5,  line_dash="dash", line_color="#FF9800",
                      annotation_text="목표 +5%", annotation_position="top right")
        fig.add_hline(y=0,  line_color="gray", line_width=0.5)
        fig.update_layout(
            height=350, margin=dict(t=30, b=20),
            xaxis_title="주차", yaxis_title="수익률 (%)",
            plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#fafafa"),
            yaxis=dict(gridcolor="rgba(255,255,255,0.1)"),
        )
        st.plotly_chart(fig, use_container_width=True)
        achieved = (weekly["profit_pct"] >= 5).sum()
        total_w  = len(weekly)
        st.caption(f"📊 주당 5% 목표 달성: **{achieved}/{total_w}주** ({achieved/total_w*100:.0f}%)")
    else:
        st.info("7일이 경과한 거래 데이터가 쌓이면 주간 차트가 표시됩니다.")

    st.divider()
    st.subheader("📈 누적 수익률 곡선")
    if not res7.empty:
        rs = res7.sort_values("timestamp").copy()
        rs["cumulative"] = (1 + rs["result_7d"]).cumprod() - 1
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(
            x=rs["timestamp"], y=rs["cumulative"] * 100,
            mode="lines+markers",
            line=dict(color="#2196F3", width=2),
            marker=dict(size=5),
            fill="tozeroy", fillcolor="rgba(33,150,243,0.1)",
            name="누적 수익률"
        ))
        fig2.add_hline(y=0, line_color="gray", line_width=0.5)
        fig2.update_layout(
            height=300, margin=dict(t=20, b=20),
            xaxis_title="날짜", yaxis_title="누적 수익률 (%)",
            plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#fafafa"),
            yaxis=dict(gridcolor="rgba(255,255,255,0.1)"),
        )
        st.plotly_chart(fig2, use_container_width=True)

    st.divider()
    st.subheader("🏷️ 종목별 성과")
    if not res7.empty:
        perf = res7.groupby("ticker").agg(
            거래횟수=("result_7d", "count"),
            평균7일수익=("result_7d", "mean"),
            최대7일수익=("result_7d", "max"),
            최소7일수익=("result_7d", "min"),
        ).reset_index()
        perf["승률(%)"] = (
            res7.groupby("ticker").apply(lambda x: (x["result_7d"] > 0).mean()).values * 100
        ).round(1)
        for col in ["평균7일수익", "최대7일수익", "최소7일수익"]:
            perf[col] = (perf[col] * 100).round(2)
        perf = perf.sort_values("평균7일수익", ascending=False)
        st.dataframe(perf, use_container_width=True, hide_index=True)


# ─── 백테스트 ─────────────────────────────────────────────────────────────────

@st.cache_data(ttl=1800, show_spinner=False)
def _fetch_ticker_data(ticker: str, period: str, rate: float):
    """종목 데이터 다운로드 및 KRW 가격 변환."""
    df = yf.download(ticker, period=period, progress=False)
    if df.empty or len(df) < 60:
        return None, None, None, None
    is_us   = not (ticker.upper().endswith(".KS") or ticker.upper().endswith(".KQ"))
    prices  = df["Close"][ticker] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
    volumes = df["Volume"][ticker] if isinstance(df.columns, pd.MultiIndex) else df["Volume"]
    prices_krw = prices * rate if is_us else prices
    return prices, prices_krw, volumes, df.index.tolist()


@st.cache_data(ttl=1800, show_spinner=False)
def _run_portfolio_backtest(
    tickers: tuple, period: str, initial_balance: float,
    budget_per_trade: float, trailing_stop_pct: float, rate: float
) -> dict:
    """
    단일 포트폴리오 방식 백테스트.
    모든 종목이 하나의 잔액(initial_balance)을 공유하며,
    같은 날 여러 신호 발생 시 final_score 높은 순으로 매수.
    """
    try:
        spy_df     = yf.download("SPY", period=period, progress=False)
        spy_prices = spy_df["Close"] if not spy_df.empty else None

        # ── 종목별 데이터 사전 로드 ────────────────────────
        ticker_data = {}
        for ticker in tickers:
            prices, prices_krw, volumes, dates = _fetch_ticker_data(ticker, period, rate)
            if prices is None:
                continue
            ticker_data[ticker] = {
                "prices": prices, "prices_krw": prices_krw,
                "volumes": volumes, "dates": dates,
            }

        if not ticker_data:
            return {"error": "유효한 종목 데이터 없음"}

        # 공통 날짜 인덱스 (가장 긴 종목 기준)
        all_dates = sorted(set(
            d for td in ticker_data.values() for d in td["dates"]
        ))

        # ── 포트폴리오 상태 ────────────────────────────────
        balance   = initial_balance
        holdings  = {}   # ticker -> {shares, buy_price_krw, max_price_krw}
        trades    = []
        equity    = []

        for date in all_dates:
            date_str   = date.strftime("%Y-%m-%d")
            port_value = balance

            # 보유 종목 평가액 합산
            for ticker, pos in list(holdings.items()):
                td = ticker_data.get(ticker)
                if td is None:
                    continue
                pkrw = td["prices_krw"]
                if date not in pkrw.index:
                    continue
                cur = float(pkrw.loc[date])
                if not np.isfinite(cur) or cur <= 0:
                    continue
                port_value += pos["shares"] * cur

                # Trailing Stop 체크
                if cur <= pos["max_price_krw"] * (1 - trailing_stop_pct / 100):
                    pnl = (cur - pos["buy_price_krw"]) / pos["buy_price_krw"] * 100
                    proceeds = pos["shares"] * cur
                    balance += proceeds
                    port_value = balance  # 갱신
                    trades.append({
                        "날짜": date_str, "종목": ticker, "매매": "SELL(Trail)",
                        "가격(원)": round(cur, 0), "수량": pos["shares"],
                        "손익(%)": round(pnl, 2), "잔액(원)": round(balance, 0),
                    })
                    del holdings[ticker]
                elif cur > pos["max_price_krw"]:
                    holdings[ticker]["max_price_krw"] = cur

            equity.append({"date": date, "total": port_value})

            # ── 신호 수집 (이 날짜에 신호 있는 종목들) ──────
            buy_signals  = []
            sell_signals = []

            for ticker, td in ticker_data.items():
                if date not in td["dates"]:
                    continue
                idx = td["dates"].index(date)
                if idx < 60:
                    continue

                prices_slice  = td["prices"].iloc[:idx+1]
                volumes_slice = td["volumes"].iloc[:idx+1]

                try:
                    spy_sub = spy_prices.loc[:date] if spy_prices is not None else None
                    sig     = get_trading_signals(prices_slice, volumes=volumes_slice, spy_prices=spy_sub)
                except Exception:
                    continue

                status = sig.get("status", "")
                if "적극" not in status:
                    continue

                pkrw = td["prices_krw"]
                if date not in pkrw.index:
                    continue
                cur = float(pkrw.loc[date])
                if not np.isfinite(cur) or cur <= 0:
                    continue

                score = sig.get("final_score", 0)

                if "매수" in status and ticker not in holdings:
                    buy_signals.append((score, ticker, cur, sig))
                elif "매도" in status and ticker in holdings:
                    sell_signals.append((ticker, cur))

            # ── 매도 먼저 처리 ────────────────────────────────
            for ticker, cur in sell_signals:
                pos = holdings.get(ticker)
                if not pos:
                    continue
                pnl = (cur - pos["buy_price_krw"]) / pos["buy_price_krw"] * 100
                balance += pos["shares"] * cur
                trades.append({
                    "날짜": date_str, "종목": ticker, "매매": "SELL",
                    "가격(원)": round(cur, 0), "수량": pos["shares"],
                    "손익(%)": round(pnl, 2), "잔액(원)": round(balance, 0),
                })
                del holdings[ticker]

            # ── 점수 높은 순으로 매수 ─────────────────────────
            buy_signals.sort(key=lambda x: x[0], reverse=True)
            for score, ticker, cur, sig in buy_signals:
                if balance <= 0:
                    break
                ratio   = 1.0 if score >= 10 else (0.8 if score >= 9 else 0.5)
                invest  = min(budget_per_trade * ratio, balance)
                shares  = int(invest // cur)
                if shares <= 0:
                    continue
                cost    = shares * cur
                balance -= cost
                holdings[ticker] = {
                    "shares":         shares,
                    "buy_price_krw":  cur,
                    "max_price_krw":  cur,
                }
                trades.append({
                    "날짜": date_str, "종목": ticker, "매매": "BUY",
                    "가격(원)": round(cur, 0), "수량": shares,
                    "손익(%)": 0.0, "잔액(원)": round(balance, 0),
                })

        # ── 최종 청산 ─────────────────────────────────────────
        final_total = balance
        for ticker, pos in holdings.items():
            td = ticker_data.get(ticker)
            if td is None:
                continue
            last_krw = float(td["prices_krw"].iloc[-1])
            final_total += pos["shares"] * last_krw

        total_return = (final_total - initial_balance) / initial_balance * 100

        # ── MDD 계산 ──────────────────────────────────────────
        eq_df         = pd.DataFrame(equity)
        eq_df["peak"] = eq_df["total"].cummax()
        eq_df["dd"]   = (eq_df["total"] - eq_df["peak"]) / eq_df["peak"] * 100
        mdd           = eq_df["dd"].min()

        # ── 승률 ──────────────────────────────────────────────
        sells    = [t for t in trades if "SELL" in t["매매"]]
        win_rate = len([t for t in sells if t["손익(%)"] > 0]) / len(sells) * 100 if sells else 0.0

        # ── 종목별 성과 집계 ──────────────────────────────────
        ticker_stats = {}
        for t in trades:
            tk = t["종목"]
            if tk not in ticker_stats:
                ticker_stats[tk] = {"trades": 0, "wins": 0, "pnl_sum": 0.0}
            ticker_stats[tk]["trades"] += 1
            if "SELL" in t["매매"]:
                ticker_stats[tk]["wins"]    += 1 if t["손익(%)"] > 0 else 0
                ticker_stats[tk]["pnl_sum"] += t["손익(%)"]

        return {
            "trades":        trades,
            "equity_curve":  equity,
            "total_return":  round(total_return, 2),
            "final_balance": round(final_total, 0),
            "mdd":           round(mdd, 2),
            "win_rate":      round(win_rate, 1),
            "total_trades":  len(trades),
            "ticker_stats":  ticker_stats,
        }
    except Exception as e:
        import traceback
        return {"error": str(e) + "\n" + traceback.format_exc()}


def _show_backtest_ui(rate: float):
    st.subheader("🔬 전략 백테스트")
    st.caption("하나의 초기 자본으로 여러 종목을 실제 데몬과 동일한 방식으로 운용하는 포트폴리오 시뮬레이션입니다.")

    with st.expander("⚙️ 백테스트 설정", expanded=True):
        # ── 종목 선택 ─────────────────────────────────────
        input_mode = st.radio(
            "종목 선택 방식",
            ["직접 입력", "그룹 선택", "데몬 운용 종목"],
            horizontal=True
        )
        tickers_input = ""
        if input_mode == "직접 입력":
            tickers_input = st.text_input(
                "종목 코드 (쉼표로 구분)", value="AAPL, NVDA, TSLA",
                help="예: AAPL, NVDA, 005930.KS"
            )
        elif input_mode == "그룹 선택":
            groups = load_ticker_groups()
            if not groups:
                st.warning("저장된 그룹이 없습니다. '📁 종목 그룹 관리' 탭에서 먼저 그룹을 만들어주세요.")
            else:
                selected_group = st.selectbox("그룹 선택", list(groups.keys()))
                group_tickers  = groups.get(selected_group, [])
                st.caption(f"포함 종목 ({len(group_tickers)}개): {', '.join(group_tickers)}")
                tickers_input  = ", ".join(group_tickers)
        else:
            daemon_tickers = _get_daemon_tickers()
            if not daemon_tickers:
                st.warning("현재 보유 종목과 관심 종목이 모두 비어 있습니다.")
            else:
                st.caption(f"자동 연동 종목 ({len(daemon_tickers)}개): {', '.join(daemon_tickers)}")
                tickers_input = ", ".join(daemon_tickers)

        st.divider()

        # ── 운용 설정 ─────────────────────────────────────
        col1, col2 = st.columns(2)
        with col1:
            period = st.selectbox(
                "백테스트 기간", ["6mo", "1y", "2y"], index=1,
                format_func=lambda x: {"6mo": "6개월", "1y": "1년", "2y": "2년"}[x]
            )
            initial_balance  = st.number_input(
                "초기 자본 (원)", min_value=1_000_000,
                value=10_000_000, step=1_000_000, format="%d"
            )
            budget_per_trade = st.number_input(
                "종목당 최대 투자금 (원)", min_value=100_000,
                value=1_000_000, step=100_000, format="%d"
            )
            trailing_stop = st.slider("Trailing Stop (%)", min_value=1, max_value=10, value=3)

        with col2:
            st.markdown("**📊 목표 수익률 설정**")
            target_rate = st.number_input(
                "목표 수익률 (%)", min_value=0.1, max_value=100.0,
                value=5.0, step=0.5,
                help="그래프에 목표선으로 표시됩니다."
            )
            target_unit = st.selectbox(
                "기준 단위",
                ["주(weekly)", "월(monthly)", "연(yearly)"],
                index=0
            )
            # 기간에 따른 단위 수 계산
            period_unit_map = {
                "6mo":  {"주(weekly)": 26,  "월(monthly)": 6,  "연(yearly)": 0.5},
                "1y":   {"주(weekly)": 52,  "월(monthly)": 12, "연(yearly)": 1.0},
                "2y":   {"주(weekly)": 104, "월(monthly)": 24, "연(yearly)": 2.0},
            }
            unit_count    = period_unit_map[period][target_unit]
            target_total  = (1 + target_rate / 100) ** unit_count - 1
            target_pct    = target_total * 100
            st.caption(
                f"📌 {period_unit_map[period][target_unit]:.0f}{target_unit[:1]} × "
                f"{target_rate}% 복리 → **목표 누적 수익 {target_pct:.1f}%**"
            )

    if not st.button("▶ 백테스트 실행", type="primary", use_container_width=True):
        st.info("설정 후 '백테스트 실행' 버튼을 눌러주세요.")
        return

    tickers = tuple(t.strip().upper() for t in tickers_input.split(",") if t.strip())
    if not tickers:
        st.warning("종목 코드를 입력해주세요.")
        return

    with st.spinner(f"{len(tickers)}개 종목 포트폴리오 시뮬레이션 중... (종목 수에 따라 1~3분 소요)"):
        result = _run_portfolio_backtest(
            tickers, period, float(initial_balance),
            float(budget_per_trade), float(trailing_stop), rate
        )

    if "error" in result:
        st.error(f"백테스트 오류: {result['error']}")
        return

    trades       = result["trades"]
    equity_curve = result["equity_curve"]
    ticker_stats = result.get("ticker_stats", {})
    period_label = {"6mo": "6개월", "1y": "1년", "2y": "2년"}[period]

    # ── 전체 요약 카드 ─────────────────────────────────────
    st.subheader("📌 포트폴리오 백테스트 결과")
    profit_krw = result["final_balance"] - float(initial_balance)
    ca, cb, cc, cd, ce = st.columns(5)
    ca.metric("초기 자본",               f"{initial_balance:,.0f}원")
    cb.metric("최종 평가 금액",          f"{result['final_balance']:,.0f}원",
              delta=f"{profit_krw:+,.0f}원",
              delta_color="normal" if profit_krw >= 0 else "inverse")
    cc.metric(f"수익률 ({period_label})", f"{result['total_return']:+.2f}%",
              delta_color="normal" if result["total_return"] >= 0 else "inverse")
    cd.metric("매도 승률",               f"{result['win_rate']:.1f}%")
    ce.metric("최대 낙폭(MDD)",          f"{result['mdd']:.2f}%")

    # 목표 달성 여부
    if result["total_return"] >= target_pct:
        st.success(f"🎯 목표 수익 {target_pct:.1f}% 달성! (실제: {result['total_return']:+.2f}%)")
    else:
        gap = target_pct - result["total_return"]
        st.warning(f"📉 목표 {target_pct:.1f}% 대비 {gap:.1f}%p 부족 (실제: {result['total_return']:+.2f}%)")

    st.divider()

    # ── 자산 곡선 ──────────────────────────────────────────
    st.subheader("📈 포트폴리오 자산 곡선")
    eq_df = pd.DataFrame(equity_curve)
    eq_df["return_pct"] = (eq_df["total"] - float(initial_balance)) / float(initial_balance) * 100

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=eq_df["date"], y=eq_df["return_pct"],
        name="포트폴리오 수익률",
        line=dict(color="#2196F3", width=2),
        fill="tozeroy", fillcolor="rgba(33,150,243,0.08)",
        mode="lines"
    ))
    fig.add_hline(y=0, line_color="gray", line_width=0.5)
    fig.add_hline(
        y=target_pct, line_dash="dash", line_color="#FF9800",
        annotation_text=f"목표 {target_rate}%/{target_unit[:1]} → {target_pct:.1f}%",
        annotation_position="top left"
    )
    fig.update_layout(
        height=400, margin=dict(t=30, b=20),
        xaxis_title="날짜", yaxis_title="수익률 (%)",
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#fafafa"),
        yaxis=dict(gridcolor="rgba(255,255,255,0.1)"),
        legend=dict(bgcolor="rgba(0,0,0,0)")
    )
    st.plotly_chart(fig, use_container_width=True)

    st.divider()

    # ── 종목별 성과 테이블 ─────────────────────────────────
    if ticker_stats:
        st.subheader("📊 종목별 매매 성과")
        stat_rows = []
        for tk, s in sorted(ticker_stats.items(),
                             key=lambda x: x[1]["pnl_sum"], reverse=True):
            sell_cnt = s["wins"] + max(0, s["trades"] - s["wins"])
            wr = s["wins"] / sell_cnt * 100 if sell_cnt > 0 else 0.0
            stat_rows.append({
                "종목":       tk,
                "총 거래":    s["trades"],
                "승률(%)":    round(wr, 1),
                "손익합(%)":  round(s["pnl_sum"], 2),
            })
        df_stat = pd.DataFrame(stat_rows)
        def _style_stat(styler):
            styler.applymap(
                lambda v: f"color: {'#4CAF50' if isinstance(v,(int,float)) and v > 0 else '#f44336'}"
                if isinstance(v,(int,float)) else "",
                subset=["손익합(%)"]
            )
            styler.format({"승률(%)": "{:.1f}", "손익합(%)": "{:+.2f}"})
            return styler
        st.dataframe(_style_stat(df_stat.style), use_container_width=True, hide_index=True)

    st.divider()

    # ── 전체 거래 내역 ─────────────────────────────────────
    with st.expander(f"📋 전체 거래 내역 ({len(trades)}건)", expanded=False):
        df_t = pd.DataFrame(trades)
        def _style_bt(styler):
            styler.applymap(
                lambda v: "color: #2196F3" if v == "BUY" else "color: #f44336",
                subset=["매매"]
            )
            styler.applymap(
                lambda v: f"color: {'#4CAF50' if isinstance(v,(int,float)) and v > 0 else '#f44336'}"
                if isinstance(v,(int,float)) else "",
                subset=["손익(%)"]
            )
            return styler
        st.dataframe(_style_bt(df_t.style), use_container_width=True, hide_index=True)


# ─── 종목 그룹 관리 탭 ───────────────────────────────────────────────────────

def _show_group_manager():
    st.subheader("📁 종목 그룹 관리")
    st.caption("종목을 그룹으로 묶어 백테스트에 한번에 사용할 수 있습니다.")

    groups = load_ticker_groups()

    # ── 데몬 운용 종목 자동 동기화 안내 ─────────────────────
    daemon_tickers = _get_daemon_tickers()
    with st.expander("🤖 데몬 운용 종목 현황 (자동 연동)", expanded=False):
        if daemon_tickers:
            st.caption(f"현재 보유 + 관심 종목 합계 {len(daemon_tickers)}개")
            cols = st.columns(5)
            for i, t in enumerate(daemon_tickers):
                cols[i % 5].code(t)
            # 그룹으로 저장 버튼
            if st.button("이 목록을 '데몬 운용 종목' 그룹으로 저장", type="secondary"):
                groups["데몬 운용 종목"] = daemon_tickers
                save_ticker_groups(groups)
                st.success(f"'데몬 운용 종목' 그룹 저장 완료 ({len(daemon_tickers)}개)")
                st.rerun()
        else:
            st.info("현재 보유 종목과 관심 종목이 없습니다.")

    st.divider()

    # ── 새 그룹 만들기 ───────────────────────────────────────
    st.subheader("➕ 새 그룹 만들기")
    col1, col2 = st.columns([2, 3])
    with col1:
        new_group_name = st.text_input("그룹 이름", placeholder="예: 기술주, 바이오, 장기보유")
    with col2:
        new_group_tickers = st.text_input(
            "종목 코드 (쉼표로 구분)",
            placeholder="예: AAPL, NVDA, TSLA, 005930.KS"
        )

    if st.button("그룹 저장", type="primary"):
        if not new_group_name.strip():
            st.warning("그룹 이름을 입력해주세요.")
        elif not new_group_tickers.strip():
            st.warning("종목 코드를 입력해주세요.")
        else:
            tickers = [t.strip().upper() for t in new_group_tickers.split(",") if t.strip()]
            groups[new_group_name.strip()] = tickers
            save_ticker_groups(groups)
            st.success(f"'{new_group_name}' 그룹 저장 완료 ({len(tickers)}개 종목)")
            st.rerun()

    st.divider()

    # ── 기존 그룹 목록 ───────────────────────────────────────
    if not groups:
        st.info("저장된 그룹이 없습니다. 위에서 새 그룹을 만들어보세요.")
        return

    st.subheader(f"📋 저장된 그룹 ({len(groups)}개)")

    for group_name, tickers in groups.items():
        with st.expander(f"**{group_name}** — {len(tickers)}개 종목", expanded=False):
            # 종목 표시
            ticker_cols = st.columns(min(len(tickers), 6))
            for i, t in enumerate(tickers):
                ticker_cols[i % 6].code(t)

            st.write("")
            edit_col, del_col = st.columns([3, 1])

            # 종목 편집
            with edit_col:
                edited = st.text_input(
                    "종목 편집 (쉼표 구분)",
                    value=", ".join(tickers),
                    key=f"edit_{group_name}"
                )
                if st.button("수정 저장", key=f"save_{group_name}"):
                    updated = [t.strip().upper() for t in edited.split(",") if t.strip()]
                    groups[group_name] = updated
                    save_ticker_groups(groups)
                    st.success(f"'{group_name}' 수정 완료")
                    st.rerun()

            # 그룹 삭제
            with del_col:
                st.write("")
                st.write("")
                if st.button("🗑️ 삭제", key=f"del_{group_name}", type="secondary"):
                    del groups[group_name]
                    save_ticker_groups(groups)
                    st.success(f"'{group_name}' 삭제 완료")
                    st.rerun()


# ─── 단타 신호 ───────────────────────────────────────────────────────────────

def _calc_scalping_signals(ticker: str, interval: str) -> dict:
    """인트라데이 봉 데이터로 단타 신호 계산."""
    try:
        period_map = {"5m": "5d", "15m": "5d", "30m": "1mo", "1h": "1mo"}
        period = period_map.get(interval, "5d")

        df = yf.download(ticker, period=period, interval=interval, progress=False)
        if df.empty:
            return {"error": "데이터를 가져올 수 없습니다. 티커를 확인하거나 장 마감 후에는 이전 데이터가 표시됩니다."}
        if len(df) < 20:
            return {"error": f"데이터 부족 ({len(df)}개 봉, 최소 20개 필요)"}

        if isinstance(df.columns, pd.MultiIndex):
            opens   = df["Open"][ticker].dropna()
            highs   = df["High"][ticker].dropna()
            lows    = df["Low"][ticker].dropna()
            closes  = df["Close"][ticker].dropna()
            volumes = df["Volume"][ticker].dropna()
        else:
            opens   = df["Open"].dropna()
            highs   = df["High"].dropna()
            lows    = df["Low"].dropna()
            closes  = df["Close"].dropna()
            volumes = df["Volume"].dropna()

        # 공통 인덱스 맞추기
        idx = closes.index
        opens   = opens.reindex(idx)
        highs   = highs.reindex(idx)
        lows    = lows.reindex(idx)
        volumes = volumes.reindex(idx).fillna(0)

        curr_p = float(closes.iloc[-1])

        # RSI(7)
        delta    = closes.diff()
        avg_gain = delta.clip(lower=0).ewm(com=6, adjust=False).mean()
        avg_loss = (-delta).clip(lower=0).ewm(com=6, adjust=False).mean()
        rsi7     = float(100 - 100 / (1 + avg_gain.iloc[-1] / max(float(avg_loss.iloc[-1]), 1e-10)))

        # MACD(8, 13, 5) — 단타용 빠른 설정
        ema8        = closes.ewm(span=8,  adjust=False).mean()
        ema13       = closes.ewm(span=13, adjust=False).mean()
        macd_line   = ema8 - ema13
        signal_line = macd_line.ewm(span=5, adjust=False).mean()
        macd_hist   = float(macd_line.iloc[-1] - signal_line.iloc[-1])
        macd_cross  = (float(macd_line.iloc[-1]) >  float(signal_line.iloc[-1]) and
                       float(macd_line.iloc[-2]) <= float(signal_line.iloc[-2]))
        macd_dcross = (float(macd_line.iloc[-1]) <  float(signal_line.iloc[-1]) and
                       float(macd_line.iloc[-2]) >= float(signal_line.iloc[-2]))

        # Bollinger %B (20, 2)
        if len(closes) >= 20:
            ma20  = closes.rolling(20).mean()
            std20 = closes.rolling(20).std()
            bb_up = ma20 + 2 * std20
            bb_lo = ma20 - 2 * std20
            width = max(float(bb_up.iloc[-1] - bb_lo.iloc[-1]), 1e-10)
            bb_pct_b = float((closes.iloc[-1] - bb_lo.iloc[-1]) / width)
        else:
            bb_pct_b = 0.5

        # Stochastic(5, 3)
        if len(closes) >= 5:
            lo5 = lows.rolling(5).min()
            hi5 = highs.rolling(5).max()
            k_raw = 100 * (closes - lo5) / (hi5 - lo5 + 1e-10)
            stoch_k = float(k_raw.iloc[-1])
            stoch_d = float(k_raw.rolling(3).mean().iloc[-1])
        else:
            stoch_k, stoch_d = 50.0, 50.0

        # Volume ratio (vs 20봉 평균)
        vol_avg   = float(volumes.rolling(20).mean().iloc[-1]) if len(volumes) >= 20 else float(volumes.mean())
        vol_ratio = float(volumes.iloc[-1]) / max(vol_avg, 1)

        # MA(5, 20)
        ma5_val  = float(closes.rolling(5).mean().iloc[-1])  if len(closes) >= 5  else curr_p
        ma20_val = float(closes.rolling(20).mean().iloc[-1]) if len(closes) >= 20 else curr_p

        # ── 점수 계산 ──────────────────────────────────────────────────
        score   = 0
        signals = []

        if   rsi7 < 20: score += 2; signals.append("RSI 극단 과매도")
        elif rsi7 < 35: score += 1; signals.append("RSI 과매도")
        elif rsi7 > 80: score -= 2; signals.append("RSI 극단 과매수")
        elif rsi7 > 65: score -= 1; signals.append("RSI 과매수")

        if   stoch_k < 15 and stoch_k > stoch_d: score += 2; signals.append("Stoch 과매도 반등")
        elif stoch_k < 25:                        score += 1; signals.append("Stoch 과매도")
        elif stoch_k > 85 and stoch_k < stoch_d: score -= 2; signals.append("Stoch 과매수 하락")
        elif stoch_k > 75:                        score -= 1; signals.append("Stoch 과매수")

        if macd_cross:
            score += 2; signals.append("MACD 골든크로스")
        elif macd_hist > 0:
            score += 1; signals.append("MACD 상승 우위")
        if macd_dcross:
            score -= 2; signals.append("MACD 데드크로스")
        elif macd_hist < 0 and not macd_cross:
            score -= 1; signals.append("MACD 하락 우위")

        if   bb_pct_b < 0.05: score += 2; signals.append("볼린저 하단 터치")
        elif bb_pct_b < 0.2:  score += 1; signals.append("볼린저 하단 근접")
        elif bb_pct_b > 0.95: score -= 2; signals.append("볼린저 상단 터치")
        elif bb_pct_b > 0.8:  score -= 1; signals.append("볼린저 상단 근접")

        if vol_ratio >= 2.0 and abs(score) > 0:
            extra = 1 if score > 0 else -1
            score += extra
            signals.append(f"거래량 급증 {vol_ratio:.1f}배")

        # ── 판정 ───────────────────────────────────────────────────────
        if   score >= 5:  verdict, v_color, v_bg, v_icon = "강력 매수", "#1b5e20", "#c8e6c9", "🟢🟢"
        elif score >= 2:  verdict, v_color, v_bg, v_icon = "매수 신호", "#2e7d32", "#dcedc8", "🟢"
        elif score <= -5: verdict, v_color, v_bg, v_icon = "강력 매도", "#b71c1c", "#ffcdd2", "🔴🔴"
        elif score <= -2: verdict, v_color, v_bg, v_icon = "매도 신호", "#c62828", "#ffebee", "🔴"
        else:             verdict, v_color, v_bg, v_icon = "관망",      "#1565c0", "#e3f2fd", "🔵"

        # ── ATR 기반 손절/목표가 ────────────────────────────────────────
        tr = pd.concat([
            highs - lows,
            (highs - closes.shift()).abs(),
            (lows  - closes.shift()).abs(),
        ], axis=1).max(axis=1)
        atr = float(tr.rolling(14).mean().iloc[-1]) if len(tr) >= 14 else float(tr.mean())

        return {
            "ticker":      ticker,
            "interval":    interval,
            "curr_p":      curr_p,
            "score":       score,
            "verdict":     verdict,
            "v_color":     v_color,
            "v_bg":        v_bg,
            "v_icon":      v_icon,
            "signals":     signals,
            "rsi7":        round(rsi7, 1),
            "stoch_k":     round(stoch_k, 1),
            "stoch_d":     round(stoch_d, 1),
            "macd_hist":   macd_hist,
            "macd_cross":  macd_cross,
            "macd_dcross": macd_dcross,
            "bb_pct_b":    round(bb_pct_b, 3),
            "vol_ratio":   round(vol_ratio, 2),
            "ma5":         round(ma5_val, 2),
            "ma20":        round(ma20_val, 2),
            "stop_loss":   round(curr_p - 1.5 * atr, 2),
            "target1":     round(curr_p + 1.5 * atr, 2),
            "target2":     round(curr_p + 2.5 * atr, 2),
            "atr":         atr,
            "opens":       opens,
            "highs":       highs,
            "lows":        lows,
            "closes":      closes,
            "volumes":     volumes,
            "macd_line":   macd_line,
            "signal_line": signal_line,
            "timestamp":   datetime.now().strftime("%H:%M:%S"),
        }
    except Exception as e:
        import traceback
        return {"error": str(e) + "\n" + traceback.format_exc()}


def _render_scalping_chart(result: dict):
    """인트라데이 캔들스틱 + 볼린저밴드 + MACD 3단 차트."""
    from plotly.subplots import make_subplots

    opens   = result["opens"]
    highs   = result["highs"]
    lows    = result["lows"]
    closes  = result["closes"]
    volumes = result["volumes"]
    macd_l  = result["macd_line"]
    sig_l   = result["signal_line"]

    n = {"5m": 78, "15m": 60, "30m": 48, "1h": 40}.get(result["interval"], 78)
    o_ = opens.iloc[-n:];  h_ = highs.iloc[-n:]
    l_ = lows.iloc[-n:];   c_ = closes.iloc[-n:]
    v_ = volumes.iloc[-n:]
    m_ = macd_l.iloc[-n:]; s_ = sig_l.iloc[-n:]
    hist_ = m_ - s_

    ma20  = closes.rolling(20).mean().iloc[-n:]
    std20 = closes.rolling(20).std().iloc[-n:]
    bb_up = (ma20 + 2 * std20).rename("bb_up")
    bb_lo = (ma20 - 2 * std20).rename("bb_lo")
    ma5_s = closes.rolling(5).mean().iloc[-n:]

    fig = make_subplots(
        rows=3, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.55, 0.2, 0.25],
        subplot_titles=["가격 / 볼린저밴드", "거래량", "MACD(8,13,5)"],
    )

    # Row 1: 캔들 + BB + MA5/MA20
    fig.add_trace(go.Candlestick(
        x=c_.index, open=o_, high=h_, low=l_, close=c_,
        increasing_line_color="#e63946", decreasing_line_color="#1d6fe8",
        name="가격",
    ), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=bb_up.index, y=bb_up,
        line=dict(color="rgba(255,165,0,0.5)", width=1), name="BB상단", showlegend=False,
    ), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=bb_lo.index, y=bb_lo,
        line=dict(color="rgba(255,165,0,0.5)", width=1),
        fill="tonexty", fillcolor="rgba(255,165,0,0.05)",
        name="BB하단", showlegend=False,
    ), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=ma20.index, y=ma20,
        line=dict(color="rgba(255,165,0,0.8)", width=1, dash="dot"),
        name="MA20", showlegend=False,
    ), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=ma5_s.index, y=ma5_s,
        line=dict(color="rgba(0,200,100,0.8)", width=1),
        name="MA5", showlegend=False,
    ), row=1, col=1)

    # Row 2: 거래량
    vol_colors = [
        "#e63946" if float(c) >= float(o) else "#1d6fe8"
        for c, o in zip(c_.values, o_.values)
    ]
    fig.add_trace(go.Bar(
        x=v_.index, y=v_, marker_color=vol_colors, name="거래량", showlegend=False,
    ), row=2, col=1)

    # Row 3: MACD
    hist_colors = ["#e63946" if v >= 0 else "#1d6fe8" for v in hist_.values]
    fig.add_trace(go.Bar(
        x=hist_.index, y=hist_, marker_color=hist_colors, name="Hist", showlegend=False,
    ), row=3, col=1)
    fig.add_trace(go.Scatter(
        x=m_.index, y=m_, line=dict(color="#1d6fe8", width=1.5), name="MACD", showlegend=False,
    ), row=3, col=1)
    fig.add_trace(go.Scatter(
        x=s_.index, y=s_, line=dict(color="#FF9800", width=1.5, dash="dot"),
        name="Signal", showlegend=False,
    ), row=3, col=1)

    fig.update_layout(
        height=560,
        margin=dict(t=30, b=0, l=0, r=0),
        xaxis_rangeslider_visible=False,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#fafafa"),
        yaxis=dict(gridcolor="rgba(255,255,255,0.07)"),
        yaxis2=dict(gridcolor="rgba(255,255,255,0.07)"),
        yaxis3=dict(gridcolor="rgba(255,255,255,0.07)"),
    )
    st.plotly_chart(fig, use_container_width=True)


def _render_scalping_result(result: dict):
    """단타 신호 분석 결과 렌더링."""
    curr_p  = result["curr_p"]
    score   = result["score"]
    verdict = result["verdict"]

    # ── 종합 신호 카드 + 가격 레벨 ────────────────────────────────────
    col_v, col_p = st.columns([2, 3])

    with col_v:
        st.markdown(
            f"<div style='background:{result['v_bg']};border-radius:12px;"
            f"padding:20px 16px;text-align:center;min-height:140px'>"
            f"<div style='font-size:28px'>{result['v_icon']}</div>"
            f"<div style='font-size:22px;font-weight:bold;color:{result['v_color']}'>{verdict}</div>"
            f"<div style='font-size:13px;color:#555;margin-top:4px'>점수 {score:+d}점 (최대 ±10)</div>"
            f"<div style='font-size:11px;color:#888;margin-top:2px'>갱신: {result['timestamp']}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )

    with col_p:
        st.markdown("**📍 ATR 기반 진입 참고 가격**")
        pc1, pc2, pc3, pc4 = st.columns(4)
        pc1.metric("현재가", f"{curr_p:,.2f}")
        pc2.metric("손절가", f"{result['stop_loss']:,.2f}",
                   delta=f"{(result['stop_loss'] - curr_p) / curr_p * 100:+.1f}%",
                   delta_color="inverse")
        pc3.metric("목표①", f"{result['target1']:,.2f}",
                   delta=f"{(result['target1'] - curr_p) / curr_p * 100:+.1f}%")
        pc4.metric("목표②", f"{result['target2']:,.2f}",
                   delta=f"{(result['target2'] - curr_p) / curr_p * 100:+.1f}%")
        st.caption(
            f"ATR={result['atr']:.4g}  ·  MA5={result['ma5']:,.2f}  ·  MA20={result['ma20']:,.2f}"
        )

    # ── 지표 카드 5개 ─────────────────────────────────────────────────
    st.divider()

    def _ind_card(col, label, value_str, sub, color):
        col.markdown(
            f"<div style='text-align:center;padding:10px 6px;"
            f"border:1px solid rgba(128,128,128,0.3);border-radius:8px'>"
            f"<div style='font-size:11px;color:#888'>{label}</div>"
            f"<div style='font-size:20px;font-weight:bold;color:{color}'>{value_str}</div>"
            f"<div style='font-size:10px;color:#888'>{sub}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )

    i1, i2, i3, i4, i5 = st.columns(5)

    rsi = result["rsi7"]
    _ind_card(i1, "RSI(7)", f"{rsi:.1f}",
              "과매도" if rsi < 30 else "과매수" if rsi > 70 else "중립",
              "#4CAF50" if rsi < 35 else "#f44336" if rsi > 65 else "#9E9E9E")

    sk, sd = result["stoch_k"], result["stoch_d"]
    _ind_card(i2, "Stoch %K", f"{sk:.0f}",
              f"D: {sd:.0f}",
              "#4CAF50" if sk < 25 else "#f44336" if sk > 75 else "#9E9E9E")

    mh = result["macd_hist"]
    mc, mdc = result["macd_cross"], result["macd_dcross"]
    mh_str = f"{mh:.4g}"
    _ind_card(i3, "MACD Hist", mh_str,
              "골든크로스" if mc else "데드크로스" if mdc else ("상승" if mh > 0 else "하락"),
              "#4CAF50" if (mc or mh > 0) else "#f44336")

    bb = result["bb_pct_b"]
    _ind_card(i4, "BB %B", f"{bb:.2f}",
              "하단 근접" if bb < 0.2 else "상단 근접" if bb > 0.8 else "중립",
              "#4CAF50" if bb < 0.2 else "#f44336" if bb > 0.8 else "#9E9E9E")

    vr = result["vol_ratio"]
    _ind_card(i5, "거래량 비율", f"{vr:.1f}x",
              "급증" if vr >= 2 else "증가" if vr >= 1.5 else "보통",
              "#4CAF50" if vr >= 2 else "#FF9800" if vr >= 1.5 else "#9E9E9E")

    # ── 감지 신호 태그 ────────────────────────────────────────────────
    if result["signals"]:
        st.write("")
        sig_html = "  ".join(
            f"<span style='background:rgba(128,128,128,0.15);border-radius:12px;"
            f"padding:3px 10px;font-size:12px'>{s}</span>"
            for s in result["signals"]
        )
        st.markdown(sig_html, unsafe_allow_html=True)

    st.divider()
    _render_scalping_chart(result)


def _show_scalping_tab():
    """⚡ 단타 신호 탭 — 인트라데이 봉 기반 단기 매매 신호."""
    st.subheader("⚡ 단타 신호 분석")
    st.caption("인트라데이 봉 기반 단기 매매 신호 — RSI(7) · MACD(8,13,5) · 볼린저밴드 · Stochastic(5,3) · 거래량")

    c1, c2, c3 = st.columns([3, 2, 1])
    ticker_in = c1.text_input(
        "종목 코드",
        value=st.session_state.get("scalp_ticker_v", "AAPL"),
        placeholder="예) 005930.KS, AAPL, NVDA",
        key="scalp_ticker_in",
    )
    interval = c2.selectbox(
        "봉 단위",
        ["5m", "15m", "30m", "1h"],
        format_func=lambda x: {"5m": "5분봉", "15m": "15분봉", "30m": "30분봉", "1h": "1시간봉"}[x],
        key="scalp_interval",
    )
    c3.write(""); c3.write("")
    run_btn = c3.button("🔍 분석", type="primary", use_container_width=True, key="scalp_run")

    st.caption(
        "⚠️ 장중(KST 09:00~15:30 / US EST 09:30~16:00)에 가장 의미 있습니다. "
        "5·15분봉은 최근 7일치만 제공됩니다."
    )

    if run_btn:
        st.session_state["scalp_ticker_v"] = ticker_in.strip().upper()
        st.session_state.pop("scalp_result", None)

    ticker = st.session_state.get("scalp_ticker_v", "")
    if not ticker:
        st.info("종목 코드를 입력하고 '분석'을 눌러주세요.")
        return

    if "scalp_result" not in st.session_state or run_btn:
        with st.spinner(f"{ticker} 인트라데이 데이터 로딩 중..."):
            result = _calc_scalping_signals(ticker, interval)
            st.session_state["scalp_result"] = result

    result = st.session_state.get("scalp_result", {})
    if not result:
        return
    if "error" in result:
        st.error(result["error"])
        return

    _render_scalping_result(result)
