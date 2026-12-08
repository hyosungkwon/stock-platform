"""tests/test_phase13_n8n_dispatcher.py — Phase 13-1 NAS n8n 정각 스냅샷 디스패처 검증."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WF_PATH = ROOT / "docs" / "n8n" / "n8n-snapshot-dispatcher.json"


def test_dispatcher_workflow_structure_and_no_secrets():
    raw = WF_PATH.read_text(encoding="utf-8")
    assert "ghp_" not in raw
    assert "github_pat_" not in raw
    wf = json.loads(raw)

    assert wf["settings"]["timezone"] == "Asia/Seoul"
    nodes = {n["name"]: n for n in wf["nodes"]}
    assert "Schedule (KST Pre + Market 30m)" in nodes
    assert "HTTP: Check Latest Run" in nodes
    assert "HTTP: Dispatch snapshot.yml" in nodes
    assert "Telegram (@Stock_Kwonbot)" in nodes

    # 모든 connections가 실존 노드를 가리키는지 확인
    for src, conn in wf["connections"].items():
        assert src in nodes
        for branch in conn.get("main", []):
            for edge in branch:
                assert edge["node"] in nodes

    post_node = nodes["HTTP: Dispatch snapshot.yml"]
    assert post_node["parameters"]["method"] == "POST"
    assert "/actions/workflows/snapshot.yml/dispatches" in post_node["parameters"]["url"]
    assert post_node["parameters"]["jsonBody"] == '{"ref":"main"}'


def test_dispatcher_js_nodes_logic():
    node_exe = shutil.which("node")
    if not node_exe:
        pytest.skip("node not installed")

    wf = json.loads(WF_PATH.read_text(encoding="utf-8"))
    by_id = {n["id"]: n["parameters"]["jsCode"] for n in wf["nodes"] if n["type"] == "n8n-nodes-base.code"}

    script = f"""
const evalRun = new Function('$', '$input', {json.dumps(by_id['node-disp-eval-run'])});
const verify204 = new Function('$', '$input', {json.dumps(by_id['node-disp-result'])});

const gateCtx = (isManual) => () => ({{ first: () => ({{ json: {{ isManual, kstStamp: 'Wed 09:07 KST' }} }}) }});

// 1) in_progress 실행 중이면 canDispatch = false
const busy = evalRun(gateCtx(false), {{ first: () => ({{ json: {{ workflow_runs: [{{ id: 1, status: 'in_progress' }}] }} }}) }});
if (busy[0].json.canDispatch !== false) throw new Error('busy should block dispatch');

// 2) completed 상태면 canDispatch = true
const idle = evalRun(gateCtx(false), {{ first: () => ({{ json: {{ workflow_runs: [{{ id: 2, status: 'completed' }}] }} }}) }});
if (idle[0].json.canDispatch !== true) throw new Error('idle should allow dispatch');

// 3) 정기 실행 204 -> 알림 0건(조용히 성공)
const okSched = verify204(gateCtx(false), {{ first: () => ({{ json: {{ statusCode: 204 }} }}) }});
if (okSched.length !== 0) throw new Error('scheduled 204 should be silent');

// 4) 수동 테스트 204 -> 성공 확인 메시지 1건
const okMan = verify204(gateCtx(true), {{ first: () => ({{ json: {{ statusCode: 204 }} }}) }});
if (okMan.length !== 1 || !okMan[0].json.message.includes('204')) throw new Error('manual 204 should confirm');

// 5) 403 실패 -> 권한 안내 경고 1건
const fail403 = verify204(gateCtx(false), {{ first: () => ({{ json: {{ statusCode: 403 }} }}) }});
if (fail403.length !== 1 || !fail403[0].json.message.includes('Actions: Read and write')) throw new Error('403 should alert');

console.log('DISPATCHER_JS_OK');
"""
    proc = subprocess.run([node_exe, "-e", script], capture_output=True, text=True, check=True)
    assert "DISPATCHER_JS_OK" in proc.stdout
