"""P1 UI 대개편 계약 테스트 (2026-12-31) — 요약 탭 재배치 · 레거시 UI 제거 · 휴장일 표기.

화면이 다시 예전 순서·죽은 요소로 되돌아가지 않게 고정한다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def _html() -> str:
    return (DOCS / "index.html").read_text(encoding="utf-8")


def test_krx_holidays_js_mirrors_config_json():
    cfg = json.loads((ROOT / "config" / "krx_holidays.json").read_text(encoding="utf-8"))
    src = (DOCS / "js" / "krx_holidays.js").read_text(encoding="utf-8")
    m = re.search(r"export const KRX_HOLIDAYS = \[(.*?)\];", src, re.S)
    assert m, "KRX_HOLIDAYS 배열을 찾지 못했습니다"
    js_days = re.findall(r'"(\d{4}-\d{2}-\d{2})"', m.group(1))
    assert js_days == cfg, "docs/js/krx_holidays.js 와 config/krx_holidays.json 이 다릅니다"


def test_summary_tab_section_order():
    html = _html()
    tab = html[html.index('id="tab-market"') : html.index('id="tab-watch"')]
    order = [
        "action-feed-section",
        "sec-market",
        "sec-picks",
        "sec-issues",
        "sec-heatmap",
        "sec-top10",
        "verify-stats-fold",
        "ai-brief-section",
        "ai-debate-section",
    ]
    positions = [tab.index(f'id="{oid}"') for oid in order]
    assert positions == sorted(positions), f"요약 탭 섹션 순서가 다릅니다: {positions}"


def test_watch_tab_no_longer_has_heatmap_or_top10_or_manage_btn():
    html = _html()
    watch = html[html.index('id="tab-watch"') : html.index('id="tab-stocks"')]
    assert 'id="sec-heatmap"' not in watch
    assert 'id="sec-top10"' not in watch
    # 고급: 서버(PAT) 편집 버튼은 "내 설정 > 고급"으로 이동
    settings = html[html.index('id="my-settings-modal"') :]
    assert 'id="wl-manage-btn"' in settings
    assert 'id="my-open-gemini-btn"' in settings


def test_verify_stats_fold_is_collapsed_and_contains_stats_sections():
    html = _html()
    assert '<details class="card verify-stats-fold" id="verify-stats-fold">' in html
    fold = html[html.index('id="verify-stats-fold"') : html.index('id="ai-brief-section"')]
    for sid in ("signal-perf-section", "calibration-section", "buyline-backtest-section", "rsi2-backtest-section"):
        assert f'id="{sid}"' in fold
    # rsi2 10년 백테스트(기준 12-14 · 낡음)는 요약에서 숨김
    app_js = (DOCS / "app.js").read_text(encoding="utf-8")
    assert "renderRsi2BacktestSection()" not in app_js


def test_ai_sections_are_collapsed_details_at_bottom():
    html = _html()
    assert '<details class="card ai-brief-card ai-brief-fold hidden" id="ai-brief-section">' in html
    assert '<details class="card ai-debate-fold" id="ai-debate-section"' in html


def test_action_feed_is_8_and_holdings_first():
    src = (DOCS / "js" / "market.js").read_text(encoding="utf-8")
    assert "actions.slice(0, 8)" in src
    # 보유 익절·손절 근접은 priority 0 (최우선)
    assert "priority: 0, order: 1" in src
    assert "priority: 0, order: 2" in src
    # 익절 근접 문턱: 목표의 25%(최소 3%p) — 목표 +15%면 +11.25%부터
    assert "Math.max(3, Math.abs(tpPct) * 0.25)" in src


def test_watch_cards_default_six_and_two_line_ai_text():
    const = (DOCS / "js" / "constants.js").read_text(encoding="utf-8")
    assert "WL_DEFAULT_LIMIT = 6" in const
    css = (DOCS / "style.css").read_text(encoding="utf-8")
    block = css[css.index(".wl-ai-line {") :]
    block = block[: block.index("}")]
    assert "-webkit-line-clamp: 2" in block
    assert "white-space: normal" in block


def test_picks_market_toggle_and_backend_hook():
    html = _html()
    assert 'id="picks-market-seg"' in html
    assert 'data-picks-market="KR"' in html
    assert 'data-picks-market="US"' in html
    src = (DOCS / "js" / "market.js").read_text(encoding="utf-8")
    # P2 추천 엔진 v2 가 내려 줄 market.top_picks 를 우선 사용
    assert "state.market?.top_picks" in src
    assert "renderTopPicks" in src


def test_dead_pickle_and_exact_backtest_ui_removed():
    app = (DOCS / "app.js").read_text(encoding="utf-8")
    sim = (DOCS / "js" / "sim.js").read_text(encoding="utf-8")
    html = _html()
    assert "sim_pickle.json" not in app
    assert "backtest/latest.json" not in app
    assert "simPickle" not in app and "simPickle" not in sim
    assert "renderExactBacktestCard" not in sim
    assert "피클 실시간" not in sim
    assert 'id="sim-pickle-section"' not in html
    assert 'id="sim-exact-bt-card"' not in html
    assert 'id="sim-orders-log-section"' in html


def test_sim_strategy_slim_and_trades_default_five():
    sim = (DOCS / "js" / "sim.js").read_text(encoding="utf-8")
    state = (DOCS / "js" / "state.js").read_text(encoding="utf-8")
    assert "strategy-card-slim" in sim
    assert "simTradesLimit: 5" in state


def test_detail_verify_fold_groups_five_blocks():
    html = _html()
    start = html.index('id="detail-verify-fold"')
    end = html.index('id="detail-rsi2-card"></details>', start) + len('id="detail-rsi2-card"></details>')
    fold = html[start:end]
    for cid in ("detail-backtest-card", "detail-buyline-card", "detail-sim-card", "mc-details", "detail-rsi2-card"):
        assert f'id="{cid}"' in fold, f"{cid} 이 검증 아코디언 밖에 있습니다"
    assert '<details class="card verify-fold" id="detail-verify-fold">' in html


def test_ai_key_prompt_removed_and_rule_debate_label():
    ai = (DOCS / "js" / "ai.js").read_text(encoding="utf-8")
    assert "ai-key-prompt" not in ai
    assert "지표 기반 3관점 요약" in ai
    assert "isRuleDebate" in ai
    assert "내 설정 &gt; 고급" in ai or "내 설정 > 고급" in ai


def test_humanized_internal_codes():
    utils = (DOCS / "js" / "utils.js").read_text(encoding="utf-8")
    for code, ko in (
        ("falling_knife", "하락 추세 급락"),
        ("pullback_in_uptrend", "상승 추세 눌림목"),
        ("overheated", "단기 과열"),
        ("fake_rebound", "거짓 반등(거래량 미동반)"),
    ):
        assert code in utils and ko in utils
    assert "MODEL_LABEL" in utils


def test_holiday_labels_present_in_js():
    utils = (DOCS / "js" / "utils.js").read_text(encoding="utf-8")
    nav = (DOCS / "js" / "nav.js").read_text(encoding="utf-8")
    assert "휴장일 (최근 거래일 종가 기준)" in utils
    assert "휴장일 스냅샷" in nav
    assert "종가 기준" in nav
