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

# 수급 수집 대상: 감시 종목 + 국내 점수 상위 N종목(합집합, 최대 ~52콜/일)
invflow_TOP_N_DEFAULT = 30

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


def select_flow_targets(
    wl_items: list[dict],
    signals_doc: dict | None,
    top_n: int = invflow_TOP_N_DEFAULT,
) -> list[dict]:
    """수급 수집 대상 = 감시(watchlist) 종목 ∪ 국내 점수 상위 top_n 종목.

    P2(2026-12-31): 예전에는 감시 종목만 수집해 감시 밖 후보(추천 TOP 3 후보)의 수급 보정이
    비어 있었다. 네이버 내부 API 1회 호출/종목 · 0.3s 간격이라 국내 상위 30 + 감시면
    최대 ~50콜(약 15~25초)로 안전하고, 하루 1회(장 마감 후)만 돈다(멱등 캐시).
    """
    def _is_domestic_code(code: str) -> bool:
        return len(code) == 6 and code.isdigit()

    out: list[dict] = []
    seen: set[str] = set()
    for w in wl_items or []:
        if not isinstance(w, dict):
            continue
        code = str(w.get("code") or "").strip()
        if not code or code in seen or not _is_domestic_code(code):
            continue
        seen.add(code)
        out.append({"code": code, "name": w.get("name") or code})

    kr_signals = [
        s for s in ((signals_doc or {}).get("signals") or [])
        if isinstance(s, dict)
        and str(s.get("market") or "").upper() == "KR"
        and _is_domestic_code(str(s.get("code") or "").strip())
    ]
    kr_signals.sort(
        key=lambda s: (float(s.get("composite") or 0.0), int(s.get("final_score") or 0)),
        reverse=True,
    )
    added = 0
    for s in kr_signals:
        if added >= max(0, int(top_n)):
            break
        code = str(s.get("code") or "").strip()
        if code in seen:
            continue
        seen.add(code)
        out.append({"code": code, "name": s.get("name") or code})
        added += 1
    return out


def build_investor_flow(
    out_path: Path,
    watchlist_path: Path,
    force: bool = False,
    sleep_sec: float = invflow.DEFAULT_SLEEP_SEC,
    max_stocks: int | None = None,
    holidays_path: Path | None = invflow.HOLIDAYS_PATH,
    signals_path: Path | None = None,
    top_n: int = invflow_TOP_N_DEFAULT,
) -> dict:
    out: dict = {"written": False, "skipped": False, "success": 0, "failed": [], "reason": "", "targets": 0}
    wl_doc = _read_json(watchlist_path) if watchlist_path.exists() else None
    wl_items = (wl_doc or {}).get("watchlist") if isinstance(wl_doc, dict) else None
    sig_path = signals_path if signals_path is not None else (out_path.parent / "signals.json")
    signals_doc = _read_json(sig_path) if sig_path.exists() else None
    if not wl_items:
        wl_items = (signals_doc or {}).get("watchlist") or []
    if not wl_items and not signals_doc:
        logger.warning("watchlist·signals 를 읽지 못해 수급 수집을 건너뜁니다: %s", watchlist_path)
        out["reason"] = "no_watchlist"
        return out

    targets = select_flow_targets(wl_items or [], signals_doc, top_n=top_n)
    out["targets"] = len(targets)
    if not targets:
        out["reason"] = "no_targets"
        return out

    existing_doc = _read_json(out_path) if out_path.exists() else None
    res = invflow.collect_investor_flow(
        watchlist_items=targets,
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
    ap.add_argument("--signals", default=None, help="signals.json 경로 (기본: <dir>/signals.json)")
    ap.add_argument("--top-n", type=int, default=invflow_TOP_N_DEFAULT, help="감시 외에 추가로 수집할 국내 점수 상위 N종목 (기본 30)")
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
            signals_path=_resolve(args.signals) if args.signals else (out_path.parent / "signals.json"),
            top_n=args.top_n,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("build_investor_flow 예외 (파이프라인 유지): %s", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
