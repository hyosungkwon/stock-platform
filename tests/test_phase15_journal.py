"""tests/test_phase15_journal.py — Phase 15-2 FIFO 매매일지/월별 리포트 · Phase 15-3 월간 n8n 워크플로 검증."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from core.journal import build_sim_journal
from scripts.validate_snapshot import _validate_sim_journal

ROOT = Path(__file__).resolve().parent.parent


def test_fifo_partial_sell_matches_ledger():
    """FIFO 부분매도: 10주 매수 → 4주 매도 → 6주 매도 시 라운드트립 2건·수량/손익 합이 원장과 일치."""
    sim_doc = {
        "usdkrw": 1400.0,
        "initial_capital_krw": 10_000_000,
        "sim_total_krw": 10_080_000,
        "sim_pnl_krw": 80_000,
        "return_pct": 0.8,
        "positions": [],
        "trades": [
            # 최신순 (sim.json 원장 순서)
            {
                "date": "2026-11-15",
                "at": "2026-11-15T14:00:00+09:00",
                "action": "SELL",
                "ticker": "005930.KS",
                "name": "삼성전자",
                "currency": "KRW",
                "shares": 6,
                "price": 60000,
                "fee_krw": 54,
                "tax_krw": 720,
                "reason_code": "MANUAL_SELL",
                "reason": "잔량 익절",
                "order_id": "ord-2",
                "order_source": "web",
            },
            {
                "date": "2026-11-10",
                "at": "2026-11-10T10:00:00+09:00",
                "action": "SELL",
                "ticker": "005930.KS",
                "name": "삼성전자",
                "currency": "KRW",
                "shares": 4,
                "price": 55000,
                "fee_krw": 33,
                "tax_krw": 440,
                "reason_code": "EXIT_TAKE",
                "reason": "1차 분할 익절",
            },
            {
                "date": "2026-11-05",
                "at": "2026-11-05T09:30:00+09:00",
                "action": "BUY",
                "ticker": "005930.KS",
                "name": "삼성전자",
                "currency": "KRW",
                "shares": 10,
                "price": 50000,
                "fee_krw": 75,
                "tax_krw": 0,
                "reason_code": "ENTRY_SCORE",
            },
        ],
    }

    doc = build_sim_journal(sim_doc, None, now="2026-11-20T09:00:00+09:00")
    rts = doc["round_trips"]
    assert len(rts) == 2

    # 최신 청산순 정렬
    rt_second, rt_first = rts[0], rts[1]
    assert rt_first["shares"] == 4
    assert rt_second["shares"] == 6
    assert rt_first["shares"] + rt_second["shares"] == 10
    assert rt_first["source"] == "auto"
    assert rt_second["source"] == "manual"
    assert rt_first["hold_days"] == 5
    assert rt_second["hold_days"] == 10

    # 총 세전손익: 4*(55000-50000) + 6*(60000-50000) = 20000 + 60000 = 80000
    assert rt_first["gross_pnl_krw"] + rt_second["gross_pnl_krw"] == 80_000
    # 총 수수료: 75 + 33 + 54 = 162, 총 세금: 440 + 720 = 1160
    assert rt_first["fee_krw"] + rt_second["fee_krw"] == 162
    assert rt_first["tax_krw"] + rt_second["tax_krw"] == 1_160
    expected_net = 80_000 - 162 - 1_160
    assert rt_first["net_pnl_krw"] + rt_second["net_pnl_krw"] == expected_net
    assert doc["summary"]["realized_pnl_krw"] == expected_net
    assert doc["summary"]["wins"] == 2
    assert doc["summary"]["losses"] == 0
    assert doc["summary"]["win_rate_pct"] == 100.0


def test_real_sim_and_history_monthly_and_open_positions():
    """실제 docs/data/sim.json·sim_history.json 기준 월별 집계·보유 분리 검산.

    월별 청산 건수·손익 기대값을 상수로 박지 않고 **sim.json 원장에서 직접 유도**한다.
    실제 모의투자 청산이 늘어도(예: 2026-12-08 삼성SDS 익절 → 2026-12-15 GILD 손절 추가)
    테스트가 함께 따라가고, 원장과 일지 집계가 어긋나는 실제 버그만 잡는다.
    """
    sim_doc = json.loads((ROOT / "docs" / "data" / "sim.json").read_text(encoding="utf-8"))
    hist_doc = json.loads((ROOT / "docs" / "data" / "sim_history.json").read_text(encoding="utf-8"))

    doc = build_sim_journal(sim_doc, hist_doc)
    errs: list[str] = []
    _validate_sim_journal(doc, errs)
    assert errs == []

    usdkrw = max(1.0, float(sim_doc.get("usdkrw") or 1400.0))
    trades = [t for t in (sim_doc.get("trades") or []) if isinstance(t, dict)]
    sells = [t for t in trades if str(t.get("action") or "").upper() == "SELL"]
    assert sells, "원장에 매도 기록이 없으면 이 검산의 전제가 깨진다"

    rts = doc["round_trips"]
    uncapped = len(rts) < 200

    # 1) 원장의 매도가 일지 라운드트립으로 빠짐없이 1회씩 반영(중복·누락 차단)
    def _sell_key(t: dict) -> tuple[str, str]:
        return (str(t.get("ticker")), str(t.get("date") or t.get("at"))[:10])

    ledger_sells = {_sell_key(t) for t in sells}
    assert {(r["ticker"], r["exit_date"]) for r in rts} == ledger_sells
    # 매도 1건의 수량 = 그 매도를 구성하는 라운드트립 수량 합 (부분 청산 분할은 허용, 중복·누락 차단)
    for key in ledger_sells:
        assert sum(float(r["shares"]) for r in rts if (r["ticker"], r["exit_date"]) == key) == pytest.approx(
            sum(float(t.get("shares") or 0) for t in sells if _sell_key(t) == key)
        ), key

    # 2) 라운드트립 산술 검산(환율·수수료·세금)과 보유일수
    for r in rts:
        fx = 1.0 if r["currency"] == "KRW" else usdkrw
        gross = round(r["exit_price"] * r["shares"] * fx) - round(r["entry_price"] * r["shares"] * fx)
        assert abs(r["gross_pnl_krw"] - gross) <= 2, r
        assert r["net_pnl_krw"] == r["gross_pnl_krw"] - r["fee_krw"] - r["tax_krw"], r
        basis = r["entry_price"] * r["shares"] * fx
        assert r["return_pct"] == pytest.approx(round(r["net_pnl_krw"] / basis * 100.0, 2), abs=0.02), r
        assert r["exit_date"] >= r["entry_date"] > "", r
        assert r["hold_days"] == (date.fromisoformat(r["exit_date"]) - date.fromisoformat(r["entry_date"])).days, r
        assert r["source"] in ("auto", "manual")

    # 3) 월 집계 = 그 달에 청산된 라운드트립의 재집계
    month_by_key = {m["month"]: m for m in doc["months"]}
    assert [m["month"] for m in doc["months"]] == sorted(month_by_key, reverse=True)

    trips_by_month: dict[str, list[dict]] = {}
    for r in rts:
        trips_by_month.setdefault(r["exit_date"][:7], []).append(r)
    hist_months = {str(p.get("date"))[:7] for p in hist_doc["points"] if p.get("date")}
    assert set(month_by_key) == set(trips_by_month) | hist_months

    for ym, m in month_by_key.items():
        m_trips = trips_by_month.get(ym, [])
        wins = [t for t in m_trips if t["net_pnl_krw"] > 0]
        assert m["closed_trades"] == len(m_trips), ym
        assert m["wins"] == len(wins), ym
        assert m["losses"] == len(m_trips) - len(wins), ym
        assert m["realized_pnl_krw"] == sum(t["net_pnl_krw"] for t in m_trips), ym
        if not m_trips:
            assert m["win_rate_pct"] is None, ym
            assert m["best"] is None and m["worst"] is None, ym
        else:
            assert m["win_rate_pct"] == round(len(wins) / len(m_trips) * 100.0, 1), ym
            assert m["best"]["ticker"] == max(m_trips, key=lambda t: (t["return_pct"], t["net_pnl_krw"]))["ticker"]
            assert m["worst"]["ticker"] == min(m_trips, key=lambda t: (t["return_pct"], t["net_pnl_krw"]))["ticker"]

    # 4) sim_history 누적 청산 건수 = 그 시점까지 원장 매도의 누적 건수(중복 가산 차단)
    #    (realized_pnl_krw 는 청산 시점 환율로 기록되므로 현재 환율 재계산값과는 소액 차이가 난다.)
    truncated = bool(((sim_doc.get("stats") or {}).get("window") or {}).get("truncated"))
    if uncapped and not truncated:
        for p in hist_doc["points"]:
            d = str(p.get("date"))[:10]
            if len(d) != 10 or "closed_trades" not in p:
                continue
            assert p["closed_trades"] == len([r for r in rts if r["exit_date"] <= d]), d

    # 월 목록은 최신 달이 맨 앞(desc) — 마지막 점의 달은 months[0] 이다.
    #   (2027-01-01 스냅샷으로 월이 넘어가며 2026-12·2027-01 두 달이 생겨 예전 "oldest==last" 가정이 깨짐)
    last_pt = max(hist_doc["points"], key=lambda p: str(p.get("date")))
    newest_month = doc["months"][0]
    assert newest_month["month"] == str(last_pt["date"])[:7]
    if len(doc["months"]) == 1:
        # 첫 달(하나뿐일 때) month_return_pct 는 sim_history 마지막 점 return_pct(초기 자본 대비)와 일치
        assert newest_month["month_return_pct"] == pytest.approx(float(last_pt["return_pct"]), abs=0.01)
    if last_pt.get("sim_total_krw") is not None:
        assert newest_month["sim_total_krw_end"] == int(round(float(last_pt["sim_total_krw"])))

    # 고정 4점 시뮬레이션에서 +3.81 검산
    fixed_hist = {
        "initial_capital_krw": 10_000_000,
        "points": [
            {"date": "2026-12-06", "sim_total_krw": 10_000_000, "return_pct": 0.0},
            {"date": "2026-12-07", "sim_total_krw": 10_227_938, "return_pct": 2.28},
            {"date": "2026-12-08", "sim_total_krw": 10_380_306, "return_pct": 3.8},
            {"date": "2026-12-09", "sim_total_krw": 10_380_833, "return_pct": 3.81},
        ],
    }
    doc_fixed = build_sim_journal(sim_doc, fixed_hist)
    # 실제 sim_doc 원장에 2027-01 청산이 생기면 2027-01 달이 맨 앞에 추가되므로 2026-12 달을 찾아 검산한다.
    m_dec = next(m for m in doc_fixed["months"] if m["month"] == "2026-12")
    assert m_dec["month_return_pct"] == 3.81

    # 5) 전체 요약은 원장·보유 포지션 수와 일치(보유 종목은 청산 승률에 섞이지 않음)
    s = doc["summary"]
    positions = sim_doc.get("positions") or []
    stats = sim_doc.get("stats") or {}
    assert s["open_positions"] == len(positions)
    if uncapped:
        assert s["closed_trades"] == len(rts)
        assert s["realized_pnl_krw"] == sum(t["net_pnl_krw"] for t in rts)
        assert s["wins"] == len([t for t in rts if t["net_pnl_krw"] > 0])
        assert s["losses"] == len([t for t in rts if t["net_pnl_krw"] <= 0])
        if rts:
            assert s["win_rate_pct"] == round(s["wins"] / len(rts) * 100.0, 1)
    assert s["closed_trades"] == sum(m["closed_trades"] for m in doc["months"])
    if stats.get("closed_trades_total") is not None:
        assert s["closed_trades_total"] == int(stats["closed_trades_total"])
    assert s["closed_trades_total"] >= s["closed_trades"]
    assert s["sim_total_krw"] == int(round(float(sim_doc["sim_total_krw"])))
    assert s["open_unrealized_pnl_krw"] == int(round(float(sim_doc["sim_pnl_krw"]))) - s["realized_pnl_krw_total"]


def test_multi_month_return_diff_zero_closed_month_and_bench():
    """전월 대비 월 수익률(%p)·청산 0건 달 win_rate_pct=None·벤치마크 유무 처리 검증."""
    sim_doc = {
        "usdkrw": 1350.0,
        "initial_capital_krw": 10_000_000,
        "sim_total_krw": 10_500_000,
        "sim_pnl_krw": 500_000,
        "return_pct": 5.0,
        "positions": [],
        "trades": [
            {
                "date": "2026-11-20",
                "at": "2026-11-20T15:00:00+09:00",
                "action": "SELL",
                "ticker": "NVDA",
                "name": "NVIDIA",
                "currency": "USD",
                "shares": 5,
                "price": 120.0,
                "fee_krw": 120,
                "tax_krw": 0,
                "reason_code": "EXIT_TAKE",
            },
            {
                "date": "2026-11-10",
                "at": "2026-11-10T15:00:00+09:00",
                "action": "BUY",
                "ticker": "NVDA",
                "name": "NVIDIA",
                "currency": "USD",
                "shares": 5,
                "price": 100.0,
                "fee_krw": 100,
                "tax_krw": 0,
                "reason_code": "ENTRY_SCORE",
            },
        ],
    }
    hist_doc = {
        "initial_capital_krw": 10_000_000,
        "points": [
            {"date": "2026-10-05", "sim_total_krw": 10_000_000, "return_pct": 0.0},
            {"date": "2026-10-30", "sim_total_krw": 10_200_000, "return_pct": 2.0},
            {"date": "2026-11-28", "sim_total_krw": 10_500_000, "return_pct": 5.0},
        ],
    }
    bench = {"2026-10-05": 2500.0, "2026-10-30": 2550.0, "2026-11-28": 2601.0}
    doc = build_sim_journal(sim_doc, hist_doc, bench_close=bench)

    # 최신월 먼저 (2026-11 → 2026-10)
    assert [m["month"] for m in doc["months"]] == ["2026-11", "2026-10"]
    m_nov, m_oct = doc["months"]

    # 10월: 청산 0건 → win_rate_pct는 0%가 아니라 None
    assert m_oct["closed_trades"] == 0
    assert m_oct["win_rate_pct"] is None
    assert m_oct["month_return_pct"] == 2.0
    assert m_oct["bench_pct"] == 2.0
    assert m_oct["excess_pct"] == 0.0

    # 11월: 5.0 - 2.0 = +3.0%p, bench = (2601/2550 - 1)*100 = +2.0% → excess = +1.0%p
    assert m_nov["month_return_pct"] == 3.0
    assert m_nov["bench_pct"] == 2.0
    assert m_nov["excess_pct"] == 1.0

    # USD 세후 수익률 계산: (5*(120-100)*1350 - 220) / (5*100*1350) = 134780 / 675000 = 19.97%
    rt = doc["round_trips"][0]
    assert rt["net_pnl_krw"] == 134_780
    assert rt["return_pct"] == 19.97


def test_journal_validator_and_cap_200():
    """round_trips 200건 상한 및 검증기 L2 금지키(avg_price 등)·월 정렬 차단 검증."""
    trades = []
    for i in range(210):
        day = f"2026-11-{(i % 28) + 1:02d}"
        trades.append({
            "date": day,
            "at": f"{day}T09:{i % 60:02d}:00+09:00",
            "action": "BUY",
            "ticker": f"T{i}",
            "name": f"종목{i}",
            "currency": "KRW",
            "shares": 1,
            "price": 10000,
            "fee_krw": 1,
            "tax_krw": 0,
        })
        trades.append({
            "date": day,
            "at": f"{day}T15:{i % 60:02d}:00+09:00",
            "action": "SELL",
            "ticker": f"T{i}",
            "name": f"종목{i}",
            "currency": "KRW",
            "shares": 1,
            "price": 11000,
            "fee_krw": 1,
            "tax_krw": 22,
        })
    doc = build_sim_journal({"trades": list(reversed(trades)), "positions": [], "usdkrw": 1400.0})
    assert len(doc["round_trips"]) == 200
    assert doc["summary"]["closed_trades"] == 210

    errs: list[str] = []
    _validate_sim_journal(doc, errs)
    assert errs == []

    # L2 금지 키(avg_price) 삽입 시 차단
    bad_l2 = {**doc, "summary": {**doc["summary"], "avg_price": 12345}}
    l2_errs: list[str] = []
    _validate_sim_journal(bad_l2, l2_errs)
    assert any("avg_price" in e for e in l2_errs)

    # 월 순서 역전(최신순 위반) 시 차단
    bad_order = {**doc, "months": [{"month": "2026-10"}, {"month": "2026-11"}]}
    ord_errs: list[str] = []
    _validate_sim_journal(bad_order, ord_errs)
    assert any("최신순" in e for e in ord_errs)


def test_journal_ui_html_and_csv_generation():
    """index.html #sim-journal-section 존재 및 journal.js CSV BOM/컬럼 검증."""
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    for elem_id in (
        "sim-journal-section",
        "sim-journal-months",
        "sim-journal-kpis",
        "sim-journal-filter",
        "sim-journal-sort",
        "sim-journal-csv-btn",
        "sim-journal-list",
    ):
        assert f'id="{elem_id}"' in html

    node_exe = shutil.which("node")
    if not node_exe:
        pytest.skip("node not installed")

    journal_js = (ROOT / "docs" / "js" / "journal.js").read_text(encoding="utf-8")
    # buildJournalCsv 순수 함수만 node로 검증
    script = f"""
const src = {json.dumps(journal_js)};
const m = src.match(/function csvEscape[\\s\\S]*?export function buildJournalCsv[\\s\\S]*?\\n\\}}/);
if (!m) throw new Error('buildJournalCsv not found');
const code = m[0].replace('export function', 'function') + '\\nreturn buildJournalCsv;';
const fn = new Function(code)();
const csv = fn([{{
  name: '삼성SDS', ticker: '018260.KS', entry_date: '2026-12-07', entry_price: 238000,
  exit_date: '2026-12-08', exit_price: 275500, shares: 7, return_pct: 15.49,
  net_pnl_krw: 258105, reason: '목표 익절, 15%'
}}]);
if (!csv.startsWith('\\uFEFF')) throw new Error('missing BOM');
if (!csv.includes('종목,코드,진입일,진입가,청산일,청산가,수량,수익률,세후손익,사유')) throw new Error('bad header');
if (!csv.includes('"목표 익절, 15%"')) throw new Error('bad csv escape: ' + csv);
console.log('JOURNAL_CSV_OK');
"""
    proc = subprocess.run([node_exe, "-e", script], capture_output=True, text=True, check=True)
    assert "JOURNAL_CSV_OK" in proc.stdout


