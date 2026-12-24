"""
core/market.py — Streamlit 의존 없는 시세·지수·환율·섹터 조회 래퍼 (파일 캐시 지원).
"""

from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import yfinance as yf

from config import DEFAULT_CANDIDATES, KR_STOCK_MAP, RECOMMENDED_TICKERS

logger = logging.getLogger(__name__)

# ─── 정적 종목명 매핑 (yfinance .info 호출 최소화) ─────────────────────

_STATIC_NAMES: dict[str, str] = {
    # 국내 주요 종목
    "267260.KS": "HD현대일렉트릭",
    "005930.KS": "삼성전자",
    "005935.KS": "삼성전자우",
    "000660.KS": "SK하이닉스",
    "373220.KS": "LG에너지솔루션",
    "207940.KS": "삼성바이오로직스",
    "005380.KS": "현대차",
    "000270.KS": "기아",
    "068270.KS": "셀트리온",
    "005490.KS": "POSCO홀딩스",
    "035420.KS": "NAVER",
    "035720.KS": "카카오",
    "006400.KS": "삼성SDI",
    "051910.KS": "LG화학",
    "012330.KS": "현대모비스",
    "105560.KS": "KB금융",
    "055550.KS": "신한지주",
    "086790.KS": "하나금융지주",
    "316140.KS": "우리금융지주",
    "028260.KS": "삼성물산",
    "066570.KS": "LG전자",
    "017670.KS": "SK텔레콤",
    "030200.KS": "KT",
    "032640.KS": "LG유플러스",
    "000810.KS": "삼성화재",
    "003550.KS": "LG",
    "034020.KS": "두산에너빌리티",
    "015760.KS": "한국전력",
    "012450.KS": "한화에어로스페이스",
    "064350.KS": "현대로템",
    "298040.KS": "효성중공업",
    "010120.KS": "LS ELECTRIC",
    "329180.KS": "HD현대중공업",
    "042660.KS": "한화오션",
    "042700.KS": "한미반도체",
    "010140.KS": "삼성중공업",
    "047050.KS": "포스코인터내셔널",
    "000100.KS": "유한양행",
    "259960.KS": "크래프톤",
    "323410.KS": "카카오뱅크",
    "352820.KS": "하이브",
    "247540.KQ": "에코프로비엠",
    "086520.KQ": "에코프로",
    "196170.KQ": "알테오젠",
    "066970.KQ": "엘앤에프",
    "028300.KQ": "HLB",
    "293490.KQ": "카카오게임즈",
    "263750.KQ": "펄어비스",
    "058470.KQ": "리노공업",
    "277810.KQ": "레인보우로보틱스",
    # 미국 주요 종목
    "AAPL": "Apple",
    "MSFT": "Microsoft",
    "NVDA": "NVIDIA",
    "GOOGL": "Alphabet",
    "AMZN": "Amazon",
    "META": "Meta Platforms",
    "TSLA": "Tesla",
    "AVGO": "Broadcom",
    "TSM": "TSMC",
    "ASML": "ASML",
    "AMD": "AMD",
    "QCOM": "Qualcomm",
    "MU": "Micron",
    "ORCL": "Oracle",
    "NFLX": "Netflix",
    "COST": "Costco",
    "WMT": "Walmart",
    "BRK-B": "Berkshire Hathaway",
    "JPM": "JPMorgan Chase",
    "V": "Visa",
    "MA": "Mastercard",
    "LLY": "Eli Lilly",
    "UNH": "UnitedHealth",
    "JNJ": "Johnson & Johnson",
    "XOM": "Exxon Mobil",
    "PG": "Procter & Gamble",
    "PLTR": "Palantir",
    "ARM": "Arm Holdings",
    "VST": "Vistra",
    "CEG": "Constellation Energy",
    "GEV": "GE Vernova",
    "LMT": "Lockheed Martin",
    "RTX": "RTX",
    "COIN": "Coinbase",
}

# config.KR_STOCK_MAP 에서도 보조 매핑 구축
_CODE_TO_TICKER: dict[str, str] = {}
for _kw, (_sym, _eng) in KR_STOCK_MAP.items():
    _code = _sym.split(".")[0]
    _CODE_TO_TICKER.setdefault(_code, _sym)
    _STATIC_NAMES.setdefault(_sym, _kw)

