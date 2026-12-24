"""tests/test_future_2035_watchlist.py — 「미래 산업 2035 · 후보 주식 25」 반영 계약 검증.

- global_watchlist.json: 25종목 메타데이터(테마·시장·통화·플래그) 완전성
- 플래그(in_domestic_watchlist / in_universe)와 watchlist.json·universe.json 실제 내용 일치
- 국내 watchlist.json은 기존 16종목 순서를 유지하고 277810만 추가
- universe.json은 6324.T(일본·JPY 표시 지원 전)를 제외한 24종목을 포함하고 max_tickers ≥ 종목 수
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FUTURE_2035_SYMBOLS = [
    # AI·반도체
    "ALAB", "ARM", "SNPS", "CRDO", "COHR",
    # 로봇·자동화
    "SYM", "TER", "6324.T", "277810.KQ", "AUR",
    # 에너지·전력
    "VRT", "GEV", "CCJ", "OKLO", "267260.KS",
    # 우주·모빌리티·방산
    "RKLB", "ASTS", "PL", "JOBY", "KTOS",
    # 바이오·보안·양자
    "CRSP", "RXRX", "TEM", "NET", "IONQ",
]
NEW_US_SYMBOLS = [
    "ALAB", "SNPS", "CRDO", "COHR", "SYM", "TER", "AUR",
    "VRT", "GEV", "CCJ", "OKLO", "RKLB", "ASTS", "PL", "JOBY", "KTOS",
    "CRSP", "RXRX", "TEM", "NET", "IONQ",
]
EXISTING_DOMESTIC_CODES = [
    "000660", "005930", "267260", "298040", "010120", "034020", "012450", "064350",
    "329180", "042660", "068270", "035420", "012330", "042700", "006400", "035720",
]
MARKET_CURRENCY = {"KR": "KRW", "US": "USD", "JP": "JPY"}


def _load(name: str) -> dict:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def test_global_watchlist_has_25_tickers_in_infographic_order():
    doc = _load("global_watchlist.json")
    assert doc["theme"] == "future_2035"
    items = doc["tickers"]
    assert len(items) == 25
    assert [it["symbol"] for it in items] == FUTURE_2035_SYMBOLS
    assert len({it["symbol"] for it in items}) == 25
    for it in items:
        assert it["theme"] == "future_2035"
        assert it["currency"] == MARKET_CURRENCY[it["market"]]
        for key in ("category", "symbol", "code", "name_ko", "role", "source"):
            assert isinstance(it.get(key), str) and it[key].strip(), f"{it.get('symbol')} {key}"


def test_global_watchlist_flags_match_source_files():
    items = _load("global_watchlist.json")["tickers"]
    wl_codes = {str(w["code"]) for w in _load("watchlist.json")["watchlist"]}
    uni_syms = {t["symbol"] for t in _load("universe.json")["tickers"]}
    for it in items:
        assert it["in_domestic_watchlist"] is (it["code"] in wl_codes), it["symbol"]
        assert it["in_universe"] is (it["symbol"] in uni_syms), it["symbol"]
    jp = [it for it in items if it["market"] == "JP"]
    assert [it["symbol"] for it in jp] == ["6324.T"]
    assert jp[0]["in_universe"] is False and jp[0]["in_domestic_watchlist"] is False
    assert "JPY" in jp[0].get("note", "")


def test_domestic_watchlist_keeps_existing_16_and_appends_277810_only():
    wl = _load("watchlist.json")["watchlist"]
    codes = [str(w["code"]) for w in wl]
    assert codes[:16] == EXISTING_DOMESTIC_CODES
    assert codes.count("277810") == 1
    assert len(codes) == len(set(codes))
    rb = next(w for w in wl if str(w["code"]) == "277810")
    assert rb["name"] == "레인보우로보틱스"
    assert 0 < rb["buy2"] < rb["buy1"]
    assert rb["tp_pct"] == 4.0 and rb["sl_pct"] == -3.0
    assert rb["surgePct"] == 3 and rb["dropPct"] == -2.5


def test_277810_resolves_to_kosdaq_not_stale_yahoo_ks():
    """Yahoo 277810.KS는 하루 지연된 불완전 일봉을 주므로 KOSDAQ(.KQ)로 고정돼야 한다."""
    from core.market import get_ticker_sector, resolve_ticker, ticker_currency, ticker_market

    assert resolve_ticker("277810") == "277810.KQ"
    assert ticker_market("277810.KQ") == "KR" and ticker_currency("277810.KQ") == "KRW"
    assert get_ticker_sector("277810.KQ") == "로봇"


def test_universe_adds_21_us_and_holds_6324_t():
    uni = _load("universe.json")
    syms = [t["symbol"] for t in uni["tickers"]]
    assert len(syms) == len(set(syms))
    assert uni["max_tickers"] >= len(syms)
    assert len(syms) >= 200 + len(NEW_US_SYMBOLS)
    for s in NEW_US_SYMBOLS:
        assert s in syms, s
    assert "6324.T" not in syms
    assert "ARM" in syms and "267260.KS" in syms and "277810.KQ" in syms
    for t in uni["tickers"]:
        assert isinstance(t.get("sector"), str) and t["sector"].strip()