def test_monthly_n8n_workflow_structure_and_branches():
    """Phase 15-3: 월간 손익 리포트 n8n 워크플로 구조(5노드·cron·자리표시자·0건 스킵·3500자 상한) 검증."""
    import re

    wf_path = ROOT / "docs" / "n8n" / "n8n-sim-monthly-report.json"
    raw = wf_path.read_text(encoding="utf-8")

    # 시크릿/실제 토큰 금지
    assert "ghp_" not in raw
    assert "github_pat_" not in raw
    assert not re.search(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b", raw)
    assert "REPLACE_WITH_CHAT_ID" in raw

    wf = json.loads(raw)
    assert isinstance(wf.get("name"), str) and wf["name"]
    assert wf.get("settings", {}).get("timezone") == "Asia/Seoul"
    assert len(wf["nodes"]) == 5

    nodes = {n["name"]: n for n in wf["nodes"]}
    assert "Schedule Trigger" in nodes
    assert "HTTP Request: sim_journal.json" in nodes
    assert "Code: Build Monthly Text" in nodes
    assert "IF closed_trades > 0" in nodes
    assert "Telegram: SweethomeK/Stock_K" in nodes

    # cron 매월 1일 08:30 KST
    cron_expr = nodes["Schedule Trigger"]["parameters"]["rule"]["interval"][0]["expression"]
    assert cron_expr == "30 8 1 * *"

    # sim_journal.json 만 읽는다 (sim.json 재계산 금지)
    fetch_url = nodes["HTTP Request: sim_journal.json"]["parameters"]["url"]
    assert "sim_journal.json" in fetch_url
    assert "$now.toMillis()" in fetch_url
    assert "sim.json" not in raw

    # connections 정합성 + IF true 분기만 Telegram 연결, false 분기는 비어있음
    for src, conn in wf["connections"].items():
        assert src in nodes
        for branch in conn.get("main", []):
            for edge in branch:
                assert edge["node"] in nodes
    if_branches = wf["connections"]["IF closed_trades > 0"]["main"]
    assert len(if_branches[0]) == 1 and if_branches[0][0]["node"] == "Telegram: SweethomeK/Stock_K"
    assert if_branches[1] == []

    node_exe = shutil.which("node")
    if not node_exe:
        pytest.skip("node not installed")

    js_code = nodes["Code: Build Monthly Text"]["parameters"]["jsCode"]
    test_script = f"""
const fn = new Function('$input', {json.dumps(js_code)});

// 1) 정상 발송 (지수 대비 있음)
const res1 = fn({{
  first: () => ({{
    json: {{
      _targetMonth: '2026-11',
      summary: {{ sim_total_krw: 10412300, total_return_pct: 4.12 }},
      months: [{{
        month: '2026-11', closed_trades: 3, wins: 2, losses: 1, win_rate_pct: 66.7,
        realized_pnl_krw: 412300, month_return_pct: 4.12, avg_hold_days: 2.3,
        sim_total_krw_end: 10412300, excess_pct: 1.8,
        best: {{ name: '삼성SDS', return_pct: 15.8, net_pnl_krw: 258105 }},
        worst: {{ name: '카카오', return_pct: -3.2, net_pnl_krw: -41200 }},
      }}],
    }},
  }}),
}})[0].json;
if (res1.closed_trades !== 3) throw new Error('expected 3');
const lines1 = res1.message.split('\\n');
if (lines1.length < 3 || res1.message.length > 3500) throw new Error('bad msg len');
if (!res1.message.includes('[웹] 2026-11 모의투자 결산') || !res1.message.includes('지수 대비 +1.8%p')) {{
  throw new Error('missing expected text: ' + res1.message);
}}

// 2) 지수 대비 null -> 해당 문구 생략 ('—'로 채우지 않음)
const res2 = fn({{
  first: () => ({{
    json: {{
      _targetMonth: '2026-11',
      summary: {{ sim_total_krw: 10200000, total_return_pct: 2.0 }},
      months: [{{
        month: '2026-11', closed_trades: 1, wins: 1, losses: 0, win_rate_pct: 100,
        realized_pnl_krw: 200000, month_return_pct: 2.0, avg_hold_days: 1.0,
        sim_total_krw_end: 10200000, excess_pct: null,
        best: {{ name: '삼성SDS', return_pct: 15.5, net_pnl_krw: 200000 }},
        worst: {{ name: '삼성SDS', return_pct: 15.5, net_pnl_krw: 200000 }},
      }}],
    }},
  }}),
}})[0].json;
if (res2.message.includes('지수 대비') || res2.message.includes('—')) {{
  throw new Error('null excess should be omitted: ' + res2.message);
}}

// 3) 청산 0건 -> 발송 생략 분기
const res3 = fn({{
  first: () => ({{
    json: {{
      _targetMonth: '2026-10',
      summary: {{ sim_total_krw: 10000000, total_return_pct: 0.0 }},
      months: [{{ month: '2026-10', closed_trades: 0 }}],
    }},
  }}),
}})[0].json;
if (res3.closed_trades !== 0 || !res3.summary.includes('지난달 청산 거래 0건 — 발송 생략') || res3.message !== '') {{
  throw new Error('zero-trade skip failed: ' + JSON.stringify(res3));
}}
console.log('MONTHLY_N8N_OK');
"""
    proc = subprocess.run([node_exe, "-e", test_script], capture_output=True, text=True, check=True)
    assert "MONTHLY_N8N_OK" in proc.stdout

