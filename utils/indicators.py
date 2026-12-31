"""
indicators.py — 다중 타임프레임 기술적 분석 + 교차검증 신호 시스템 (v2 개선판)

[기존 버그 수정 유지]
- Bug 1~3, Bug Fix: NaN/Inf/분모0 방어 (_safe_float 등)

[v2~v3 주요 개선]
- 개선 1: final_score 임계값 기준 — 적극 매수 >= 8, 매수 검토 >= 5, 매도 검토 <= -5, 적극 매도 <= -8
          거래량 급등 조건을 추가 필터로 적용하여 신호 품질 유지
- 개선 2: 거래량 급등 신호 추가 (20일 평균 대비 1.5배 이상 = 세력 진입 확인)
- 개선 3: 52주 신고가 돌파 신호 추가 (매물대 소화 완료 모멘텀)
- 개선 4: ATR 활용 — 고변동성 구간에서 점수 가중치 조절
- 개선 5: 시장 필터 강화 — SPY 과매수(RSI > 75) 시 매수 억제 패널티 추가
- 개선 6: 주봉 가중치 상향 (0.7 → 1.0) — 주봉이 일봉보다 신뢰도 높음
"""

import pandas as pd
import numpy as np
from typing import Optional

# ─── 지표 기본값 상수 ────────────────────────────────────────────
RSI_PERIOD            = 14
MACD_SLOW             = 26
MACD_FAST             = 12
MACD_SMOOTH           = 9
BB_WINDOW             = 20
BB_STD                = 2
ATR_PERIOD            = 14
STOCHASTIC_PERIOD     = 14
VOLUME_SURGE_WINDOW   = 20
VOLUME_SURGE_THRESHOLD = 1.5


# ─── 공통 안전 변환 헬퍼 ──────────────────────────────────────────

def _safe_float(val, default: float = 0.0) -> float:
    """NaN / Inf / None 을 default 로 치환한 float 반환."""
    try:
        result = float(val)
        if not np.isfinite(result):
            return default
        return result
    except (TypeError, ValueError):
        return default


def _safe_series_last(series: pd.Series, default: float = 0.0) -> float:
    if series is None or series.empty:
        return default
    return _safe_float(series.iloc[-1], default)


def _safe_series_at(series: pd.Series, idx: int, default: float = 0.0) -> float:
    try:
        return _safe_float(series.iloc[idx], default)
    except IndexError:
        return default


# ─── 기본 지표 계산 ─────────────────────────────────────────────

