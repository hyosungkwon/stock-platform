"""
ai_trader_daemon.py — AI 자율매매 엔진 (v2 개선판)

[기존 버그 수정 유지]
- Bug 4: NaN 중첩 dict 전체 정제 (_sanitize_sig)
- Bug 5/6: execute_trade 항상 5-튜플 반환
- Bug Fix: price_raw NaN 가드

[v2 신규 개선]
- 개선 1: AI 능동 매도 추가
         보유 종목에 대해 check_sell_signal_with_ai()를 호출하여
         Trailing/Time Stop 외에 AI가 뉴스+지표 종합 판단으로 매도 가능.
- 개선 2: 텔레그램 메시지 강화
         generate_rich_trade_analysis()를 통해
         차트 패턴 / 지표 해석 / 뉴스 맥락 / 시장 환경 / 리스크 항목을
         구조화된 리포트로 전송.
- 개선 3: analyze_news_sentiment 반환값 dict 처리 적용
         sentiment['score'] < 40 이면 매수 보류.
- 개선 4: SELL 신호 시에도 뉴스 체크 추가 (반대로 뉴스가 좋으면 매도 보류)
"""
import time
import math
import os
import threading
import yfinance as yf
import pandas as pd
from datetime import datetime
from utils.indicators import get_trading_signals, evaluate_past_signal
from utils.ai_logic import (
    generate_trade_rationale,
    generate_rich_trade_analysis,
    check_buy_safety_with_news,
    check_buy_signal_with_chart,
    check_sell_signal_with_ai,
    analyze_news_sentiment,
)
from utils.alert_engine import send_telegram_alert
from utils.file_lock_util import load_json_safe, save_json_safe
from data.favorites import load_favorites
from data.portfolio import load_portfolio
from data.candidate_pool import load_candidate_pool
from config import AI_MODEL, DEFAULT_CANDIDATES

AI_PORTFOLIO_FILE       = "ai_portfolio.json"
AI_TRADING_HISTORY_FILE = "ai_trading_history.json"
DAEMON_STATUS_FILE      = "daemon_status.json"

MARKET_LEADERS          = ["AAPL", "MSFT", "TSLA", "NVDA", "AMZN", "GOOGL", "AMD"]
MAX_DAILY_TRADES        = 20
SCAN_INTERVAL_SEC       = 1800

BUDGET_PER_TICKER = 1_000_000  # 종목당 최대 투자 한도 (100만원)
TRAILING_STOP_PCT  = 0.03      # 고정 Trailing Stop (ATR 기반 사용 시 fallback)
TRAILING_ATR_MULT  = 2.5       # ATR × 2.5 를 Trailing Stop 거리로 사용
TIME_STOP_DAYS     = 30        # 30일간 횡보 시 매도 (기존 14일 → 30일)
MIN_BUY_SCORE      = 8         # 최소 매수 점수 (기존 5 → 8)
TAKE_PROFIT_PCT    = 0.12      # 목표 익절 수익률 12% (1차 익절)
MA20_STOP_ENABLED  = True      # True: Time Stop 대신 20일선 이탈 기준 매도

# 개선 3: 뉴스 감성 점수 매수 최소 기준 (0~100)
NEWS_SENTIMENT_BUY_THRESHOLD = 40


# ─── NaN 정제 유틸 ───────────────────────────────────────────────

def _sanitize_value(val):
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return 0.0
    return val


def _sanitize_sig(sig: dict) -> dict:
    for key, val in sig.items():
        if isinstance(val, float):
            sig[key] = _sanitize_value(val)
        elif isinstance(val, dict):
            sig[key] = _sanitize_nested_dict(val)
        elif isinstance(val, list):
            sig[key] = [_sanitize_value(v) if isinstance(v, float) else v for v in val]
    return sig


def _sanitize_nested_dict(d: dict) -> dict:
    result = {}
    for k, v in d.items():
        if isinstance(v, float):
            result[k] = _sanitize_value(v)
        elif isinstance(v, dict):
            result[k] = _sanitize_nested_dict(v)
        elif isinstance(v, list):
            result[k] = [_sanitize_value(i) if isinstance(i, float) else i for i in v]
        else:
            result[k] = v
    return result


