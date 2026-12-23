#!/usr/bin/env python3
"""
scripts/build_investor_flow.py — 네이버 금융 투자자 매매동향 수집기 (docs/data/investor_flow.json).

- 1일 1회 멱등: 기존 investor_flow.json 의 bizdate 가 오늘(KST)이거나 이미 끝난 마지막 거래일이면
  네트워크 호출 0건으로 건너뛴다(`--force` 로 강제 가능).
- 네트워크 오류·응답 변경 시 예외를 전파하지 않고 경고 로그 + 기존 캐시 유지(항상 exit 0).
- 사용 예:
    python scripts/build_investor_flow.py --out docs/data/investor_flow.json
    python scripts/build_investor_flow.py --dir docs/data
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

from core import investor_flow as invflow  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("build_investor_flow")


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


def build_investor_flow(
    out_path: Path,
    watchlist_path: Path,
    force: bool = False,
    sleep_sec: float = invflow.DEFAULT_SLEEP_SEC,
    max_stocks: int | None = None,
    holidays_path: Path | None = invflow.HOLIDAYS_PATH,
) -> dict:
    out: dict = {"written": False, "skipped": False, "success": 0, "failed": [], "reason": ""}
    wl_doc = _read_json(watchlist_path) if watchlist_path.exists() else None
    wl_items = (wl_doc or {}).get("watchlist") if isinstance(wl_doc, dict) else None
    if not wl_items:
        alt = _read_json(Path("docs/data/signals.json"))
        wl_items = (alt or {}).get("watchlist") or []
    if not wl_items:
        logger.warning("watchlist 를 읽지 못해 수급 수집을 건너뜁니다: %s", watchlist_path)
        out["reason"] = "no_watchlist"
        return out

    existing_doc = _read_json(out_path) if out_path.exists() else None
    res = invflow.collect_investor_flow(
        watchlist_items=wl_items,
        existing_doc=existing_doc,
        holidays_path=holidays_path,
        force=force,
        sleep_sec=sleep_sec,
        max_stocks=max_stocks,
    )
    out["skipped"] = bool(res.get("skipped"))
    out["success"] = int(res.get("success") or 0)
    out["failed"] = list(res.get("failed") or [])
    out["reason"] = str(res.get("reason") or "")

    doc = res.get("doc")
    if res.get("skipped"):
        logger.info("investor_flow 수집 생략(%s) — 기존 캐시 유지", out["reason"])
        return out
    if not isinstance(doc, dict):
        logger.warning("investor_flow 수집 실패(%s) — 기존 investor_flow.json 유지", out["reason"] or "unknown")
        return out
    try:
        _atomic_write(out_path, doc)
        out["written"] = True
        logger.info(
            "investor_flow.json 생성 완료 (bizdate=%s, 종목=%d, 성공=%d, 실패=%s)",
            doc.get("bizdate"),
            len(doc.get("items") or {}),
            out["success"],
            out["failed"] or "없음",
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("investor_flow.json 쓰기 실패 (기존 파일 유지): %s", e)
    return out


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Build Naver Finance investor flow JSON (docs/data/investor_flow.json).")
    ap.add_argument("--dir", default="docs/data", help="스냅샷 디렉터리 (기본: docs/data)")
    ap.add_argument("--out", default=None, help="출력 파일 경로 (기본: <dir>/investor_flow.json)")
    ap.add_argument("--watchlist", default="watchlist.json", help="watchlist.json 경로")
    ap.add_argument("--force", action="store_true", help="오늘 이미 수집했어도 다시 수집")
    ap.add_argument("--sleep", type=float, default=invflow.DEFAULT_SLEEP_SEC, help="종목 간 sleep(초)")
    ap.add_argument("--max-stocks", type=int, default=None, help="최대 수집 종목 수 (디버그용)")
    ap.add_argument("--holidays", default=str(invflow.HOLIDAYS_PATH), help="KRX 휴장일 JSON")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        out_path = Path(args.out) if args.out else Path(args.dir) / "investor_flow.json"
        build_investor_flow(
            out_path=out_path,
            watchlist_path=_resolve(args.watchlist),
            force=args.force,
            sleep_sec=max(0.0, args.sleep),
            max_stocks=args.max_stocks,
            holidays_path=_resolve(args.holidays),
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("build_investor_flow 예외 (파이프라인 유지): %s", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