for _sym in DEFAULT_CANDIDATES:
    if _sym.endswith((".KS", ".KQ")):
        _CODE_TO_TICKER.setdefault(_sym.split(".")[0], _sym)
for _group in RECOMMENDED_TICKERS.values():
    for _sym in _group:
        if _sym.endswith((".KS", ".KQ")):
            _CODE_TO_TICKER.setdefault(_sym.split(".")[0], _sym)

# 레인보우로보틱스(277810)는 KOSDAQ(.KQ) 상장인데, Yahoo 가 277810.KS 로도
# 하루 지연된 불완전한 일봉을 돌려줘 resolve_ticker 의 .KS 우선 탐색이 오판한다.
# 명시 매핑으로 항상 .KQ 를 쓰게 한다(시세·ATR 이 전일 값으로 굳는 것 방지).
_CODE_TO_TICKER["277810"] = "277810.KQ"


# ─── 시장 지수 · 섹터 정의 ────────────────────────────────────────────

MARKET_INDICES: list[tuple[str, str, str, str]] = [
    # (key, yfinance_symbol, display_name, unit)
    ("KOSPI",  "^KS11",    "KOSPI",    "pt"),
    ("KOSDAQ", "^KQ11",    "KOSDAQ",   "pt"),
    ("SP500",  "^GSPC",    "S&P 500",  "pt"),
    ("NASDAQ", "^IXIC",    "NASDAQ",   "pt"),
    ("USDKRW", "USDKRW=X", "USD/KRW",  "KRW"),
    ("VIX",    "^VIX",     "VIX",      "pt"),
    ("US10Y",  "^TNX",     "미국 10Y", "%"),
]

US_SECTOR_ETFS: dict[str, str] = {
    "XLK":  "기술",
    "XLC":  "통신",
    "XLY":  "임의소비재",
    "XLP":  "필수소비재",
    "XLV":  "헬스케어",
    "XLF":  "금융",
    "XLI":  "산업재",
    "XLB":  "소재",
    "XLRE": "부동산",
    "XLU":  "유틸리티",
    "XLE":  "에너지",
}

KR_SECTOR_STOCKS: dict[str, tuple[str, str]] = {
    "005930.KS": ("삼성전자",       "반도체"),
    "000660.KS": ("SK하이닉스",     "반도체"),
    "005380.KS": ("현대차",         "자동차"),
    "000270.KS": ("기아",           "자동차"),
    "373220.KS": ("LG에너지솔루션", "2차전지"),
    "207940.KS": ("삼성바이오",     "바이오"),
    "068270.KS": ("셀트리온",       "바이오"),
    "005490.KS": ("POSCO홀딩스",    "철강"),
    "051910.KS": ("LG화학",         "화학"),
    "035420.KS": ("NAVER",          "IT"),
    "035720.KS": ("카카오",         "IT"),
    "105560.KS": ("KB금융",         "금융"),
    "055550.KS": ("신한지주",       "금융"),
    "000810.KS": ("삼성화재",       "보험"),
    "003550.KS": ("LG",             "지주사"),
}

