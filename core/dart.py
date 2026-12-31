"""
core/dart.py — Open DART 공시 수집·캐시 (Phase 21 · 쓰론 벤치마킹 1단계, 무료 0원 L1 공개 전용).

- Open DART `GET https://opendart.fss.or.kr/api/list.json` 연동 (DART_API_KEY 환경변수/Secret).
- 키가 없으면 경고 로그만 남기고 네트워크 호출 0건 · 빈 결과 반환 (예외 없음).
- `corpCode.xml` ZIP 파싱은 stdlib `zipfile` + `xml.etree.ElementTree` 만 사용 (신규 의존성 0).
- `last_reprt_at=Y`(정정 전 중복 제거) + `rcept_no` 기준 dedupe.
- 일 20,000건 한도(`status == "020"`)면 `DartQuotaExceeded` 로 즉시 중단 신호를 보내고
  호출부(`collect_dart_disclosures`)는 남은 종목 호출 없이 직전 캐시를 유지한다.

개인 금융 정보(L2) 금지 — 공개 L1 공시 정보만 다룬다.
"""

from __future__ import annotations

import io
import json
import logging
import os
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger(__name__)
KST = timezone(timedelta(hours=9))

DART_API_BASE = "https://opendart.fss.or.kr/api"
DART_LIST_URL = f"{DART_API_BASE}/list.json"
DART_CORPCODE_URL = f"{DART_API_BASE}/corpCode.xml"
DART_VIEWER_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"

# pblntf_ty 는 STRING(1) 단일 코드만 허용 (복수 동시 지정 불가)
VALID_PBLNTF_TY = frozenset("ABCDEFGHIJ")  # A 정기 · B 주요사항 · C 발행 · D 지분 · E 기타 · F 외부감사 · G 펀드 · H 자산유동화 · I 거래소 · J 공정위

CORP_CODE_TTL_DAYS = 30
DEFAULT_CORP_CACHE = Path("config/dart_corp_codes.json")
DISCLOSURE_LOOKBACK_DAYS = 14
MAX_DISCLOSURES_PER_STOCK = 5
DEFAULT_SLEEP_SEC = 0.15
DEFAULT_MAX_CALLS = 16
REQUEST_TIMEOUT_SEC = 20.0


class DartQuotaExceeded(RuntimeError):
    """Open DART 일일 요청 한도 초과(status == "020"). 남은 호출을 즉시 중단한다."""


def now_kst() -> datetime:
    return datetime.now(KST).replace(microsecond=0)


def get_api_key() -> str:
    return os.getenv("DART_API_KEY", "").strip()


def viewer_url(rcept_no: str) -> str:
    return DART_VIEWER_URL.format(rcept_no=rcept_no) if rcept_no else ""


# ────────────────────────────── corp_code 매핑 ──────────────────────────────

def parse_corp_code_xml(xml_bytes: bytes) -> dict[str, dict]:
    """CORPCODE.xml 바이트 → {6자리 stock_code: {corp_code, corp_name, stock_code, modify_date}}."""
    if not xml_bytes:
        return {}
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        logger.warning("corpCode.xml 파싱 실패: %s", e)
        return {}
    items: dict[str, dict] = {}
    for node in root.iter("list"):
        stock_code = (node.findtext("stock_code") or "").strip()
        if len(stock_code) != 6 or not stock_code.isdigit():
            continue
        corp_code = (node.findtext("corp_code") or "").strip()
        if not corp_code:
            continue
        items[stock_code] = {
            "corp_code": corp_code,
            "corp_name": (node.findtext("corp_name") or "").strip(),
            "stock_code": stock_code,
            "modify_date": (node.findtext("modify_date") or "").strip(),
        }
    return items


def parse_corp_code_zip(zip_bytes: bytes) -> dict[str, dict]:
    """corpCode.xml ZIP(바이너리) → stock_code 매핑 dict."""
    if not zip_bytes:
        return {}
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except (zipfile.BadZipFile, OSError) as e:
        logger.warning("corpCode.zip 열기 실패: %s", e)
        return {}
    with zf:
        for name in zf.namelist():
            if name.lower().endswith("corpcode.xml"):
                try:
                    return parse_corp_code_xml(zf.read(name))
                except Exception as e:  # noqa: BLE001
                    logger.warning("corpCode.xml 읽기 실패: %s", e)
                    return {}
    return {}


def load_corp_code_cache(cache_path: Path) -> tuple[dict[str, dict], str | None]:
    try:
        doc = json.loads(Path(cache_path).read_text(encoding="utf-8"))
        items = doc.get("items") if isinstance(doc, dict) else None
        if isinstance(items, dict):
            return items, (doc.get("updated_at") if isinstance(doc.get("updated_at"), str) else None)
    except Exception:  # noqa: BLE001
        pass
    return {}, None


