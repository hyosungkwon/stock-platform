#!/usr/bin/env python3
"""
scripts/build_macro.py — FRED(미국) · 한국은행 ECOS(한국) 거시지표 수집기 (docs/data/macro.json).

1단계(키 없이 동작):
  - FRED : FRED_API_KEY 가 있으면 JSON API(api.stlouisfed.org)를 쓰고, 없거나 실패하면
           keyless CSV(https://fred.stlouisfed.org/graph/fredgraph.csv?id=...) 로 폴백한다.
  - ECOS : ECOS_API_KEY 가 있으면 1/100(D)·1/24(M)로 받고, 없으면 sample 키로 1/10.
           sample 은 "요청 시작일부터" 최대 10행만 주고 11건 이상은 ERROR-301 이므로,
           최근 구간만 잘라 요청해 최신 관측치를 받는다.
           (실측 확인: 기준금리 722Y001/0101000 은 D·M 모두 존재. sample 첫 10행 제한에서
            안전하도록 기준금리는 M, 국고채 3·10년은 D 주기를 쓴다. CPI 901Y009/0 은 M.)

규칙:
  - KST 하루 2회 창: 15:20 이전(morning) / 15:20 이후(after_close). 같은 KST 날짜·같은 창에
    이미 유효한 macro.json 이 있으면 네트워크 호출 0건으로 건너뛴다(`--force` 예외).
  - 계열별 실패 시 기존 macro.json 의 해당 계열을 stale·preserved 로 유지하고, 어떤 예외에도
    exit 0 (snapshot.yml 파이프라인 유지).
  - API 키 값은 로그·JSON 어디에도 남기지 않는다(오류 메시지는 예외 클래스명만).
  - 파생 스프레드:
      us_kr_policy_diff_pp = DFF - kr_base_rate      (소수점 2자리)
      ktb_10y_3y_spread_pp = kr_ktb_10y - kr_ktb_3y  (소수점 3자리)
    두 피연산자가 모두 유한 숫자일 때만 계산하고 아니면 null.
  - CPI YoY: 월 관측치가 13개 이상이고 전년동월과 단위(UNIT_NAME)가 같을 때만 계산.
    아니면 yoy_pct=null + 짧은 yoy_note.

사용 예:
    python scripts/build_macro.py --dir docs/data
    python scripts/build_macro.py --dir /tmp/macro_probe --force
"""

from __future__ import annotations

import argparse
import copy
import csv
import io
import json
import logging
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("build_macro")

SCHEMA = 1
KST = timezone(timedelta(hours=9))
AFTER_CLOSE_HHMM = (15, 20)  # KST. 이 시각 전이면 morning 창, 이후면 after_close 창.

FRED_SOURCE = "FRED (Federal Reserve Bank of St. Louis)"
ECOS_SOURCE = "한국은행 경제통계시스템 ECOS(ecos.bok.or.kr)"
FRED_HOME = "https://fred.stlouisfed.org/"
ECOS_HOME = "https://ecos.bok.or.kr/"
FRED_API_URL = "https://api.stlouisfed.org/fred/series/observations"
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
ECOS_API_URL = (
    "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/{start}/{end}/"
    "{stat_code}/{cycle}/{start_date}/{end_date}/{item_code}"
)

ECOS_SAMPLE_KEY = "sample"
ECOS_SAMPLE_MAX_ROWS = 10
ECOS_KEY_ROWS = {"D": 100, "M": 24}
DEFAULT_TIMEOUT_SEC = 20.0
DEFAULT_HISTORY_LEN = 30
MONTHLY_HISTORY_LEN = 24
USER_AGENT = "stock-platform-macro/1.0 (+https://github.com/hyosungkwon/stock-platform)"

