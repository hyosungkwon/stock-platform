#!/usr/bin/env python3
"""
scripts/build_dart_disclosures.py — Open DART 공시 수집기 (docs/data/dart_disclosures.json).

- DART_API_KEY 미설정 시: 경고 로그 후 네트워크 호출 0건 · 기존 JSON 유지 · exit 0.
- status "020"(일일 요청 한도 20,000건 초과)이면 남은 호출 즉시 중단 · 직전 캐시 유지 · exit 0.
- 사용 예:
    python scripts/build_dart_disclosures.py --out docs/data/dart_disclosures.json
    python scripts/build_dart_disclosures.py --dir docs/data --max-dart-calls 16
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core import dart  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("build_dart_disclosures")


def _resolve(path_str: str) -> Path:
    p = Path(path_str)
    if p.is_absolute() or p.exists():
        return p
    alt = ROOT_DIR / p
    return alt if alt.exists() else p


def _read_json(path: Path) -> dict | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _atomic_write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def build_dart_disclosures(
    out_path: Path,
    watchlist_path: Path,
    max_calls: int = dart.DEFAULT_MAX_CALLS,
    sleep_sec: float = dart.DEFAULT_SLEEP_SEC,
    force_corp_refresh: bool = False,
    corp_cache_path: Path = dart.DEFAULT_CORP_CACHE,
    lookback_days: int = dart.DISCLOSURE_LOOKBACK_DAYS,
    max_per_stock: int = dart.MAX_DISCLOSURES_PER_STOCK,
    api_key: str | None = None,
) -> dict:
    out: dict = {"written": False, "status": "", "calls": 0, "skipped": []}
    wl_doc = _read_json(watchlist_path) if watchlist_path.exists() else None
    wl_items = (wl_doc or {}).get("watchlist") if isinstance(wl_doc, dict) else None
    if not wl_items:
        logger.warning("watchlist 를 읽지 못해 DART 공시 수집을 건너뜁니다: %s", watchlist_path)
        out["status"] = "no_watchlist"
        return out

    res = dart.collect_dart_disclosures(
        watchlist_items=wl_items,
        api_key=api_key,
        corp_cache_path=corp_cache_path,
        max_calls=max_calls,
        sleep_sec=sleep_sec,
        force_corp_refresh=force_corp_refresh,
        lookback_days=lookback_days,
        max_per_stock=max_per_stock,
    )
    out["status"] = str(res.get("status") or "")
    out["calls"] = int(res.get("calls") or 0)
    out["skipped"] = list(res.get("skipped") or [])
    doc = res.get("doc")
    if not isinstance(doc, dict):
        logger.warning("DART 공시 수집 결과 없음(%s) — 기존 dart_disclosures.json 유지", out["status"])
        return out
    try:
        _atomic_write(out_path, doc)
        out["written"] = True
        total = sum(len((v or {}).get("disclosures") or []) for v in (doc.get("items") or {}).values())
        logger.info(
            "dart_disclosures.json 생성 완료 (종목=%d, 공시=%d건, calls=%d, status=%s)",
            len(doc.get("items") or {}),
            total,
            out["calls"],
            out["status"],
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("dart_disclosures.json 쓰기 실패 (기존 파일 유지): %s", e)
    return out


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Build Open DART disclosures JSON (docs/data/dart_disclosures.json).")
    ap.add_argument("--dir", default="docs/data", help="스냅샷 디렉터리 (기본: docs/data)")
    ap.add_argument("--out", default=None, help="출력 파일 경로 (기본: <dir>/dart_disclosures.json)")
    ap.add_argument("--watchlist", default="watchlist.json", help="watchlist.json 경로")
    ap.add_argument("--corp-cache", default=str(dart.DEFAULT_CORP_CACHE), help="corpCode 매핑 캐시 경로")
    ap.add_argument("--max-dart-calls", type=int, default=dart.DEFAULT_MAX_CALLS, help="이번 실행 DART 호출 상한")
    ap.add_argument("--sleep", type=float, default=dart.DEFAULT_SLEEP_SEC, help="종목 간 sleep(초)")
    ap.add_argument("--lookback-days", type=int, default=dart.DISCLOSURE_LOOKBACK_DAYS, help="조회 기간(일)")
    ap.add_argument("--max-per-stock", type=int, default=dart.MAX_DISCLOSURES_PER_STOCK, help="종목당 최근 공시 수")
    ap.add_argument("--force-corp-refresh", action="store_true", help="corpCode 매핑 캐시 무시하고 재다운로드")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        out_path = Path(args.out) if args.out else Path(args.dir) / "dart_disclosures.json"
        build_dart_disclosures(
            out_path=out_path,
            watchlist_path=_resolve(args.watchlist),
            max_calls=max(0, args.max_dart_calls),
            sleep_sec=max(0.0, args.sleep),
            force_corp_refresh=args.force_corp_refresh,
            corp_cache_path=Path(args.corp_cache),
            lookback_days=args.lookback_days,
            max_per_stock=args.max_per_stock,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("build_dart_disclosures 예외 (파이프라인 유지): %s", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
