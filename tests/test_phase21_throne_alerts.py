"""
tests/test_phase21_throne_alerts.py — Phase 21 · 쓰론(Throne) 벤치마킹 1단계 테스트.

대상:
  - core/dart.py              (Open DART 공시 수집·corpCode ZIP 파싱·한도 020 중단·키 없음 폴백)
  - core/investor_flow.py     (네이버 금융 투자자 매매동향 v2 API 파싱·숫자 정규화·멱등 캐시·실패 시 캐시 유지)
  - core/event_alerts.py      (20일선 돌파·급등락·거래량 급증·DART 공시 이벤트·event_id·merge_dedup)
  - scripts/build_event_alerts.py (3줄 요약 LLM/룰 폴백·--max-calls·캐시·exit 0)
  - scripts/validate_snapshot.py  (신규 3개 JSON 스키마/L2/크기 검증)
"""

from __future__ import annotations

import io
import json
import logging
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core import dart, event_alerts as ea, investor_flow as invflow
from scripts import build_dart_disclosures as bdd
from scripts import build_event_alerts as bea
from scripts import build_investor_flow as bif
from scripts.validate_snapshot import FORBIDDEN_L2_KEYS, validate_directory

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 24, 9, 37, 12, tzinfo=KST)

CORPCODE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<result>
  <list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name><stock_code>005930</stock_code><modify_date>20260101</modify_date></list>
  <list><corp_code>00066000</corp_code><corp_name>SK하이닉스</corp_name><stock_code>000660</stock_code><modify_date>20260101</modify_date></list>
  <list><corp_code>99999999</corp_code><corp_name>비상장사</corp_name><stock_code> </stock_code><modify_date>20260101</modify_date></list>
