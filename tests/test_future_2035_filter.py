"""tests/test_future_2035_filter.py — 「미래 산업 2035」 필터 페이로드 · UI · 문구 정리 계약 검증.

- docs/data/future_2035.json 이 global_watchlist.json 과 일치(활성 24 + 대기 1 · JPY 활성 금지)
- 활성 24종목이 실제 docs/data/signals.json 에 모두 존재
- build_snapshot.build_future_2035_payload 가 같은 페이로드를 만들고, 원본이 없으면 None
- docs/ 어디에도 낡은 `200종목` 문구가 남아 있지 않다 (200일선·200경로 등 무관한 숫자는 허용)
- 종목 탭 필터 칩 · 24/25 안내 요소가 index.html 에 있다
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
DATA = DOCS / "data"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_docs_future_2035_json_matches_global_watchlist():
    g = _load(ROOT / "global_watchlist.json")
    f = _load(DATA / "future_2035.json")

    assert f["schema"] == 1
    assert f["theme"] == "future_2035"
    assert f["chip_label"] == "미래 산업 2035"

    active = [t for t in g["tickers"] if t["in_universe"] and t["currency"] != "JPY"]
    pending = [t for t in g["tickers"] if not (t["in_universe"] and t["currency"] != "JPY")]

    assert [t["symbol"] for t in f["tickers"]] == [t["symbol"] for t in active]
    assert [t["symbol"] for t in f["pending"]] == [t["symbol"] for t in pending]
    assert [t["symbol"] for t in f["pending"]] == ["6324.T"]
    assert f["pending"][0]["currency"] == "JPY"
    assert f["pending"][0]["market"] == "JP"

    assert f["counts"]["total"] == 25
    assert f["counts"]["active"] == len(active) == 24
    assert f["counts"]["pending"] == len(pending) == 1

    for t in f["tickers"]:
        assert t["market"] in ("KR", "US"), t["symbol"]
        assert t["currency"] in ("KRW", "USD"), t["symbol"]
        assert t["symbol"] != "6324.T"

    assert "6324.T" in f["note"] and "24/25" in f["note"]
    assert "엔화" in f["note"] and "1종 제외" in f["note"]
    assert "JPY" in f["pending"][0].get("reason", "")


def test_future_2035_active_tickers_exist_in_signals_doc():
    sig_doc = _load(DATA / "signals.json")
    sig_syms = {s["ticker"] for s in sig_doc["signals"]}
    sig_codes = {str(s["code"]) for s in sig_doc["signals"]}
    f = _load(DATA / "future_2035.json")

    for t in f["tickers"]:
        assert t["symbol"] in sig_syms or t["code"] in sig_codes, t["symbol"]
    assert "267260.KS" in [t["symbol"] for t in f["tickers"]]
    assert "277810.KQ" in [t["symbol"] for t in f["tickers"]]
    assert "6324.T" not in sig_syms and "6324" not in sig_codes

    meta = _load(DATA / "meta.json")
    assert "future_2035.json" in meta["files"]


def test_build_snapshot_future_2035_helper_roundtrip(tmp_path: Path):
    from scripts.build_snapshot import build_future_2035_payload

    payload = build_future_2035_payload(ROOT / "global_watchlist.json")
    assert payload is not None
    disk = _load(DATA / "future_2035.json")
    assert payload["tickers"] == disk["tickers"]
    assert payload["pending"] == disk["pending"]
    assert payload["counts"] == disk["counts"]
    assert payload["note"] == disk["note"]
    assert payload["chip_label"] == "미래 산업 2035"

    # global_watchlist.json 이 없으면 None — 스냅샷 빌드가 깨지지 않는다.
    assert build_future_2035_payload(tmp_path / "missing.json") is None


def test_docs_has_no_stale_200_stock_copy():
    stale = re.compile(r"200\s*(?:종목|개)")
    offenders: list[str] = []
    for path in sorted(DOCS.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".html", ".js", ".json", ".css", ".md"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for m in stale.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            offenders.append(f"{path.relative_to(ROOT)}:{line}")
    assert offenders == []


def test_stocks_tab_has_future_2035_chip_and_note():
    html = (DOCS / "index.html").read_text(encoding="utf-8")
    assert 'id="stock-future-chip"' in html
    assert 'data-filter="future2035"' in html
    assert "미래 산업 2035" in html
    assert 'id="stock-future-note"' in html
    assert "200종목" not in html

    stocks_js = (DOCS / "js" / "stocks.js").read_text(encoding="utf-8")
    assert "FUTURE_2035_FILTER" in stocks_js
    assert "future2035TickerSet" in stocks_js
    assert "stock-future-note" in stocks_js

    app_js = (DOCS / "app.js").read_text(encoding="utf-8")
    assert "FUTURE_2035_DATA_URL" in app_js
    assert "syncFuture2035Chip" in app_js
