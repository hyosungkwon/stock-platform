"""화면 계약 회귀 테스트 — 남은 P1/P2 UI 항목이 다시 빠지지 않게.

- 관심 탭 배지: `매수 근접`(신호 등급과 혼동) 대신 `📍 가격선 근접` + 툴팁 설명
- 모바일 필터 칩 가로 스크롤 힌트(.chip-row 오른쪽 페이드)
- 차트 X축 해가 바뀌는 눈금에 연도 표기
- 모의투자 실현손익 칩: 창(최근 60건)이 아니라 전체 원장 누적값을 쓴다
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def test_near_badge_separates_price_line_from_signal_grade():
    src = (DOCS / "js" / "market.js").read_text(encoding="utf-8")
    assert "📍 가격선 근접" in src
    assert "신호 등급과는 별개" in src
    # 화면에 그대로 노출되는 '매수 근접' 배지는 없어야 한다(주석 언급은 허용).
    assert ">매수 근접<" not in src
    assert "badge\">매수 근접" not in src


def test_chip_rows_have_horizontal_scroll_hint():
    css = (DOCS / "style.css").read_text(encoding="utf-8")
    block = css[css.index(".chip-row {") : css.index(".chip-row::-webkit-scrollbar")]
    assert "overflow-x: auto" in block
    assert "mask-image" in block


def test_chart_x_axis_shows_year_on_change():
    src = (DOCS / "js" / "charts.js").read_text(encoding="utf-8")
    assert "raw.slice(0, 4) !== raw.slice(0, 4)" in src.replace("prev.slice(0, 4)", "raw.slice(0, 4)")
    assert "index === 0 || yearChanged" in src


def test_sim_stats_use_cumulative_realized_pnl():
    src = (DOCS / "js" / "sim.js").read_text(encoding="utf-8")
    assert "realized_pnl_krw_total" in src
    assert "closed_trades_total" in src
    # 창 기준 값만 쓰던 예전 코드로 되돌아가지 않았는지(창 표본 안내 문구 유지).
    assert "windowMax" in src
