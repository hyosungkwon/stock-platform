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

FUTURE_2035_FILENAME = "future_2035.json"
FUTURE_2035_CHIP_LABEL = "미래 산업 2035"


def build_future_2035_payload(global_watchlist_path: Path) -> dict | None:
    """global_watchlist.json → docs/data/future_2035.json (「미래 산업 2035」 필터용 공개 페이로드).

    - 활성 목록(tickers): 유니버스에 들어가 있고 통화가 JPY가 아닌 종목.
    - 대기 목록(pending): 그 외(예: 일본 6324.T — 엔화 표시 지원 전).
    - global_watchlist.json 이 없거나 읽을 수 없으면 None 을 돌려주고 빌드는 계속한다
      (직전 future_2035.json 유지, 프론트는 파일이 없으면 칩을 숨김).
    """
    try:
        if not global_watchlist_path.exists():
            logger.info("global_watchlist.json 없음 — %s 갱신 생략(직전 파일 유지): %s", FUTURE_2035_FILENAME, global_watchlist_path)
            return None
        doc = json.loads(global_watchlist_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning("global_watchlist.json 읽기 실패 — %s 생략: %s", FUTURE_2035_FILENAME, e)
        return None

    items = doc.get("tickers") if isinstance(doc, dict) else None
    if not isinstance(items, list) or not items:
        logger.warning("global_watchlist.json 에 tickers 가 없습니다 — %s 생략", FUTURE_2035_FILENAME)
        return None

    active: list[dict] = []
    pending: list[dict] = []
    for it in items:
        if not isinstance(it, dict) or not it.get("symbol"):
            continue
        base = {
            "symbol": str(it.get("symbol")),
            "code": str(it.get("code") or it.get("symbol")),
            "name_ko": str(it.get("name_ko") or it.get("name_en") or it.get("symbol")),
            "name_en": str(it.get("name_en") or ""),
            "market": str(it.get("market") or ""),
            "currency": str(it.get("currency") or ""),
            "category": str(it.get("category") or ""),
            "role": str(it.get("role") or ""),
        }
        if it.get("in_universe") is True and base["currency"] != "JPY":
            active.append(base)
        else:
            base["reason"] = str(it.get("reason") or it.get("note") or "not in universe")
            pending.append(base)

    counts_in = doc.get("counts") if isinstance(doc.get("counts"), dict) else {}
    total_raw = counts_in.get("total")
    total = int(total_raw) if isinstance(total_raw, (int, float)) and not isinstance(total_raw, bool) else len(active) + len(pending)
    by_market_in = counts_in.get("by_market") if isinstance(counts_in.get("by_market"), dict) else {}
    by_market = {
        str(k): int(v)
        for k, v in by_market_in.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    }

    if pending:
        first = pending[0]
        if len(pending) == 1:
            note = f"일본 {first['symbol']}({first['name_ko']})는 엔화 표시 지원 전 1종 제외 ·\u00a0{len(active)}/{total}\u00a0표시"
        else:
            names = ", ".join(f"{p['symbol']} {p['name_ko']}".strip() for p in pending)
            note = f"{names} — 엔화 표시 지원 전 {len(pending)}종 제외 ·\u00a0{len(active)}/{total}\u00a0표시"
    else:
        note = f"미래 산업 2035 후보 {len(active)}종목"

    return {
        "schema": 1,
        "theme": str(doc.get("theme") or "future_2035"),
        "chip_label": FUTURE_2035_CHIP_LABEL,
        "title": str(doc.get("title") or "미래 산업 지도 2035"),
        "updated_at": doc.get("updated_at"),
        "counts": {
            "total": total,
            "active": len(active),
            "pending": len(pending),
            "by_market": by_market,
        },
        "tickers": active,
        "pending": pending,
        "note": note,
    }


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
    parser.add_argument("--global-watchlist", default="global_watchlist.json", help="global_watchlist.json 경로 (future_2035.json 원본, 없으면 생략)")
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

    future_payload = build_future_2035_payload(Path(args.global_watchlist))
    if future_payload is not None:
        payloads[FUTURE_2035_FILENAME] = future_payload
        meta_payload = payloads.get("meta.json")
        if isinstance(meta_payload, dict):
            files = meta_payload.setdefault("files", [])
            if isinstance(files, list) and FUTURE_2035_FILENAME not in files:
                files.append(FUTURE_2035_FILENAME)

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
        # (future_2035.json 등 나머지는 들여쓰기 포맷)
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