# ─── 유틸 함수 ──────────────────────────────────────────────────

def get_exchange_rate() -> float:
    try:
        data = yf.Ticker("USDKRW=X").history(period="1d")
        if not data.empty:
            rate = float(data['Close'].iloc[-1])
            if math.isfinite(rate) and rate > 0:
                return rate
    except Exception as e:
        print(f"  [경고] 환율 조회 실패: {e}")
    return 1400.0


def get_spy_prices(ticker: str = "") -> "pd.Series | None":
    """
    해외 종목 → SPY / 국내 종목(.KS) → ^KS11 / 코스닥(.KQ) → ^KQ11 로드.
    indicators.get_market_filter()와 동일한 지수 분기 로직.
    """
    is_kosdaq = ticker.upper().endswith(".KQ")
    is_korean = ticker.upper().endswith(".KS") or is_kosdaq
    symbol    = ("^KQ11" if is_kosdaq else "^KS11") if is_korean else "SPY"
    label     = ("KOSDAQ" if is_kosdaq else "KOSPI") if is_korean else "SPY"
    try:
        df = yf.download(symbol, period="2y", progress=False)
        if df.empty:
            return None
        prices = df["Close"][symbol] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
        print(f"  [{label}] 시장 지수 로드 완료 ({len(prices)}일)")
        return prices
    except Exception as e:
        print(f"  [경고] {label}({symbol}) 데이터 조회 실패: {e}")
        # 국내 실패 시 SPY fallback
        if is_korean:
            try:
                df = yf.download("SPY", period="2y", progress=False)
                if not df.empty:
                    return df["Close"]["SPY"] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
            except Exception:
                pass
    return None


def update_daemon_status(status: str, targets_count: int = 0):
    save_json_safe(DAEMON_STATUS_FILE, {
        "status":        status,
        "last_updated":  datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "targets_count": targets_count,
    })


def get_today_trade_count(history: list) -> int:
    today = datetime.now().strftime("%Y-%m-%d")
    return sum(1 for h in history if h.get("timestamp", "").startswith(today))


def is_duplicate_trade(history: list, ticker: str, action: str, window: int = 5) -> bool:
    recent = [h for h in history[-window:] if h.get("ticker") == ticker]
    return any(h.get("action") == action for h in recent)


def update_past_results(history: list, exchange_rate: float) -> list:
    tickers_needed = set(
        h["ticker"] for h in history
        if h.get("result_7d") is None or h.get("result_30d") is None
    )
    if not tickers_needed:
        return history
    print(f"  [수익률 업데이트] {len(tickers_needed)}개 종목 결과 확인 중...")
    price_cache = {}
    for ticker in tickers_needed:
        try:
            df = yf.download(ticker, period="2y", progress=False)
            if not df.empty:
                prices = df['Close'][ticker] if isinstance(df.columns, pd.MultiIndex) else df['Close']
                price_cache[ticker] = prices * exchange_rate
        except Exception:
            continue
    updated_history = []
    for record in history:
        ticker = record.get("ticker")
        if ticker in price_cache and (record.get("result_7d") is None or record.get("result_30d") is None):
            record = evaluate_past_signal(record, price_cache[ticker])
        updated_history.append(record)
    return updated_history


# ─── 텔레그램 메시지 빌더 ────────────────────────────────────────

