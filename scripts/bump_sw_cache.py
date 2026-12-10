#!/usr/bin/env python3
"""서비스워커(docs/sw.js) 캐시 버전을 올린다.

GitHub Pages 는 `cache-control: max-age=600` 으로 파일을 내려 주기 때문에, 배포해도
브라우저가 옛 sw.js(와 그 워커가 캐시한 app.js)를 최대 10분간 붙들고 있을 수 있다.
sw.js 의 내용(SW_VERSION)이 바뀌면 브라우저가 새 워커를 설치하고 `activate` 단계에서
옛 셸 캐시를 지운다.

사용법:
    python scripts/bump_sw_cache.py            # 오늘 날짜(KST)로 버전 갱신
    python scripts/bump_sw_cache.py --label p1 # 2026-12-11p1 처럼 라벨 붙이기
    python scripts/bump_sw_cache.py --check    # 바꾸지 않고 현재 버전만 출력(종료코드 0)

코드 배포 절차(권장):
    1) python scripts/bump_sw_cache.py
    2) git add docs/sw.js && git commit -m "chore(pwa): 서비스워커 캐시 버전 갱신"
    3) git push  → GitHub Pages 자동 배포
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SW_PATH = ROOT / "docs" / "sw.js"
KST = timezone(timedelta(hours=9))
VERSION_RE = re.compile(r'^const SW_VERSION = "([^"]+)";', re.MULTILINE)


def read_version(src: str) -> str:
    m = VERSION_RE.search(src)
    if not m:
        raise SystemExit("docs/sw.js 에서 `const SW_VERSION = \"...\";` 를 찾지 못했습니다.")
    return m.group(1)


def next_version(current: str, label: str | None) -> str:
    """오늘(KST) 날짜 + 라벨. 같은 날 재실행하면 a→b→c 로 올린다."""
    stamp = datetime.now(KST).strftime("%Y-%m-%d")
    if label:
        candidate = f"{stamp}{label}"
        if candidate != current:
            return candidate
        label = None
    base = f"{stamp}a"
    if current != base and not current.startswith(stamp):
        return base
    if current == base:
        return f"{stamp}b"
    m = re.fullmatch(rf"{re.escape(stamp)}([a-z])", current)
    if m:
        nxt = chr(ord(m.group(1)) + 1)
        return f"{stamp}{nxt}" if nxt <= "z" else f"{stamp}z1"
    return base


def main() -> int:
    parser = argparse.ArgumentParser(description="docs/sw.js 캐시 버전 올리기")
    parser.add_argument("--check", action="store_true", help="바꾸지 않고 현재 버전만 출력")
    parser.add_argument("--label", default=None, help="날짜 뒤에 붙일 라벨(예: p1)")
    args = parser.parse_args()

    if not SW_PATH.exists():
        raise SystemExit(f"sw.js 가 없습니다: {SW_PATH}")

    src = SW_PATH.read_text(encoding="utf-8")
    current = read_version(src)
    if args.check:
        print(current)
        return 0

    new = next_version(current, args.label)
    if new == current:
        print(f"이미 최신입니다: {current}")
        return 0
    SW_PATH.write_text(VERSION_RE.sub(f'const SW_VERSION = "{new}";', src, count=1), encoding="utf-8")
    print(f"SW_VERSION {current} → {new}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
