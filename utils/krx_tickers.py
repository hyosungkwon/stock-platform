"""
KRX 전체 종목 인덱스 — FinanceDataReader 기반
KOSPI + KOSDAQ 합산 약 2,700여 종목을 로컬 JSON 캐시로 관리.
캐시 TTL: 24시간 (장 종료 이후 자동 갱신)
"""
import json
import os
from datetime import datetime, timedelta

_CACHE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "data", "krx_index.json"
)
_CACHE_TTL = timedelta(hours=24)


# ── 다운로드 ─────────────────────────────────────────────────────

def _download_krx() -> list[dict]:
    """KRX KOSPI + KOSDAQ 전체 종목 다운로드."""
    import FinanceDataReader as fdr

    stocks: list[dict] = []
    for market, suffix in [("KOSPI", ".KS"), ("KOSDAQ", ".KQ")]:
        try:
            df = fdr.StockListing(market)[["Code", "Name"]].copy()
            df = df.dropna(subset=["Code", "Name"])
            for _, row in df.iterrows():
                code = str(row["Code"]).strip().zfill(6)
                name = str(row["Name"]).strip()
                if code and name:
                    stocks.append({
                        "code":    code,
                        "name":    name,
                        "ticker":  code + suffix,
                        "market":  market,
                    })
        except Exception:
            pass
    return stocks


# ── 캐시 읽기/쓰기 ───────────────────────────────────────────────

def _load_cache() -> tuple[list[dict], datetime | None]:
    try:
        if os.path.exists(_CACHE_PATH):
            with open(_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            ts = datetime.fromisoformat(data.get("timestamp", "2000-01-01"))
            return data.get("stocks", []), ts
    except Exception:
        pass
    return [], None


def _save_cache(stocks: list[dict]) -> None:
    try:
        os.makedirs(os.path.dirname(_CACHE_PATH), exist_ok=True)
        with open(_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(
                {"timestamp": datetime.now().isoformat(), "stocks": stocks},
                f, ensure_ascii=False, separators=(",", ":"),
            )
    except Exception:
        pass


# ── 공개 API ─────────────────────────────────────────────────────

def get_krx_index(force_refresh: bool = False) -> list[dict]:
    """KRX 전체 종목 리스트 반환. 캐시 만료 또는 force_refresh 시 재다운로드."""
    stocks, ts = _load_cache()
    expired = (ts is None) or (datetime.now() - ts > _CACHE_TTL)

    if force_refresh or not stocks or expired:
        try:
            fresh = _download_krx()
            if fresh:
                stocks = fresh
                _save_cache(stocks)
        except Exception:
            pass  # 실패 시 기존 캐시 사용

    return stocks


def get_cache_timestamp() -> datetime | None:
    """캐시 최종 갱신 시각 반환."""
    _, ts = _load_cache()
    return ts


def search_krx(query: str, max_results: int = 10) -> list[dict]:
    """
    종목명 또는 종목코드로 KRX 종목 검색.

    Returns:
        [{"code": "005930", "name": "삼성전자", "ticker": "005930.KS", "market": "KOSPI"}, ...]
    """
    q = query.strip()
    if not q:
        return []

    stocks = get_krx_index()
    if not stocks:
        return []

    q_lower  = q.lower()
    q_digits = q.zfill(6) if q.isdigit() and len(q) <= 6 else None

    exact, starts, contains = [], [], []

    for s in stocks:
        name_l = s["name"].lower()
        code   = s["code"]

        # 코드 직접 매칭
        if q_digits and code == q_digits:
            exact.append(s)
            continue

        if name_l == q_lower:
            exact.append(s)
        elif name_l.startswith(q_lower):
            starts.append(s)
        elif q_lower in name_l:
            contains.append(s)

    combined = exact + starts + contains
    # 중복 제거 (ticker 기준)
    seen: set[str] = set()
    result: list[dict] = []
    for s in combined:
        if s["ticker"] not in seen:
            seen.add(s["ticker"])
            result.append(s)
        if len(result) >= max_results:
            break

    return result