def _build_trade_telegram_msg(
    ticker: str,
    action: str,
    price_krw: float,
    shares: int,
    rich: dict,
    balance: float,
    trigger: str = "AI 신호",
) -> str:
    """1차 메시지: 지표 분석 중심 즉시 발송."""
    action_str = "🔵 매수(BUY)" if action in ("BUY", "매수") else "🔴 매도(SELL)"
    total_val  = price_krw * shares

    return (
        f"🤖 *AI 자율매매 체결 리포트*\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📌 *종목*: `{ticker}`\n"
        f"⚡ *동작*: {action_str}\n"
        f"💵 *체결가*: {price_krw:,.0f}원\n"
        f"📦 *수량*: {shares}주 (총 {total_val:,.0f}원)\n"
        f"🎯 *발동 원인*: {trigger}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📊 *차트 패턴*\n_{rich.get('chart_pattern', 'N/A')}_\n\n"
        f"📈 *거래량 분석*\n_{rich.get('volume_analysis', 'N/A')}_\n\n"
        f"🔢 *지표 해석*\n_{rich.get('indicator_interp', 'N/A')}_\n\n"
        f"🌍 *시장 환경*\n_{rich.get('market_context', 'N/A')}_\n\n"
        f"⚠️ *리스크 요인*\n_{rich.get('risk_factors', 'N/A')}_\n\n"
        f"✅ *AI 결론*\n*{rich.get('conclusion', 'N/A')}*\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"💰 *잔여 예수금*: {balance:,.0f}원"
    )


def _build_news_followup_msg(ticker: str, action: str, rich: dict) -> str:
    """2차 메시지: 백그라운드 뉴스 분석 완료 후 후속 발송."""
    action_str = "매수" if action in ("BUY", "매수") else "매도"
    news_ctx   = rich.get("news_context", "뉴스 없음")
    conclusion = rich.get("conclusion", "")

    return (
        f"📰 *{ticker} {action_str} — 뉴스 맥락 분석 완료*\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📋 *뉴스 맥락*\n_{news_ctx}_\n\n"
        f"✅ *종합 결론*\n*{conclusion}*"
    )


def _build_risk_sell_telegram_msg(
    ticker: str,
    reason: str,
    price_krw: float,
    balance: float,
    sell_type: str = "리스크 관리",
) -> str:
    """리스크 관리(Trailing/Time Stop) 매도 알림 메시지."""
    icon = "📉" if "Trailing" in sell_type else "⏰"
    return (
        f"{icon} *{sell_type} 매도*\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📌 *종목*: `{ticker}`\n"
        f"🔴 *동작*: 매도(SELL)\n"
        f"💵 *매도가*: {price_krw:,.0f}원\n"
        f"📋 *이유*: {reason}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"💰 *잔여 예수금*: {balance:,.0f}원"
    )


def _async_news_and_followup(
    ticker: str, action: str, sig: dict,
    raw_news: list, price_krw: float, exchange_rate: float,
) -> None:
    """
    백그라운드 스레드에서 실행.
    뉴스 감성 + 종합 리포트(뉴스 포함)를 분석한 뒤 텔레그램 2차 발송.
    """
    try:
        from config import AI_MODEL
        rich = generate_rich_trade_analysis(
            AI_MODEL, ticker, action, sig, raw_news, price_krw, exchange_rate
        )
        # 뉴스 맥락이 실제로 분석됐을 때만 발송
        if rich.get("news_context") not in ("분석 불가", "뉴스 없음", None):
            send_telegram_alert(_build_news_followup_msg(ticker, action, rich))
    except Exception as e:
        print(f"  [백그라운드 뉴스 분석 오류] {ticker}: {e}")


# ─── 핵심 매매 실행 ─────────────────────────────────────────────