# FRED 미국 지표 5종 (series_id, 표시 이름, 단위, 주기)
FRED_SERIES: tuple[dict[str, str], ...] = (
    {"id": "DGS2", "name": "미국 국채 2년 금리", "unit": "%", "cycle": "D"},
    {"id": "T10Y2Y", "name": "미국 10년-2년 금리차", "unit": "pp", "cycle": "D"},
    {"id": "DFF", "name": "미국 연방기금 실효금리", "unit": "%", "cycle": "D"},
    {"id": "UNRATE", "name": "미국 실업률", "unit": "%", "cycle": "M"},
    {"id": "CPIAUCSL", "name": "미국 소비자물가지수(도시소비자 전체)", "unit": "index", "cycle": "M"},
)
FRED_CPI_ID = "CPIAUCSL"

# ECOS 한국 지표 4종
ECOS_SERIES: tuple[dict[str, str], ...] = (
    {"key": "kr_base_rate", "stat_code": "722Y001", "item_code": "0101000", "cycle": "M",
     "name": "한국은행 기준금리", "unit": "연%"},
    {"key": "kr_ktb_3y", "stat_code": "817Y002", "item_code": "010200000", "cycle": "D",
     "name": "국고채(3년)", "unit": "연%"},
    {"key": "kr_ktb_10y", "stat_code": "817Y002", "item_code": "010210000", "cycle": "D",
     "name": "국고채(10년)", "unit": "연%"},
    {"key": "kr_cpi", "stat_code": "901Y009", "item_code": "0", "cycle": "M",
     "name": "소비자물가지수 총지수", "unit": "index"},
)
ECOS_CPI_KEY = "kr_cpi"

FRED_KEYS = tuple(s["id"] for s in FRED_SERIES)
KR_KEYS = tuple(s["key"] for s in ECOS_SERIES)
SPREAD_KEYS = ("us_kr_policy_diff_pp", "ktb_10y_3y_spread_pp")

FRED_MODES = ("api", "csv_fallback", "preserved", "unavailable")
ECOS_MODES = ("api", "sample", "preserved", "unavailable")

ECOS_ERROR_HINTS = {
    "INFO-100": "인증키가 유효하지 않습니다",
    "INFO-200": "해당하는 데이터가 없습니다",
    "ERROR-101": "주기와 날짜 형식이 맞지 않습니다",
    "ERROR-301": "조회건수가 허용 범위를 넘었습니다(sample 최대 10건)",
}


# ────────────────────────────── 공통 유틸 ──────────────────────────────

def now_kst() -> datetime:
    return datetime.now(KST).replace(microsecond=0)


def kst_window(dt: datetime) -> str:
    """KST 날짜 기준 하루 2회 창 — 15:20 이전 morning, 이후 after_close."""
    local = dt.astimezone(KST) if dt.tzinfo is not None else dt.replace(tzinfo=KST)
    return "morning" if (local.hour, local.minute) < AFTER_CLOSE_HHMM else "after_close"


