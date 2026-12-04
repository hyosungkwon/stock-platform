#!/usr/bin/env python3
"""
scripts/reset_sim.py — GitHub Actions 모의투자 엔진 콜드 스타트 트리거.

sim_config.json의 reset_token을 새 값으로 갱신해 다음 정산 실행에서
웹 404 구간 없이 포지션·거래·자산 추이를 깨끗하게 초기화합니다.

사용 예시:
    python scripts/reset_sim.py --token now
    python scripts/reset_sim.py --token now --commit
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.snapshot import load_sim_config  # noqa: E402

KST = timezone(timedelta(hours=9))


def resolve_token(raw: str) -> str:
    if not raw or raw.lower() == "now":
        return datetime.now(KST).replace(microsecond=0).isoformat()
    return raw.strip()


def update_reset_token(config_path: Path, token: str) -> dict:
    cfg = load_sim_config(config_path)
    cfg["reset_token"] = token
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = config_path.with_suffix(config_path.suffix + ".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(config_path)
    return cfg


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Update sim_config.json reset_token for next cold start.")
    parser.add_argument("--config", default="sim_config.json", help="설정 JSON 경로 (기본: sim_config.json)")
    parser.add_argument("--token", default="now", help="초기화 토큰 ('now'면 현재 KST ISO 시각)")
    parser.add_argument("--commit", action="store_true", help="변경된 설정 파일을 바로 git commit")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config_path = Path(args.config)
    token = resolve_token(args.token)
    update_reset_token(config_path, token)
    print(f"Updated {config_path} reset_token={token}")

    if args.commit:
        subprocess.run(["git", "add", str(config_path)], check=True)
        subprocess.run(
            ["git", "commit", "-m", f"chore(sim): reset virtual sim token ({token})"],
            check=True,
        )
        print("Committed reset_token change. Push to trigger cold start on next snapshot run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
