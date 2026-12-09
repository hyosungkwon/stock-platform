"""tests/test_phase14_sector_and_weekly.py — Phase 14 섹터 필드 · 주간 리포트 n8n 워크플로 검증."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WK_PATH = ROOT / "docs" / "n8n" / "n8n-weekly-performance-report.json"


def test_weekly_report_workflow_structure_and_format():
    raw = WK_PATH.read_text(encoding="utf-8")
    assert "ghp_" not in raw
    assert "github_pat_" not in raw
    wf = json.loads(raw)

    assert wf["settings"]["timezone"] == "Asia/Seoul"
    nodes = {n["name"]: n for n in wf["nodes"]}
    assert "Schedule (Fri 18:30 KST)" in nodes
    assert "HTTP: Fetch signal_performance.json" in nodes
    assert "HTTP: Fetch sim.json" in nodes
    assert "Code: Format Weekly Report" in nodes

    for src, conn in wf["connections"].items():
        assert src in nodes
        for branch in conn.get("main", []):
            for edge in branch:
                assert edge["node"] in nodes

    node_exe = shutil.which("node")
    if not node_exe:
        pytest.skip("node not installed")

    code = nodes["Code: Format Weekly Report"]["parameters"]["jsCode"]
    script = f"""
const fn = new Function('$', '$input', {json.dumps(code)});
const perf = {{
  generated_at: '2026-12-09T07:07:00+09:00',
  mode: 'replay_seed',
  live_summary: {{ tracked: 12, evaluated_5d: 0 }},
  summary: {{
    '5d': {{ count: 120, hit_rate_pct: 55.8, avg_ret_pct: 1.2, avg_excess_pct: 0.4 }},
    '10d': {{ count: 95, hit_rate_pct: 52.0, avg_ret_pct: 2.1, avg_excess_pct: 0.9 }},
    '20d': {{ count: 63, hit_rate_pct: 58.0, avg_ret_pct: 4.5, avg_excess_pct: 1.8 }},
  }},
  recent: [{{ date: '2026-12-04', name: '삼성전자', source: 'buy_signal', ret_5d: 3.2, excess_5d: 1.5 }}],
}};
const sim = {{
  generated_at: '2026-12-09T07:07:00+09:00',
  sim_total_krw: 10380306,
  sim_cash_krw: 1722958,
  return_pct: 3.8,
  positions: [{{ name: '삼성E&A', return_pct: 4.1 }}],
}};
const $ = (name) => {{
  if (name === 'Build Context') return {{ first: () => ({{ json: {{ isManual: false }} }}) }};
  if (name === 'HTTP: Fetch signal_performance.json') return {{ first: () => ({{ json: perf }}) }};
  throw new Error('unexpected node ' + name);
}};
const out = fn($, {{ first: () => ({{ json: sim }}) }});
const msg = out[0].json.message;
if (!msg.includes('55.8%') || !msg.includes('10,380,306원') || !msg.includes('삼성전자')) {{
  throw new Error('unexpected message: ' + msg);
}}
console.log('WEEKLY_REPORT_OK');
"""
    proc = subprocess.run([node_exe, "-e", script], capture_output=True, text=True, check=True)
    assert "WEEKLY_REPORT_OK" in proc.stdout

    # Phase 16-B: by_score 없을 때는 캘리브레이션 줄 생략(—로 채우지 않음), 있을 때는 1줄 포함
    cal_script = f"""
const fn = new Function('$', '$input', {json.dumps(code)});
const runWith = (byScore) => {{
  const perf = {{
    generated_at: '2026-12-10T07:07:00+09:00',
    mode: 'replay_seed',
    live_summary: {{ tracked: 12, evaluated_5d: 0 }},
    summary: {{
      '5d': {{ count: 120, hit_rate_pct: 55.8, avg_ret_pct: 1.2, avg_excess_pct: 0.4 }},
      '10d': {{ count: 95, hit_rate_pct: 52.0, avg_ret_pct: 2.1, avg_excess_pct: 0.9 }},
      '20d': {{ count: 63, hit_rate_pct: 58.0, avg_ret_pct: 4.5, avg_excess_pct: 1.8 }},
    }},
    recent: [],
    ...(byScore ? {{ by_score: byScore }} : {{}}),
  }};
  const sim = {{
    generated_at: '2026-12-10T07:07:00+09:00',
    sim_total_krw: 10380306,
    sim_cash_krw: 1722958,
    return_pct: 3.8,
    positions: [],
  }};
  const $ = (name) => {{
    if (name === 'Build Context') return {{ first: () => ({{ json: {{ isManual: false }} }}) }};
    if (name === 'HTTP: Fetch signal_performance.json') return {{ first: () => ({{ json: perf }}) }};
    throw new Error('unexpected node ' + name);
  }};
  return fn($, {{ first: () => ({{ json: sim }}) }})[0].json.message;
}};

const msgNoCal = runWith(null);
if (msgNoCal.includes('점수 6 vs 5')) throw new Error('should omit when no by_score: ' + msgNoCal);

const msgNullCal = runWith({{
  '5': {{ count: 2, evaluated_5d: 2, avg_ret_5d_pct: null }},
  '6': {{ count: 10, evaluated_5d: 10, avg_ret_5d_pct: 1.2 }},
}});
if (msgNullCal.includes('점수 6 vs 5')) throw new Error('should omit when null: ' + msgNullCal);

const msgWithCal = runWith({{
  '5': {{ count: 38, evaluated_5d: 38, avg_ret_5d_pct: 0.8 }},
  '6': {{ count: 41, evaluated_5d: 41, avg_ret_5d_pct: 1.2 }},
}});
if (!msgWithCal.includes('· 점수 6 vs 5 (5일) 기대 +0.4%p (표본 41/38)')) {{
  throw new Error('missing calibration line: ' + msgWithCal);
}}
console.log('WEEKLY_CAL_OK');
"""
    proc2 = subprocess.run([node_exe, "-e", cal_script], capture_output=True, text=True, check=True)
    assert "WEEKLY_CAL_OK" in proc2.stdout


def test_select_universe_populates_sector_from_universe_json():
    from core.snapshot import load_universe, select_universe

    u = load_universe()
    assert u and u.get("tickers")
    items = select_universe([], max_tickers=10, universe_items=u["tickers"])
    assert len(items) == 10
    assert all(isinstance(i.get("sector"), str) and len(i["sector"]) > 0 for i in items)