</result>"""


def _corpcode_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("CORPCODE.xml", CORPCODE_XML.encode("utf-8"))
    return buf.getvalue()


class _FakeResp:
    def __init__(self, status_code: int = 200, payload=None, content: bytes = b""):
        self.status_code = status_code
        self._payload = payload
        self.content = content
        self.text = json.dumps(payload, ensure_ascii=False) if isinstance(payload, (dict, list)) else ""

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


# ══════════════════════════ 1. DART ══════════════════════════

def test_dart_no_key_zero_network_and_warning(tmp_path: Path, monkeypatch, caplog):
    touched = []

    def fake_get(*a, **kw):
        touched.append((a, kw))
        raise AssertionError("DART_API_KEY 없이 네트워크 호출이 발생하면 안 됩니다")

    monkeypatch.setattr(dart.requests, "get", fake_get)
    with caplog.at_level(logging.WARNING):
        res = dart.collect_dart_disclosures(
            [{"code": "005930", "name": "삼성전자"}],
            api_key="",
            corp_cache_path=tmp_path / "corp.json",
            now=NOW,
        )
    assert res["status"] == "no_key"
    assert res["doc"] is None
    assert res["calls"] == 0
    assert touched == []
    assert any("DART_API_KEY" in r.getMessage() for r in caplog.records)


def test_dart_script_without_key_keeps_existing_json_and_exit_0(tmp_path: Path, monkeypatch):
    wl = tmp_path / "watchlist.json"
    _write(wl, {"watchlist": [{"code": "005930", "name": "삼성전자"}]})
    out = tmp_path / "dart_disclosures.json"
    existing = {"schema": 1, "generated_at": "2026-12-23T15:38:00+09:00", "bizdate": "20261223", "items": {"005930": {"code": "005930"}}}
    _write(out, existing)
    before = out.read_text(encoding="utf-8")

    monkeypatch.delenv("DART_API_KEY", raising=False)
    monkeypatch.setattr(dart.requests, "get", lambda *a, **kw: pytest.fail("네트워크 호출 금지"))

    rc = bdd.main(["--out", str(out), "--watchlist", str(wl), "--corp-cache", str(tmp_path / "corp.json")])
    assert rc == 0
    assert out.read_text(encoding="utf-8") == before


def test_dart_parse_list_status_000_013_and_dedupe():
    payload = {
        "status": "000",
        "message": "정상",
        "list": [
            {"corp_cls": "Y", "corp_name": "삼성전자", "corp_code": "00126380", "stock_code": "005930",
             "report_nm": "주요사항보고서(유상증자결정)", "rcept_no": "20261224000123", "flr_nm": "삼성전자", "rcept_dt": "20261224", "rm": ""},
            {"corp_cls": "Y", "corp_name": "삼성전자", "corp_code": "00126380", "stock_code": "005930",
             "report_nm": "주요사항보고서(유상증자결정)", "rcept_no": "20261224000123", "flr_nm": "삼성전자", "rcept_dt": "20261224", "rm": ""},
            {"corp_name": "삼성전자", "stock_code": "005930", "report_nm": "분기보고서", "rcept_no": "20261223000001", "flr_nm": "삼성전자", "rcept_dt": "20261223", "rm": ""},
        ],
    }
    status, items, _ = dart.parse_disclosure_list(payload)
    assert status == "000"
    assert [i["rcept_no"] for i in items] == ["20261224000123", "20261223000001"]
    assert items[0]["url"] == "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261224000123"

    assert dart.parse_disclosure_list({"status": "013", "message": "조회된 데이터가 없습니다."}) == ("013", [], "조회된 데이터가 없습니다.")
    assert dart.parse_disclosure_list({"status": "010", "message": "등록되지 않은 키"})[0] == "010"
    assert dart.parse_disclosure_list("not-dict")[0] == "parse_error"


def test_dart_status_020_stops_immediately_and_keeps_cache(tmp_path: Path, monkeypatch):
    list_calls = []

    def fake_get(url, params=None, **kw):
        if "corpCode.xml" in url:
            return _FakeResp(200, content=_corpcode_zip())
        list_calls.append(dict(params or {}))
        return _FakeResp(200, payload={"status": "020", "message": "요청 제한을 초과하였습니다."})

    monkeypatch.setattr(dart.requests, "get", fake_get)
    res = dart.collect_dart_disclosures(
        [{"code": "005930", "name": "삼성전자"}, {"code": "000660", "name": "SK하이닉스"}],
        api_key="test-key",
        corp_cache_path=tmp_path / "corp.json",
        now=NOW,
        sleep_sec=0,
    )
    assert res["aborted"] is True
    assert res["status"] == "quota_exceeded"
    assert res["doc"] is None  # 기존 캐시 유지 신호
    assert len(list_calls) == 1  # 두 번째 종목은 호출하지 않음


def test_dart_corpcode_zip_parse_and_cache_reuse(tmp_path: Path, monkeypatch):
    calls = []

    def fake_get(url, params=None, **kw):
        calls.append((url, dict(params or {})))
        assert "corpCode.xml" in url
        return _FakeResp(200, content=_corpcode_zip())

    monkeypatch.setattr(dart.requests, "get", fake_get)
    cache = tmp_path / "dart_corp_codes.json"
    mapping = dart.fetch_corp_codes(api_key="k", cache_path=cache, now=NOW)
    assert mapping["005930"]["corp_code"] == "00126380"
    assert mapping["000660"]["corp_code"] == "00066000"
    assert "99999999" not in {v["corp_code"] for v in mapping.values()}  # 비상장(빈 stock_code) 제외
    assert len(calls) == 1
    assert cache.exists()

    # TTL(30일) 이내 재호출 → 네트워크 0건
    again = dart.fetch_corp_codes(api_key="k", cache_path=cache, now=NOW + timedelta(days=3))
    assert again["005930"]["corp_code"] == "00126380"
    assert len(calls) == 1


def test_dart_request_params_include_last_reprt_at_and_pblntf_ty_rules(tmp_path: Path, monkeypatch):
    captured = {}

    def fake_get(url, params=None, **kw):
        if "corpCode.xml" in url:
            return _FakeResp(200, content=_corpcode_zip())
        captured.update(params or {})
        return _FakeResp(200, payload={"status": "000", "message": "정상", "list": [
            {"corp_name": "삼성전자", "stock_code": "005930", "report_nm": "유상증자결정", "rcept_no": "20261224000123",
             "flr_nm": "삼성전자", "rcept_dt": "20261224", "rm": ""},
        ]})

    monkeypatch.setattr(dart.requests, "get", fake_get)
    res = dart.collect_dart_disclosures(
        [{"code": "005930", "name": "삼성전자"}],
        api_key="test-key",
        corp_cache_path=tmp_path / "corp.json",
        now=NOW,
        sleep_sec=0,
    )
    assert res["doc"] is not None
    assert captured["last_reprt_at"] == "Y"
    assert captured["corp_code"] == "00126380"
    assert captured["bgn_de"] == "20261210" and captured["end_de"] == "20261224"
    assert captured["page_count"] == 100
    assert "pblntf_ty" not in captured  # 전체 유형 1회 호출(호출 수 절약) — 제목 키워드로 선별
    assert res["doc"]["items"]["005930"]["disclosures"][0]["rcept_no"] == "20261224000123"

    # pblntf_ty 단일 코드 검증
    with pytest.raises(ValueError):
        dart.fetch_disclosures("00126380", "k", "20261210", "20261224", pblntf_ty="ZZ")

    captured.clear()
    fake_status = dart.fetch_disclosures("00126380", "k", "20261210", "20261224", pblntf_ty="b")
    assert fake_status[0] == "000"
    assert captured["pblntf_ty"] == "B"


# ══════════════════════════ 2. 네이버 수급 ══════════════════════════

NAVER_PAYLOAD = {
    "hasNext": True,
    "items": [
        {"localTradedAt": "2026-12-23", "foreignHoldingStockQuantity": "2662939065", "foreignHoldingRatio": "45.55",
         "krx": {"foreignNetVolume": "918557", "organizationNetVolume": "1333235", "individualNetVolume": "-2284593", "closingPrice": "182300"}},
        {"localTradedAt": "2026-12-22", "foreignHoldingStockQuantity": "2662020508", "foreignHoldingRatio": "45.53",
         "krx": {"foreignNetVolume": "-2427443", "organizationNetVolume": "277367", "individualNetVolume": "1892235"}},
        {"localTradedAt": "2026-12-21", "foreignHoldingRatio": "45.59",
         "krx": {"foreignNetVolume": "-1806888", "organizationNetVolume": "3037842", "individualNetVolume": "-1112344"}},
        {"localTradedAt": "2026-12-18", "foreignHoldingRatio": "45.61",
         "krx": {"foreignNetVolume": "-388332", "organizationNetVolume": "-315112", "individualNetVolume": "548596"}},
        {"localTradedAt": "2026-12-17", "foreignHoldingRatio": "45.61",
         "krx": {"foreignNetVolume": "-2197073", "organizationNetVolume": "1899607", "individualNetVolume": "338497"}},
        {"localTradedAt": "2026-12-16", "foreignHoldingRatio": "45.60",
         "krx": {"foreignNetVolume": "999999", "organizationNetVolume": "111111", "individualNetVolume": "-111111"}},
    ],
}


def test_naver_number_normalization():
    assert invflow.parse_number("+918,557") == 918557
    assert invflow.parse_number("-2,284,593") == -2284593
    assert invflow.parse_number("1,062,345") == 1062345
    assert invflow.parse_number(123) == 123
    assert invflow.parse_number("") is None
    assert invflow.parse_number("-") is None
    assert invflow.parse_float("45.55%") == pytest.approx(45.55)


def test_parse_investor_trend_payload_day_and_5d_sum():
    item = invflow.parse_investor_trend_payload(NAVER_PAYLOAD, "005930", name="삼성전자", now=NOW)
    assert item["bizdate"] == "20261223"
    assert item["foreign_net"] == 918557
    assert item["institution_net"] == 1333235
    assert item["individual_net"] == -2284593
    # 최근 5거래일만 합산(6번째 999,999 는 제외)
    assert item["foreign_5d_net"] == 918557 - 2427443 - 1806888 - 388332 - 2197073
    assert item["institution_5d_net"] == 1333235 + 277367 + 3037842 - 315112 + 1899607
    assert item["foreign_hold_ratio"] == pytest.approx(45.55)
    assert item["foreign_hold_shares"] == 2662939065
    assert item["foreign_streak"] == 1
    assert invflow.parse_investor_trend_payload({"items": []}, "005930") is None
    assert invflow.parse_investor_trend_payload({"oops": 1}, "005930") is None


def test_fetch_investor_flow_success_and_failure(monkeypatch, caplog):
    seen = {}

    def fake_get(url, params=None, headers=None, timeout=None):
        seen["url"] = url
        seen["params"] = params
        seen["headers"] = headers
        return _FakeResp(200, payload=NAVER_PAYLOAD)

    monkeypatch.setattr(invflow.requests, "get", fake_get)
    item = invflow.fetch_investor_flow("005930", name="삼성전자", now=NOW)
    assert item["bizdate"] == "20261223"
    assert "investor-trend/v2/domestic/005930" in seen["url"]
    assert seen["params"] == {"exchangeType": "krx", "size": 10}
    assert "Mozilla" in seen["headers"]["User-Agent"]

    def boom(*a, **kw):
        raise RuntimeError("연결 실패")

    monkeypatch.setattr(invflow.requests, "get", boom)
    with caplog.at_level(logging.WARNING):
        assert invflow.fetch_investor_flow("005930", retries=0) is None
    assert any("수급 조회 실패" in r.getMessage() for r in caplog.records)

    monkeypatch.setattr(invflow.requests, "get", lambda *a, **kw: _FakeResp(500))
    assert invflow.fetch_investor_flow("005930", retries=0) is None


def test_investor_flow_idempotent_skip_and_partial_keep_existing(tmp_path: Path):
    wl = [{"code": "005930", "name": "삼성전자"}, {"code": "000660", "name": "SK하이닉스"}]
    day = datetime(2026, 12, 24, 15, 40, tzinfo=KST)  # 장 마감 후 → 오늘이 마지막 거래일
    existing = {"schema": 1, "bizdate": "20261224", "items": {
        "005930": {"code": "005930", "bizdate": "20261224", "foreign_net": 1},
        "000660": {"code": "000660", "bizdate": "20261224", "foreign_net": 1},
    }}
    calls = []
    res = invflow.collect_investor_flow(
        wl, existing_doc=existing, now=day, holidays_path=ROOT / "config/krx_holidays.json",
        fetcher=lambda code, name: calls.append(code),
    )
    assert res["skipped"] is True and res["reason"] == "already_today"
    assert calls == []

    # 오전(장중) → 이미 끝난 마지막 거래일(전일) 기준으로도 skip
    morning = datetime(2026, 12, 24, 9, 7, tzinfo=KST)
    existing_prev = {"schema": 1, "bizdate": "20261223", "items": {"005930": {"code": "005930", "bizdate": "20261223"}}}
    res2 = invflow.collect_investor_flow(
        wl, existing_doc=existing_prev, now=morning, holidays_path=ROOT / "config/krx_holidays.json",
        fetcher=lambda code, name: calls.append(code),
    )
    assert res2["skipped"] is True and res2["reason"] == "up_to_date"
    assert calls == []

    # 일부 실패 → 성공 종목만 갱신, 실패 종목은 기존 캐시 유지
    newer = datetime(2026, 12, 25, 15, 40, tzinfo=KST)  # 휴장일(성탄절) → 마지막 거래일은 12-24
    res3 = invflow.collect_investor_flow(
        wl, existing_doc=existing, now=newer, holidays_path=ROOT / "config/krx_holidays.json",
        sleep_sec=0, force=True,
        fetcher=lambda code, name: None if code == "000660" else {"code": code, "name": name, "bizdate": "20261224", "foreign_net": 10},
    )
    assert res3["success"] == 1 and res3["failed"] == ["000660"]
    assert res3["doc"]["items"]["005930"]["foreign_net"] == 10
    assert res3["doc"]["items"]["000660"]["foreign_net"] == 1  # 기존 캐시 유지


def test_investor_flow_script_failure_keeps_cache_and_exit_0(tmp_path: Path, monkeypatch):
    wl = tmp_path / "watchlist.json"
    _write(wl, {"watchlist": [{"code": "005930", "name": "삼성전자"}]})
    out = tmp_path / "investor_flow.json"
    _write(out, {"schema": 1, "bizdate": "20261222", "generated_at": "2026-12-23T18:00:00+09:00", "items": {"005930": {"code": "005930", "bizdate": "20261222", "foreign_net": 5}}})
    before = out.read_text(encoding="utf-8")

    monkeypatch.setattr(invflow, "fetch_investor_flow", lambda *a, **kw: None)
    rc = bif.main(["--out", str(out), "--watchlist", str(wl), "--sleep", "0", "--force", "--holidays", str(ROOT / "config/krx_holidays.json")])
    assert rc == 0
    assert out.read_text(encoding="utf-8") == before


def test_last_completed_trading_date_rules():
    holidays = invflow.load_holidays(ROOT / "config/krx_holidays.json")
    assert invflow.last_completed_trading_date(datetime(2026, 12, 24, 6, 0, tzinfo=KST), holidays) == "20261223"
    assert invflow.last_completed_trading_date(datetime(2026, 12, 24, 15, 37, tzinfo=KST), holidays) == "20261224"
    assert invflow.last_completed_trading_date(datetime(2026, 12, 25, 16, 0, tzinfo=KST), holidays) == "20261224"  # 휴장일
    assert invflow.last_completed_trading_date(datetime(2026, 12, 28, 9, 0, tzinfo=KST), holidays) == "20261224"  # 월요일 장중


# ══════════════════════════ 3. 이벤트 감지 ══════════════════════════

def _chart(closes: list[float]) -> dict:
    return {"ticker": "005930.KS", "d": ["261223"] * len(closes), "c": closes}


def _inputs(cross_up: bool = True):
    # 21개 종가: 상향 돌파(전일 98 <= ma20_prev 99.9, 당일 110 > ma20_today 100.4)
    c_up = [100.0] * 19 + [98.0, 110.0]
    c_down = [100.0] * 19 + [102.0, 90.0]
    c_flat = [100.0] * 21
    watchlist = {
        "watchlist": [
            {"code": "005930", "name": "삼성전자", "surgePct": 3, "dropPct": -2.5},
            {"code": "035720", "name": "카카오", "surgePct": 3, "dropPct": -3},
            {"code": "000660", "name": "SK하이닉스", "surgePct": 3, "dropPct": -2.5},
        ]
    }
    signals = {
        "schema": 1,
        "signals": [
            {"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "price": 180600, "price_pct_1d": 4.2, "rsi": 55.0,
             "daily": {"snapshot": {"vol_ratio": 2.1, "vol_surge": True, "price": 180600, "rsi": 55.0}}},
            {"ticker": "035720.KS", "code": "035720", "name": "카카오", "price": 30500, "price_pct_1d": -2.8, "rsi": 41.0,
             "daily": {"snapshot": {"vol_ratio": 0.8, "vol_surge": False, "price": 30500, "rsi": 41.0}}},
            {"ticker": "000660.KS", "code": "000660", "name": "SK하이닉스", "price": 118000, "price_pct_1d": 0.5, "rsi": 40.0,
             "daily": {"snapshot": {"vol_ratio": 1.8, "vol_surge": True, "price": 118000, "rsi": 40.0}}},  # |pct|<1 → 노이즈 가드
        ],
        "watchlist": watchlist["watchlist"],
    }
    details = {
        "005930": {"code": "005930", "daily_snapshot": {"bb_sma": 100.4, "vol_ratio": 2.1, "vol_surge": True, "price": 180600, "price_pct_1d": 4.2, "rsi": 55.0},
                   "news": [{"title": "삼성전자 급등", "url": "https://news.example/1", "source": "테스트", "published": "2026-12-24"}]},
        "035720": {"code": "035720", "daily_snapshot": {"bb_sma": 100.0, "vol_ratio": 0.8, "vol_surge": False, "price": 30500, "price_pct_1d": -2.8, "rsi": 41.0}, "news": []},
        "000660": {"code": "000660", "daily_snapshot": {"bb_sma": 100.0, "vol_ratio": 1.8, "vol_surge": True, "price": 118000, "price_pct_1d": 0.5, "rsi": 40.0}, "news": []},
    }
    charts = {
        "005930": _chart(c_up if cross_up else c_flat),
        "035720": _chart(c_flat),
        "000660": _chart(c_down),  # 000660 은 하향 돌파
    }
    flow = {"schema": 1, "bizdate": "20261223", "items": {
        "005930": {"code": "005930", "bizdate": "20261223", "foreign_net": -123456, "institution_net": 234567,
                   "foreign_5d_net": 1234567, "institution_5d_net": -234567},
    }}
    dart_doc = {"schema": 1, "bizdate": "20261224", "items": {
        "005930": {"code": "005930", "disclosures": [
            {"rcept_no": "20261224000123", "report_nm": "주요사항보고서(유상증자결정)", "rcept_dt": "20261224", "flr_nm": "삼성전자",
             "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261224000123", "rm": ""},
            {"rcept_no": "20261224000555", "report_nm": "유상증자결정(철회)", "rcept_dt": "20261224", "flr_nm": "삼성전자", "url": "", "rm": "철회"},
            {"rcept_no": "20261223000999", "report_nm": "분기보고서", "rcept_dt": "20261223", "flr_nm": "삼성전자", "url": "", "rm": ""},
        ]},
    }}
    return watchlist, signals, details, charts, flow, dart_doc


def test_detect_events_types_event_ids_and_signals():
    watchlist, signals, details, charts, flow, dart_doc = _inputs()
    events = ea.detect_events(signals, watchlist, details, charts, investor_flow=flow, dart_doc=dart_doc, now=NOW)
    by_id = {e["event_id"]: e for e in events}

    assert "2026-12-24:005930:MA20_UP" in by_id
    assert "2026-12-24:005930:SURGE" in by_id
    assert "2026-12-24:005930:VOL_SURGE" in by_id
    assert "2026-12-24:005930:DART:20261224000123" in by_id
    assert "2026-12-24:000660:MA20_DOWN" in by_id
    # 카카오: -2.8% > dropPct(-3.0) → 급락 아님 · 거래량 0.8배 → 거래량 급증 아님
    assert not any(e["code"] == "035720" for e in events)
    # SK하이닉스: |0.5%| < 1.0% → 거래량 급증 노이즈 가드로 미기록
    assert not any(e["event_id"] == "2026-12-24:000660:VOL_SURGE" for e in events)

    surge = by_id["2026-12-24:005930:SURGE"]
    assert surge["type"] == "surge"
    assert surge["price"] == 180600 and surge["price_pct_1d"] == 4.2
    assert surge["metrics"]["surgePct"] == 3.0 and surge["metrics"]["dropPct"] == -2.5
    assert surge["signals"]["flow"]["bizdate"] == "20261223"
    assert surge["signals"]["flow"]["foreign_net"] == -123456
    assert surge["signals"]["news"][0]["title"] == "삼성전자 급등"
    assert surge["summary"] is None  # 요약은 스크립트가 채운다

    dart_ev = by_id["2026-12-24:005930:DART:20261224000123"]
    assert dart_ev["type"] == "dart"
    assert dart_ev["metrics"]["disclosure_count"] == 1  # 철회·전일 공시 제외
    assert dart_ev["signals"]["dart"][0]["rcept_no"] == "20261224000123"

    # 재실행 결정성
    events2 = ea.detect_events(signals, watchlist, details, charts, investor_flow=flow, dart_doc=dart_doc, now=NOW)
    assert [e["event_id"] for e in events] == [e["event_id"] for e in events2]


def test_ma20_cross_boundaries():
    assert ea.detect_ma20_cross(close=101.0, prev_close=100.0, ma20_today=100.5, ma20_prev=100.0) == "ma20_cross_up"
    assert ea.detect_ma20_cross(close=100.5, prev_close=100.0, ma20_today=100.5, ma20_prev=100.0) is None  # 경계(같음) 아님
    assert ea.detect_ma20_cross(close=99.0, prev_close=100.0, ma20_today=99.5, ma20_prev=100.0) == "ma20_cross_down"
    assert ea.detect_ma20_cross(close=99.5, prev_close=100.0, ma20_today=99.5, ma20_prev=100.0) is None
    assert ea.compute_chart_ma20({"c": [1.0] * 20}) is None  # 21개 미만 skip


def test_event_id_rules_and_dart_rcept_no():
    assert ea.event_id_for("2026-12-24", "005930", "ma20_cross_up") == "2026-12-24:005930:MA20_UP"
    assert ea.event_id_for("2026-12-24", "005930", "ma20_cross_down") == "2026-12-24:005930:MA20_DOWN"
    assert ea.event_id_for("2026-12-24", "005930", "surge") == "2026-12-24:005930:SURGE"
    assert ea.event_id_for("2026-12-24", "005930", "drop") == "2026-12-24:005930:DROP"
    assert ea.event_id_for("2026-12-24", "005930", "vol_surge") == "2026-12-24:005930:VOL_SURGE"
    assert ea.event_id_for("2026-12-24", "005930", "dart", rcept_no="20261224000123") == "2026-12-24:005930:DART:20261224000123"


def test_kakao_drop_threshold_is_minus_3():
    watchlist, signals, details, charts, flow, dart_doc = _inputs()
    signals["signals"][1]["price_pct_1d"] = -3.0
    details["035720"]["daily_snapshot"]["price_pct_1d"] = -3.0
    events = ea.detect_events(signals, watchlist, details, charts, investor_flow=flow, dart_doc=dart_doc, now=NOW)
    assert any(e["event_id"] == "2026-12-24:035720:DROP" for e in events)


def test_merge_dedup_keeps_summary_updates_last_seen_and_prunes_old():
    summary = {"lines": ["a", "b", "c"], "source": "llm", "model": "gemini-3.6-flash", "cache_key": "k" * 24, "generated_at": "2026-12-24T09:00:00+09:00"}
    old_event = {
        "event_id": "2026-12-24:005930:SURGE", "code": "005930", "name": "삼성전자", "type": "surge",
        "detected_at": "2026-12-24T09:00:00+09:00", "last_seen_at": "2026-12-24T09:00:00+09:00",
        "market_date": "2026-12-24", "summary": summary,
    }
    stale_event = {
        "event_id": "2026-12-01:005930:SURGE", "code": "005930", "name": "삼성전자", "type": "surge",
        "detected_at": "2026-12-01T09:00:00+09:00", "last_seen_at": "2026-12-01T09:00:00+09:00",
        "market_date": "2026-12-01", "summary": summary,
    }
    new_same = dict(old_event, summary=None, last_seen_at="2026-12-24T09:37:12+09:00")
    new_other = {
        "event_id": "2026-12-24:005930:VOL_SURGE", "code": "005930", "name": "삼성전자", "type": "vol_surge",
        "detected_at": NOW.isoformat(), "last_seen_at": NOW.isoformat(), "market_date": "2026-12-24", "summary": None,
    }
    merged, added = ea.merge_dedup([old_event, stale_event], [new_same, new_other], now=NOW)
    ids = [e["event_id"] for e in merged]
    assert "2026-12-01:005930:SURGE" not in ids  # 7거래일 초과 정리
    assert sorted(ids) == ["2026-12-24:005930:SURGE", "2026-12-24:005930:VOL_SURGE"]
    same = next(e for e in merged if e["event_id"] == "2026-12-24:005930:SURGE")
    assert same["last_seen_at"] == NOW.isoformat()
    assert same["detected_at"] == "2026-12-24T09:00:00+09:00"
    assert same["summary"] == summary  # 요약 재호출 금지(기존 유지)
    assert [e["event_id"] for e in added] == ["2026-12-24:005930:VOL_SURGE"]

    # 같은 이벤트를 두 번 감지해도 1건만
    merged2, added2 = ea.merge_dedup([], [new_other, dict(new_other)], now=NOW)
    assert len(merged2) == 1 and len(added2) == 1


def test_event_cache_key_deterministic():
    watchlist, signals, details, charts, flow, dart_doc = _inputs()
    events = ea.detect_events(signals, watchlist, details, charts, investor_flow=flow, dart_doc=dart_doc, now=NOW)
    keys1 = {e["event_id"]: ea.compute_event_cache_key(e) for e in events}
    events2 = ea.detect_events(signals, watchlist, details, charts, investor_flow=flow, dart_doc=dart_doc, now=NOW)
    keys2 = {e["event_id"]: ea.compute_event_cache_key(e) for e in events2}
    assert keys1 == keys2
    assert all(len(k) == 24 for k in keys1.values())
    dart_ev = next(e for e in events if e["type"] == "dart")
    changed = json.loads(json.dumps(dart_ev))
    changed["signals"]["dart"][0]["rcept_no"] = "20261224000999"
    assert ea.compute_event_cache_key(changed) != keys1[dart_ev["event_id"]]


# ══════════════════════════ 4. 3줄 요약 스크립트 ══════════════════════════

def _seed_alert_dir(tmp_path: Path) -> tuple[Path, Path]:
    data_dir = tmp_path / "data"
    _write(data_dir / "signals.json", _inputs()[1])
    _, _, details, charts, flow, dart_doc = _inputs()
    for code, d in details.items():
        _write(data_dir / "detail" / f"{code}.json", d)
    for code, c in charts.items():
        _write(data_dir / "charts" / f"{code}.json", c)
    _write(data_dir / "investor_flow.json", flow)
    _write(data_dir / "dart_disclosures.json", dart_doc)
    wl = tmp_path / "watchlist.json"
    _write(wl, _inputs()[0])
    return data_dir, wl


def test_rule_based_lines_always_three_short_korean_lines():
    watchlist, signals, details, charts, flow, dart_doc = _inputs()
    events = ea.detect_events(signals, watchlist, details, charts, investor_flow=flow, dart_doc=dart_doc, now=NOW)
    for ev in events:
        lines = bea.rule_based_lines(ev)
        assert len(lines) == 3
        assert all(isinstance(x, str) and x.strip() for x in lines)
        assert all(len(x) <= 120 for x in lines)
    surge = next(e for e in events if e["event_id"] == "2026-12-24:005930:SURGE")
    lines = bea.rule_based_lines(surge)
    assert "삼성전자(005930)" in lines[0] and "+4.20%" in lines[0] and "급등" in lines[0]
    assert "외국인 -123,456주" in lines[1] and "기관 +234,567주" in lines[1]
    assert "유상증자결정" in lines[2]


def test_build_event_alerts_llm_unavailable_uses_rule_and_no_generate(tmp_path: Path):
    data_dir, wl = _seed_alert_dir(tmp_path)
    calls = []

    def fake_generate(prompt, temperature=0.2):
        calls.append(prompt)
        return '{"lines": ["a", "b", "c"]}'

    res = bea.build_event_alerts(
        data_dir, wl, max_calls=10, skip_dart=True, fetch_news=False, now=NOW,
        generate_fn=fake_generate, available_fn=lambda: False,
    )
    assert res["ok"] and res["written"]
    assert calls == []
    doc = json.loads((data_dir / "alerts_events.json").read_text(encoding="utf-8"))
    assert doc["market_date"] == "2026-12-24"
    assert len(doc["events"]) == res["candidates"] > 0
    for ev in doc["events"]:
        assert len(ev["summary"]["lines"]) == 3
        assert ev["summary"]["source"] == "rule"
        assert ev["summary"]["model"] == "rule"
        assert len(ev["summary"]["cache_key"]) == 24


def test_build_event_alerts_llm_fenced_json_uses_utils_llm_model(tmp_path: Path, monkeypatch):
    data_dir, wl = _seed_alert_dir(tmp_path)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-phase21-test")
    prompts = []

    def fake_generate(prompt, temperature=0.2):
        prompts.append((prompt, temperature))
        return '```json\n{"lines": ["첫째 줄 요약", "둘째 줄 요약", "셋째 줄 요약"]}\n```'

    res = bea.build_event_alerts(
        data_dir, wl, max_calls=10, skip_dart=True, fetch_news=False, now=NOW,
        generate_fn=fake_generate, available_fn=lambda: True,
    )
    assert res["ok"] and res["llm_hits"] == res["candidates"]
    assert res["model"] == "gemini-phase21-test"  # utils/llm.py 의 GEMINI_MODEL 값을 그대로 사용
    assert prompts and prompts[0][1] == 0.2
    doc = json.loads((data_dir / "alerts_events.json").read_text(encoding="utf-8"))
    assert all(ev["summary"]["source"] == "llm" for ev in doc["events"])
    assert all(ev["summary"]["model"] == "gemini-phase21-test" for ev in doc["events"])
    assert doc["events"][0]["summary"]["lines"][0] == "첫째 줄 요약"


def test_build_event_alerts_max_calls_limit_and_cache_hit(tmp_path: Path):
    data_dir, wl = _seed_alert_dir(tmp_path)
    calls = []

    def fake_generate(prompt, temperature=0.2):
        calls.append(1)
        return '{"lines": ["L1", "L2", ""]}'  # 마지막 줄 비움 → 룰 문장으로 채워져야 함

    res1 = bea.build_event_alerts(
        data_dir, wl, max_calls=1, skip_dart=True, fetch_news=False, now=NOW,
        generate_fn=fake_generate, available_fn=lambda: True,
    )
    assert res1["llm_calls"] == 1 and res1["llm_hits"] == 1
    assert len(calls) == 1
    assert res1["candidates"] > 1
    doc = json.loads((data_dir / "alerts_events.json").read_text(encoding="utf-8"))
    sources = [ev["summary"]["source"] for ev in doc["events"]]
    assert sources.count("llm") == 1 and sources.count("rule") == res1["candidates"] - 1
    llm_ev = next(ev for ev in doc["events"] if ev["summary"]["source"] == "llm")
    assert llm_ev["summary"]["lines"][:2] == ["L1", "L2"] and llm_ev["summary"]["lines"][2].strip()

    # 같은 데이터로 재실행 → 신규 이벤트 0 · LLM 호출 0 · last_seen_at 갱신
    later = NOW + timedelta(minutes=30)
    res2 = bea.build_event_alerts(
        data_dir, wl, max_calls=10, skip_dart=True, fetch_news=False, now=later,
        generate_fn=fake_generate, available_fn=lambda: True,
    )
    assert res2["new_events"] == 0 and res2["llm_calls"] == 0
    assert len(calls) == 1
    doc2 = json.loads((data_dir / "alerts_events.json").read_text(encoding="utf-8"))
    assert all(ev["last_seen_at"] == later.isoformat() for ev in doc2["events"])
    assert all(ev["summary"]["lines"] == next(x for x in doc["events"] if x["event_id"] == ev["event_id"])["summary"]["lines"] for ev in doc2["events"])


def test_parse_llm_lines_code_fence_and_bullets():
    parsed = bea._parse_llm_lines('```json\n{"lines": ["가", "나", "다"]}\n```')
    assert parsed == ["가", "나", "다"]
    assert bea._parse_llm_lines('{"lines": ["가", "나"]}') == ["가", "나"]
    assert bea._parse_llm_lines("1. 첫째\n- 둘째\n• 셋째") == ["첫째", "둘째", "셋째"]
    assert bea._parse_llm_lines("") is None
    assert bea._parse_llm_lines("   ") is None
    assert bea._normalize_lines(["가"], ["f1", "f2", "f3"]) == ["가", "f2", "f3"]
    assert len(bea._normalize_lines(["x" * 300, "b", "c"], ["f1", "f2", "f3"])[0]) == 120


def test_build_event_alerts_generate_exception_falls_back_and_main_exit_0(tmp_path: Path, monkeypatch):
    data_dir, wl = _seed_alert_dir(tmp_path)

    def boom(prompt, temperature=0.2):
        raise RuntimeError("LLM 오류")

    res = bea.build_event_alerts(
        data_dir, wl, max_calls=10, skip_dart=True, fetch_news=False, now=NOW,
        generate_fn=boom, available_fn=lambda: True,
    )
    assert res["ok"] and res["llm_hits"] == 0
    doc = json.loads((data_dir / "alerts_events.json").read_text(encoding="utf-8"))
    assert all(ev["summary"]["source"] == "rule" for ev in doc["events"])

    # main() 은 어떤 예외에도 exit 0
    monkeypatch.setattr(bea.llm, "available", lambda: True)
    monkeypatch.setattr(bea.llm, "generate", boom)
    monkeypatch.delenv("DART_API_KEY", raising=False)
    rc = bea.main(["--dir", str(data_dir), "--watchlist", str(wl), "--max-calls", "0", "--no-news-fetch", "--holidays", str(ROOT / "config/krx_holidays.json")])
    assert rc == 0

    # signals.json 이 없어도 exit 0, 파일 생성 안 함
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    assert bea.main(["--dir", str(empty_dir), "--watchlist", str(wl), "--skip-dart", "--no-news-fetch"]) == 0
    assert not (empty_dir / "alerts_events.json").exists()

    # main 내부에서 예외가 나도 0
    monkeypatch.setattr(bea, "build_event_alerts", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("x")))
    assert bea.main(["--dir", str(data_dir)]) == 0


def test_build_event_alerts_skips_dart_without_key_and_uses_existing_dart_doc(tmp_path: Path, monkeypatch):
    data_dir, wl = _seed_alert_dir(tmp_path)
    monkeypatch.delenv("DART_API_KEY", raising=False)
    monkeypatch.setattr(dart.requests, "get", lambda *a, **kw: pytest.fail("DART 네트워크 호출 금지"))
    res = bea.build_event_alerts(
        data_dir, wl, max_calls=0, skip_dart=False, fetch_news=False, now=NOW,
        generate_fn=lambda *a, **kw: "", available_fn=lambda: False,
    )
    assert res["ok"] and res["dart_written"] is False
    doc = json.loads((data_dir / "alerts_events.json").read_text(encoding="utf-8"))
    # 기존 dart_disclosures.json 의 당일 이벤트성 공시가 이벤트로 잡힌다
    assert any(ev["type"] == "dart" for ev in doc["events"])


def test_enforce_size_budget_trims_oldest():
    events = []
    for i in range(20):
        events.append({
            "event_id": f"2026-12-24:005930:SURGE:{i}", "code": "005930", "name": "삼성전자", "type": "surge",
            "detected_at": (NOW - timedelta(minutes=i)).isoformat(), "last_seen_at": NOW.isoformat(),
            "market_date": "2026-12-24", "summary": {"lines": ["x" * 100] * 3, "source": "rule", "model": "rule", "cache_key": "k" * 24, "generated_at": NOW.isoformat()},
        })
    trimmed = ea.enforce_size_budget(events, now=NOW, max_bytes=6000)
    assert 0 < len(trimmed) < len(events)
    # 가장 오래된 이벤트부터 제거
    assert trimmed[0]["event_id"] == "2026-12-24:005930:SURGE:0"


# ══════════════════════════ 5. 스키마 검증 ══════════════════════════

def _data_dir_with_required(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    for name in ("meta.json", "market.json", "signals.json", "charts.json", "sim.json"):
        (data_dir / name).write_bytes((ROOT / "docs/data" / name).read_bytes())
    return data_dir


def _l2_keys_in(obj, found=None):
    found = found if found is not None else []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_L2_KEYS:
                found.append(str(k))
            _l2_keys_in(v, found)
    elif isinstance(obj, list):
        for v in obj:
            _l2_keys_in(v, found)
    return found


def test_generated_docs_pass_validate_directory(tmp_path: Path):
    data_dir = _data_dir_with_required(tmp_path)
    _write(data_dir / "investor_flow.json", invflow.build_investor_flow_doc({
        "005930": {"code": "005930", "name": "삼성전자", "bizdate": "20261223", "foreign_net": 1, "institution_net": 2,
                   "individual_net": -3, "foreign_5d_net": 4, "institution_5d_net": 5, "fetched_at": NOW.isoformat()},
    }, NOW, bizdate="20261223"))
    _write(data_dir / "dart_disclosures.json", {
        "schema": 1, "generated_at": NOW.isoformat(), "bizdate": "20261224", "source": "opendart_list", "status": "ok", "calls": 1,
        "items": {"005930": {"code": "005930", "name": "삼성전자", "corp_code": "00126380", "fetched_at": NOW.isoformat(),
                             "disclosures": [{"rcept_no": "20261224000123", "report_nm": "유상증자결정", "rcept_dt": "20261224",
                                              "flr_nm": "삼성전자", "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261224000123", "rm": ""}]}},
    })

    wl = ROOT / "watchlist.json"
    res = bea.build_event_alerts(data_dir, wl, max_calls=0, skip_dart=True, fetch_news=False, now=NOW, available_fn=lambda: False)
    assert res["ok"] and res["total_events"] > 0

    errors = validate_directory(data_dir, watchlist_path=wl)
    assert errors == []

    # L2 금지 키 없음 · 파일 크기 200KB 이하 (과거 파일을 옮겨온 경우 제외한 신규 3개만)
    for name in ("investor_flow.json", "dart_disclosures.json", "alerts_events.json"):
        p = data_dir / name
        assert p.stat().st_size <= 200 * 1024
        doc = json.loads(p.read_text(encoding="utf-8"))
        assert _l2_keys_in(doc) == []


def test_validate_alerts_events_detects_bad_summary():
    doc = {"schema": 1, "generated_at": NOW.isoformat(), "events": [
        {"event_id": "2026-12-24:005930:SURGE", "code": "005930", "name": "삼성전자", "type": "surge",
         "summary": {"lines": ["한 줄만"], "source": "rule"}},
    ]}
    errs = ea.validate_events_doc(doc)
    assert any("정확히 3줄" in e for e in errs)
    errs2 = ea.validate_events_doc({"schema": 1, "generated_at": NOW.isoformat(), "events": []})
    assert errs2 == []