def _cache_is_fresh(updated_iso: str | None, now: datetime, ttl_days: int = CORP_CODE_TTL_DAYS) -> bool:
    if not updated_iso:
        return False
    try:
        dt = datetime.fromisoformat(str(updated_iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return (now - dt) < timedelta(days=ttl_days)
    except Exception:  # noqa: BLE001
        return False


def save_corp_code_cache(cache_path: Path, items: dict[str, dict], now: datetime | None = None) -> bool:
    now = now or now_kst()
    try:
        p = Path(cache_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": 1,
            "generated_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "count": len(items),
            "items": items,
        }
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(p)
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("corp_code 캐시 저장 실패: %s", e)
        return False


def fetch_corp_codes(
    api_key: str | None = None,
    cache_path: Path = DEFAULT_CORP_CACHE,
    now: datetime | None = None,
    force: bool = False,
    timeout: float = REQUEST_TIMEOUT_SEC,
) -> dict[str, dict]:
    """corpCode.xml ZIP 조회 → 6자리 stock_code 매핑. 실패 시 기존 캐시 사용(없으면 {})."""
    now = now or now_kst()
    api_key = (api_key if api_key is not None else get_api_key()).strip()
    cached, updated_at = load_corp_code_cache(cache_path)
    if cached and not force and _cache_is_fresh(updated_at, now):
        return cached
    if not api_key:
        if cached:
            return cached
        return {}
    try:
        resp = requests.get(
            DART_CORPCODE_URL,
            params={"crtfc_key": api_key},
            timeout=timeout,
            headers={"User-Agent": "StockPlatformDart/1.0"},
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("DART corpCode.xml 다운로드 실패 (기존 캐시 유지): %s", e)
        return cached
    if resp.status_code != 200:
        logger.warning("DART corpCode.xml HTTP %s (기존 캐시 유지)", resp.status_code)
        return cached
    mapping = parse_corp_code_zip(resp.content)
    if not mapping:
        logger.warning("DART corpCode.xml 응답에서 매핑을 얻지 못함 (기존 캐시 유지)")
        return cached
    save_corp_code_cache(cache_path, mapping, now=now)
    return mapping


# ────────────────────────────── 공시 목록 ──────────────────────────────

def normalize_disclosure(item: dict) -> dict:
    rcept_no = str(item.get("rcept_no") or "").strip()
    return {
        "rcept_no": rcept_no,
        "report_nm": str(item.get("report_nm") or "").strip(),
        "rcept_dt": str(item.get("rcept_dt") or "").strip(),
        "flr_nm": str(item.get("flr_nm") or "").strip(),
        "corp_name": str(item.get("corp_name") or "").strip(),
        "stock_code": str(item.get("stock_code") or "").strip(),
        "rm": str(item.get("rm") or "").strip(),
        "url": viewer_url(rcept_no),
    }


def dedupe_by_rcept_no(items: list[dict]) -> list[dict]:
    """rcept_no 기준 중복 제거(먼저 나온 순서 유지)."""
    seen: set[str] = set()
    out: list[dict] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        key = str(it.get("rcept_no") or "").strip()
        if key:
            if key in seen:
                continue
            seen.add(key)
        out.append(it)
    return out


def parse_disclosure_list(payload: Any) -> tuple[str, list[dict], str]:
    """list.json 응답 → (status, 정규화+dedupe된 list, message)."""
    if not isinstance(payload, dict):
        return "parse_error", [], "응답이 JSON 객체가 아닙니다"
    status = str(payload.get("status") or "").strip()
    msg = str(payload.get("message") or "").strip()
    if status == "000":
        raw = payload.get("list")
        if not isinstance(raw, list):
            return status, [], msg
        items = [normalize_disclosure(it) for it in raw if isinstance(it, dict)]
        return status, dedupe_by_rcept_no(items), msg
    if status == "013":  # 조회된 데이터 없음
        return status, [], msg
    return status, [], msg


def fetch_disclosures(
    corp_code: str,
    api_key: str,
    bgn_de: str,
    end_de: str,
    pblntf_ty: str = "",
    last_reprt_at: str = "Y",
    page_no: int = 1,
    page_count: int = 100,
    timeout: float = REQUEST_TIMEOUT_SEC,
) -> tuple[str, list[dict], str]:
    """
    단일 corp_code 공시 목록 조회.

    반환: (status, items, message)
    - status == "020"(일일 한도)이면 `DartQuotaExceeded` 예외를 던진다(호출부에서 중단 처리).
    - 그 밖의 오류(HTTP/파싱/키 오류 등)는 경고 로그 후 status 와 빈/부분 결과를 반환한다.
    """
    pblntf_ty = (pblntf_ty or "").strip().upper()
    if pblntf_ty and pblntf_ty not in VALID_PBLNTF_TY:
        raise ValueError(f"pblntf_ty는 A~J 중 단일 코드여야 합니다: {pblntf_ty!r}")
    params: dict[str, Any] = {
        "crtfc_key": api_key,
        "corp_code": str(corp_code).strip(),
        "bgn_de": str(bgn_de),
        "end_de": str(end_de),
        "last_reprt_at": last_reprt_at or "Y",
        "page_no": int(page_no),
        "page_count": min(100, max(1, int(page_count))),
    }
    if pblntf_ty:
        params["pblntf_ty"] = pblntf_ty
    try:
        resp = requests.get(
            DART_LIST_URL,
            params=params,
            timeout=timeout,
            headers={"User-Agent": "StockPlatformDart/1.0"},
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("DART list.json 요청 실패: %s", e)
        return "network_error", [], str(e)
    if resp.status_code != 200:
        logger.warning("DART list.json HTTP %s", resp.status_code)
        return f"http_{resp.status_code}", [], f"HTTP {resp.status_code}"
    try:
        payload = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.warning("DART list.json JSON 파싱 실패: %s", e)
        return "parse_error", [], str(e)

    status, items, msg = parse_disclosure_list(payload)
    if status == "020":
        raise DartQuotaExceeded(msg or "DART 일일 요청 한도 초과")
    if status not in ("000", "013"):
        logger.warning("DART list.json status=%s (%s)", status, msg)
    return status, items, msg


def collect_dart_disclosures(
    watchlist_items: list[dict],
    api_key: str | None = None,
    corp_cache_path: Path = DEFAULT_CORP_CACHE,
    now: datetime | None = None,
    max_calls: int = DEFAULT_MAX_CALLS,
    sleep_sec: float = DEFAULT_SLEEP_SEC,
    force_corp_refresh: bool = False,
    lookback_days: int = DISCLOSURE_LOOKBACK_DAYS,
    max_per_stock: int = MAX_DISCLOSURES_PER_STOCK,
) -> dict:
    """
    watchlist 16종목 공시 수집 → dart_disclosures.json 문서(dict) 반환.

    반환 dict:
      {"doc": dict | None, "status": "ok"|"no_key"|"quota_exceeded"|"no_data"|"error",
       "calls": int, "skipped": [codes], "aborted": bool}
    doc 은 status "ok"/"partial" 일 때만 비-None (호출부는 None이면 기존 JSON 유지).
    """
    now = now or now_kst()
    api_key = (api_key if api_key is not None else get_api_key()) or ""
    api_key = api_key.strip()
    result: dict[str, Any] = {"doc": None, "status": "ok", "calls": 0, "skipped": [], "aborted": False}
    if not api_key:
        logger.warning("DART_API_KEY 미설정 — DART 공시 수집을 건너뜁니다(네트워크 호출 0건, 기존 캐시 유지).")
        result["status"] = "no_key"
        return result

    corp_map = fetch_corp_codes(api_key=api_key, cache_path=corp_cache_path, now=now, force=force_corp_refresh)
    if not corp_map:
        logger.warning("DART corp_code 매핑 없음 — 공시 수집을 건너뜁니다(기존 캐시 유지).")
        result["status"] = "no_data"
        return result

    end_de = now.strftime("%Y%m%d")
    bgn_de = (now.date() - timedelta(days=max(1, lookback_days))).strftime("%Y%m%d")
    items: dict[str, dict] = {}
    calls = 0
    should_stop = False
    status_any_fail = False
    now_iso = now.isoformat()

    for w in watchlist_items or []:
        if not isinstance(w, dict):
            continue
        code = str(w.get("code") or "").strip()
        if not code:
            continue
        mapped = corp_map.get(code)
        if not mapped:
            logger.warning("DART corp_code 매핑에 없는 종목 — 건너뜀: %s (%s)", code, w.get("name", ""))
            result["skipped"].append(code)
            continue
        if calls >= max(0, int(max_calls)):
            logger.info("DART 호출 상한(--max-dart-calls=%s) 도달 — 남은 종목 건너뜀", max_calls)
            break
        if calls > 0 and sleep_sec > 0:
            time.sleep(sleep_sec)
        calls += 1
        try:
            status, disclosures, msg = fetch_disclosures(
                corp_code=mapped["corp_code"],
                api_key=api_key,
                bgn_de=bgn_de,
                end_de=end_de,
                last_reprt_at="Y",
                page_count=100,
            )
        except DartQuotaExceeded as e:
            logger.warning("DART 일일 한도 초과(status 020) — 남은 호출 즉시 중단, 직전 캐시 유지: %s", e)
            should_stop = True
            result["aborted"] = True
            break
        if status == "013":
            disclosures = []
        elif status != "000":
            status_any_fail = True
            disclosures = []
        # 최신순(rcept_dt/rcept_no 내림차순) 상위 N건
        disclosures = sorted(
            disclosures,
            key=lambda d: (str(d.get("rcept_dt") or ""), str(d.get("rcept_no") or "")),
            reverse=True,
        )[: max(0, int(max_per_stock))]
        items[code] = {
            "code": code,
            "name": str(w.get("name") or mapped.get("corp_name") or code),
            "corp_code": mapped["corp_code"],
            "disclosures": disclosures,
            "fetched_at": now_iso,
        }

    result["calls"] = calls
    if should_stop:
        result["status"] = "quota_exceeded"
        result["doc"] = None
        return result
    if not items:
        result["status"] = "no_data"
        return result

    doc = {
        "schema": 1,
        "generated_at": now_iso,
        "bizdate": end_de,
        "source": "opendart_list",
        "status": "partial" if status_any_fail else "ok",
        "calls": calls,
        "items": items,
    }
    result["doc"] = doc
    result["status"] = doc["status"]
    return result

# ────────────────────── 공시 이벤트 키워드 분류 (P2 · 추천 엔진 v2) ──────────────────────
# 공시 제목(report_nm)에 아래 키워드가 있으면 긍정(+3)/부정(−5) 보정 대상으로 본다.
# (사전은 여기 한 곳에 두고 core/factors.py·scripts/build_snapshot.py 가 같은 것을 쓴다)
POSITIVE_EVENT_KEYWORDS: tuple[str, ...] = (
    "공급계약",
    "수주",
    "자사주",
    "자기주식취득",
    "자기주식 소각",
    "자기주식소각",
    "흑자전환",
    "실적개선",
    "영업이익 증가",
    "매출액 증가",
    "무상증자",
    "현금배당",
    "배당결정",
    "기술이전",
    "임상",
    "품목허가",
    "사업제휴",
)
NEGATIVE_EVENT_KEYWORDS: tuple[str, ...] = (
    "유상증자",
    "전환사채",
    "신주인수권부사채",
    "교환사채",
    "자기주식처분",
    "자기주식 처분",
    "자기주식처분결과",
    "횡령",
    "배임",
    "영업정지",
    "영업 정지",
    "감사의견 거절",
    "감사의견 비적정",
    "의견거절",
    "관리종목",
    "불성실공시",
    "상장폐지",
    "부도",
    "채무보증",
    "금전대여",
    "대여금",
    "최대주주 변경",
    "대표이사 변경",
    "소송",
    "압수수색",
    "조사 착수",
)


def classify_disclosure_title(report_nm: str) -> str:
    """공시 제목 1건 → 'positive' | 'negative' | '' (부정 키워드 우선)."""
    title = str(report_nm or "")
    if not title:
        return ""
    if any(k in title for k in NEGATIVE_EVENT_KEYWORDS):
        return "negative"
    if any(k in title for k in POSITIVE_EVENT_KEYWORDS):
        return "positive"
    return ""


def classify_recent_disclosures(
    disclosures: list[dict] | None,
    today: str,
    max_age_days: int = 3,
) -> dict[str, list[str]]:
    """최근 max_age_days(달력일) 안 공시 제목만 골라 긍정/부정 이벤트로 분류.

    반환: {"positive": [report_nm...], "negative": [report_nm...]} (같은 제목 중복 제거).
    today: 'YYYY-MM-DD'. rcept_dt 'YYYYMMDD' 변환 실패한 항목은 무시한다(보수적).
    """
    out: dict[str, list[str]] = {"positive": [], "negative": []}
    if not disclosures or not today:
        return out
    try:
        base = datetime.strptime(str(today)[:10], "%Y-%m-%d").date()
    except ValueError:
        return out
    seen: set[str] = set()
    for d in disclosures:
        if not isinstance(d, dict):
            continue
        raw_dt = str(d.get("rcept_dt") or "").strip()
        if len(raw_dt) != 8 or not raw_dt.isdigit():
            continue
        try:
            dt = datetime.strptime(raw_dt, "%Y%m%d").date()
        except ValueError:
            continue
        age = (base - dt).days
        if age < 0 or age > int(max_age_days):
            continue
        nm = str(d.get("report_nm") or "").strip()
        if not nm or nm in seen:
            continue
        seen.add(nm)
        pol = classify_disclosure_title(nm)
        if pol in ("positive", "negative"):
            out[pol].append(nm)
    return out
