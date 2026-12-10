"""공개 스냅샷 데이터 계약 테스트 (P0-2·P0-3·P0-4 회귀 방지).

공개 웹(https://hyosungkwon.github.io/stock-platform/)은 `docs/data/*.json`을 그대로 읽는다.
화면에서 쓰는 숫자·문구가 서로 어긋나지 않도록 데이터 단계에서 검사한다.

1. 모의투자 실현손익(P0-4): `sim.stats.realized_pnl_krw` == 매도 거래 net_pnl_krw 합계.
   `sim_history` 마지막 점도 같은 값이어야 하고, 실현+평가+기타 = 총자산-초기자본.
2. 승률 신뢰성(P0-3): 승률을 표시하려면 표본(closed_trades)이 함께 있어야 한다.
3. 기준시각(P0-2): meta/ai_brief 에 날짜가 들어간 생성 시각이 있어야 한다.
4. 내부 용어(P0-4): 사용자에게 보이는 사유 문구에 RR·EXIT_* 같은 내부 코드가 남지 않는다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"


def _load(name: str) -> dict:
    path = DATA / name
    if not path.exists():
        pytest.skip(f"스냅샷이 없습니다: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def test_realized_pnl_matches_trade_ledger():
    """실현손익은 거래 원장 합계와 같아야 한다(+258,105 vs +261,314 불일치 재발 방지).

    창(최근 60건) 값은 `stats.realized_pnl_krw`, 전체 원장 누적은
    `stats.realized_pnl_krw_total` 이다. sim_history 는 누적 값을 쓴다.
    """
    sim = _load("sim.json")
    sells = [t for t in sim.get("trades") or [] if t.get("action") == "SELL"]
    ledger = round(sum(float(t.get("net_pnl_krw") or 0) for t in sells))
    stats = sim.get("stats") or {}
    assert int(stats.get("realized_pnl_krw") or 0) == ledger

    total = stats.get("realized_pnl_krw_total")
    if total is not None:
        # 누적은 창 합계보다 크거나 같다(창 밖 거래 손익 포함).
        assert int(total) >= ledger
        closed_total = stats.get("closed_trades_total")
        if closed_total is not None:
            assert int(closed_total) >= int(stats.get("closed_trades") or 0)

    expected_realized = int(total) if total is not None else ledger
    hist = _load("sim_history.json")
    init = int(hist.get("initial_capital_krw") or sim.get("initial_capital_krw"))
    last = (hist.get("points") or [])[-1]
    assert int(last.get("realized_pnl_krw") or 0) == expected_realized
    assert (
        int(last["realized_pnl_krw"]) + int(last["unrealized_pnl_krw"]) + int(last.get("other_pnl_krw") or 0)
        == int(last["sim_total_krw"]) - init
    )


def test_win_rate_always_has_sample_size():
    """승률을 보여 주려면 청산 거래 수(표본)가 함께 있어야 한다 — UI가 5건 미만이면 %를 숨긴다."""
    sim = _load("sim.json")
    stats = sim.get("stats") or {}
    assert "closed_trades" in stats
    if stats.get("win_rate_pct") is not None:
        assert isinstance(stats["closed_trades"], int) and stats["closed_trades"] > 0


def test_timestamps_carry_date():
    """기준시각 표기(P0-2): meta·AI 브리핑 생성 시각에 날짜가 포함된다."""
    meta = _load("meta.json")
    ai_brief = _load("ai_brief.json")
    for doc, key in ((meta, "generated_at"), (ai_brief, "generated_at")):
        value = str(doc.get(key) or "")
        assert re.match(r"^\d{4}-\d{2}-\d{2}T", value), f"{key} 날짜 누락: {value!r}"


def test_no_internal_terms_in_user_facing_reasons():
    """사유 문구에 RR·EXIT_* 같은 내부 용어가 그대로 노출되지 않는다(P0-4)."""
    sim = _load("sim.json")
    offenders = []
    for trade in sim.get("trades") or []:
        reason = str(trade.get("reason") or "")
        if re.search(r"(^|[^가-힣A-Za-z])RR\s", reason) or "EXIT_" in reason or "ENTRY_" in reason:
            offenders.append(reason)
    assert not offenders, f"내부 용어 노출: {offenders[:3]}"

    # 매도 규칙 라벨은 한글 설명이어야 한다(코드만 덩그러니 두지 않는다).
    for rule in (sim.get("strategy") or {}).get("sell") or []:
        label = str(rule.get("label") or "")
        assert label and rule.get("code", "") not in label