# Phase 5.7: 종목 ↔ 섹터 매핑 확대 (미국은 섹터 ETF 키, 국내는 섹터명)
TICKER_SECTOR_MAP: dict[str, str] = {
    # 국내 (KR)
    "005930.KS": "반도체", "005935.KS": "반도체", "000660.KS": "반도체",
    "042700.KS": "반도체", "058470.KQ": "반도체",
    "277810.KQ": "로봇",
    "267260.KS": "전력·중공업", "298040.KS": "전력·중공업", "010120.KS": "전력·중공업",
    "034020.KS": "전력·중공업", "015760.KS": "전력·중공업",
    "012450.KS": "방산·조선", "064350.KS": "방산·조선", "329180.KS": "방산·조선",
    "042660.KS": "방산·조선", "010140.KS": "방산·조선",
    "005380.KS": "자동차", "000270.KS": "자동차", "012330.KS": "자동차",
    "373220.KS": "2차전지", "006400.KS": "2차전지", "247540.KQ": "2차전지",
    "086520.KQ": "2차전지", "066970.KQ": "2차전지",
    "207940.KS": "바이오", "068270.KS": "바이오", "196170.KQ": "바이오",
    "000100.KS": "바이오", "028300.KQ": "바이오",
    "035420.KS": "IT", "035720.KS": "IT", "259960.KS": "IT",
    "105560.KS": "금융", "055550.KS": "금융", "086790.KS": "금융",
    "316140.KS": "금융", "323410.KS": "금융", "000810.KS": "보험",
    "005490.KS": "철강", "051910.KS": "화학", "003550.KS": "지주사",
    "028260.KS": "지주사", "066570.KS": "IT",
    # 미국 (US -> Sector ETF symbol)
    "AAPL": "XLK", "MSFT": "XLK", "NVDA": "XLK", "AVGO": "XLK",
    "TSM": "XLK", "ASML": "XLK", "AMD": "XLK", "QCOM": "XLK",
    "MU": "XLK", "ORCL": "XLK", "PLTR": "XLK", "ARM": "XLK",
    "GOOGL": "XLC", "META": "XLC", "NFLX": "XLC",
    "AMZN": "XLY", "TSLA": "XLY",
    "COST": "XLP", "WMT": "XLP", "PG": "XLP",
    "LLY": "XLV", "UNH": "XLV", "JNJ": "XLV",
    "JPM": "XLF", "V": "XLF", "MA": "XLF", "BRK-B": "XLF", "COIN": "XLF",
    "XOM": "XLE",
    "LMT": "XLI", "RTX": "XLI", "GEV": "XLI",
    "VST": "XLU", "CEG": "XLU",
}


def get_ticker_sector(ticker: str) -> Optional[str]:
    return TICKER_SECTOR_MAP.get(ticker.upper().strip())


# ─── 티커 유틸리티 ────────────────────────────────────────────────────

def is_korean_ticker(ticker: str) -> bool:
    t = ticker.upper().strip()
    return t.endswith(".KS") or t.endswith(".KQ")


def ticker_code(ticker: str) -> str:
    return ticker.upper().strip().replace(".KS", "").replace(".KQ", "")


def ticker_market(ticker: str) -> str:
    return "KR" if is_korean_ticker(ticker) else "US"


def ticker_currency(ticker: str) -> str:
    return "KRW" if is_korean_ticker(ticker) else "USD"


def get_stock_name(ticker: str, fallback: str = "") -> str:
    t = ticker.upper().strip()
    if fallback:
        return fallback
    return _STATIC_NAMES.get(t, ticker_code(t))


def resolve_ticker(raw_code: str) -> str:
    """
    6자리 국내 종목코드(예: '267260') 또는 완성된 티커('005930.KS', 'NVDA')를
    yfinance 티커 문자열로 정규화합니다.
    """
    s = raw_code.upper().strip()
    if s.endswith((".KS", ".KQ")) or not re.fullmatch(r"\d{6}", s):
        return s
    if s in _CODE_TO_TICKER:
        return _CODE_TO_TICKER[s]
    # 매핑에 없으면 .KS 우선 확인 후 .KQ 시도
    for suffix in (".KS", ".KQ"):
        cand = f"{s}{suffix}"
        try:
            df = yf.download(cand, period="5d", progress=False, auto_adjust=True)
            if df is not None and not df.empty:
                _CODE_TO_TICKER[s] = cand
                return cand
        except Exception:
            continue
    return f"{s}.KS"


# ─── 파일 캐시 헬퍼 ───────────────────────────────────────────────────

def _cache_path(cache_dir: str, key: str) -> Path:
    safe_key = re.sub(r"[^A-Za-z0-9._-]", "_", key)
    return Path(cache_dir) / f"{safe_key}.csv"


def _read_cached_df(path: Path, ttl_sec: int) -> Optional[pd.DataFrame]:
    if ttl_sec <= 0 or not path.exists():
        return None
    age = time.time() - path.stat().st_mtime
    if age > ttl_sec:
        return None
    try:
        df = pd.read_csv(path, index_col=0, parse_dates=True)
        if not df.empty:
            return df
    except Exception as e:
        logger.debug("Cache read failed (%s): %s", path, e)
    return None


def _write_cached_df(path: Path, df: pd.DataFrame) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path)
    except Exception as e:
        logger.debug("Cache write failed (%s): %s", path, e)


