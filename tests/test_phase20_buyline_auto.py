"""tests/test_phase20_buyline_auto.py — Phase 20 매수선 자동 재세팅 스크립트 계약 테스트.

대상: scripts/update_watchlist_buyline.py
- compute_buyline / valid / apply_updates 순수 함수
- 휴장일(is_holiday) · 실패 30% 룰(main exit 1, 무쓰기) · --dry-run 무쓰기
- chase_guard(시초 +2% 갭상승 시 buy1 상향 금지) · 스키마 보존 · L2 금지 키 없음
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime

import pytest

from scripts import update_watchlist_buyline as ub
from scripts.validate_snapshot import _validate_watchlist_item

DOC = {"updated_at": "2026-12-22T09:14:34+09:00", "watchlist": [
    {"code": "005930", "name": "삼성전자", "buy1": 180300, "buy2": 178000,
     "tp_pct": 2.5, "sl_pct": -2.0, "surgePct": 3.0, "dropPct": -3.0}]}


def _doc_n(n: int) -> dict:
    """테스트용 n종목 watchlist 문서(모두 기존 buy1/buy2 보유)."""
    items = []
    for i in range(n):
        items.append({
            "code": f"00000{i + 1}", "name": f"종목{i + 1}", "buy1": 180300, "buy2": 178000,
            "tp_pct": 2.5, "sl_pct": -2.0, "surgePct": 3.0, "dropPct": -3.0,
        })
    return {"updated_at": "2026-12-22T09:14:34+09:00", "watchlist": items}


def _quote(price=190000, atr=0.02, gap=0.5, source="naver"):
    return {"price": price, "atr_ratio": atr, "gap_open_pct": gap, "source": source}


# ─── ① compute_buyline ───────────────────────────────────────────────

def test_normal_atr():
    b1, b2 = ub.compute_buyline(200000, 0.0276)
    assert b2 < b1 < 200000 and abs(b1 / 200000 - 0.9862) < 0.001
    assert abs(b2 / 200000 - 0.9724) < 0.001


def test_low_vol_floor():
    b1, b2 = ub.compute_buyline(200000, 0.010)
    assert abs(b1 / 200000 - 0.988) < 0.001 and abs(b2 / 200000 - 0.975) < 0.001


def test_tick_floor_matches_krx_tick_size():
    # 호가 단위(20만~50만: 500원, 5만~20만: 100원)로 내림되는지
    b1, b2 = ub.compute_buyline(250000, 0.02)  # 247,500 / 245,000 → 500원 단위
    assert b1 % 500 == 0 and b2 % 500 == 0
    b1, b2 = ub.compute_buyline(100000, 0.02)
    assert b1 % 100 == 0 and b2 % 100 == 0


# ─── ② 불변식 ────────────────────────────────────────────────────────

def test_invariant():
    # 설계 테스트: buy1 >= price(위반) / buy1 < price×0.90(위반)
    assert not ub.valid(100000, 100000, 90000) and not ub.valid(100000, 89000, 88000)
    # buy2 < buy1 < price, buy1 >= 0.90×price, 양수
    assert ub.valid(100000, 97000, 96000)
    assert ub.valid(100000, 90000, 89000)        # path1 경계: buy1 == 0.90×price
    assert not ub.valid(100000, 97000, 97000)    # buy2 == buy1
    assert not ub.valid(100000, 97000, 98000)    # buy2 > buy1
    assert not ub.valid(100000, 97000, 0)        # buy2 <= 0
    assert not ub.valid(0, 0, 0)


def test_invariant_violation_skips_and_keeps_existing():
    # ATR 50% → buy1 = 0.75×price (< 0.90×price) → skipped, 기존 값 보존
    doc, log, changed = ub.apply_updates(copy.deepcopy(DOC),
        {"005930": {"price": 200000, "atr_ratio": 0.5, "gap_open_pct": 0.0, "source": "naver"}})
    assert log["rows"][0]["action"] == "skipped"
    assert log["rows"][0]["reason"] == "invariant violated"
    assert not changed and doc == DOC


# ─── ③ chase_guard ───────────────────────────────────────────────────

def test_chase_guard_holds_raise():
    doc, log, changed = ub.apply_updates(copy.deepcopy(DOC),
        {"005930": {"price": 210000, "atr_ratio": 0.02, "gap_open_pct": 2.5}})
    assert doc["watchlist"][0]["buy1"] == 180300 and log["rows"][0]["chase_guard"]
    assert log["rows"][0]["action"] == "held" and not changed


def test_gap_below_guard_updates():
    doc, log, changed = ub.apply_updates(copy.deepcopy(DOC),
        {"005930": {"price": 190000, "atr_ratio": 0.02, "gap_open_pct": 1.0}})
    assert changed and doc["watchlist"][0]["buy1"] != 180300
    assert log["rows"][0]["chase_guard"] is False


def test_chase_guard_allows_lowering():
    # 갭 +2% 이상이어도 새 buy1이 기존보다 낮으면 반영(하향만 허용)
    doc, log, changed = ub.apply_updates(copy.deepcopy(DOC),
        {"005930": {"price": 170000, "atr_ratio": 0.02, "gap_open_pct": 3.0}})
    assert changed and doc["watchlist"][0]["buy1"] < 180300
    assert log["rows"][0]["chase_guard"] is True and log["rows"][0]["action"] == "updated"


# ─── ④ 스키마 보존 · 금지 키 ─────────────────────────────────────────

def test_missing_quote_held_and_schema_preserved():
    doc, log, changed = ub.apply_updates(copy.deepcopy(DOC), {})
    assert not changed and doc == DOC
    assert log["rows"][0]["action"] == "held" and log["rows"][0]["reason"] == "price/atr missing"


def test_missing_atr_held():
    doc, log, changed = ub.apply_updates(copy.deepcopy(DOC),
        {"005930": {"price": 190000, "atr_ratio": None, "gap_open_pct": 0.5}})
    assert not changed and doc == DOC and log["rows"][0]["reason"] == "price/atr missing"


def test_no_forbidden_keys():
    doc, log, _ = ub.apply_updates(copy.deepcopy(DOC),
        {"005930": {"price": 190000, "atr_ratio": 0.02, "gap_open_pct": 0.5}})
    assert not ({"quantity", "shares", "avg_price", "account"} & set(doc["watchlist"][0]))
    assert doc["updated_at"].endswith("+09:00")
    # 기존 필드·순서 보존 (키 순서까지 동일)
    assert list(doc["watchlist"][0].keys()) == list(DOC["watchlist"][0].keys())
    assert doc["watchlist"][0]["tp_pct"] == 2.5 and doc["watchlist"][0]["sl_pct"] == -2.0
    # 로그 행에도 L2 금지 키 없음
    for row in log["rows"]:
        assert not ({"quantity", "shares", "avg_price", "account"} & set(row))


def test_updated_output_passes_watchlist_validator():
    doc, _, _ = ub.apply_updates(copy.deepcopy(DOC),
        {"005930": {"price": 190000, "atr_ratio": 0.02, "gap_open_pct": 0.5}})
    errors: list[str] = []
    _validate_watchlist_item(doc["watchlist"][0], "watchlist[0]", errors)
    assert errors == []


# ─── ⑤ 휴장일 ────────────────────────────────────────────────────────

def test_is_holiday_weekend_and_list(tmp_path):
    holidays = tmp_path / "h.json"
    holidays.write_text(json.dumps(["2026-12-25", "2026-12-31"]), encoding="utf-8")
    assert ub.is_holiday(datetime(2026, 12, 26, 9, 15, tzinfo=ub.KST), holidays) is True   # 토
    assert ub.is_holiday(datetime(2026, 12, 27, 9, 15, tzinfo=ub.KST), holidays) is True   # 일
    assert ub.is_holiday(datetime(2026, 12, 25, 9, 15, tzinfo=ub.KST), holidays) is True   # 성탄절
    assert ub.is_holiday(datetime(2026, 12, 23, 9, 15, tzinfo=ub.KST), holidays) is False  # 평일 거래일


def test_is_holiday_reads_repo_config_and_covers_2026_2027():
    # 저장소 config/krx_holidays.json이 실제로 2026·2027 KRX 휴장일을 담고 있는지
    assert ub.is_holiday(datetime(2026, 5, 1, 9, 15, tzinfo=ub.KST)) is True   # 근로자의 날
    assert ub.is_holiday(datetime(2026, 7, 17, 9, 15, tzinfo=ub.KST)) is True  # 제헌절
    assert ub.is_holiday(datetime(2026, 12, 31, 9, 15, tzinfo=ub.KST)) is True  # 연말 휴장
    assert ub.is_holiday(datetime(2027, 1, 1, 9, 15, tzinfo=ub.KST)) is True   # 2027 신정
    assert ub.is_holiday(datetime(2027, 9, 15, 9, 15, tzinfo=ub.KST)) is True  # 2027 추석
    assert ub.is_holiday(datetime(2026, 12, 23, 9, 15, tzinfo=ub.KST)) is False
    assert ub.is_holiday(datetime(2027, 1, 4, 9, 15, tzinfo=ub.KST)) is False  # 2027 첫 거래일


def test_is_holiday_returns_false_when_config_missing(tmp_path):
    assert ub.is_holiday(datetime(2026, 12, 23, 9, 15, tzinfo=ub.KST), tmp_path / "nope.json") is False


# ─── ⑥ main 통합: 휴장일·실패 30%·dry-run·정상 쓰기 (네트워크 없음) ──

@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(ub.time, "sleep", lambda *_: None)


def _setup_main(monkeypatch, tmp_path, doc, *, holiday=False, quotes=None, atrs=None, extra_argv=None):
    wl = tmp_path / "watchlist.json"
    wl.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    sig = tmp_path / "signals.json"
    sig.write_text(json.dumps({"generated_at": "2026-12-23T09:08:32+09:00", "signals": []}), encoding="utf-8")
    logdir = tmp_path / "logs"

    monkeypatch.setattr(ub, "is_holiday", lambda now, holidays_path=None: holiday)
    quotes = quotes or {}

    def fake_naver(code):
        q = quotes.get(code)
        if q is None:
            raise RuntimeError("naver failed")
        return dict(q)

    monkeypatch.setattr(ub, "fetch_naver", fake_naver)
    if atrs is None:
        atrs = {c: q["atr_ratio"] for c, q in quotes.items() if q.get("atr_ratio")}
    monkeypatch.setattr(ub, "load_atrs", lambda signals_path, now, **kw: (atrs, "2026-12-23T09:08:32+09:00"))
    monkeypatch.setattr(ub, "atr_fallback", lambda code: None)
    argv = ["--watchlist", str(wl), "--signals", str(sig), "--log", str(logdir)] + (extra_argv or [])
    return wl, logdir, argv


def test_main_holiday_writes_nothing(monkeypatch, tmp_path, no_sleep):
    doc = _doc_n(4)
    wl, logdir, argv = _setup_main(monkeypatch, tmp_path, doc, holiday=True,
                                   quotes={c["code"]: _quote() for c in doc["watchlist"]})
    before = wl.read_text(encoding="utf-8")
    assert ub.main(argv) == 0
    assert wl.read_text(encoding="utf-8") == before
    assert not logdir.exists()


def test_main_fail_ratio_over_30_exit1_no_write(monkeypatch, tmp_path, no_sleep):
    doc = _doc_n(4)
    quotes = {c["code"]: _quote() for c in doc["watchlist"][:2]}  # 2/4 = 50% 실패
    wl, logdir, argv = _setup_main(monkeypatch, tmp_path, doc, quotes=quotes)
    before = wl.read_text(encoding="utf-8")
    rc = ub.main(argv)
    assert rc == 1
    assert wl.read_text(encoding="utf-8") == before  # 무쓰기
    assert not logdir.exists()


def test_main_fail_ratio_boundary_3_of_16_exit1(monkeypatch, tmp_path, no_sleep):
    # 16종목 중 5종목 실패 = 31.25% > 30% → exit 1, 무쓰기
    doc = _doc_n(16)
    quotes = {c["code"]: _quote() for c in doc["watchlist"][:11]}
    wl, logdir, argv = _setup_main(monkeypatch, tmp_path, doc, quotes=quotes)
    before = wl.read_text(encoding="utf-8")
    assert ub.main(argv) == 1
    assert wl.read_text(encoding="utf-8") == before and not logdir.exists()


def test_main_partial_failure_under_30_holds_failed_updates_rest(monkeypatch, tmp_path, no_sleep):
    # 16종목 중 4종목 실패 = 25% ≤ 30% → 나머지는 갱신, 실패 종목은 기존 값 유지
    doc = _doc_n(16)
    quotes = {c["code"]: _quote(price=190000, atr=0.02, gap=0.5) for c in doc["watchlist"][:12]}
    wl, logdir, argv = _setup_main(monkeypatch, tmp_path, doc, quotes=quotes)
    assert ub.main(argv) == 0
    out = json.loads(wl.read_text(encoding="utf-8"))
    assert out["watchlist"][0]["buy1"] == 187700 and out["watchlist"][0]["buy2"] == 185200  # 190000×0.99 / ×0.98
    for it in out["watchlist"][12:]:
        assert (it["buy1"], it["buy2"]) == (180300, 178000)  # 실패 종목은 기존 값 보존
    logs = list(logdir.glob("*.json"))
    assert len(logs) == 1
    log = json.loads(logs[0].read_text(encoding="utf-8"))
    assert log["summary"] == {"updated": 12, "held": 4, "skipped": 0}
    assert log["signal_generated_at"] == "2026-12-23T09:08:32+09:00"
    assert {r["source"] for r in log["rows"] if r["action"] == "updated"} == {"naver"}
    assert log["sources"] == ["naver"]


def test_main_dry_run_writes_nothing(monkeypatch, tmp_path, no_sleep):
    doc = _doc_n(4)
    quotes = {c["code"]: _quote() for c in doc["watchlist"]}
    wl, logdir, argv = _setup_main(monkeypatch, tmp_path, doc, quotes=quotes, extra_argv=["--dry-run"])
    before = wl.read_text(encoding="utf-8")
    assert ub.main(argv) == 0
    assert wl.read_text(encoding="utf-8") == before
    assert not logdir.exists()


def test_main_unchanged_writes_nothing(monkeypatch, tmp_path, no_sleep):
    # 새 계산이 기존 값과 같으면 updated_at도 파일도 그대로
    doc = _doc_n(4)
    for it in doc["watchlist"]:
        it["buy1"], it["buy2"] = 187700, 185200
    quotes = {c["code"]: _quote() for c in doc["watchlist"]}
    wl, logdir, argv = _setup_main(monkeypatch, tmp_path, doc, quotes=quotes)
    before = wl.read_text(encoding="utf-8")
    assert ub.main(argv) == 0
    assert wl.read_text(encoding="utf-8") == before and not logdir.exists()


def test_main_writes_watchlist_and_log_atomically(monkeypatch, tmp_path, no_sleep):
    doc = _doc_n(4)
    quotes = {c["code"]: _quote(price=190000, atr=0.02, gap=0.5) for c in doc["watchlist"]}
    wl, logdir, argv = _setup_main(monkeypatch, tmp_path, doc, quotes=quotes)
    assert ub.main(argv) == 0
    out = json.loads(wl.read_text(encoding="utf-8"))
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+09:00", out["updated_at"])
    assert out["updated_at"] != doc["updated_at"]
    assert [it["code"] for it in out["watchlist"]] == [it["code"] for it in doc["watchlist"]]  # 순서 보존
    assert all(it["buy1"] == 187700 and it["buy2"] == 185200 for it in out["watchlist"])
    logs = list(logdir.glob("*.json"))
    assert len(logs) == 1
    log = json.loads(logs[0].read_text(encoding="utf-8"))
    assert log["summary"] == {"updated": 4, "held": 0, "skipped": 0}
    assert set(log["rows"][0]) >= {"code", "name", "price", "atr_ratio", "gap_open_pct",
                                   "chase_guard", "before", "after", "action", "reason"}
    assert log["rows"][0]["before"] == {"buy1": 180300, "buy2": 178000}
    assert log["rows"][0]["after"] == {"buy1": 187700, "buy2": 185200}


# ─── ⑦ 네이버 응답 파싱 · ATR 신선도 ─────────────────────────────────

class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_naver_parses_comma_fields_and_gap(monkeypatch):
    payload = {"datas": [{
        "closePrice": "180,600", "compareToPreviousClosePrice": "1,700",
        "openPrice": "179,000", "accumulatedTradingVolume": "8,305,300",
    }]}
    monkeypatch.setattr(ub.urllib.request, "urlopen", lambda req, timeout=10: _FakeResp(payload))
    q = ub.fetch_naver("005930")
    assert q["price"] == 180600 and q["source"] == "naver"
    assert q["prev_close"] == 178900
    assert q["gap_open_pct"] == round((179000 / 178900 - 1) * 100, 2)
    assert q["volume"] == 8305300


def test_fetch_naver_rejects_out_of_30pct_band(monkeypatch):
    payload = {"datas": [{
        "closePrice": "300,000", "compareToPreviousClosePrice": "100,000",
        "openPrice": "250,000", "accumulatedTradingVolume": "10",
    }]}
    monkeypatch.setattr(ub.urllib.request, "urlopen", lambda req, timeout=10: _FakeResp(payload))
    with pytest.raises(ValueError):
        ub.fetch_naver("005930")


def test_load_atrs_uses_fresh_same_day_only(tmp_path):
    sig = {"generated_at": "2026-12-23T09:08:32+09:00", "signals": [
        {"code": "005930", "daily": {"snapshot": {"atr_ratio": 0.0276}}},
        {"code": "000660", "daily": {"snapshot": {"atr_ratio": 0.0355}}},
    ]}
    p = tmp_path / "signals.json"
    p.write_text(json.dumps(sig), encoding="utf-8")
    now = datetime(2026, 12, 23, 9, 15, tzinfo=ub.KST)
    atrs, gen = ub.load_atrs(p, now)
    assert atrs == {"005930": 0.0276, "000660": 0.0355} and gen == sig["generated_at"]
    # 91분 뒤 → 신선도 초과 → 빈 dict
    atrs, _ = ub.load_atrs(p, datetime(2026, 12, 23, 10, 40, tzinfo=ub.KST))
    assert atrs == {}
    # 다음 날 → 빈 dict
    atrs, _ = ub.load_atrs(p, datetime(2026, 12, 24, 9, 15, tzinfo=ub.KST))
    assert atrs == {}
