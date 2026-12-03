"""Phase 2 단위 테스트: check_tickers 이관 및 n8n v5 워크플로 무결성 검증."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
N8N_V5_PATH = ROOT / "docs" / "n8n" / "n8n-stock-alert-v5.json"


def test_root_check_tickers_removed():
    """루트의 구버전 중복 로직 check_tickers.py는 삭제되어야 합니다."""
    assert not (ROOT / "check_tickers.py").exists()
    assert (ROOT / "scripts" / "check_tickers.py").exists()


def test_scripts_check_tickers_uses_single_source_of_truth():
    """scripts/check_tickers.py는 utils.indicators.get_trading_signals를 import해야 합니다."""
    src = (ROOT / "scripts" / "check_tickers.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "utils.indicators":
            for alias in node.names:
                imported.add(alias.name)
    assert "get_trading_signals" in imported
    assert "USE_BUILTIN" not in src
    assert "calc_rsi" not in src


def test_n8n_v5_workflow_structure_and_rules():
    """n8n v5 워크플로 JSON 구조, 캐시·일괄 조회·JS 재계산 금지 규칙 검증."""
    doc = json.loads(N8N_V5_PATH.read_text(encoding="utf-8"))
    nodes = doc.get("nodes", [])
    names = {n["name"] for n in nodes}

    assert "HTTP: Fetch watchlist.json" in names
    assert "HTTP: Naver Realtime Batch" in names
    assert "Code: Signals 10m Cache Gate" in names
    assert "HTTP: Fetch signals.json" in names
    assert "Code: Evaluate Python Signals" in names
    assert "Telegram (@Stock_Kwonbot)" in names

    # 모든 connections 대상 노드가 실제로 존재하는지 검증
    connections = doc.get("connections", {})
    for src_name, branches in connections.items():
        assert src_name in names, f"connection source missing: {src_name}"
        for outputs in branches.get("main", []):
            for edge in outputs:
                assert edge["node"] in names, f"connection target missing: {edge['node']}"

    # v4의 fchart 개별 호출이나 JS RSI 재계산 로직이 없어야 함
    raw_text = N8N_V5_PATH.read_text(encoding="utf-8")
    assert "fchart.stock.naver.com" not in raw_text
    assert "docs/data/signals.json" in raw_text
    assert "polling.finance.naver.com/api/realtime" in raw_text

    # 각 Code 노드의 JavaScript 문법을 node로 검증 (node 설치 시)
    code_nodes = [n for n in nodes if n.get("type") == "n8n-nodes-base.code"]
    assert len(code_nodes) >= 4
    for cn in code_nodes:
        js = cn["parameters"]["jsCode"]
        wrapped = f"async function __n8n_node($input, $, $execution, $getWorkflowStaticData) {{\n{js}\n}}\n"
        try:
            proc = subprocess.run(
                ["node", "-e", f"new Function({json.dumps(wrapped)})"],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"JS syntax error in {cn['name']}: {proc.stderr}"
        except FileNotFoundError:
            break
