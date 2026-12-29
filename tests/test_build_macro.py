"""
tests/test_build_macro.py — FRED · ECOS 거시지표 1단계(scripts/build_macro.py + validate_snapshot.py macro.json) 테스트.

대상:
  - FRED JSON API 경로(키 있음) / keyless fredgraph.csv 폴백 / '.' 결측 skip
  - FRED CPIAUCSL YoY(13개월 이상) 계산과 부족 시 null + note
  - ECOS sample 1/10(첫 10행·ERROR-301 회피) 창 계산, UNIT_NAME 보존, 단위 혼재 YoY 가드
  - ECOS API 키 경로(1/100·1/24) · INFO-100 sample 폴백 · 오류 코드 메시지
  - HTTP/Timeout 실패 시 기존 macro.json 계열 보존(stale·preserved) + exit 0
  - 파생 스프레드(us_kr_policy_diff_pp, ktb_10y_3y_spread_pp)와 null 규칙
  - KST 하루 2회 창 캐시 가드(같은 창 skip / 다른 창·--force·키 누락 재수집)
  - validate_snapshot.py 의 선택 파일 macro.json 검증(정상 통과 · NaN · 스키마 오류)
  - API 키 값이 로그·JSON 어디에도 남지 않음
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from scripts import build_macro as bm
from scripts.validate_snapshot import _validate_macro, validate_directory

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
NOW_MORNING = datetime(2026, 12, 29, 11, 0, 0, tzinfo=KST)
NOW_MORNING_LATER = datetime(2026, 12, 29, 11, 20, 0, tzinfo=KST)
NOW_AFTER = datetime(2026, 12, 29, 15, 40, 0, tzinfo=KST)
NOW_NEXT_DAY = datetime(2026, 12, 30, 8, 10, 0, tzinfo=KST)


# ────────────────────────────── 픽스처 ──────────────────────────────

class FakeResp:
    def __init__(self, status_code: int = 200, payload=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text else (json.dumps(payload, ensure_ascii=False) if payload is not None else "")

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


def _route(monkeypatch, handler):
    """requests.get 을 가짜 라우터로 교체하고 호출 기록 리스트를 돌려준다."""
    calls: list[dict] = []

    def fake_get(url, params=None, timeout=None, headers=None, **kw):
        p = dict(params or {})
        calls.append({"url": url, "params": p})
        return handler(url, p)

    monkeypatch.setattr(bm.requests, "get", fake_get)
    return calls


def _cpiaucsl_csv() -> str:
    """2025-11 ~ 2026-11 월별 13개 관측치. 2025-11=325.063, 2026-11=337.196 → YoY 3.73%."""
    rows = ["observation_date,CPIAUCSL"]
    months = [(2025, 11), (2025, 12)] + [(2026, m) for m in range(1, 12)]
    for y, m in months:
        val = 325.063 if (y, m) == (2025, 11) else (337.196 if (y, m) == (2026, 11) else 330.0)
        rows.append(f"{y:04d}-{m:02d}-01,{val}")
    return "\n".join(rows) + "\n"


FRED_CSV = {
    "DGS2": "observation_date,DGS2\n2026-12-22,4.85\n2026-12-23,4.86\n2026-12-24,4.85\n",
    # 2026-12-25 '.'(휴장) · 2026-12-29 빈 값 → 건너뛰고 최신은 12-28
    "T10Y2Y": "observation_date,T10Y2Y\n2026-12-24,0.19\n2026-12-25,.\n2026-12-28,0.19\n2026-12-29,\n",
    "DFF": "observation_date,DFF\n2026-12-24,4.14\n2026-12-25,4.14\n",
    "UNRATE": "observation_date,UNRATE\n2026-10-01,4.1\n2026-11-01,4.0\n",
    "CPIAUCSL": _cpiaucsl_csv(),
}


def _ecos_row(stat: str, item: str, name: str, unit: str, time_str: str, value) -> dict:
    return {
        "STAT_CODE": stat, "STAT_NAME": "stat", "ITEM_CODE1": item, "ITEM_NAME1": name,
        "ITEM_CODE2": None, "ITEM_NAME2": None, "ITEM_CODE3": None, "ITEM_NAME3": None,
        "ITEM_CODE4": None, "ITEM_NAME4": None, "UNIT_NAME": unit, "WGT": None,
        "TIME": time_str, "DATA_VALUE": str(value),
    }


def _ecos_ok(rows: list[dict]) -> dict:
    return {"StatisticSearch": {"list_total_count": len(rows), "row": rows}}


def _ecos_fixture_rows(stat: str, item: str, cycle: str):
    """(stat, item, cycle) → ECOS row 리스트(오름차순) 또는 None(INFO-200)."""
    if stat == "722Y001" and item == "0101000" and cycle == "M":
        rows = []
        for m in range(3, 12):  # 202603 ~ 202611
            v = 3.25 if m >= 11 else (3.0 if m >= 10 else 2.75)
            rows.append(_ecos_row(stat, item, "한국은행 기준금리", "연%", f"2026{m:02d}", v))
        return rows
    if stat == "817Y002" and item in ("010200000", "010210000") and cycle == "D":
        name = "국고채(3년)" if item == "010200000" else "국고채(10년)"
        dates = ["20261216", "20261217", "20261218", "20261221", "20261222", "20261223", "20261224", "20261228"]
        vals = [3.475, 3.51, 3.543, 3.528, 3.475, 3.463, 3.456, 3.47] if item == "010200000" else \
               [3.61, 3.62, 3.64, 3.66, 3.65, 3.66, 3.642, 3.627]
        return [_ecos_row(stat, item, name, "연%", d, v) for d, v in zip(dates, vals)]
    if stat == "901Y009" and item == "0" and cycle == "M":
        rows = []
        for m in range(3, 12):  # 202603 ~ 202611 (202612 미발표)
            v = 120.4 if m >= 10 else 119.5
            rows.append(_ecos_row(stat, item, "총지수", "2020=100", f"2026{m:02d}", v))
        return rows
    return None


def _full_handler(url: str, params: dict) -> FakeResp:
    if url == bm.FRED_CSV_URL:
        sid = params.get("id", "")
        if sid in FRED_CSV:
            return FakeResp(200, text=FRED_CSV[sid])
        return FakeResp(404, text="not found")
    if url.startswith(bm.FRED_API_URL):
        sid = params.get("series_id", "")
        if sid == "CPIAUCSL":
            obs = [
                {"date": "2026-11-01", "value": "337.196"},
                {"date": "2026-10-01", "value": "337.476"},
                {"date": "2025-11-01", "value": "325.063"},
            ]
            return FakeResp(200, payload={"observations": obs})
        obs = [{"date": "2026-12-24", "value": "4.85"}, {"date": "2026-12-23", "value": "4.86"},
               {"date": "2026-12-25", "value": "."}]
        return FakeResp(200, payload={"observations": obs})
    if "/api/StatisticSearch/" in url:
        parts = url.split("/")
        stat, cycle, item = parts[-5], parts[-4], parts[-1]
        rows = _ecos_fixture_rows(stat, item, cycle)
        if rows is None:
            return FakeResp(200, payload={"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}})
        return FakeResp(200, payload=_ecos_ok(rows))
    return FakeResp(404, text="unexpected url")


# ────────────────────────────── 1. FRED ──────────────────────────────

def test_fred_api_path_used_when_key_set(monkeypatch):
    calls = _route(monkeypatch, _full_handler)
    cfg = bm.FRED_SERIES[0]  # DGS2
    obs, mode, errors = bm.fetch_fred_series(cfg, api_key="test-fred-key", now=NOW_MORNING)

    assert mode == "api"
    assert errors == []
    assert [o["date"] for o in obs] == ["2026-12-23", "2026-12-24"]  # desc 응답 → 오름차순 정렬, '.' 제외
    assert obs[-1]["value"] == 4.85
    assert len(calls) == 1
    assert calls[0]["url"] == bm.FRED_API_URL
    p = calls[0]["params"]
    assert p["series_id"] == "DGS2"
    assert p["api_key"] == "test-fred-key"
    assert p["file_type"] == "json"
    assert p["sort_order"] == "desc"
    assert p["limit"] == bm.DEFAULT_HISTORY_LEN


def test_fred_csv_fallback_when_no_key_and_skips_missing_values(monkeypatch):
    calls = _route(monkeypatch, _full_handler)
    cfg = next(c for c in bm.FRED_SERIES if c["id"] == "T10Y2Y")
    obs, mode, errors = bm.fetch_fred_series(cfg, api_key="", now=NOW_MORNING)

    assert mode == "csv_fallback"
    assert errors == []
    assert [o["date"] for o in obs] == ["2026-12-24", "2026-12-28"]  # '.'·빈 값 skip
    assert all(o["value"] == 0.19 for o in obs)
    assert len(calls) == 1
    assert calls[0]["url"] == bm.FRED_CSV_URL
    assert calls[0]["params"] == {"id": "T10Y2Y", "cosd": "2026-10-15"}  # 오늘-75일


def test_fred_api_failure_falls_back_to_csv_and_never_leaks_key(monkeypatch, caplog):
    secret = "SUPER_SECRET_FRED_KEY_123"
    calls = []

    def handler(url, params):
        calls.append(url)
        if url == bm.FRED_API_URL:
            # 예외 문자열에 키가 들어가는 상황을 흉내낸다 — 오류 메시지에 키가 새면 실패
            raise requests.HTTPError(f"500 for {url}?api_key={secret}")
        return FakeResp(200, text=FRED_CSV["DGS2"])

    _route(monkeypatch, handler)
    cfg = bm.FRED_SERIES[0]
    with caplog.at_level(logging.DEBUG):
        obs, mode, errors = bm.fetch_fred_series(cfg, api_key=secret, now=NOW_MORNING)

    assert mode == "csv_fallback"
    assert obs and obs[-1]["value"] == 4.85
    assert len(calls) == 2
    joined = " ".join(errors)
    assert "API 실패(HTTPError)" in joined and "CSV 폴백" in joined
    assert secret not in joined
    assert all(secret not in r.getMessage() for r in caplog.records)


def test_fred_csv_missing_all_values_reports_error(monkeypatch):
    _route(monkeypatch, lambda url, p: FakeResp(200, text="observation_date,DGS2\n2026-12-24,.\n2026-12-25,\n"))
    cfg = bm.FRED_SERIES[0]
    obs, mode, errors = bm.fetch_fred_series(cfg, api_key="", now=NOW_MORNING)
    assert obs == [] and mode is None
    assert any("유효 관측치 없음" in e for e in errors)


def test_parse_fred_csv_never_emits_nan_or_inf():
    text = "observation_date,X\n2026-12-24,NaN\n2026-12-25,inf\n2026-12-26,-inf\n2026-12-27,1.5\n"
    obs = bm.parse_fred_csv(text)
    assert obs == [{"date": "2026-12-27", "value": 1.5, "unit_name": None}]


def test_cpiaucsl_yoy_calculation_and_short_series_note(monkeypatch):
    _route(monkeypatch, _full_handler)
    cfg = next(c for c in bm.FRED_SERIES if c["id"] == "CPIAUCSL")
    obs, mode, _ = bm.fetch_fred_series(cfg, api_key="", now=NOW_MORNING)
    assert mode == "csv_fallback" and len(obs) == 13
    yoy, note = bm.compute_yoy_monthly(obs)
    assert yoy == 3.73 and note is None

    # 12개월 이하면 계산하지 않고 note
    yoy2, note2 = bm.compute_yoy_monthly(obs[-12:])
    assert yoy2 is None and "13개월 미만" in note2

    # 13개 이상이어도 전년동월 행이 없으면 note (2024-01~2024-12 + 2026-11 → 2025-11 없음)
    gap = [{"date": f"2024-{m:02d}-01", "value": 300.0 + m, "unit_name": None} for m in range(1, 13)]
    gap.append({"date": "2026-11-01", "value": 337.196, "unit_name": None})
    yoy3, note3 = bm.compute_yoy_monthly(gap)
    assert yoy3 is None and "전년동월" in note3


# ────────────────────────────── 2. ECOS ──────────────────────────────

def test_ecos_sample_requests_max_10_rows_recent_window(monkeypatch):
    calls = _route(monkeypatch, _full_handler)
    cfg_by_key = {c["key"]: c for c in bm.ECOS_SERIES}

    obs, mode, errors = bm.fetch_ecos_series(cfg_by_key["kr_ktb_3y"], api_key="", now=NOW_MORNING)
    assert mode == "sample" and errors == []
    assert obs[-1]["date"] == "20261228" and obs[-1]["value"] == 3.47
    assert obs[-1]["unit_name"] == "연%"
    # sample · 1/10 · 최근 13일 창(영업일 최대 10일) → 서버가 첫 10행만 줘도 최신행 포함
    assert calls[-1]["url"] == (
        "https://ecos.bok.or.kr/api/StatisticSearch/sample/json/kr/1/10/817Y002/D/20261216/20261229/010200000"
    )

    obs_m, mode_m, _ = bm.fetch_ecos_series(cfg_by_key["kr_base_rate"], api_key="", now=NOW_MORNING)
    assert mode_m == "sample"
    assert obs_m[-1]["date"] == "202611" and obs_m[-1]["value"] == 3.25
    assert calls[-1]["url"].endswith("/sample/json/kr/1/10/722Y001/M/202603/202612/0101000")

    obs_c, _, _ = bm.fetch_ecos_series(cfg_by_key["kr_cpi"], api_key="", now=NOW_MORNING)
    assert obs_c[-1]["unit_name"] == "2020=100"
    assert calls[-1]["url"].endswith("/sample/json/kr/1/10/901Y009/M/202603/202612/0")

    # sample 모드에서는 어떤 호출도 1/10 을 넘지 않는다(ERROR-301 회피)
    assert all("/1/10/" in c["url"] for c in calls if "/api/StatisticSearch/" in c["url"])


def test_ecos_window_row_budget_for_sample_and_key():
    for offset in range(7):  # 요일을 바꿔 가며 창이 영업일 10일을 넘지 않는지 확인
        now = NOW_MORNING + timedelta(days=offset)
        start, end = bm.ecos_window("D", bm.ECOS_SAMPLE_MAX_ROWS, now)
        d0 = datetime.strptime(start, "%Y%m%d").date()
        d1 = datetime.strptime(end, "%Y%m%d").date()
        weekdays = sum(1 for i in range((d1 - d0).days + 1) if (d0 + timedelta(days=i)).weekday() < 5)
        assert weekdays <= bm.ECOS_SAMPLE_MAX_ROWS, (start, end, weekdays)

    start, end = bm.ecos_window("D", bm.ECOS_KEY_ROWS["D"], NOW_MORNING)
    assert (start, end) == ("20260821", "20261229")
    d0 = datetime.strptime(start, "%Y%m%d").date()
    d1 = datetime.strptime(end, "%Y%m%d").date()
    weekdays = sum(1 for i in range((d1 - d0).days + 1) if (d0 + timedelta(days=i)).weekday() < 5)
    assert weekdays <= 100

    assert bm.ecos_window("M", 10, NOW_MORNING) == ("202603", "202612")
    assert bm.ecos_window("M", 24, NOW_MORNING) == ("202501", "202612")


@pytest.mark.parametrize("code,hint", [
    ("INFO-100", "인증키"),
    ("INFO-200", "데이터가 없습니다"),
    ("ERROR-101", "날짜 형식"),
    ("ERROR-301", "조회건수"),
])
def test_ecos_error_codes_are_reported_without_raising(monkeypatch, code, hint):
    _route(monkeypatch, lambda url, p: FakeResp(200, payload={"RESULT": {"CODE": code, "MESSAGE": "원문 " + code}}))
    cfg = bm.ECOS_SERIES[1]  # kr_ktb_3y
    obs, mode, errors = bm.fetch_ecos_series(cfg, api_key="", now=NOW_MORNING)
    assert obs == [] and mode is None
    assert len(errors) == 1
    assert code in errors[0] and hint in errors[0]


def test_ecos_api_key_path_uses_100_and_24_rows(monkeypatch):
    calls = _route(monkeypatch, _full_handler)
    cfg_by_key = {c["key"]: c for c in bm.ECOS_SERIES}
    obs, mode, errors = bm.fetch_ecos_series(cfg_by_key["kr_ktb_3y"], api_key="ecos-secret", now=NOW_MORNING)
    assert mode == "api" and errors == []
    assert "/ecos-secret/json/kr/1/100/817Y002/D/20260821/20261229/010200000" in calls[-1]["url"]
    assert obs[-1]["value"] == 3.47

    obs_m, mode_m, _ = bm.fetch_ecos_series(cfg_by_key["kr_base_rate"], api_key="ecos-secret", now=NOW_MORNING)
    assert mode_m == "api"
    assert "/ecos-secret/json/kr/1/24/722Y001/M/202501/202612/0101000" in calls[-1]["url"]
    assert obs_m[-1]["value"] == 3.25


def test_ecos_invalid_key_info100_falls_back_to_sample(monkeypatch):
    secret = "BAD_SECRET_ECOS_KEY"
    calls = []

    def handler(url, params):
        calls.append(url)
        if f"/{secret}/" in url:
            return FakeResp(200, payload={"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}})
        return FakeResp(200, payload=_ecos_ok(_ecos_fixture_rows("817Y002", "010200000", "D")))

    _route(monkeypatch, handler)
    cfg = bm.ECOS_SERIES[1]
    obs, mode, errors = bm.fetch_ecos_series(cfg, api_key=secret, now=NOW_MORNING)
    assert mode == "sample"
    assert obs and obs[-1]["value"] == 3.47
    assert len(calls) == 2
    assert "/sample/json/kr/1/10/" in calls[1]
    assert "INFO-100" in errors[0] and "sample 폴백" in errors[0]
    assert secret not in " ".join(errors)


def test_ecos_unit_name_preserved_and_mixed_unit_yoy_guard():
    obs = []
    months = [(2025, m) for m in range(11, 13)] + [(2026, m) for m in range(1, 12)]
    for i, (y, m) in enumerate(months):
        unit = "2025=100" if (y, m) == (2026, 11) else "2020=100"
        val = 102.0 if (y, m) == (2026, 11) else 100.0
        obs.append({"date": f"{y:04d}{m:02d}", "value": val, "unit_name": unit})

    yoy, note = bm.compute_yoy_monthly(obs)
    assert yoy is None
    assert "단위 불일치" in note and "2020=100" in note and "2025=100" in note

    # 같은 단위면 계산된다
    for o in obs:
        o["unit_name"] = "2025=100"
    yoy2, note2 = bm.compute_yoy_monthly(obs)
    assert yoy2 == 2.0 and note2 is None


def test_ecos_cpi_unit_name_reaches_entry(monkeypatch):
    _route(monkeypatch, _full_handler)
    cfg = next(c for c in bm.ECOS_SERIES if c["key"] == "kr_cpi")
    obs, _, _ = bm.fetch_ecos_series(cfg, api_key="", now=NOW_MORNING)
    entry = bm._fresh_entry(
        sid="kr_cpi", name=cfg["name"], obs=obs, unit=cfg["unit"], cycle="M",
        source="ECOS", source_mode="sample", unit_name=obs[-1]["unit_name"],
    )
    assert entry["unit_name"] == "2020=100"
    assert entry["unit"] == "2020=100"
    assert entry["value"] == 120.4 and entry["date"] == "202611"


# ────────────────────────────── 3. build_macro 통합 ──────────────────────────────

def test_build_macro_full_without_keys(monkeypatch, tmp_path: Path):
    calls = _route(monkeypatch, _full_handler)
    res = bm.build_macro(tmp_path, now=NOW_MORNING, fred_key="", ecos_key="")

    assert res["written"] is True and res["skipped"] is False
    assert res["fred_mode"] == "csv_fallback" and res["ecos_mode"] == "sample"
    doc = json.loads((tmp_path / "macro.json").read_text(encoding="utf-8"))

    assert doc["schema"] == 1
    assert doc["generated_at"] == "2026-12-29T11:00:00+09:00"
    assert doc["window"] == "morning"
    assert doc["mode"] == {"fred": "csv_fallback", "ecos": "sample"}
    assert doc["sources"]["fred"] == "FRED (Federal Reserve Bank of St. Louis)"
    assert doc["sources"]["ecos"] == "한국은행 경제통계시스템 ECOS(ecos.bok.or.kr)"
    assert doc["errors"] == []

    assert set(doc["us"]) == {"DGS2", "T10Y2Y", "DFF", "UNRATE", "CPIAUCSL"}
    assert doc["us"]["DGS2"]["value"] == 4.85 and doc["us"]["DGS2"]["date"] == "2026-12-24"
    assert doc["us"]["T10Y2Y"]["value"] == 0.19 and doc["us"]["T10Y2Y"]["date"] == "2026-12-28"
    assert doc["us"]["T10Y2Y"]["unit"] == "pp"
    assert doc["us"]["DFF"]["value"] == 4.14
    assert doc["us"]["UNRATE"]["value"] == 4.0 and doc["us"]["UNRATE"]["date"] == "2026-11-01"
    assert doc["us"]["CPIAUCSL"]["value"] == 337.196
    assert doc["us"]["CPIAUCSL"]["yoy_pct"] == 3.73 and doc["us"]["CPIAUCSL"]["yoy_note"] is None
    assert len(doc["us"]["CPIAUCSL"]["history"]) == 13
    assert all(v["stale"] is False and v["preserved"] is False for v in doc["us"].values())

    assert set(doc["kr"]) == {"kr_base_rate", "kr_ktb_3y", "kr_ktb_10y", "kr_cpi"}
    assert doc["kr"]["kr_base_rate"]["value"] == 3.25 and doc["kr"]["kr_base_rate"]["date"] == "202611"
    assert doc["kr"]["kr_base_rate"]["unit_name"] == "연%"
    assert doc["kr"]["kr_ktb_3y"]["value"] == 3.47 and doc["kr"]["kr_ktb_3y"]["date"] == "20261228"
    assert doc["kr"]["kr_ktb_10y"]["value"] == 3.627
    assert doc["kr"]["kr_cpi"]["value"] == 120.4 and doc["kr"]["kr_cpi"]["date"] == "202611"
    assert doc["kr"]["kr_cpi"]["unit_name"] == "2020=100" and doc["kr"]["kr_cpi"]["unit"] == "2020=100"
    assert doc["kr"]["kr_cpi"]["yoy_pct"] is None
    assert "13개월 미만" in doc["kr"]["kr_cpi"]["yoy_note"]

    assert doc["spreads"] == {"us_kr_policy_diff_pp": 0.89, "ktb_10y_3y_spread_pp": 0.157}

    raw = (tmp_path / "macro.json").read_text(encoding="utf-8")
    assert "NaN" not in raw and "Infinity" not in raw
    errs: list[str] = []
    _validate_macro(doc, errs)
    assert errs == []

    # 키 없이: FRED 는 CSV(graph), ECOS 는 sample 만 호출됐다
    fred_calls = [c for c in calls if c["url"] in (bm.FRED_CSV_URL, bm.FRED_API_URL)]
    ecos_calls = [c for c in calls if "/api/StatisticSearch/" in c["url"]]
    assert len(fred_calls) == 5 and all(c["url"] == bm.FRED_CSV_URL for c in fred_calls)
    assert len(ecos_calls) == 4
    assert all("/sample/json/kr/1/10/" in c["url"] for c in ecos_calls)


def test_build_macro_with_keys_records_mode_and_no_secret_leak(monkeypatch, tmp_path: Path, caplog):
    fred_secret = "FRED_SECRET_ABC_999"
    ecos_secret = "ECOS_SECRET_XYZ_888"
    calls = _route(monkeypatch, _full_handler)
    with caplog.at_level(logging.INFO):
        res = bm.build_macro(tmp_path, now=NOW_MORNING, fred_key=fred_secret, ecos_key=ecos_secret)

    assert res["written"] is True
    assert res["fred_mode"] == "api" and res["ecos_mode"] == "api"
    doc = json.loads((tmp_path / "macro.json").read_text(encoding="utf-8"))
    assert doc["mode"] == {"fred": "api", "ecos": "api"}
    raw = (tmp_path / "macro.json").read_text(encoding="utf-8")
    assert fred_secret not in raw and ecos_secret not in raw
    assert all(fred_secret not in r.getMessage() and ecos_secret not in r.getMessage() for r in caplog.records)
    # API 키가 실제 요청에만 쓰였는지
    assert any(c["url"] == bm.FRED_API_URL and c["params"].get("api_key") == fred_secret for c in calls)
    assert any(f"/{ecos_secret}/" in c["url"] for c in calls)


def test_graceful_fallback_preserves_previous_series_on_timeout(monkeypatch, tmp_path: Path, caplog):
    _route(monkeypatch, _full_handler)
    bm.build_macro(tmp_path, now=NOW_MORNING, fred_key="", ecos_key="")
    before = json.loads((tmp_path / "macro.json").read_text(encoding="utf-8"))

    # 다음 창(장 마감 후): 모든 요청이 타임아웃
    def timeout_handler(url, params):
        raise requests.exceptions.Timeout("timed out")

    _route(monkeypatch, timeout_handler)
    with caplog.at_level(logging.WARNING):
        res = bm.build_macro(tmp_path, now=NOW_AFTER, fred_key="", ecos_key="")

    assert res["written"] is True and res["skipped"] is False
    assert res["fred_mode"] == "preserved" and res["ecos_mode"] == "preserved"
    doc = json.loads((tmp_path / "macro.json").read_text(encoding="utf-8"))
    assert doc["generated_at"] == "2026-12-29T15:40:00+09:00"
    assert doc["window"] == "after_close"
    assert doc["mode"] == {"fred": "preserved", "ecos": "preserved"}

    for sid in bm.FRED_KEYS:
        assert doc["us"][sid]["value"] == before["us"][sid]["value"]
        assert doc["us"][sid]["date"] == before["us"][sid]["date"]
        assert doc["us"][sid]["stale"] is True and doc["us"][sid]["preserved"] is True
        assert doc["us"][sid]["source_mode"] == "preserved"
    for key in bm.KR_KEYS:
        assert doc["kr"][key]["value"] == before["kr"][key]["value"]
        assert doc["kr"][key]["stale"] is True and doc["kr"][key]["preserved"] is True
    assert doc["kr"]["kr_cpi"]["unit_name"] == "2020=100"
    # 보존된 값으로 스프레드도 다시 계산된다
    assert doc["spreads"] == {"us_kr_policy_diff_pp": 0.89, "ktb_10y_3y_spread_pp": 0.157}
    assert any("이전 값 유지(stale)" in e for e in doc["errors"])
    assert any("요청 실패(Timeout)" in e for e in doc["errors"])
    errs: list[str] = []
    _validate_macro(doc, errs)
    assert errs == []


def test_first_run_total_failure_writes_null_series_and_exit_0(monkeypatch, tmp_path: Path):
    def timeout_handler(url, params):
        raise requests.exceptions.Timeout("timed out")

    _route(monkeypatch, timeout_handler)
    rc = bm.main(["--dir", str(tmp_path), "--force"])
    assert rc == 0
    doc = json.loads((tmp_path / "macro.json").read_text(encoding="utf-8"))
    assert doc["mode"] == {"fred": "unavailable", "ecos": "unavailable"}
    assert doc["spreads"] == {"us_kr_policy_diff_pp": None, "ktb_10y_3y_spread_pp": None}
    assert all(v["value"] is None for v in doc["us"].values())
    assert all(v["value"] is None for v in doc["kr"].values())
    errs: list[str] = []
    _validate_macro(doc, errs)
    assert errs == []


def test_partial_failure_preserves_one_series_and_keeps_fresh_others(tmp_path: Path):
    _route_patch = None  # (네트워크 없이 주입 fetcher 로만)
    def fred_ok(cfg, key, now, timeout):
        obs = [{"date": "2026-12-24", "value": 4.85, "unit_name": None if cfg["id"] != "CPIAUCSL" else None}]
        if cfg["id"] == "CPIAUCSL":
            obs = [{"date": "2026-11-01", "value": 337.196, "unit_name": None}] + [
                {"date": f"2025-{m:02d}-01", "value": 325.0, "unit_name": None} for m in range(1, 12)
            ] + [{"date": "2026-10-01", "value": 337.0, "unit_name": None}]
        return obs, "csv_fallback", []

    ecos_obs = {
        "kr_base_rate": [{"date": "202611", "value": 3.25, "unit_name": "연%"}],
        "kr_ktb_3y": [{"date": "20261228", "value": 3.47, "unit_name": "연%"}],
    }
    def ecos_partial(cfg, key, now, timeout):
        if cfg["key"] == "kr_ktb_10y":
            return [], None, ["ECOS 817Y002: INFO-200 — 해당하는 데이터가 없습니다"]
        if cfg["key"] == "kr_cpi":
            return [{"date": "202611", "value": 120.4, "unit_name": "2020=100"}], "sample", []
        return ecos_obs[cfg["key"]], "sample", []

    # 1차: 모두 성공시켜 이전 값을 만든다(kr_ktb_10y=3.6 으로 바꿔 둔다)
    res1 = bm.build_macro(tmp_path, now=NOW_MORNING, fred_key="", ecos_key="",
                           fred_fetch=fred_ok,
                           ecos_fetch=lambda cfg, k, n, t: ([{"date": "20261228", "value": 3.6, "unit_name": "연%"}], "sample", [])
                           if cfg["key"] == "kr_ktb_10y" else
                           ([{"date": "202611", "value": 3.25, "unit_name": "연%"}], "sample", []) if cfg["key"] == "kr_base_rate" else
                           ([{"date": "20261228", "value": 3.47, "unit_name": "연%"}], "sample", []) if cfg["key"] == "kr_ktb_3y" else
                           ([{"date": "202611", "value": 120.4, "unit_name": "2020=100"}], "sample", []))
    assert res1["written"] is True

    res2 = bm.build_macro(tmp_path, now=NOW_AFTER, fred_key="", ecos_key="",
                           fred_fetch=fred_ok, ecos_fetch=ecos_partial)
    doc = res2["doc"]

    assert doc["kr"]["kr_ktb_10y"]["value"] == 3.6  # 이전 값 보존
    assert doc["kr"]["kr_ktb_10y"]["stale"] is True and doc["kr"]["kr_ktb_10y"]["preserved"] is True
    assert doc["kr"]["kr_ktb_3y"]["stale"] is False
    assert doc["mode"] == {"fred": "csv_fallback", "ecos": "sample"}  # 신규 수집이 있으면 해당 모드
    assert doc["spreads"]["ktb_10y_3y_spread_pp"] == 0.13  # 3.6 - 3.47
    assert any("ECOS 817Y002: INFO-200" in e for e in doc["errors"])
    assert any("이전 값 유지(stale)" in e for e in doc["errors"])


def test_compute_spreads_null_rules():
    us = {"DFF": {"value": 4.14}}
    kr = {"kr_base_rate": {"value": 3.25}, "kr_ktb_3y": {"value": 3.47}, "kr_ktb_10y": {"value": 3.627}}
    assert bm.compute_spreads(us, kr) == {"us_kr_policy_diff_pp": 0.89, "ktb_10y_3y_spread_pp": 0.157}

    assert bm.compute_spreads({"DFF": {"value": None}}, kr)["us_kr_policy_diff_pp"] is None
    assert bm.compute_spreads(us, {"kr_base_rate": {"value": 3.25}}) == {
        "us_kr_policy_diff_pp": 0.89, "ktb_10y_3y_spread_pp": None,
    }
    assert bm.compute_spreads({}, {}) == {"us_kr_policy_diff_pp": None, "ktb_10y_3y_spread_pp": None}


# ────────────────────────────── 4. 캐시 가드 ──────────────────────────────

def test_kst_window_boundaries():
    assert bm.kst_window(datetime(2026, 12, 29, 15, 19, 59, tzinfo=KST)) == "morning"
    assert bm.kst_window(datetime(2026, 12, 29, 15, 20, 0, tzinfo=KST)) == "after_close"
    assert bm.kst_window(datetime(2026, 12, 29, 7, 10, 0, tzinfo=KST)) == "morning"
    assert bm.kst_window(datetime(2026, 12, 29, 6, 20, 0, tzinfo=timezone.utc)) == "after_close"  # 15:20 KST


def test_cache_guard_same_window_skip_vs_next_window_and_force(monkeypatch, tmp_path: Path, caplog):
    calls = _route(monkeypatch, _full_handler)
    r1 = bm.build_macro(tmp_path, now=NOW_MORNING, fred_key="", ecos_key="")
    assert r1["written"] is True
    n_calls = len(calls)
    raw1 = (tmp_path / "macro.json").read_text(encoding="utf-8")

    # 같은 날 같은 morning 창 → 네트워크 0건 · 파일 그대로
    with caplog.at_level(logging.INFO):
        r2 = bm.build_macro(tmp_path, now=NOW_MORNING_LATER, fred_key="", ecos_key="")
    assert r2["skipped"] is True and r2["reason"] == "already_in_window" and r2["written"] is False
    assert len(calls) == n_calls
    assert (tmp_path / "macro.json").read_text(encoding="utf-8") == raw1
    assert any("생략(already_in_window)" in rec.getMessage() for rec in caplog.records)

    # 같은 날 after_close 창 → 다시 수집
    r3 = bm.build_macro(tmp_path, now=NOW_AFTER, fred_key="", ecos_key="")
    assert r3["skipped"] is False and r3["written"] is True and len(calls) > n_calls
    doc3 = json.loads((tmp_path / "macro.json").read_text(encoding="utf-8"))
    assert doc3["generated_at"] == "2026-12-29T15:40:00+09:00" and doc3["window"] == "after_close"

    # 같은 after_close 창이라도 --force 면 다시 수집
    n_calls = len(calls)
    r4 = bm.build_macro(tmp_path, now=NOW_AFTER + timedelta(minutes=10), force=True, fred_key="", ecos_key="")
    assert r4["skipped"] is False and r4["written"] is True and len(calls) > n_calls

    # 다음 날 morning → 다시 수집
    r5 = bm.build_macro(tmp_path, now=NOW_NEXT_DAY, fred_key="", ecos_key="")
    assert r5["skipped"] is False and r5["written"] is True

    # 같은 창이라도 필수 키가 빠져 있으면 다시 수집
    doc = json.loads((tmp_path / "macro.json").read_text(encoding="utf-8"))
    doc["generated_at"] = "2026-12-30T08:10:00+09:00"
    del doc["us"]["DFF"]
    (tmp_path / "macro.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert bm.should_skip(doc, NOW_NEXT_DAY + timedelta(minutes=5)) is None
    assert bm.missing_required_keys(doc) == ["us.DFF"]

    # generated_at 이 깨졌으면 skip 하지 않는다
    assert bm.should_skip({"generated_at": "not-a-date"}, NOW_MORNING) is None
    assert bm.should_skip(None, NOW_MORNING) is None
    # 어제 파일이면 skip 하지 않는다
    assert bm.should_skip({"schema": 1, "generated_at": "2026-12-28T11:00:00+09:00"}, NOW_MORNING) is None


def test_main_skips_when_same_window_and_prints(monkeypatch, tmp_path: Path, capsys):
    _route(monkeypatch, _full_handler)
    assert bm.main(["--dir", str(tmp_path)]) == 0
    assert "macro: generated" in capsys.readouterr().out
    # 두 번째 실행은 같은 창 가드에 걸려 skip 된다(테스트 현재시각이 15:20 전 morning 창)
    assert bm.main(["--dir", str(tmp_path)]) == 0
    assert "macro: skipped(already_in_window)" in capsys.readouterr().out


# ────────────────────────────── 5. 검증기 (macro.json 선택 파일) ──────────────────────────────

def _valid_macro_doc() -> dict:
    return {
        "schema": 1,
        "generated_at": "2026-12-29T11:00:00+09:00",
        "window": "morning",
        "mode": {"fred": "csv_fallback", "ecos": "sample"},
        "sources": {"fred": bm.FRED_SOURCE, "ecos": bm.ECOS_SOURCE},
        "us": {
            "DGS2": {"id": "DGS2", "value": 4.85, "date": "2026-12-24", "unit": "%", "stale": False, "preserved": False,
                     "history": [{"date": "2026-12-24", "value": 4.85}]},
            "CPIAUCSL": {"id": "CPIAUCSL", "value": 337.196, "date": "2026-11-01", "unit": "index",
                         "yoy_pct": 3.73, "yoy_note": None, "stale": False, "preserved": False, "history": []},
        },
        "kr": {
            "kr_base_rate": {"id": "kr_base_rate", "value": 3.25, "date": "202611", "unit": "연%", "unit_name": "연%",
                             "stale": False, "preserved": False, "history": []},
            "kr_cpi": {"id": "kr_cpi", "value": 120.4, "date": "202611", "unit": "2020=100", "unit_name": "2020=100",
                       "yoy_pct": None, "yoy_note": "13개월 미만", "stale": False, "preserved": False, "history": []},
        },
        "spreads": {"us_kr_policy_diff_pp": 0.89, "ktb_10y_3y_spread_pp": 0.157},
        "errors": [],
    }


def test_validate_macro_accepts_valid_doc():
    errs: list[str] = []
    _validate_macro(_valid_macro_doc(), errs)
    assert errs == []


def test_validate_macro_accepts_null_values():
    doc = _valid_macro_doc()
    doc["us"]["DGS2"]["value"] = None
    doc["kr"]["kr_cpi"]["yoy_pct"] = None
    doc["spreads"] = {"us_kr_policy_diff_pp": None, "ktb_10y_3y_spread_pp": None}
    doc["mode"] = {"fred": "unavailable", "ecos": "unavailable"}
    errs: list[str] = []
    _validate_macro(doc, errs)
    assert errs == []


def test_validate_macro_rejects_nan_and_malformed_schema():
    doc = _valid_macro_doc()
    doc["schema"] = 2
    doc["us"]["DGS2"]["value"] = float("nan")
    doc["us"]["CPIAUCSL"]["yoy_pct"] = float("inf")
    doc["kr"]["kr_base_rate"]["value"] = "3.25"
    doc["spreads"]["us_kr_policy_diff_pp"] = "0.89"
    doc["mode"]["fred"] = "bogus"
    doc["errors"] = "oops"
    errs: list[str] = []
    _validate_macro(doc, errs)
    joined = "\n".join(errs)
    assert "schema는 1" in joined
    assert "[macro.json] us.DGS2.value는 숫자 또는 null" in joined
    assert "[macro.json] us.CPIAUCSL.yoy_pct는 숫자 또는 null" in joined
    assert "[macro.json] kr.kr_base_rate.value는 숫자 또는 null" in joined
    assert "[macro.json] spreads.us_kr_policy_diff_pp는 숫자 또는 null" in joined
    assert "mode.fred 허용값 오류" in joined
    assert "errors는 문자열 리스트" in joined


def test_validate_macro_rejects_missing_value_and_bad_types():
    doc = _valid_macro_doc()
    del doc["us"]["DGS2"]["value"]
    doc["kr"]["kr_cpi"]["history"] = [{"date": "202611"}]
    doc["spreads"] = []
    errs: list[str] = []
    _validate_macro(doc, errs)
    joined = "\n".join(errs)
    assert "[macro.json] us.DGS2.value 누락" in joined
    assert "kr.kr_cpi.history[0]" in joined
    assert "[macro.json] spreads는 dict여야 합니다" in joined


def test_validate_directory_accepts_macro_json_and_rejects_nan_file(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    for name in ("meta.json", "market.json", "signals.json", "charts.json", "sim.json"):
        (data_dir / name).write_bytes((ROOT / "docs/data" / name).read_bytes())

    # macro.json 없이도 기존처럼 통과
    base_errors = validate_directory(data_dir, watchlist_path=tmp_path / "none.json")
    assert base_errors == []

    # 정상 macro.json → 통과
    (data_dir / "macro.json").write_text(json.dumps(_valid_macro_doc(), ensure_ascii=False), encoding="utf-8")
    assert validate_directory(data_dir, watchlist_path=tmp_path / "none.json") == []

    # NaN 리터럴이 들어간 macro.json → JSON 파싱 단계에서 거부
    raw = json.dumps(_valid_macro_doc(), ensure_ascii=False).replace("4.85", "NaN", 1)
    (data_dir / "macro.json").write_text(raw, encoding="utf-8")
    nan_errors = validate_directory(data_dir, watchlist_path=tmp_path / "none.json")
    assert any("macro.json" in e for e in nan_errors)

    # 스키마 오류 → 거부
    bad = _valid_macro_doc()
    bad["schema"] = 9
    (data_dir / "macro.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    schema_errors = validate_directory(data_dir, watchlist_path=tmp_path / "none.json")
    assert any("[macro.json] schema는 1" in e for e in schema_errors)


def test_existing_docs_pass_validate_directory_without_macro(tmp_path: Path):
    """macro.json 이 아직 없는 현재 docs/data 도 그대로 통과해야 한다(생겨도 검증은 통과해야 함)."""
    errors = validate_directory(ROOT / "docs/data", watchlist_path=ROOT / "watchlist.json")
    assert errors == []
