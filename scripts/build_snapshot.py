#!/usr/bin/env python3
"""
scripts/build_snapshot.py — GitHub Pages 정적 웹앱용 공개 스냅샷 JSON 빌더.

사용 예시:
    python scripts/build_snapshot.py --out docs/data --max-tickers 35
    python scripts/build_snapshot.py --out docs/data --codes 005930,267260,NVDA,AAPL
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

# 프로젝트 루트를 sys.path에 추가 (직접 실행/모듈 실행 모두 지원)
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.snapshot import build_all_snapshots  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("build_snapshot")


def _write_json_atomic(path: Path, payload: dict, compact: bool = False) -> int:
    """임시 파일에 먼저 기록한 뒤 원자적으로 교체합니다. 생성 바이트 수 반환."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    if compact:
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    else:
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(path)
    return path.stat().st_size


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build L1 public JSON snapshots for GitHub Pages.")
    parser.add_argument("--out", default="docs/data", help="출력 디렉터리 (기본: docs/data)")
    parser.add_argument("--max-tickers", type=int, default=None, help="최대 분석 종목 수 (미지정 시 universe.json의 max_tickers)")
    parser.add_argument("--universe", default="universe.json", help="universe.json 경로 (없으면 레거시 DEFAULT_UNIVERSE)")
    parser.add_argument("--codes", default="", help="쉼표로 구분된 분석 종목 코드 (예: 005930,267260,NVDA)")
    parser.add_argument("--watchlist", default="watchlist.json", help="watchlist.json 경로 (읽기 전용)")
    parser.add_argument("--sim-config", default="sim_config.json", help="모의투자 전략 설정 JSON 경로 (없으면 기본값)")
    parser.add_argument("--orders", default="sim_orders.json", help="수동 주문 큐 JSON 경로 (기본: sim_orders.json)")
    parser.add_argument("--no-orders", action="store_true", help="수동 주문 큐 정산 비활성화 (테스트·비상용)")
    parser.add_argument("--no-cache", action="store_true", help="로컬 시세 파일 캐시 비활성화")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out_dir = Path(args.out)
    watchlist_path = Path(args.watchlist)
    custom_codes = [c.strip() for c in args.codes.split(",") if c.strip()] if args.codes else None
    cache_dir = None if args.no_cache else str(ROOT_DIR / "cache")
    orders_path = None if args.no_orders else Path(args.orders)

    logger.info(
        "스냅샷 빌드 시작 (out=%s, max_tickers=%s, universe=%s, custom_codes=%s, orders=%s)",
        out_dir,
        args.max_tickers if args.max_tickers is not None else "universe.json",
        args.universe,
        custom_codes or "default",
        orders_path or "disabled",
    )

    try:
        payloads, orders_doc = build_all_snapshots(
            out_dir=out_dir,
            watchlist_path=watchlist_path,
            max_tickers=(max(1, args.max_tickers) if args.max_tickers is not None else None),
            custom_codes=custom_codes,
            cache_dir=cache_dir,
            sim_config_path=Path(args.sim_config),
            orders_path=orders_path,
            universe_path=Path(args.universe),
        )
    except RuntimeError as e:
        logger.error("스냅샷 빌드 중단 (직전 파일 유지): %s", e)
        return 0 if (out_dir / "signals.json").exists() else 1
    except Exception as e:
        logger.exception("스냅샷 빌드 중 예기치 못한 오류: %s", e)
        return 1

    extra_files = payloads.pop("__extra_files__", {}) or {}
    written_extra = 0
    for rel_path, data in extra_files.items():
        target = out_dir / rel_path
        _write_json_atomic(target, data, compact=True)
        written_extra += 1
    if written_extra:
        logger.info("상세/차트 파일 %d개 갱신 (detail/*.json, charts/*.json)", written_extra)

    for filename, data in payloads.items():
        # charts.json·signals.json은 200KB 상한 여유 확보를 위해 콤팩트 포맷 사용
        compact = filename in ("charts.json", "signals.json")
        size = _write_json_atomic(out_dir / filename, data, compact=compact)
        # 혹시 다른 파일도 180KB를 넘으면 콤팩트 포맷으로 자동 전환
        if not compact and size > 180 * 1024:
            size = _write_json_atomic(out_dir / filename, data, compact=True)
        logger.info("생성 완료: %s (%.1f KB)", out_dir / filename, size / 1024.0)

    if orders_doc is not None and orders_path is not None:
        size = _write_json_atomic(orders_path, orders_doc, compact=False)
        logger.info("주문 큐 마킹 완료: %s (%.1f KB)", orders_path, size / 1024.0)

    counts = payloads["meta.json"].get("counts", {})
    logger.info(
        "빌드 성공 — 종목 %d개, 감시 %d개, 지수 %d개, 모의보유 %d개, 몬테카를로 %d종목, RSI-2 신호 %d종목, queue pending %d",
        counts.get("signals", 0),
        counts.get("watchlist", 0),
        counts.get("indices", 0),
        counts.get("sim_positions", 0),
        counts.get("montecarlo", 0),
        counts.get("rsi2_signals", 0),
        counts.get("sim_orders_pending", 0),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