def _normalize_single_ohlcv(df: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """yfinance 단일 종목 DataFrame의 MultiIndex 컬럼을 평탄화합니다."""
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        lvl0 = df.columns.get_level_values(0)
        lvl1 = df.columns.get_level_values(1)
        if ticker in lvl1:
            df = df.xs(ticker, axis=1, level=1)
        elif ticker in lvl0:
            df = df.xs(ticker, axis=1, level=0)
        else:
            df = df.copy()
            df.columns = lvl0
    cols = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in df.columns]
    if "Close" not in cols:
        return pd.DataFrame()
    out = df[cols].copy()
    out = out.dropna(subset=["Close"])
    if not isinstance(out.index, pd.DatetimeIndex):
        out.index = pd.to_datetime(out.index)
    if out.index.tz is not None:
        out.index = out.index.tz_localize(None)
    return out.sort_index()


# ─── OHLCV / 환율 / 지수 / 섹터 다운로드 ──────────────────────────────

def fetch_ohlcv(
    ticker: str,
    period: str = "2y",
    cache_dir: Optional[str] = None,
    ttl_sec: int = 600,
) -> pd.DataFrame:
    """단일 종목 OHLCV 조회 (선택적 로컬 파일 캐시)."""
    cpath = _cache_path(cache_dir, f"ohlcv_{ticker}_{period}") if cache_dir else None
    if cpath is not None:
        cached = _read_cached_df(cpath, ttl_sec)
        if cached is not None:
            return cached

    try:
        raw = yf.download(ticker, period=period, interval="1d", progress=False, auto_adjust=True)
        df = _normalize_single_ohlcv(raw, ticker)
        if not df.empty and cpath is not None and ttl_sec > 0:
            _write_cached_df(cpath, df)
        return df
    except Exception as e:
        logger.warning("OHLCV fetch failed (%s): %s", ticker, e)
        return pd.DataFrame()


def _slice_batch_ohlcv(raw: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """배치 yf.download 결과에서 단일 종목 OHLCV 프레임을 추출한다."""
    try:
        if raw is None or raw.empty:
            return pd.DataFrame()
        if isinstance(raw.columns, pd.MultiIndex):
            lvl1 = raw.columns.get_level_values(1)
            lvl0 = raw.columns.get_level_values(0)
            if symbol in lvl1:
                df = raw.xs(symbol, axis=1, level=1)
            elif symbol in lvl0:
                df = raw[symbol]
            else:
                return pd.DataFrame()
        else:
            if "Close" not in raw.columns:
                return pd.DataFrame()
            df = raw
        keep = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in df.columns]
        df = df[keep].dropna(subset=["Close"])
        if isinstance(df.index, pd.DatetimeIndex) and df.index.tz is not None:
            df.index = df.index.tz_localize(None)
        return df.sort_index()
    except Exception:
        return pd.DataFrame()