def parse_iso_kst(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def _num_or_none(value: Any) -> float | None:
    """유한한 실수만 float 로. bool·NaN·Infinity·문자열은 None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, str):
        s = value.strip().replace(",", "")
        if s in ("", ".", "-", "--", "N/A", "NA", "null", "None", "NaN", "nan"):
            return None
        try:
            f = float(s)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _read_json(path: Path) -> dict | None:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _atomic_write(path: Path, doc: dict) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("쓰기 실패 (기존 파일 유지) %s: %s", path.name, type(e).__name__)
        return False


def _http_get(url: str, params: dict | None = None, timeout: float = DEFAULT_TIMEOUT_SEC):
    return requests.get(url, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT})


def _short_msg(msg: Any, limit: int = 80) -> str:
    text = " ".join(str(msg or "").split())
    return text[:limit]


# ────────────────────────────── 캐시 가드 ──────────────────────────────

def missing_required_keys(doc: dict | None) -> list[str]:
    """macro.json 계약상 반드시 있어야 하는 키가 빠졌으면 그 목록을 돌려준다."""
    if not isinstance(doc, dict):
        return ["doc"]
    miss: list[str] = []
    if doc.get("schema") != SCHEMA:
        miss.append("schema")
    us = doc.get("us")
    for k in FRED_KEYS:
        if not isinstance(us, dict) or not isinstance(us.get(k), dict) or "value" not in us[k]:
            miss.append(f"us.{k}")
    kr = doc.get("kr")
    for k in KR_KEYS:
        if not isinstance(kr, dict) or not isinstance(kr.get(k), dict) or "value" not in kr[k]:
            miss.append(f"kr.{k}")
    sp = doc.get("spreads")
    for k in SPREAD_KEYS:
        if not isinstance(sp, dict) or k not in sp:
            miss.append(f"spreads.{k}")
    return miss


def should_skip(existing_doc: dict | None, now: datetime, force: bool = False) -> str | None:
    """멱등 캐시 판정. 생략 사유 문자열 또는 None(수집 필요)."""
    if force or not isinstance(existing_doc, dict):
        return None
    dt = parse_iso_kst(existing_doc.get("generated_at"))
    if dt is None:
        return None
    now_local = now.astimezone(KST) if now.tzinfo is not None else now.replace(tzinfo=KST)
    if dt.date() != now_local.date() or kst_window(dt) != kst_window(now_local):
        return None
    if missing_required_keys(existing_doc):
        return None
    return "already_in_window"


# ────────────────────────────── FRED ──────────────────────────────

def parse_fred_csv(text: str) -> list[dict[str, Any]]:
    """fredgraph.csv 본문 → [{date, value, unit_name}] 오름차순. '.'·빈값·비유한값 제외."""
    out: list[dict[str, Any]] = []
    reader = csv.reader(io.StringIO(text or ""))
    first = True
    for row in reader:
        if not row:
            continue
        if first:
            first = False
            # 헤더 행(observation_date,DGS2 / DATE,DGS2 등)은 두 번째 열이 숫자가 아니면 건너뛴다.
            if len(row) >= 2 and _num_or_none(row[1]) is None:
                continue
        if len(row) < 2:
            continue
        d = str(row[0]).strip()
        v = _num_or_none(row[1])
        if not d or v is None:
            continue
        out.append({"date": d, "value": v, "unit_name": None})
    out.sort(key=lambda o: o["date"])
    return out


def parse_fred_api_json(payload: Any) -> list[dict[str, Any]]:
    """FRED observations JSON → [{date, value, unit_name}] 오름차순."""
    if not isinstance(payload, dict):
        return []
    rows = payload.get("observations")
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d = str(r.get("date") or "").strip()
        v = _num_or_none(r.get("value"))
        if not d or v is None:
            continue
        out.append({"date": d, "value": v, "unit_name": None})
    out.sort(key=lambda o: o["date"])
    return out


def _fred_cosd(cycle: str, now: datetime) -> str:
    """keyless CSV 에서 받을 시작일 — 일별은 최근 ~70일, 월별은 최근 ~26개월."""
    today = now.astimezone(KST).date() if now.tzinfo is not None else now.date()
    if cycle == "M":
        return (today - timedelta(days=800)).isoformat()
    return (today - timedelta(days=75)).isoformat()


def fetch_fred_series(
    cfg: dict[str, str],
    api_key: str = "",
    now: datetime | None = None,
    timeout: float = DEFAULT_TIMEOUT_SEC,
) -> tuple[list[dict[str, Any]], str | None, list[str]]:
    """FRED 계열 1개 → (observations, source_mode, errors).

    FRED_API_KEY 가 있으면 JSON API(desc 정렬·최신 limit 건) → 실패/빈 응답 시 CSV 폴백.
    키가 없으면 처음부터 keyless fredgraph.csv.
    오류 메시지에는 URL·키·예외 원문(str(e))을 넣지 않는다.
    """
    now = now or now_kst()
    sid = cfg["id"]
    cycle = cfg.get("cycle", "D")
    errors: list[str] = []

    if api_key:
        try:
            params = {
                "series_id": sid,
                "api_key": api_key,
                "file_type": "json",
                "sort_order": "desc",
                "limit": MONTHLY_HISTORY_LEN if cycle == "M" else DEFAULT_HISTORY_LEN,
            }
            resp = _http_get(FRED_API_URL, params=params, timeout=timeout)
            resp.raise_for_status()
            obs = parse_fred_api_json(resp.json())
            if obs:
                return obs, "api", errors
            errors.append(f"FRED {sid}: API 빈 응답 — CSV 폴백")
        except Exception as e:  # noqa: BLE001
            errors.append(f"FRED {sid}: API 실패({type(e).__name__}) — CSV 폴백")

    try:
        resp = _http_get(FRED_CSV_URL, params={"id": sid, "cosd": _fred_cosd(cycle, now)}, timeout=timeout)
        resp.raise_for_status()
        obs = parse_fred_csv(getattr(resp, "text", ""))
        if obs:
            return obs, "csv_fallback", errors
        errors.append(f"FRED {sid}: CSV 유효 관측치 없음")
    except Exception as e:  # noqa: BLE001
        errors.append(f"FRED {sid}: CSV 실패({type(e).__name__})")
    return [], None, errors


# ────────────────────────────── ECOS ──────────────────────────────

def ecos_window(cycle: str, n_rows: int, now: datetime) -> tuple[str, str]:
    """ECOS 조회 시작·끝 날짜. sample 은 '시작일부터 최대 10행'이므로 최근 구간만 잡는다.

    - M: 끝=이번 달 YYYYMM, 시작=(n_rows-1)개월 전 YYYYMM → 최대 n_rows행.
    - D: 끝=오늘 YYYYMMDD, 시작=오늘-(n_rows*1.3)일 → 영업일 기준 최대 n_rows행 이하.
      (기준금리 D 처럼 주 7일 모두 행이 있는 계열은 쓰지 않는다 — M 주기 사용)
    """
    today = now.astimezone(KST).date() if now.tzinfo is not None else now.date()
    if cycle == "M":
        y, m = today.year, today.month
        total = y * 12 + (m - 1) - (max(1, int(n_rows)) - 1)
        sy, sm0 = divmod(total, 12)
        return f"{sy:04d}{sm0 + 1:02d}", f"{today.year:04d}{today.month:02d}"
    span = max(1, int(n_rows * 1.3))
    start = today - timedelta(days=span)
    return start.strftime("%Y%m%d"), today.strftime("%Y%m%d")


def parse_ecos_payload(payload: Any) -> tuple[str, str, list[dict[str, Any]]]:
    """ECOS StatisticSearch 응답 → (status_code, message, rows). 정상이면 status '000'."""
    if not isinstance(payload, dict):
        return "parse_error", "응답이 JSON 객체가 아님", []
    result = payload.get("RESULT")
    if isinstance(result, dict):
        return str(result.get("CODE") or ""), str(result.get("MESSAGE") or ""), []
    ss = payload.get("StatisticSearch")
    if isinstance(ss, dict):
        rows = ss.get("row")
        if rows is None:
            return "INFO-200", "해당하는 데이터가 없습니다.", []
        if not isinstance(rows, list):
            return "parse_error", "row 형식 오류", []
        return "000", "OK", [r for r in rows if isinstance(r, dict)]
    return "parse_error", "StatisticSearch/RESULT 키 없음", []


def parse_ecos_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """ECOS row[] → [{date, value, unit_name, item_name}] 오름차순. DATA_VALUE 비수치 제외."""
    out: list[dict[str, Any]] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d = str(r.get("TIME") or "").strip()
        v = _num_or_none(r.get("DATA_VALUE"))
        if not d or v is None:
            continue
        unit_name = r.get("UNIT_NAME")
        item_name = r.get("ITEM_NAME1")
        out.append({
            "date": d,
            "value": v,
            "unit_name": str(unit_name).strip() if unit_name is not None else None,
            "item_name": str(item_name).strip() if item_name is not None else None,
        })
    out.sort(key=lambda o: o["date"])
    return out


def _ecos_request(
    key: str,
    cfg: dict[str, str],
    n_rows: int,
    now: datetime,
    timeout: float,
) -> tuple[str, str, list[dict[str, Any]]]:
    start_date, end_date = ecos_window(cfg.get("cycle", "D"), n_rows, now)
    url = ECOS_API_URL.format(
        key=key,
        start=1,
        end=n_rows,
        stat_code=cfg["stat_code"],
        cycle=cfg.get("cycle", "D"),
        start_date=start_date,
        end_date=end_date,
        item_code=cfg["item_code"],
    )
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
        payload = resp.json()
    except Exception as e:  # noqa: BLE001
        return "http_error", type(e).__name__, []
    return parse_ecos_payload(payload)


def _ecos_error_text(stat_code: str, code: str, message: str) -> str:
    if code == "http_error":
        return f"ECOS {stat_code}: 요청 실패({_short_msg(message, 40)}) — 이전 값 유지"
    hint = ECOS_ERROR_HINTS.get(code)
    if hint:
        return f"ECOS {stat_code}: {code} — {hint}"
    return f"ECOS {stat_code}: {code or 'error'} — {_short_msg(message)}"


def fetch_ecos_series(
    cfg: dict[str, str],
    api_key: str = "",
    now: datetime | None = None,
    timeout: float = DEFAULT_TIMEOUT_SEC,
) -> tuple[list[dict[str, Any]], str | None, list[str]]:
    """ECOS 계열 1개 → (observations, source_mode, errors).

    - ECOS_API_KEY 있음: 1/100(D)·1/24(M) → mode 'api'.
      인증 실패(INFO-100)면 sample(1/10)로 폴백하고 mode 'sample'.
    - ECOS_API_KEY 없음: sample 키 1/10 → mode 'sample'.
    """
    now = now or now_kst()
    errors: list[str] = []
    cycle = cfg.get("cycle", "D")
    use_key = bool(api_key)
    key = api_key if use_key else ECOS_SAMPLE_KEY
    n_rows = ECOS_KEY_ROWS.get(cycle, ECOS_KEY_ROWS["D"]) if use_key else ECOS_SAMPLE_MAX_ROWS
    mode = "api" if use_key else "sample"

    code, message, rows = _ecos_request(key, cfg, n_rows, now, timeout)

    if use_key and code == "INFO-100":
        errors.append(f"ECOS {cfg['stat_code']}: ECOS_API_KEY 인증 실패(INFO-100) — sample 폴백")
        key, n_rows, mode = ECOS_SAMPLE_KEY, ECOS_SAMPLE_MAX_ROWS, "sample"
        code, message, rows = _ecos_request(key, cfg, n_rows, now, timeout)

    if code != "000":
        errors.append(_ecos_error_text(cfg["stat_code"], code, message))
        return [], None, errors

    obs = parse_ecos_rows(rows)
    if not obs:
        errors.append(f"ECOS {cfg['stat_code']}: 유효 관측치 없음")
        return [], None, errors
    return obs, mode, errors


# ────────────────────────────── YoY · 엔트리 구성 ──────────────────────────────

def _prev_year_date(d: str) -> str | None:
    s = str(d or "").strip()
    try:
        if len(s) == 8 and s.isdigit():  # YYYYMMDD
            return f"{int(s[:4]) - 1:04d}{s[4:]}"
        if len(s) == 6 and s.isdigit():  # YYYYMM
            return f"{int(s[:4]) - 1:04d}{s[4:]}"
        if len(s) == 10 and s[4] == "-" and s[7] == "-":  # YYYY-MM-DD
            return f"{int(s[:4]) - 1:04d}{s[4:]}"
    except ValueError:
        return None
    return None


def compute_yoy_monthly(obs: list[dict[str, Any]]) -> tuple[float | None, str | None]:
    """월 관측치(오름차순)의 전년동월 대비 YoY(%). (값, note) 반환.

    - 관측치가 13개 미만이면 계산하지 않고 note.
    - 전년동월 행의 unit_name 이 최신 행과 다르면(예: CPI 기준연도 개편 2020=100→2025=100)
      계산하지 않고 note.
    """
    n = len(obs)
    if n < 13:
        return None, f"월 관측치 {n}건(13개월 미만) — 전년동월 YoY 계산 불가(ECOS_API_KEY 등록 시 24개월 수신)"
    latest = obs[-1]
    prev_date = _prev_year_date(str(latest.get("date") or ""))
    prev = next((o for o in obs if str(o.get("date")) == prev_date), None) if prev_date else None
    if prev is None:
        return None, "전년동월 관측치 없음 — YoY 계산 불가"
    lu, pu = latest.get("unit_name"), prev.get("unit_name")
    if lu != pu:
        return None, f"단위 불일치(전년동월 {pu or '없음'} → 최신 {lu or '없음'}) — YoY 계산 불가"
    base = _num_or_none(prev.get("value"))
    last = _num_or_none(latest.get("value"))
    if base is None or last is None or base == 0:
        return None, "전년동월 값이 0 또는 비수치 — YoY 계산 불가"
    return round((last / base - 1.0) * 100.0, 2), None


def _history(obs: list[dict[str, Any]], cycle: str) -> list[dict[str, Any]]:
    n = MONTHLY_HISTORY_LEN if cycle == "M" else DEFAULT_HISTORY_LEN
    tail = obs[-n:]
    return [{"date": str(o["date"]), "value": _num_or_none(o.get("value"))} for o in tail]


def _fresh_entry(
    *,
    sid: str,
    name: str,
    obs: list[dict[str, Any]],
    unit: str,
    cycle: str,
    source: str,
    source_mode: str,
    unit_name: str | None = None,
) -> dict[str, Any]:
    latest = obs[-1]
    entry: dict[str, Any] = {
        "id": sid,
        "name": name,
        "value": _num_or_none(latest.get("value")),
        "date": str(latest.get("date")),
        "unit": unit_name or unit,
        "frequency": "monthly" if cycle == "M" else "daily",
        "source": source,
        "source_mode": source_mode,
        "stale": False,
        "preserved": False,
        "history": _history(obs, cycle),
    }
    if unit_name is not None:
        entry["unit_name"] = unit_name
    return entry


def _empty_entry(*, sid: str, name: str, unit: str, cycle: str, source: str) -> dict[str, Any]:
    return {
        "id": sid,
        "name": name,
        "value": None,
        "date": None,
        "unit": unit,
        "frequency": "monthly" if cycle == "M" else "daily",
        "source": source,
        "source_mode": "unavailable",
        "stale": True,
        "preserved": False,
        "history": [],
    }


def _preserved_entry(prev: dict[str, Any]) -> dict[str, Any]:
    entry = copy.deepcopy(prev)
    entry["source_mode"] = "preserved"
    entry["stale"] = True
    entry["preserved"] = True
    return entry


def _aggregate_mode(fresh_modes: set[str], preserved: int, total: int, *, primary: str, secondary: str) -> str:
    """fred: api > csv_fallback, ecos: api > sample. 신규 0건이면 preserved/unavailable."""
    if fresh_modes:
        if primary in fresh_modes:
            return primary
        return secondary
    if preserved > 0:
        return "preserved"
    return "unavailable"


def compute_spreads(us: dict[str, Any], kr: dict[str, Any]) -> dict[str, float | None]:
    dff = _num_or_none((us.get("DFF") or {}).get("value")) if isinstance(us.get("DFF"), dict) else None
    base = _num_or_none((kr.get("kr_base_rate") or {}).get("value")) if isinstance(kr.get("kr_base_rate"), dict) else None
    k10 = _num_or_none((kr.get("kr_ktb_10y") or {}).get("value")) if isinstance(kr.get("kr_ktb_10y"), dict) else None
    k3 = _num_or_none((kr.get("kr_ktb_3y") or {}).get("value")) if isinstance(kr.get("kr_ktb_3y"), dict) else None
    return {
        "us_kr_policy_diff_pp": round(dff - base, 2) if dff is not None and base is not None else None,
        "ktb_10y_3y_spread_pp": round(k10 - k3, 3) if k10 is not None and k3 is not None else None,
    }


# ────────────────────────────── 메인 빌드 ──────────────────────────────

def build_macro(
    data_dir: Path,
    *,
    force: bool = False,
    now: datetime | None = None,
    fred_key: str | None = None,
    ecos_key: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    fred_fetch: Callable[..., tuple[list[dict[str, Any]], str | None, list[str]]] | None = None,
    ecos_fetch: Callable[..., tuple[list[dict[str, Any]], str | None, list[str]]] | None = None,
) -> dict[str, Any]:
    now = now or now_kst()
    data_dir = Path(data_dir)
    out_path = data_dir / "macro.json"
    out: dict[str, Any] = {
        "skipped": False, "written": False, "reason": "", "doc": None,
        "fred_mode": "", "ecos_mode": "", "errors": [],
    }

    existing = _read_json(out_path) if out_path.exists() else None
    skip_reason = should_skip(existing, now, force=force)
    if skip_reason:
        logger.info("macro 수집 생략(%s) — 같은 KST 창의 기존 macro.json 유지", skip_reason)
        out["skipped"] = True
        out["reason"] = skip_reason
        out["doc"] = existing
        return out

    fk = (os.environ.get("FRED_API_KEY", "") if fred_key is None else fred_key) or ""
    ek = (os.environ.get("ECOS_API_KEY", "") if ecos_key is None else ecos_key) or ""
    fk, ek = fk.strip(), ek.strip()
    logger.info(
        "macro 수집 시작 — FRED_API_KEY %s, ECOS_API_KEY %s (값은 기록하지 않음)",
        "설정됨" if fk else "미설정(CSV 폴백)",
        "설정됨" if ek else "미설정(sample)",
    )
    fred_fn = fred_fetch or fetch_fred_series
    ecos_fn = ecos_fetch or fetch_ecos_series

    errors: list[str] = []
    prev_us = existing.get("us") if isinstance(existing, dict) and isinstance(existing.get("us"), dict) else {}
    prev_kr = existing.get("kr") if isinstance(existing, dict) and isinstance(existing.get("kr"), dict) else {}

    # 1) FRED 미국 지표 5종
    us: dict[str, Any] = {}
    fred_modes: set[str] = set()
    fred_preserved = 0
    for cfg in FRED_SERIES:
        sid = cfg["id"]
        obs, mode, errs = fred_fn(cfg, fk, now, timeout)
        errors.extend(errs or [])
        if obs and mode:
            entry = _fresh_entry(
                sid=sid, name=cfg["name"], obs=obs, unit=cfg["unit"], cycle=cfg.get("cycle", "D"),
                source="FRED", source_mode=mode,
            )
            if sid == FRED_CPI_ID:
                yoy, note = compute_yoy_monthly(obs)
                entry["yoy_pct"] = yoy
                entry["yoy_note"] = note
            us[sid] = entry
            fred_modes.add(mode)
            continue
        prev = prev_us.get(sid)
        if isinstance(prev, dict) and "value" in prev:
            us[sid] = _preserved_entry(prev)
            fred_preserved += 1
            errors.append(f"FRED {sid}: 이전 값 유지(stale)")
        else:
            us[sid] = _empty_entry(sid=sid, name=cfg["name"], unit=cfg["unit"], cycle=cfg.get("cycle", "D"), source="FRED")

    # 2) ECOS 한국 지표 4종
    kr: dict[str, Any] = {}
    ecos_modes: set[str] = set()
    ecos_preserved = 0
    for cfg in ECOS_SERIES:
        keyname = cfg["key"]
        obs, mode, errs = ecos_fn(cfg, ek, now, timeout)
        errors.extend(errs or [])
        if obs and mode:
            unit_name = obs[-1].get("unit_name")
            entry = _fresh_entry(
                sid=keyname, name=cfg["name"], obs=obs, unit=cfg["unit"], cycle=cfg.get("cycle", "D"),
                source="ECOS", source_mode=mode, unit_name=unit_name,
            )
            if keyname == ECOS_CPI_KEY:
                yoy, note = compute_yoy_monthly(obs)
                entry["yoy_pct"] = yoy
                entry["yoy_note"] = note
            kr[keyname] = entry
            ecos_modes.add(mode)
            continue
        prev = prev_kr.get(keyname)
        if isinstance(prev, dict) and "value" in prev:
            kr[keyname] = _preserved_entry(prev)
            ecos_preserved += 1
            errors.append(f"ECOS {cfg['stat_code']}: 이전 값 유지(stale)")
        else:
            kr[keyname] = _empty_entry(sid=keyname, name=cfg["name"], unit=cfg["unit"], cycle=cfg.get("cycle", "D"), source="ECOS")

    fred_mode = _aggregate_mode(fred_modes, fred_preserved, len(FRED_SERIES), primary="api", secondary="csv_fallback")
    ecos_mode = _aggregate_mode(ecos_modes, ecos_preserved, len(ECOS_SERIES), primary="api", secondary="sample")
    spreads = compute_spreads(us, kr)

    # errors 는 짧고 비밀 없는 문자열만, 30개 상한
    clean_errors = [str(e)[:160] for e in errors if str(e).strip()][:30]

    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": now.astimezone(KST).isoformat() if now.tzinfo is not None else now.replace(tzinfo=KST).isoformat(),
        "window": kst_window(now),
        "mode": {"fred": fred_mode, "ecos": ecos_mode},
        "sources": {
            "fred": FRED_SOURCE,
            "ecos": ECOS_SOURCE,
            "fred_url": FRED_HOME,
            "ecos_url": ECOS_HOME,
        },
        "us": us,
        "kr": kr,
        "spreads": spreads,
        "errors": clean_errors,
    }
    out.update({"doc": doc, "fred_mode": fred_mode, "ecos_mode": ecos_mode, "errors": clean_errors})

    if _atomic_write(out_path, doc):
        out["written"] = True
        logger.info(
            "macro.json 생성 완료 (fred=%s, ecos=%s, us=%d, kr=%d, 오류=%d)",
            fred_mode, ecos_mode, len(us), len(kr), len(clean_errors),
        )
    else:
        out["reason"] = "write_failed"
    return out


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Build macro indicators JSON (FRED + ECOS → docs/data/macro.json).")
    ap.add_argument("--dir", default="docs/data", help="스냅샷 디렉터리 (기본: docs/data)")
    ap.add_argument("--force", action="store_true", help="같은 KST 창에 이미 생성됐어도 다시 수집")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SEC, help="요청 타임아웃(초)")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        res = build_macro(data_dir=Path(args.dir), force=bool(args.force), timeout=max(1.0, float(args.timeout)))
        if res.get("skipped"):
            print(f"macro: skipped({res.get('reason')}) — 기존 macro.json 유지")
        elif res.get("written"):
            print(
                f"macro: generated — fred={res.get('fred_mode')} ecos={res.get('ecos_mode')} "
                f"errors={len(res.get('errors') or [])}"
            )
        else:
            print(f"macro: not written ({res.get('reason') or 'unknown'}) — 기존 파일 유지")
    except Exception as e:  # noqa: BLE001
        logger.warning("build_macro 예외 (파이프라인 유지): %s", type(e).__name__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
