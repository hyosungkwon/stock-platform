#!/usr/bin/env python3
"""
scripts/validate_orders.py — 저장소 루트 sim_orders.json 주문 큐 스키마 · L2 가드 검증기.

사용 예시:
    python scripts/validate_orders.py --path sim_orders.json

특징:
  - 파일이 없거나 주문이 0건이면 경고만 출력하고 exit 0 (CI를 막지 않음)
  - schema / 필수 키 / ID 유일성 / MAX_ORDERS(200) / L2 개인 계좌 키 누출 검증
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.orders import (  # noqa: E402
    CODE_RE,
    ID_RE,
    MAX_ORDERS,
    ORDER_SCHEMA,
    VALID_ACTIONS,
    VALID_SOURCES,
)

FORBIDDEN_ORDER_L2_KEYS = frozenset({
    "account",
    "account_no",
    "account_number",
    "account_id",
    "real_portfolio",
    "value_krw",
    "cost_krw",
    "total_krw",
    "jeonse_deposit",
    "savings",
    "cash",
})


def _check_l2_recursive(obj: Any, path: str, errors: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            cur = f"{path}.{k}" if path else str(k)
            if str(k).lower() in FORBIDDEN_ORDER_L2_KEYS:
                errors.append(f"L2 금지 키 발견: '{cur}'")
            _check_l2_recursive(v, cur, errors)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _check_l2_recursive(item, f"{path}[{i}]", errors)
    elif isinstance(obj, float) and not math.isfinite(obj):
        errors.append(f"NaN/Inf 수치 발견: '{path}'")


def validate_orders_doc(doc: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(doc, dict):
        return ["최상위 구조는 JSON 객체(dict)여야 합니다."]
    if doc.get("schema") != ORDER_SCHEMA:
        errors.append(f"schema는 {ORDER_SCHEMA}이어야 합니다 (현재: {doc.get('schema')!r}).")
    orders = doc.get("orders")
    if not isinstance(orders, list):
        errors.append("orders는 list여야 합니다.")
        return errors
    if len(orders) > MAX_ORDERS:
        errors.append(f"orders 길이 초과: {len(orders)} > {MAX_ORDERS}")

    _check_l2_recursive(doc, "", errors)

    seen_ids: set[str] = set()
    for i, item in enumerate(orders):
        label = f"orders[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        oid = item.get("id")
        if not isinstance(oid, str) or not ID_RE.fullmatch(oid):
            errors.append(f"{label}.id 형식 오류: {oid!r}")
        elif oid in seen_ids:
            errors.append(f"{label}.id 중복: {oid}")
        else:
            seen_ids.add(oid)

        if not isinstance(item.get("ts"), str) or not item["ts"].strip():
            errors.append(f"{label}.ts 누락")

        action = str(item.get("action", "")).upper()
        if action not in VALID_ACTIONS:
            errors.append(f"{label}.action 오류: {item.get('action')!r}")

        code = str(item.get("code", "")).strip().upper()
        if not CODE_RE.fullmatch(code):
            errors.append(f"{label}.code 형식 오류: {item.get('code')!r}")

        qty = item.get("qty")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 0:
            errors.append(f"{label}.qty는 0 이상의 정수여야 합니다: {qty!r}")
        elif action == "BUY" and qty == 0:
            errors.append(f"{label}.qty는 BUY에서 1 이상이어야 합니다.")

        price = item.get("price")
        if price is not None:
            if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(float(price)) or float(price) <= 0:
                errors.append(f"{label}.price는 양수 또는 null이어야 합니다: {price!r}")

        source = str(item.get("source", "")).lower()
        if source not in VALID_SOURCES:
            errors.append(f"{label}.source 오류: {item.get('source')!r}")

        if not isinstance(item.get("processed"), bool):
            errors.append(f"{label}.processed는 bool이어야 합니다.")

    return errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate sim_orders.json order queue.")
    parser.add_argument("--path", default="sim_orders.json", help="주문 큐 파일 경로 (기본: sim_orders.json)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    p = Path(args.path)
    if not p.exists():
        print(f"ORDERS SKIP: {p} 없음 (주문 0건, 정상)")
        return 0
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"ORDERS VALIDATION FAILED: JSON 파싱 실패 ({e})", file=sys.stderr)
        return 1

    errors = validate_orders_doc(doc)
    if errors:
        print(f"ORDERS VALIDATION FAILED ({len(errors)}건):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    orders = doc.get("orders") or []
    pending = sum(1 for o in orders if isinstance(o, dict) and o.get("processed") is False)
    print(f"ORDERS VALIDATION PASSED: {p} (총 {len(orders)}건, pending {pending}건)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