def fetch_ohlcv_batch(
    tickers: list[str],
    period: str = "2y",
    cache_dir: Optional[str] = None,
    ttl_sec: int = 600,
    chunk_size: int = 40,
) -> dict[str, pd.DataFrame]:
    """여러 종목 OHLCV를 청크 단위 배치(yf.download)로 한 번에 가져온다.

    종목당 HTTP 1회(단건 루프) 대비 40종목 = 1회로 줄어 200종목도 수십 초 안에 끝난다.
    실패한 청크는 단건 조회로 1회만 폴백하고, 그래도 없으면 빈 DataFrame을 돌려준다.
    캐시(cache_dir)는 기존 `fetch_ohlcv`와 같은 파일명 규칙을 공유한다.
    """
    out: dict[str, pd.DataFrame] = {}
    targets: list[str] = []
    for sym in tickers:
        t = str(sym).upper().strip()
        if not t or t in out or t in targets:
            continue
        cpath = _cache_path(cache_dir, f"ohlcv_{t}_{period}") if cache_dir else None
        if cpath is not None and ttl_sec > 0:
            cached = _read_cached_df(cpath, ttl_sec)
            if cached is not None and not cached.empty:
                out[t] = cached
                continue
        targets.append(t)

    for i in range(0, len(targets), max(1, chunk_size)):
        chunk = targets[i : i + max(1, chunk_size)]
        try:
            raw = yf.download(
                chunk if len(chunk) > 1 else chunk[0],
                period=period,
                interval="1d",
                progress=False,
                auto_adjust=True,
                threads=True,
                group_by="column",
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("배치 OHLCV 실패(%d종목): %s", len(chunk), e)
            raw = pd.DataFrame()

        for sym in chunk:
            df = _slice_batch_ohlcv(raw, sym)
            if df.empty:
                # 단건 폴백 1회
                df = fetch_ohlcv(sym, period=period, cache_dir=None, ttl_sec=0)
            if df is not None and not df.empty:
                out[sym] = df
                cpath = _cache_path(cache_dir, f"ohlcv_{sym}_{period}") if cache_dir else None
                if cpath is not None and ttl_sec > 0:
                    try:
                        _write_cached_df(cpath, df)
                    except Exception:  # noqa: BLE001
                        pass
    return out


def _extract_batch_close(raw: pd.DataFrame, symbol: str) -> pd.Series:
    """배치 yf.download 결과에서 단일 종목 Close Series를 안전하게 추출."""
    if raw is None or raw.empty:
        return pd.Series(dtype=float)
    try:
        if isinstance(raw.columns, pd.MultiIndex):
            if "Close" in raw.columns.get_level_values(0):
                close_df = raw["Close"]
                if isinstance(close_df, pd.DataFrame) and symbol in close_df.columns:
                    s = close_df[symbol].dropna()
                elif isinstance(close_df, pd.Series):
                    s = close_df.dropna()
                else:
                    return pd.Series(dtype=float)
            elif symbol in raw.columns.get_level_values(0):
                sub = raw[symbol]
                s = sub["Close"].dropna() if "Close" in sub.columns else pd.Series(dtype=float)
            else:
                return pd.Series(dtype=float)
        else:
            if "Close" in raw.columns:
                s = raw["Close"].dropna()
            elif symbol in raw.columns:
                s = raw[symbol].dropna()
            else:
                return pd.Series(dtype=float)
        if isinstance(s.index, pd.DatetimeIndex) and s.index.tz is not None:
            s.index = s.index.tz_localize(None)
        return s.sort_index()
    except Exception:
        return pd.Series(dtype=float)


def _safe_pct(curr: float, prev: float) -> Optional[float]:
    if not np.isfinite(curr) or not np.isfinite(prev) or prev == 0:
        return None
    val = (curr / prev - 1.0) * 100.0
    return round(float(val), 2) if np.isfinite(val) else None


def fetch_indices(
    cache_dir: Optional[str] = None,
    ttl_sec: int = 600,
) -> tuple[list[dict], dict[str, pd.Series], float]:
    """
    주요 지수 + SPY + USD/KRW 2년 일봉 일괄 조회.

    Returns:
        (indices_summary, index_series_map, usdkrw)
    """
    symbols = [sym for _, sym, _, _ in MARKET_INDICES] + ["SPY"]
    index_series: dict[str, pd.Series] = {}

    try:
        raw = yf.download(symbols, period="2y", interval="1d", progress=False, auto_adjust=True)
    except Exception as e:
        logger.warning("Indices batch download failed: %s", e)
        raw = pd.DataFrame()

    indices_summary: list[dict] = []
    usdkrw = 1400.0

    for key, sym, name, unit in MARKET_INDICES:
        s = _extract_batch_close(raw, sym)
        if s.empty:
            # 개별 폴백 1회
            df_one = fetch_ohlcv(sym, period="2y", cache_dir=cache_dir, ttl_sec=ttl_sec)
            s = df_one["Close"] if "Close" in df_one.columns else pd.Series(dtype=float)
        if s.empty:
            continue

        index_series[key] = s
        curr = float(s.iloc[-1])
        prev_1d = float(s.iloc[-2]) if len(s) >= 2 else curr
        prev_1w = float(s.iloc[-6]) if len(s) >= 6 else prev_1d

        if key == "USDKRW" and np.isfinite(curr) and curr > 0:
            usdkrw = round(curr, 2)

        indices_summary.append({
            "key": key,
            "symbol": sym,
            "name": name,
            "unit": unit,
            "price": round(curr, 2),
            "change_pct_1d": _safe_pct(curr, prev_1d),
            "change_pct_1w": _safe_pct(curr, prev_1w),
        })

    # SPY 시계열 별도 추출 (해외 시장 필터용)
    spy_s = _extract_batch_close(raw, "SPY")
    if spy_s.empty:
        df_spy = fetch_ohlcv("SPY", period="2y", cache_dir=cache_dir, ttl_sec=ttl_sec)
        spy_s = df_spy["Close"] if "Close" in df_spy.columns else pd.Series(dtype=float)
    if not spy_s.empty:
        index_series["SPY"] = spy_s

    return indices_summary, index_series, usdkrw


def fetch_sectors() -> dict:
    """미국 11개 섹터 ETF + 국내 주요 섹터 대표주 수익률 조회."""
    us_rows: list[dict] = []
    kr_rows: list[dict] = []

    # 1) US Sector ETFs
    try:
        raw_us = yf.download(
            list(US_SECTOR_ETFS.keys()), period="1mo", interval="1d", progress=False, auto_adjust=True
        )
        for sym, name in US_SECTOR_ETFS.items():
            s = _extract_batch_close(raw_us, sym)
            if len(s) < 2:
                continue
            curr = float(s.iloc[-1])
            d1 = _safe_pct(curr, float(s.iloc[-2]))
            w1 = _safe_pct(curr, float(s.iloc[-6])) if len(s) >= 6 else None
            m1 = _safe_pct(curr, float(s.iloc[0])) if len(s) >= 15 else None
            us_rows.append({
                "symbol": sym,
                "name": name,
                "price": round(curr, 2),
                "d1": d1,
                "w1": w1,
                "m1": m1,
            })
        us_rows.sort(key=lambda r: r["d1"] if r["d1"] is not None else -999, reverse=True)
    except Exception as e:
        logger.warning("US sectors fetch failed: %s", e)

    # 2) KR Sector Leaders
    try:
        raw_kr = yf.download(
            list(KR_SECTOR_STOCKS.keys()), period="1mo", interval="1d", progress=False, auto_adjust=True
        )
        for sym, (name, sector) in KR_SECTOR_STOCKS.items():
            s = _extract_batch_close(raw_kr, sym)
            if len(s) < 2:
                continue
            curr = float(s.iloc[-1])
            d1 = _safe_pct(curr, float(s.iloc[-2]))
            w1 = _safe_pct(curr, float(s.iloc[-6])) if len(s) >= 6 else None
            m1 = _safe_pct(curr, float(s.iloc[0])) if len(s) >= 15 else None
            kr_rows.append({
                "ticker": sym,
                "code": ticker_code(sym),
                "name": name,
                "sector": sector,
                "price": round(curr, 0),
                "d1": d1,
                "w1": w1,
                "m1": m1,
            })
        kr_rows.sort(key=lambda r: r["d1"] if r["d1"] is not None else -999, reverse=True)
    except Exception as e:
        logger.warning("KR sectors fetch failed: %s", e)

    return {"us": us_rows, "kr": kr_rows}


_BATCH_PRICE_CACHE: dict[str, tuple[float, float]] = {}


def fetch_batch_prices(tickers: list[str], ttl_sec: int = 300) -> dict[str, float]:
    """여러 종목의 최신 종가를 단일 배치 yf.download + 메모리 캐시로 조회합니다 (Streamlit 비의존)."""
    now = time.time()
    result: dict[str, float] = {}
    missing: list[str] = []

    for t in tickers:
        cached = _BATCH_PRICE_CACHE.get(t)
        if cached and ttl_sec > 0 and (now - cached[1]) < ttl_sec:
            result[t] = cached[0]
        else:
            missing.append(t)

    if not missing:
        return result

    try:
        raw = yf.download(
            missing if len(missing) > 1 else missing[0],
            period="5d",
            interval="1d",
            progress=False,
            auto_adjust=True,
        )
        for t in missing:
            s = _extract_batch_close(raw, t)
            if not s.empty:
                val = float(s.iloc[-1])
                if np.isfinite(val) and val > 0:
                    result[t] = val
                    _BATCH_PRICE_CACHE[t] = (val, now)
    except Exception as e:
        logger.warning("배치 시세 조회 실패 (%d종목): %s", len(missing), e)

    return result
