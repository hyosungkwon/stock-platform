"""Phase 2 단위 테스트: check_tickers 이관 및 n8n v5 워크플로 무결성 검증."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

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

    # 매도(익절·손절) 알림은 holding 플래그로만 동작해야 함
    price_node = next(n for n in nodes if n["name"] == "Code: Evaluate Price Alerts")
    price_js = price_node["parameters"]["jsCode"]
    assert "key: 'tp'" in price_js and "key: 'sl'" in price_js
    assert "w.holding === true" in price_js
    assert "tpPrice" in price_js and "slPrice" in price_js
    for key in ("quantity", "avg_price", "value_krw", "cost_krw"):
        assert key not in raw_text, f"n8n 워크플로에 L2 키 '{key}'가 있으면 안 됩니다."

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


def test_n8n_v5_sell_alert_runtime_holding_gate():
    """매도 알림 실행 검증: holding:true+tpPrice면 익절 1회, 같은 날 재실행은 0건, holding 없으면 0건.

    quickjs가 설치되어 있으면 quickjs로, 미설치(예: Windows Python 3.14)면 node로 실행합니다.
    """
    doc = json.loads(N8N_V5_PATH.read_text(encoding="utf-8"))
    node_obj = next(n for n in doc["nodes"] if n["name"] == "Code: Evaluate Price Alerts")
    js = node_obj["parameters"]["jsCode"]

    prelude = "\n".join([
        "var __store = {};",
        "function $getWorkflowStaticData(){ return __store; }",
        "function $(name){ return { first: function(){ return { json: { isManual: globalThis.IS_MANUAL, watchlist: globalThis.WL } }; } }; }",
        "var $input = { first: function(){ return { json: JSON.parse(globalThis.PAYLOAD) }; } };",
    ])

    holding_wl = [
        {"code": "005930", "name": "삼성전자", "buy1": 198000, "holding": True, "tpPrice": 203000, "slPrice": 192000}
    ]
    legacy_wl = [{"code": "005930", "name": "삼성전자", "buy1": 198000}]
    areas = [{"cd": "005930", "nv": "203500", "cr": "2.50", "rf": "1"}]

    try:
        import quickjs  # type: ignore

        def _set(ctx, watchlist, areas_data, is_manual):
            ctx.eval("globalThis.WL = " + json.dumps(watchlist, ensure_ascii=False) + ";")
            ctx.eval("globalThis.IS_MANUAL = " + ("true" if is_manual else "false") + ";")
            payload = {"result": {"areas": [{"datas": areas_data}]}}
            ctx.eval("globalThis.PAYLOAD = " + json.dumps(json.dumps(payload)) + ";")

        def _run(ctx):
            ctx.eval("var __alerts = (function(){\n" + js + "\n})();")
            return json.loads(ctx.eval("JSON.stringify(__alerts)"))[0]["json"]["alerts"]

        ctx = quickjs.Context()
        ctx.eval(prelude)
        _set(ctx, holding_wl, areas, is_manual=True)
        first = _run(ctx)

        _set(ctx, holding_wl, areas, is_manual=False)
        second = _run(ctx)

        legacy_ctx = quickjs.Context()
        legacy_ctx.eval(prelude)
        _set(legacy_ctx, legacy_wl, areas, is_manual=True)
        legacy = _run(legacy_ctx)
    except ImportError:
        runner_js = "\n".join([
            "const runScenario = (calls) => {",
            prelude,
            "  const results = [];",
            "  for (const c of calls) {",
            "    globalThis.WL = c.wl;",
            "    globalThis.IS_MANUAL = c.isManual;",
            "    globalThis.PAYLOAD = JSON.stringify({result:{areas:[{datas:c.areas}]}});",
            "    const out = (function(){\n" + js + "\n    })();",
            "    results.push(out[0].json.alerts);",
            "  }",
            "  return results;",
            "};",
            f"const holdingWl = {json.dumps(holding_wl, ensure_ascii=False)};",
            f"const legacyWl = {json.dumps(legacy_wl, ensure_ascii=False)};",
            f"const areas = {json.dumps(areas, ensure_ascii=False)};",
            "const [first, second] = runScenario([",
            "  {wl: holdingWl, areas, isManual: true},",
            "  {wl: holdingWl, areas, isManual: false},",
            "]);",
            "const [legacy] = runScenario([{wl: legacyWl, areas, isManual: true}]);",
            "process.stdout.write(JSON.stringify({first, second, legacy}));",
        ])
        try:
            proc = subprocess.run(
                ["node", "-e", runner_js],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
        except FileNotFoundError:
            pytest.skip("quickjs 또는 node 런타임이 필요합니다.")
        assert proc.returncode == 0, f"node 실행 실패: {proc.stderr}"
        parsed = json.loads(proc.stdout)
        first, second, legacy = parsed["first"], parsed["second"], parsed["legacy"]

    assert len(first) == 1, first
    assert "익절" in first[0]["text"]
    assert second == [], "같은 날 재실행 시 익절 알림이 중복 발송되면 안 됩니다."
    assert legacy == [], "holding 필드가 없으면 매도 알림이 나가면 안 됩니다." 