def calculate_rsi(prices: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    delta = prices.diff()
    gain  = delta.where(delta > 0, 0).rolling(window=period).mean()
    loss  = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs    = gain / loss.replace(0, np.nan)
    rsi   = 100 - (100 / (1 + rs))
    return rsi.fillna(50.0)


def calculate_macd(prices: pd.Series, slow: int = MACD_SLOW, fast: int = MACD_FAST, smooth: int = MACD_SMOOTH):
    exp1   = prices.ewm(span=fast, adjust=False).mean()
    exp2   = prices.ewm(span=slow, adjust=False).mean()
    macd   = exp1 - exp2
    signal = macd.ewm(span=smooth, adjust=False).mean()
    hist   = macd - signal
    return macd, signal, hist


def calculate_bollinger_bands(prices: pd.Series, window: int = BB_WINDOW, num_std: float = BB_STD):
    sma = prices.rolling(window=window).mean()
    std = prices.rolling(window=window).std()
    return sma + std * num_std, sma, sma - std * num_std


def calculate_obv(prices: pd.Series, volumes: pd.Series) -> pd.Series:
    return (np.sign(prices.diff()) * volumes).fillna(0).cumsum()


def calculate_atr_series(prices: pd.Series, period: int = ATR_PERIOD) -> pd.Series:
    """스냅샷 ATR(간이) 시계열 — 2일 종가 레인지(max−min)의 period일 평균.

    정식 TR(True Range)14 ATR(backtest_strategies._calc_atr14 · 추천선 기준)과는
    계산이 다르다. 스냅샷 신호·risk 요인·Buyline 자동 세팅은 이 정의를 쓴다(P2에서
    backtest_buyline 도 같은 정의로 맞춰 백테스트·실운영 점수 척도를 일치시켰다).
    """
    high_low = prices.rolling(2).max() - prices.rolling(2).min()
    return high_low.rolling(window=period).mean()


def calculate_atr(prices: pd.Series, period: int = ATR_PERIOD) -> float:
    atr = calculate_atr_series(prices, period=period)
    return _safe_series_last(atr, default=0.0)


def calculate_stochastic(prices: pd.Series, period: int = STOCHASTIC_PERIOD) -> tuple[float, float]:
    low_min     = prices.rolling(window=period).min()
    high_max    = prices.rolling(window=period).max()
    price_range = (high_max - low_min).replace(0, np.nan)
    k = (100 * (prices - low_min) / price_range).fillna(50.0)
    d = k.rolling(window=3).mean().fillna(50.0)
    return _safe_float(k.iloc[-1], 50.0), _safe_float(d.iloc[-1], 50.0)


def is_bullish_alignment(prices: pd.Series) -> bool:
    """이동평균 정배열 (5 > 20 > 60일)"""
    ma5  = _safe_float(prices.rolling(5).mean().iloc[-1])
    ma20 = _safe_float(prices.rolling(20).mean().iloc[-1])
    ma60 = _safe_float(prices.rolling(60).mean().iloc[-1])
    if ma5 == 0 or ma20 == 0 or ma60 == 0:
        return False
    return ma5 > ma20 > ma60


def resample_to_weekly(prices: pd.Series, volumes: Optional[pd.Series] = None):
    prices_w  = prices.resample('W').last().dropna()
    volumes_w = volumes.resample('W').sum().dropna() if volumes is not None else None
    return prices_w, volumes_w


# ─── 개선 2: 거래량 급등 판단 ────────────────────────────────────

def is_volume_surge(volumes: Optional[pd.Series], window: int = VOLUME_SURGE_WINDOW,
                    threshold: float = VOLUME_SURGE_THRESHOLD) -> tuple[bool, float]:
    """
    개선 2: 최근 거래량이 20일 평균 대비 threshold배 이상인지 확인.
    거래량 급등은 세력 진입의 핵심 신호.

    Returns:
        (is_surge, ratio) — ratio는 현재 거래량 / 20일 평균
    """
    if volumes is None or len(volumes) < window + 1:
        return False, 1.0

    vol_ma   = _safe_float(volumes.rolling(window).mean().iloc[-1])
    curr_vol = _safe_float(volumes.iloc[-1])

    if vol_ma <= 0:
        return False, 1.0

    ratio = curr_vol / vol_ma
    return ratio >= threshold, round(ratio, 2)


# ─── 개선 3: 52주 신고가 돌파 판단 ──────────────────────────────

def is_52week_breakout(prices: pd.Series) -> bool:
    """
    개선 3: 현재가가 52주(약 252거래일) 신고가를 돌파했는지 확인.
    신고가 돌파 = 모든 매물대 소화 완료 = 강한 모멘텀 신호.
    """
    if len(prices) < 252:
        return False

    # 최근 252일 중 마지막 1일을 제외한 구간의 최고가
    high_52w = _safe_float(prices.iloc[-252:-1].max())
    curr     = _safe_float(prices.iloc[-1])

    if high_52w <= 0:
        return False

    return curr > high_52w


# ─── 타임프레임별 신호 분석 ─────────────────────────────────────

def _analyze_timeframe(prices: pd.Series, volumes: Optional[pd.Series],
                        label: str) -> dict:
    """
    단일 타임프레임 신호 계산.

    v2 변경:
    - 개선 2: 거래량 급등 신호 추가
    - 개선 3: 52주 신고가 돌파 신호 추가
    - 개선 4: ATR 고변동성 구간 가중치 조절
    """
    if len(prices) < 60:
        return {"label": label, "score": 0, "signals": [], "snapshot": {}, "valid": False}

    # ── 지표 계산 ──
    rsi_series               = calculate_rsi(prices)
    macd, macd_sig, macd_hist = calculate_macd(prices)
    upper, sma, lower        = calculate_bollinger_bands(prices)
    stoch_k, stoch_d         = calculate_stochastic(prices)

    curr_price  = _safe_series_last(prices)
    prev_price  = _safe_series_at(prices, -2, default=curr_price)
    rsi         = _safe_series_last(rsi_series, 50.0)
    curr_macd   = _safe_series_last(macd)
    prev_macd   = _safe_series_at(macd, -2)
    curr_sig    = _safe_series_last(macd_sig)
    prev_sig    = _safe_series_at(macd_sig, -2)
    curr_hist   = _safe_series_last(macd_hist)
    prev_hist   = _safe_series_at(macd_hist, -2)
    curr_upper  = _safe_series_last(upper)
    curr_lower  = _safe_series_last(lower)
    curr_sma    = _safe_series_last(sma)

    bb_width    = ((curr_upper - curr_lower) / curr_sma) if curr_sma != 0 else 0.0
    bb_width    = _safe_float(bb_width, 0.0)
    price_pct   = ((curr_price - prev_price) / prev_price * 100) if prev_price != 0 else 0.0
    price_pct   = _safe_float(price_pct, 0.0)

    obv_val = obv_ma = None
    if volumes is not None:
        obv     = calculate_obv(prices, volumes)
        obv_val = _safe_series_last(obv)
        obv_ma  = _safe_float(obv.rolling(20).mean().iloc[-1])

    bullish_align = is_bullish_alignment(prices)

    # 개선 2: 거래량 급등
    vol_surge, vol_ratio = is_volume_surge(volumes)

    # 개선 3: 52주 신고가
    breakout_52w = is_52week_breakout(prices)

    # 개선 4: ATR 기반 변동성 판단
    atr       = calculate_atr(prices)
    atr_ratio = (atr / curr_price) if curr_price > 0 else 0.0
    # ATR/가격 비율이 5% 초과 = 고변동성 → 신호 가중치 하향
    high_volatility = atr_ratio > 0.05

    # ── 신호 판단 ──
    signals = []
    score   = 0

    # [1] RSI
    if rsi < 30:
        if stoch_k < 20:
            signals.append(f"RSI 강한 과매도 ({rsi:.1f}) + 스토캐스틱 확인")
            score += 3
        else:
            signals.append(f"RSI 과매도 ({rsi:.1f})")
            score += 2
    elif rsi > 70:
        if stoch_k > 80:
            signals.append(f"RSI 강한 과매수 ({rsi:.1f}) + 스토캐스틱 확인")
            score -= 3
        else:
            signals.append(f"RSI 과매수 ({rsi:.1f})")
            score -= 2

    # [2] MACD 크로스
    macd_golden = prev_macd < prev_sig and curr_macd > curr_sig
    macd_dead   = prev_macd > prev_sig and curr_macd < curr_sig
    if macd_golden:
        if curr_hist > 0 and prev_hist < 0:
            signals.append("MACD 골든크로스 + 히스토그램 전환 확인")
            score += 3
        else:
            signals.append("MACD 골든크로스")
            score += 2
    elif macd_dead:
        if curr_hist < 0 and prev_hist > 0:
            signals.append("MACD 데드크로스 + 히스토그램 전환 확인")
            score -= 3
        else:
            signals.append("MACD 데드크로스")
            score -= 2

    # [3] 볼린저 밴드
    if curr_price < curr_lower:
        pt = 1 if bb_width < 0.05 else 2
        tag = "(밴드 수렴 중, 신뢰도 낮음)" if bb_width < 0.05 else "(과매도 반등 구간)"
        signals.append(f"볼린저 하단 이탈 {tag}")
        score += pt
    elif curr_price > curr_upper:
        pt = -1 if bb_width < 0.05 else -2
        tag = "(밴드 수렴 중, 신뢰도 낮음)" if bb_width < 0.05 else "(과매수 구간)"
        signals.append(f"볼린저 상단 이탈 {tag}")
        score += pt

    # [4] OBV
    if obv_val is not None and obv_ma is not None:
        obv_rising = obv_val > obv_ma
        if obv_rising and not macd_golden:
            signals.append("OBV 상승 추세 (독립 세력 유입 확인)")
            score += 2
        elif obv_rising and macd_golden:
            signals.append("OBV 상승 (MACD와 동시 — 가중치 제한)")
            score += 1
        elif not obv_rising and not macd_dead:
            signals.append("OBV 하락 추세 (세력 이탈 신호)")
            score -= 1

    # [5] 이동평균 정배열
    if bullish_align:
        signals.append("이동평균 정배열 (5>20>60일 상승세)")
        score += 2
    else:
        ma5  = _safe_float(prices.rolling(5).mean().iloc[-1])
        ma20 = _safe_float(prices.rolling(20).mean().iloc[-1])
        if ma5 != 0 and ma20 != 0 and ma5 < ma20:
            signals.append("단기 이평 역배열 (하락세)")
            score -= 1

    # [6] 개선 2: 거래량 급등
    if vol_surge:
        if score > 0:
            # 매수 신호와 동반된 거래량 급등 → 신뢰도 강화
            signals.append(f"거래량 급등 ({vol_ratio:.1f}배) — 매수 신호 신뢰도 상승")
            score += 2
        elif score < 0:
            # 매도 신호와 동반된 거래량 급등 → 하락 가속 위험
            signals.append(f"거래량 급등 ({vol_ratio:.1f}배) — 매도 신호 신뢰도 상승")
            score -= 2
        else:
            signals.append(f"거래량 급등 ({vol_ratio:.1f}배) — 방향 미확정")

    # [7] 개선 3: 52주 신고가 돌파
    if breakout_52w:
        signals.append("52주 신고가 돌파 (매물대 소화 완료, 강한 모멘텀)")
        score += 3

    # [8] 개선 4: 고변동성 패널티
    if high_volatility:
        signals.append(f"고변동성 구간 (ATR/가격={atr_ratio:.1%}) — 점수 하향 조정")
        score = int(score * 0.8)  # 고변동성 시 신호 신뢰도 20% 감쇄

    # ── 스냅샷 ──
    snapshot = {
        "rsi":           _safe_float(rsi, 50.0),
        "stoch_k":       _safe_float(stoch_k, 50.0),
        "stoch_d":       _safe_float(stoch_d, 50.0),
        "macd":          _safe_float(curr_macd),
        "macd_signal":   _safe_float(curr_sig),
        "macd_hist":     _safe_float(curr_hist),
        "bb_upper":      _safe_float(curr_upper),
        "bb_lower":      _safe_float(curr_lower),
        "bb_sma":        _safe_float(curr_sma),
        "bb_width":      _safe_float(bb_width),
        "price":         _safe_float(curr_price),
        "price_pct_1d":  _safe_float(price_pct),
        "bullish_align": bullish_align,
        "obv":           _safe_float(obv_val) if obv_val is not None else 0.0,
        "obv_ma20":      _safe_float(obv_ma)  if obv_ma  is not None else 0.0,
        "vol_surge":     vol_surge,
        "vol_ratio":     vol_ratio,
        "breakout_52w":  breakout_52w,
        "atr":           _safe_float(atr),
        "atr_ratio":     _safe_float(atr_ratio),
        "high_volatility": high_volatility,
    }

    return {"label": label, "score": score, "signals": signals,
            "snapshot": snapshot, "valid": True}


# ─── 시장 전체 흐름 필터 ────────────────────────────────────────

def _analyze_index(index_prices: pd.Series, index_name: str) -> dict:
    """
    단일 지수(SPY / ^KS11 / ^KQ11)의 시장 상태를 분석합니다.
    공통 로직을 분리하여 SPY/KOSPI/KOSDAQ 모두 동일하게 처리.
    """
    _unknown = {"trend": "unknown", "score_adj": 0,
                "description": f"{index_name} 데이터 없음 (필터 미적용)",
                "index_rsi": None, "index_ma_above": None, "index_name": index_name}

    if index_prices is None:
        return _unknown
    index_prices = index_prices.dropna()
    if len(index_prices) < 60:
        return _unknown

    idx_rsi   = _safe_float(calculate_rsi(index_prices).iloc[-1], 50.0)
    idx_price = _safe_float(index_prices.iloc[-1])

    idx_ma200 = None
    if len(index_prices) >= 200:
        idx_ma200 = _safe_float(index_prices.rolling(200).mean().iloc[-1])

    lookback   = min(5, len(index_prices) - 1)
    idx_prev   = _safe_float(index_prices.iloc[-lookback - 1], idx_price)
    idx_1w_chg = ((idx_price - idx_prev) / idx_prev * 100) if idx_prev != 0 else 0.0
    idx_1w_chg = _safe_float(idx_1w_chg, 0.0)
    idx_ma_above = (idx_price > idx_ma200) if idx_ma200 else None

    if idx_rsi > 75:
        trend, adj, desc = "overbought", -2, \
            f"{index_name} 과매수 주의 (RSI {idx_rsi:.0f}) — 매수 신중"
    elif idx_rsi < 40 and idx_1w_chg < -2:
        trend, adj, desc = "bearish", -3, \
            f"{index_name} 하락장 (RSI {idx_rsi:.0f}, 주간 {idx_1w_chg:.1f}%) — 매수 억제"
    elif idx_rsi < 45 or idx_1w_chg < -1:
        trend, adj, desc = "bearish", -2, \
            f"{index_name} 약세 (RSI {idx_rsi:.0f}, 주간 {idx_1w_chg:.1f}%)"
    elif idx_rsi > 60 and idx_1w_chg > 0:
        trend, adj, desc = "bullish", 0, \
            f"{index_name} 강세 (RSI {idx_rsi:.0f}, 주간 {idx_1w_chg:.1f}%)"
    else:
        trend, adj, desc = "neutral", -1, \
            f"{index_name} 중립 (RSI {idx_rsi:.0f}, 주간 {idx_1w_chg:.1f}%)"

    return {"trend": trend, "score_adj": adj, "description": desc,
            "index_rsi": round(idx_rsi, 1), "index_ma_above": idx_ma_above,
            "index_name": index_name,
            # 하위 호환: spy_rsi 키도 유지
            "spy_rsi": round(idx_rsi, 1), "spy_ma_above": idx_ma_above}


def get_market_filter(spy_prices: Optional[pd.Series] = None,
                      ticker: str = "") -> dict:
    """
    시장 지수 흐름 분석.
    - 국내 종목(.KS/.KQ): KOSPI(^KS11) 또는 KOSDAQ(^KQ11) 기준
    - 해외 종목: S&P500(SPY) 기준
    ticker를 넘기면 자동으로 적절한 지수를 선택합니다.
    spy_prices는 하위 호환을 위해 유지 (해외 종목 기본값).
    """
    import yfinance as yf

    is_kosdaq = ticker.upper().endswith(".KQ")
    is_kospi  = ticker.upper().endswith(".KS")
    is_korean = is_kospi or is_kosdaq

    if is_korean:
        index_symbol = "^KQ11" if is_kosdaq else "^KS11"
        index_name   = "KOSDAQ" if is_kosdaq else "KOSPI"
        try:
            df = yf.download(index_symbol, period="2y", progress=False)
            if not df.empty:
                idx_prices = df["Close"][index_symbol] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
                idx_prices = idx_prices.dropna()
                if not idx_prices.empty:
                    return _analyze_index(idx_prices, index_name)
        except Exception:
            pass
        # 실패 시 SPY로 fallback
        return _analyze_index(spy_prices, "SPY(fallback)")
    else:
        return _analyze_index(spy_prices, "SPY")


# ─── 메인: 다중 타임프레임 종합 신호 ───────────────────────────

def get_trading_signals(prices: pd.Series,
                         volumes: Optional[pd.Series] = None,
                         spy_prices: Optional[pd.Series] = None,
                         ticker: str = "",
                         highs: Optional[pd.Series] = None,
                         lows: Optional[pd.Series] = None,
                         index_prices: Optional[pd.Series] = None,
                         sector_ret_20: Optional[float] = None,
                         sector_name: Optional[str] = None,
                         investor_flow: Optional[dict] = None,
                         dart_events: Optional[dict] = None,
                         market_weak: bool = False) -> dict:
    """
    일봉 + 주봉 교차검증 + 시장 필터 + 다중 팩터(mf_v1) 통합 매매 신호.

    기존 반환 키(final_score, status, color, daily, weekly, market_filter 등)를
    그대로 유지하면서 mf_v1 6요인(factors, composite, risk_reward, entry_plan, flags)과
    전환 비교용 final_score_legacy를 함께 반환합니다.
    """
    if len(prices) < 60:
        return {
            "status": "데이터 부족", "color": "gray", "final_score": 0,
            "final_score_legacy": 0, "score_model": "mf_v1", "composite": 50.0,
            "signals": ["최소 60일 이상의 데이터가 필요합니다."],
            "daily": {}, "weekly": {}, "market_filter": {}, "tf_agreement": "N/A",
            "score": 0, "rsi": 0.0, "macd": 0.0, "bb_upper": 0.0, "bb_lower": 0.0,
        }

    daily  = _analyze_timeframe(prices, volumes, label="일봉")
    weekly = {"label": "주봉", "score": 0, "signals": [], "snapshot": {}, "valid": False}

    if len(prices) >= 120:
        try:
            prices_w, volumes_w = resample_to_weekly(prices, volumes)
            if len(prices_w) >= 30:
                weekly = _analyze_timeframe(prices_w, volumes_w, label="주봉")
        except Exception:
            pass

    t_upper = (ticker or "").upper()
    is_kosdaq = t_upper.endswith(".KQ")
    is_kospi = t_upper.endswith(".KS")
    is_korean = is_kospi or is_kosdaq
    idx_name = "KOSDAQ" if is_kosdaq else ("KOSPI" if is_kospi else "SPY")

    if index_prices is not None:
        market = _analyze_index(index_prices, idx_name)
        rs_index_series = index_prices
    else:
        market = get_market_filter(spy_prices, ticker=ticker)
        rs_index_series = None if is_korean else spy_prices

    d_score = daily["score"]
    w_score = weekly["score"] if weekly["valid"] else 0

    if weekly["valid"]:
        both_buy  = d_score > 0 and w_score > 0
        both_sell = d_score < 0 and w_score < 0
        if both_buy:
            tf_agreement, tf_bonus = "일치 (매수)", 2
        elif both_sell:
            tf_agreement, tf_bonus = "일치 (매도)", -2
        elif d_score * w_score < 0:
            tf_agreement, tf_bonus = "불일치 (신호 상충)", -2
        else:
            tf_agreement, tf_bonus = "중립", 0
    else:
        tf_agreement, tf_bonus = "주봉 데이터 부족 (일봉만 사용)", 0

    raw_score = _safe_float((d_score + w_score * 1.0) + tf_bonus + market["score_adj"], 0.0)
    legacy_final_score = int(round(raw_score))

    snap = daily.get("snapshot", {})
    # MACD 골든크로스 및 직전 히스토그램
    macd_s, macd_sig_s, macd_hist_s = calculate_macd(prices)
    prev_macd = _safe_series_at(macd_s, -2)
    curr_macd = _safe_series_last(macd_s)
    prev_sig = _safe_series_at(macd_sig_s, -2)
    curr_sig = _safe_series_last(macd_sig_s)
    prev_hist = _safe_series_at(macd_hist_s, -2)
    macd_golden = bool(prev_macd < prev_sig and curr_macd > curr_sig)

    from core.factors import evaluate_multifactor

    mf = evaluate_multifactor(
        prices=prices,
        volumes=volumes,
        highs=highs,
        lows=lows,
        index_prices=rs_index_series,
        index_name=idx_name,
        daily_snapshot=snap,
        macd_golden=macd_golden,
        prev_macd_hist=prev_hist,
        tf_agreement=tf_agreement,
        market_trend=market.get("trend", "neutral"),
        is_kr=is_korean or (ticker == ""),
        sector_ret_20=sector_ret_20,
        sector_name=sector_name,
        investor_flow=investor_flow,
        dart_events=dart_events,
        market_weak=bool(market_weak),
    )

    final_score = mf["final_score"]
    status = mf["status"]
    color = mf["color"]

    all_signals = []
    # 요인별 근거를 최상단에 요약
    factor_notes = []
    for fk in ("trend", "volume", "rs", "rr", "momentum", "risk"):
        notes = mf["factors"].get(fk, {}).get("notes") or []
        if notes:
            factor_notes.append(notes[0])
    if factor_notes:
        all_signals.append("[mf_v1] " + " | ".join(factor_notes))
    adjustments = mf.get("adjustments") or []
    if adjustments:
        adj_txt = " · ".join(f"{a['note']} {a['points']:+.0f}" for a in adjustments)
        all_signals.append(f"[보정 v2] {adj_txt} (합계 {mf.get('adjust_total', 0):+.0f})")
    if daily["signals"]:
        all_signals.append("[일봉] " + " | ".join(daily["signals"]))
    if weekly["valid"] and weekly["signals"]:
        all_signals.append("[주봉] " + " | ".join(weekly["signals"]))
    all_signals.append(f"[시장] {market['description']}")
    all_signals.append(f"[타임프레임] {tf_agreement}")

    return {
        "status":             status,
        "color":              color,
        "final_score":        final_score,
        "final_score_legacy": legacy_final_score,
        "score_model":        mf["score_model"],
        "score_model_version": mf.get("score_model_version", 1),
        "composite":          mf["composite"],
        "adjustments":        adjustments,
        "adjust_total":       mf.get("adjust_total", 0.0),
        "factors":            mf["factors"],
        "risk_reward":        mf["risk_reward"],
        "relative_strength":  mf["relative_strength"],
        "entry_plan":         mf["entry_plan"],
        "flags":              mf["flags"],
        "signals":            all_signals,
        "daily":              daily,
        "weekly":             weekly,
        "market_filter":      market,
        "tf_agreement":       tf_agreement,
        "score":              final_score,
        "rsi":                snap.get("rsi",      0.0),
        "macd":               snap.get("macd",     0.0),
        "bb_upper":           snap.get("bb_upper", 0.0),
        "bb_lower":           snap.get("bb_lower", 0.0),
    }


# ─── 검증용: 7일/30일 후 수익률 계산 ──────────────────────────

def evaluate_past_signal(trade_record: dict, current_prices: pd.Series) -> dict:
    from datetime import datetime, timedelta

    record       = trade_record.copy()
    trade_dt     = datetime.strptime(record["timestamp"], "%Y-%m-%d %H:%M:%S")
    price_at_trade = _safe_float(record.get("price_krw", 0))

    if price_at_trade <= 0:
        return record

    def _get_price_after(days: int) -> Optional[float]:
        target_dt = trade_dt + timedelta(days=days)
        idx = current_prices.index
        if hasattr(idx, 'tz') and idx.tz is not None:
            target_dt = pd.Timestamp(target_dt).tz_localize(idx.tz)
        future_prices = current_prices[current_prices.index >= target_dt]
        if future_prices.empty:
            return None
        return _safe_float(future_prices.iloc[0])

    for days, key in [(7, "result_7d"), (30, "result_30d")]:
        if record.get(key) is None:
            future_price = _get_price_after(days)
            if future_price is not None and future_price > 0:
                pct = (future_price - price_at_trade) / price_at_trade * 100
                record[key] = round(_safe_float(pct, 0.0), 2)

    return record
