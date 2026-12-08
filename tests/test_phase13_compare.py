"""tests/test_phase13_compare.py — Phase 13-3 종목 비교·상관계수·편중 진단 순수 로직 테스트."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
COMPARE_CORE = ROOT / "docs" / "js" / "compare_core.js"


def test_compare_core_math_and_portfolio_diagnostics():
    node_exe = shutil.which("node")
    if not node_exe:
        pytest.skip("node not installed")

    mod_url = COMPARE_CORE.resolve().as_uri()
    script = f"""
import {{
  calcNormalizedSeries,
  calcDailyReturns,
  calcPearsonCorr,
  analyzePortfolioDiagnostics,
}} from {mod_url!r};

// 1) 정규화 수익률 (0% 출발)
const norm = calcNormalizedSeries([100, 105, 110, 95]);
if (norm[0] !== 0 || norm[2] !== 10 || norm[3] !== -5) {{
  throw new Error('norm mismatch: ' + JSON.stringify(norm));
}}

// 2) 완전 양의 상관(r=1) & 완전 음의 상관(r=-1)
const base = Array.from({{ length: 30 }}, (_, i) => 100 * Math.pow(1 + ((i % 3) - 1) * 0.02 + 0.005, i));
const same = base.map((v) => v * 2.5);
const inv = Array.from({{ length: 30 }}, (_, i) => 100 * Math.pow(1 - ((i % 3) - 1) * 0.02 + 0.005, i));
const rSame = calcPearsonCorr(calcDailyReturns(base), calcDailyReturns(same));
if (rSame < 0.99) throw new Error('expected r~1, got ' + rSame);
const rInv = calcPearsonCorr(calcDailyReturns(base), calcDailyReturns(inv));
if (rInv > -0.9) throw new Error('expected r<-0.9, got ' + rInv);

// 3) 포트폴리오 편중(반도체 70% 경고) + 고상관 경고
const positions = [
  {{ ticker: '005930.KS', name: '삼성전자', market: 'KR', eval_krw: 4000000 }},
  {{ ticker: '000660.KS', name: 'SK하이닉스', market: 'KR', eval_krw: 3000000 }},
  {{ ticker: 'NVDA', name: 'NVIDIA', market: 'US', eval_krw: 3000000 }},
];
const sigs = {{
  '005930.KS': {{ market: 'KR', sector: '반도체' }},
  '000660.KS': {{ market: 'KR', sector: '반도체' }},
  'NVDA': {{ market: 'US', sector: '미국 반도체' }},
}};
const charts = {{
  '005930.KS': {{ c: base }},
  '000660.KS': {{ c: same }},
  'NVDA': {{ c: inv }},
}};
const diag = analyzePortfolioDiagnostics(positions, sigs, charts);
if (diag.krWeightPct !== 70 || diag.usWeightPct !== 30) throw new Error('market weights wrong: ' + JSON.stringify(diag));
if (!diag.sectorWarn || diag.topSector.sector !== '반도체') throw new Error('sectorWarn missing');
if (!diag.corrWarn || diag.pairs[0].r < 0.99) throw new Error('corrWarn missing');
console.log('COMPARE_CORE_OK');
"""
    proc = subprocess.run([node_exe, "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    assert "COMPARE_CORE_OK" in proc.stdout