def execute_trade(portfolio: dict, history: list, ticker: str, action: str,
                  price_krw: float, sig: dict) -> tuple:
    """
    매매 실행. 항상 5-튜플 반환:
    - 실패: (portfolio, history, False, "", "")
    - 성공: (portfolio, history, True, ai_rationale, sig_summary)
    """
    _FAIL = (portfolio, history, False, "", "")

    holdings = portfolio.get("holdings", {})
    balance  = portfolio.get("balance", 10_000_000.0)
    score    = sig.get("final_score", 0)

    if ticker in holdings and isinstance(holdings[ticker], (int, float)):
        holdings[ticker] = {
            "shares": int(holdings[ticker]),
            "max_price_krw": price_krw,
            "first_buy_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }

    if action == "BUY":
        ratio = 1.0 if score >= 10 else (0.8 if score >= 9 else 0.5)
        target_val = BUDGET_PER_TICKER * ratio

        current_data   = holdings.get(ticker, {"shares": 0})
        if not isinstance(current_data, dict):
            current_data = {"shares": int(current_data)}

        current_shares = current_data.get("shares", 0)
        current_val    = current_shares * price_krw
        needed_val     = target_val - current_val

        if needed_val <= price_krw:
            print(f"    [스킵] {ticker}: 이미 목표 비중({target_val/10000:,.0f}만원)을 채움")
            return _FAIL

        shares_to_buy = int(min(needed_val, balance) // price_krw)
        if shares_to_buy <= 0:
            if balance < price_krw:
                print(f"    [스킵] {ticker}: 예수금 부족 (잔액: {balance:,.0f}원)")
            else:
                print(f"    [스킵] {ticker}: 수량 계산 결과 0주")
            return _FAIL

        actual_cost = shares_to_buy * price_krw
        balance -= actual_cost

        if ticker not in holdings or not isinstance(holdings[ticker], dict):
            holdings[ticker] = {
                "shares": shares_to_buy,
                "max_price_krw": price_krw,
                "first_buy_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
        else:
            holdings[ticker]["shares"] += shares_to_buy
            holdings[ticker]["max_price_krw"] = max(holdings[ticker]["max_price_krw"], price_krw)

        shares_executed = shares_to_buy

    elif action == "SELL":
        current_data  = holdings.get(ticker, {"shares": 0})
        if not isinstance(current_data, dict):
            current_data = {"shares": int(current_data)}
        shares_to_sell = current_data.get("shares", 0)
        if shares_to_sell <= 0:
            return _FAIL

        balance += shares_to_sell * price_krw
        del holdings[ticker]
        shares_executed = shares_to_sell
    else:
        return _FAIL

    portfolio["balance"]  = balance
    portfolio["holdings"] = holdings

    daily_snap  = sig.get("daily",  {}).get("snapshot", {})
    weekly_snap = sig.get("weekly", {}).get("snapshot", {})
    market      = sig.get("market_filter", {})

    sig_summary  = " | ".join(sig.get("signals", []))
    m_trend      = market.get("trend", "unknown")
    print(f"  [AI 분석] {ticker} {action} 근거 생성 중...")
    ai_rationale = generate_trade_rationale(AI_MODEL, ticker, action, sig_summary, m_trend)

    trade_record = {
        "timestamp":        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "ticker":           ticker,
        "action":           action,
        "price_krw":        round(price_krw, 0),
        "shares":           shares_executed,
        "ai_rationale":     ai_rationale,
        "reason":           sig_summary,
        "final_score":      sig.get("final_score", 0),
        "tf_agreement":     sig.get("tf_agreement", ""),
        "daily_rsi":        daily_snap.get("rsi"),
        "daily_stoch_k":    daily_snap.get("stoch_k"),
        "daily_macd":       daily_snap.get("macd"),
        "daily_macd_hist":  daily_snap.get("macd_hist"),
        "daily_bb_upper":   daily_snap.get("bb_upper"),
        "daily_bb_lower":   daily_snap.get("bb_lower"),
        "daily_bb_width":   daily_snap.get("bb_width"),
        "weekly_rsi":       weekly_snap.get("rsi"),
        "weekly_macd":      weekly_snap.get("macd"),
        "weekly_bb_width":  weekly_snap.get("bb_width"),
        "market_trend":     market.get("trend"),
        "market_spy_rsi":   market.get("spy_rsi"),
        "market_score_adj": market.get("score_adj"),
        "result_7d":        None,
        "result_30d":       None,
    }
    history.append(trade_record)
    return portfolio, history, True, ai_rationale, sig_summary


# ─── 리스크 관리 ────────────────────────────────────────────────

def process_risk_management(portfolio: dict, history: list, ticker: str,
                            current_price_krw: float, exchange_rate: float,
                            raw_news: list = None,
                            prices: "pd.Series | None" = None,
                            sig: dict = None) -> tuple[dict, list, bool]:
    """
    보유 종목 리스크 관리.
    - ATR Trailing Stop
    - 목표가 익절 (TAKE_PROFIT_PCT)
    - 20일선 이탈 매도 (MA20_STOP_ENABLED)
    - Time Stop (fallback)
    """
    holdings = portfolio.get("holdings", {})
    if ticker not in holdings:
        return portfolio, history, False

    data = holdings[ticker]
    if not isinstance(data, dict):
        holdings[ticker] = {
            "shares": int(data),
            "max_price_krw": current_price_krw,
            "first_buy_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        data = holdings[ticker]

    shares = data.get("shares", 0)
    max_price = data.get("max_price_krw", 0)
    first_buy_time_str = data.get("first_buy_time", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    first_buy_time = datetime.strptime(first_buy_time_str, "%Y-%m-%d %H:%M:%S")
    buy_price = data.get("buy_price_krw", max_price)  # 개선 1에서 활용

    # 고점 갱신
    if current_price_krw > max_price:
        data["max_price_krw"] = current_price_krw
        max_price = current_price_krw
        print(f"    [{ticker}] 고점 경신: {max_price:,.0f}원")

    # ── ATR 기반 Trailing Stop ──────────────────────────────────
    # ATR × TRAILING_ATR_MULT 만큼 고점에서 하락하면 매도
    # ATR 계산 불가 시 고정 비율(TRAILING_STOP_PCT) fallback
    atr_val = sig.get("daily", {}).get("snapshot", {}).get("atr", 0) if sig else 0
    if atr_val and atr_val > 0 and max_price > 0:
        stop_distance = atr_val * TRAILING_ATR_MULT
        stop_price    = max_price - stop_distance
        stop_pct_used = stop_distance / max_price * 100
    else:
        stop_price    = max_price * (1 - TRAILING_STOP_PCT)
        stop_pct_used = TRAILING_STOP_PCT * 100

    if current_price_krw <= stop_price:
        reason = (
            f"ATR Trailing Stop "
            f"(고점 {max_price:,.0f}원 → 손절선 {stop_price:,.0f}원, "
            f"하락폭 {stop_pct_used:.1f}%)"
        )
        print(f"    [매도!] {ticker}: {reason}")
        portfolio, history, success, _, _ = execute_trade(
            portfolio, history, ticker, "SELL", current_price_krw, {"signals": [reason]}
        )
        if success:
            send_telegram_alert(
                _build_risk_sell_telegram_msg(
                    ticker, reason, current_price_krw,
                    portfolio["balance"], "리스크 관리 (ATR Trailing Stop)"
                )
            )
            return portfolio, history, True

    # ── 목표가 익절 (TAKE_PROFIT) ───────────────────────────────
    # 매수가 대비 TAKE_PROFIT_PCT 이상 상승 시 전량 익절
    if buy_price > 0:
        profit_pct = (current_price_krw - buy_price) / buy_price
        if profit_pct >= TAKE_PROFIT_PCT:
            reason = (
                f"목표가 익절 "
                f"(매수가 {buy_price:,.0f}원 → 현재 {current_price_krw:,.0f}원, "
                f"+{profit_pct*100:.1f}% 달성)"
            )
            print(f"    [익절!] {ticker}: {reason}")
            portfolio, history, success, _, _ = execute_trade(
                portfolio, history, ticker, "SELL", current_price_krw, {"signals": [reason]}
            )
            if success:
                send_telegram_alert(
                    _build_risk_sell_telegram_msg(
                        ticker, reason, current_price_krw,
                        portfolio["balance"], "🎯 목표가 익절"
                    )
                )
                return portfolio, history, True

    # ── 20일선 이탈 기준 매도 (Time Stop 대체) ───────────────────
    days_held = (datetime.now() - first_buy_time).days
    if MA20_STOP_ENABLED and prices is not None and len(prices) >= 20:
        # 20일 이동평균선 계산
        ma20 = float(prices.rolling(20).mean().iloc[-1])
        if current_price_krw < ma20 and days_held >= 5:
            # 매수 후 최소 5일은 보유 (노이즈 방지)
            reason = (
                f"20일선 이탈 매도 "
                f"(현재 {current_price_krw:,.0f}원 < MA20 {ma20:,.0f}원, "
                f"보유 {days_held}일)"
            )
            print(f"    [매도!] {ticker}: {reason}")
            portfolio, history, success, _, _ = execute_trade(
                portfolio, history, ticker, "SELL", current_price_krw, {"signals": [reason]}
            )
            if success:
                send_telegram_alert(
                    _build_risk_sell_telegram_msg(
                        ticker, reason, current_price_krw,
                        portfolio["balance"], "리스크 관리 (20일선 이탈)"
                    )
                )
                return portfolio, history, True
    else:
        # MA20 비활성화 또는 데이터 부족 시 기존 Time Stop 사용
        if days_held >= TIME_STOP_DAYS:
            reason = f"Time Stop (보유 {days_held}일 경과 / 기준 {TIME_STOP_DAYS}일)"
            print(f"    [매도!] {ticker}: {reason}")
            portfolio, history, success, _, _ = execute_trade(
                portfolio, history, ticker, "SELL", current_price_krw, {"signals": [reason]}
            )
            if success:
                send_telegram_alert(
                    _build_risk_sell_telegram_msg(
                        ticker, reason, current_price_krw,
                        portfolio["balance"], "리스크 관리 (Time Stop)"
                    )
                )
                return portfolio, history, True

    return portfolio, history, False


# ─── 메인 루프 ──────────────────────────────────────────────────

def run_daemon():
    print(f"[{datetime.now()}] AI 백그라운드 매매 감시 시작...")
    update_daemon_status("running")

    while True:
        try:
            portfolio = load_json_safe(AI_PORTFOLIO_FILE, "dict")
            history   = load_json_safe(AI_TRADING_HISTORY_FILE, "list")

            targets = set(load_favorites())
            manual_portfolio = load_portfolio()
            candidate_data = load_candidate_pool()

            targets.update(list(portfolio.get("holdings", {}).keys()))
            targets.update(list(manual_portfolio.keys()))
            targets.update(candidate_data.get("pool", []))
            targets.update(DEFAULT_CANDIDATES)
            targets.update(MARKET_LEADERS)

            exchange_rate = get_exchange_rate()
            print(f"[{datetime.now()}] {len(targets)}개 종목 스캔 중... (환율: {exchange_rate:,.0f})")
            update_daemon_status("scanning", len(targets))

            history = update_past_results(history, exchange_rate)
            save_json_safe(AI_TRADING_HISTORY_FILE, history)

            if get_today_trade_count(history) >= MAX_DAILY_TRADES:
                print(f"  [중단] 일 최대 거래 횟수({MAX_DAILY_TRADES}회) 도달.")
                time.sleep(SCAN_INTERVAL_SEC)
                continue

            for ticker in targets:
                try:
                    df = yf.download(ticker, period="2y", progress=False)
                    if df.empty:
                        continue

                    prices  = df['Close'][ticker] if isinstance(df.columns, pd.MultiIndex) else df['Close']
                    volumes = df['Volume'][ticker] if isinstance(df.columns, pd.MultiIndex) else df['Volume']

                    price_raw = float(prices.iloc[-1])
                    if not math.isfinite(price_raw) or price_raw <= 0:
                        print(f"  [스킵] {ticker}: 유효하지 않은 가격 ({price_raw})")
                        continue

                    price_krw = price_raw if (ticker.endswith(".KS") or ticker.endswith(".KQ")) \
                                else price_raw * exchange_rate

                    # ── 뉴스 수집 (공통으로 한 번만) ──
                    raw_news = []
                    try:
                        raw_news = yf.Ticker(ticker).news or []
                    except Exception:
                        pass

                    # ── 시장 지수 로드 (종목별로 국내/해외 분기) ──
                    spy_prices = get_spy_prices(ticker=ticker)
                    print(f"  [{ticker}] 시장 지수 {'로드 완료' if spy_prices is not None else '로드 실패 — 필터 미적용'}")

                    # ── 신호 계산 (리스크 관리 + 매매 판단 공유) ──
                    sig = get_trading_signals(prices, volumes=volumes, spy_prices=spy_prices, ticker=ticker)
                    sig = _sanitize_sig(sig)

                    # ── 리스크 관리 우선 실행 ──
                    portfolio, history, risk_executed = process_risk_management(
                        portfolio, history, ticker, price_krw, exchange_rate, raw_news,
                        prices=prices, sig=sig
                    )
                    if risk_executed:
                        save_json_safe(AI_PORTFOLIO_FILE, portfolio)
                        save_json_safe(AI_TRADING_HISTORY_FILE, history)
                        continue

                    status = sig.get("status", "")
                    score  = sig.get("final_score", 0)

                    # ── 개선 1: 보유 종목 AI 능동 매도 판단 (차트+거래량 기반) ──
                    holdings = portfolio.get("holdings", {})
                    if ticker in holdings:
                        holding_data = holdings[ticker]
                        buy_price    = holding_data.get("buy_price_krw",
                                       holding_data.get("max_price_krw", price_krw))

                        if not is_duplicate_trade(history, ticker, "SELL"):
                            sell_signal = check_sell_signal_with_ai(
                                AI_MODEL, ticker, sig,
                                buy_price, price_krw
                            )
                            if sell_signal["should_sell"] and sell_signal["urgency"] in ("HIGH", "MEDIUM"):
                                print(f"  [AI 매도 신호] {ticker}: {sell_signal['reason']} (긴급도: {sell_signal['urgency']})")

                                # 1차: 차트/지표 분석만으로 즉시 메시지 빌드
                                instant_rich = {
                                    "chart_pattern":    sig.get("tf_agreement", "멀티TF 분석"),
                                    "volume_analysis":  f"거래량배율={sig.get('volume_ratio', 'N/A')}, 급등={sig.get('volume_surge', False)}",
                                    "indicator_interp": "; ".join(sig.get("signals", [])),
                                    "market_context":   sig.get("market_filter", {}).get("trend", "N/A"),
                                    "risk_factors":     sell_signal["reason"],
                                    "conclusion":       f"AI 매도 판단: {sell_signal['reason']}",
                                }
                                portfolio, history, success, _, _ = execute_trade(
                                    portfolio, history, ticker, "SELL", price_krw, sig
                                )
                                if success:
                                    save_json_safe(AI_PORTFOLIO_FILE, portfolio)
                                    save_json_safe(AI_TRADING_HISTORY_FILE, history)
                                    msg = _build_trade_telegram_msg(
                                        ticker, "SELL", price_krw,
                                        history[-1].get("shares", 0),
                                        instant_rich, portfolio["balance"],
                                        trigger=f"AI 능동 매도 ({sell_signal['reason']})"
                                    )
                                    send_telegram_alert(msg)
                                    # 2차: 뉴스 포함 종합 리포트 백그라운드 발송
                                    threading.Thread(
                                        target=_async_news_and_followup,
                                        args=(ticker, "SELL", sig, raw_news, price_krw, exchange_rate),
                                        daemon=True
                                    ).start()
                                continue

                    # ── 지표 기반 신호 확인 ──
                    if "적극" not in status:
                        time.sleep(0.5)
                        continue

                    action = "BUY" if "매수" in status else "SELL"
                    print(f"  [신호] {ticker} {action} (점수: {score})")

                    # ── 최소 매수 점수 필터 (MIN_BUY_SCORE)
                    if action == "BUY" and score < MIN_BUY_SCORE:
                        print(f"    [스킵] {ticker}: 점수 {score} < 최소 기준 {MIN_BUY_SCORE}")
                        continue

                    # ── 매수 전 차트+거래량 AI 점검 (뉴스 없이 즉시) ──
                    if action == "BUY":
                        chart_check = check_buy_signal_with_chart(
                            AI_MODEL, ticker, sig, price_krw
                        )
                        if not chart_check["should_buy"]:
                            print(f"    [취소] {ticker}: 차트 판단 부적합 ({chart_check['reason']})")
                            send_telegram_alert(
                                f"⚠️ *매수 취소 (차트 판단)*\n"
                                f"📌 *종목*: `{ticker}`\n"
                                f"📊 *신뢰도*: {chart_check['confidence']}\n"
                                f"📋 *이유*: {chart_check['reason']}"
                            )
                            continue
                        if chart_check["confidence"] == "LOW":
                            print(f"    [주의] {ticker}: 차트 신뢰도 낮음 ({chart_check['reason']}) — 진행은 허용")

                    if is_duplicate_trade(history, ticker, action):
                        print(f"  [스킵] {ticker} {action}: 중복 거래")
                        continue

                    # ── 즉시 발송용 리포트 (차트+지표 기반, 뉴스 없음) ──
                    snap_d = sig.get("daily", {}).get("snapshot", {})
                    market = sig.get("market_filter", {})
                    instant_rich = {
                        "chart_pattern":    sig.get("tf_agreement", "멀티TF 분석"),
                        "volume_analysis":  (
                            f"거래량배율={sig.get('volume_ratio', snap_d.get('volume_ratio', 'N/A'))}배"
                            f", 급등={sig.get('volume_surge', snap_d.get('volume_surge', False))}"
                            f", 돌파={sig.get('breakout', snap_d.get('breakout', False))}"
                        ),
                        "indicator_interp": (
                            f"RSI={snap_d.get('rsi','N/A')}, MACD={snap_d.get('macd','N/A')}"
                            f", Stoch K={snap_d.get('stoch_k','N/A')}"
                        ),
                        "market_context":   f"추세={market.get('trend','N/A')}, SPY RSI={market.get('spy_rsi','N/A')}",
                        "risk_factors":     f"ATR={sig.get('atr', snap_d.get('atr','N/A'))}, BB폭={snap_d.get('bb_width','N/A')}",
                        "conclusion":       "; ".join(sig.get("signals", [action + " 신호 감지"])[:2]),
                    }
                    if action == "BUY":
                        instant_rich["conclusion"] += f" (신뢰도: {chart_check.get('confidence','N/A')})"

                    # ── 매매 실행 ──
                    portfolio, history, success, ai_rationale, sig_summary = execute_trade(
                        portfolio, history, ticker, action, price_krw, sig
                    )

                    if success:
                        save_json_safe(AI_PORTFOLIO_FILE, portfolio)
                        save_json_safe(AI_TRADING_HISTORY_FILE, history)

                        executed_shares = history[-1].get("shares", 0)
                        trigger_str = f"기술적 지표+거래량 신호 (점수: {score}/10)"

                        # 1차 텔레그램: 즉시 발송
                        msg = _build_trade_telegram_msg(
                            ticker, action, price_krw,
                            executed_shares, instant_rich,
                            portfolio["balance"],
                            trigger=trigger_str
                        )
                        send_telegram_alert(msg)

                        # 2차 텔레그램: 뉴스 분석 백그라운드 발송
                        threading.Thread(
                            target=_async_news_and_followup,
                            args=(ticker, action, sig, raw_news, price_krw, exchange_rate),
                            daemon=True
                        ).start()

                    time.sleep(1)

                except Exception as e:
                    print(f"  [오류] {ticker} 처리 중 예외: {e}")
                    continue

            save_json_safe(AI_TRADING_HISTORY_FILE, history)
            print(f"[{datetime.now()}] 스캔 완료. {SCAN_INTERVAL_SEC // 60}분 후 재시작.")
            update_daemon_status("idle", len(targets))

        except Exception as e:
            print(f"[오류] 스캔 루프 예외: {e}")
            update_daemon_status("error")

        time.sleep(SCAN_INTERVAL_SEC)


if __name__ == "__main__":
    run_daemon()
