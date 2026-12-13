// Phase 17-C-3: 래리 코너스 RSI-2 (200·2·10·5) 눌림목 신호 · 한국장 10년 백테스트 UI
import { state } from "./state.js";
import { esc, fmtPct, pctClass } from "./utils.js";

export const RSI2_SIGNALS_URL = "data/rsi2_signals.json";
export const RSI2_BACKTEST_URL = "data/rsi2_backtest.json";
export const RSI2_NOTE_TEXT = "RSI-2는 과거 가격 규칙 신호입니다 · 미래 수익 보장 아님 · 투자 조언 아님";

const STATE_LABELS = {
  signal: "눌림목 신호(오늘 종가 기준)",
  near: "눌림 임박(근접)",
  in_trend: "200일선 위(과매도 아님)",
  below_ma200: "200일선 하회(추세 아님)",
  insufficient: "표본 부족",
};

function isFiniteNum(v) {
  return typeof v === "number" && Number.isFinite(v);
}

export function getRsi2Item(ticker) {
  if (!ticker || !state.rsi2Signals || !state.rsi2Signals.items) return null;
  return state.rsi2Signals.items[ticker] || null;
}

export function isRsi2Signal(ticker) {
  if (!ticker || !state.rsi2Signals) return false;
  if (Array.isArray(state.rsi2Signals.signals)) {
    return state.rsi2Signals.signals.includes(ticker);
  }
  return getRsi2Item(ticker)?.state === "signal";
}

function buildRsi2Tooltip(item) {
  const rsiTxt = isFiniteNum(item.rsi2) ? item.rsi2.toFixed(1) : "—";
  const g200 = isFiniteNum(item.gap_ma200_pct) ? fmtPct(item.gap_ma200_pct, 1) : "—";
  const g5 = isFiniteNum(item.gap_ma5_pct) ? fmtPct(item.gap_ma5_pct, 1) : "—";
  const parts = [`RSI(2) ${rsiTxt}`, `200일선 ${g200}`, `5일선 ${g5}`];
  const btRes = state.rsi2Backtest?.result;
  if (btRes && isFiniteNum(btRes.win_rate_pct) && isFiniteNum(btRes.trades) && btRes.trades > 0) {
    parts.push(`10년 백테스트 승률 ${btRes.win_rate_pct.toFixed(1)}%(${btRes.trades.toLocaleString("ko-KR")}건)`);
  }
  return parts.join(" · ");
}

/**
 * 관심 탭 카드(wl-row-3 / wl-mc-line 아래) 1줄 HTML.
 * signal일 때만 배지 "눌림목", near는 회색 1줄, in_trend·below_ma200·insufficient는 줄 자체를 만들지 않는다.
 */
export function renderWatchCardRsi2Line(ticker) {
  const item = getRsi2Item(ticker);
  if (!item) return "";
  if (item.state !== "signal" && item.state !== "near") return "";
  if (!isFiniteNum(item.rsi2)) return "";

  const tip = buildRsi2Tooltip(item);
  if (item.state === "signal") {
    const g200 = isFiniteNum(item.gap_ma200_pct) ? fmtPct(item.gap_ma200_pct, 1) : "—";
    return `<div class="wl-rsi2-line" title="${esc(tip)}">📉 RSI-2 <b>${item.rsi2.toFixed(1)}</b> · 200일선 ${esc(g200)} <span class="rsi2-badge">눌림목</span></div>`;
  }
  return `<div class="wl-rsi2-line is-near" title="${esc(tip)}">RSI-2 ${item.rsi2.toFixed(1)} (근접)</div>`;
}

/**
 * 관심 그리드 아래 면책 1줄(#rsi2-note) 표시/숨김.
 */
export function updateWatchlistRsi2Note() {
  const el = document.getElementById("rsi2-note");
  if (!el) return;
  if (!state.rsi2Signals) {
    el.classList.add("hidden");
    return;
  }
  el.textContent = RSI2_NOTE_TEXT;
  el.classList.remove("hidden");
}

/**
 * 종목 탭 목록 행의 RSI-2 배지 (signal 종목만).
 */
export function renderStockRowRsi2Badge(ticker) {
  if (!isRsi2Signal(ticker)) return "";
  const item = getRsi2Item(ticker);
  const tip = item ? buildRsi2Tooltip(item) : "RSI-2 눌림목 신호";
  return ` <span class="rsi2-row-badge" title="${esc(tip)}">RSI-2</span>`;
}

/**
 * 종목 상세 접이식 카드(#detail-rsi2-card).
 * rsi2_signals.json의 items에 있는 유효 종목만 표시, 그 외에는 숨긴다.
 */
export function renderDetailRsi2Card(sig) {
  const card = document.getElementById("detail-rsi2-card");
  if (!card) return;

  const item = sig ? getRsi2Item(sig.ticker) : null;
  if (!item || item.state === "insufficient" || !isFiniteNum(item.rsi2)) {
    card.classList.add("hidden");
    card.innerHTML = "";
    return;
  }

  const g200 = isFiniteNum(item.gap_ma200_pct) ? fmtPct(item.gap_ma200_pct, 1) : "—";
  const g5 = isFiniteNum(item.gap_ma5_pct) ? fmtPct(item.gap_ma5_pct, 1) : "—";
  const stateLabel = STATE_LABELS[item.state] || item.state;
  const badgeHtml =
    item.state === "signal"
      ? `<span class="rsi2-badge">눌림목</span>`
      : item.state === "near"
      ? `<span class="badge badge-muted">근접</span>`
      : "";

  const code = String(sig.code || item.code || "");
  const tkBt = code ? state.rsi2Backtest?.by_ticker?.[code] : null;
  const tkBtHtml =
    tkBt && isFiniteNum(tkBt.trades) && tkBt.trades > 0
      ? `<p class="detail-rsi2-line">이 종목 과거 <strong>${tkBt.trades.toLocaleString("ko-KR")}건</strong> · 승률 <strong>${Number(tkBt.win_rate_pct).toFixed(1)}%</strong> · 평균 <strong class="${pctClass(tkBt.avg_ret_pct)}">${fmtPct(tkBt.avg_ret_pct, 2)}</strong></p>`
      : "";

  card.innerHTML = `
    <summary class="mc-summary">
      <span>📉 RSI-2 눌림목 (200·2·10·5)</span>
      <span class="mc-summary-right">
        ${badgeHtml}
        <span class="hint">RSI(2) ${item.rsi2.toFixed(1)}</span>
      </span>
    </summary>
    <div class="mc-body detail-rsi2-body">
      <p class="detail-rsi2-line">RSI(2) <strong>${item.rsi2.toFixed(1)}</strong> · 200일선 <strong class="${pctClass(item.gap_ma200_pct)}">${esc(g200)}</strong> · 5일선 <strong class="${pctClass(item.gap_ma5_pct)}">${esc(g5)}</strong></p>
      <p class="detail-rsi2-line">상태: <strong>${esc(stateLabel)}</strong></p>
      ${tkBtHtml}
      <p class="hint detail-rsi2-foot">과거 규칙 신호 · 5일선 청산 가정 · 투자 조언 아님</p>
    </div>
  `;
  card.classList.remove("hidden");
}

/**
 * 대시보드(요약 탭) RSI-2 한국장 10년 백테스트 카드(#rsi2-backtest-section).
 * rsi2_backtest.json이 없으면 섹션 숨김(콘솔 0).
 */
export function renderRsi2BacktestSection() {
  const sec = document.getElementById("rsi2-backtest-section");
  if (!sec) return;

  const doc = state.rsi2Backtest;
  const res = doc?.result;
  if (!doc || !res || !isFiniteNum(res.trades)) {
    sec.classList.add("hidden");
    sec.innerHTML = "";
    return;
  }

  const winTo = doc.window?.to || (doc.generated_at ? String(doc.generated_at).slice(0, 10) : "—");
  const years = doc.window?.years || 10;
  const trades = res.trades;
  const conf = res.confidence || "낮음";
  const isLowConf = conf === "낮음" || trades < 30;
  const confBadgeCls = conf === "높음" ? "badge-emerald" : conf === "보통" ? "badge-accent" : "badge-amber";
  const confLabel = isLowConf ? `표본 부족(${trades}건)` : `신뢰도 ${conf}`;

  const winRateVal = isLowConf
    ? `표본 부족 <span class="rsi2-kpi-sub">(${trades}건)</span>`
    : `${Number(res.win_rate_pct).toFixed(1)}% <span class="rsi2-kpi-sub">(${trades.toLocaleString("ko-KR")}건)</span>`;
  const avgRetStr = isFiniteNum(res.avg_ret_pct) ? fmtPct(res.avg_ret_pct, 2) : "—";
  const mddStr = isFiniteNum(res.mdd_pct) ? `${res.mdd_pct.toFixed(1)}%` : "—";
  const holdStr = isFiniteNum(res.avg_hold_days) ? `${res.avg_hold_days.toFixed(1)}일` : "—";

  const er = res.exit_reasons || {};
  const closeVar = doc.variants?.close_entry;
  const closeVarHtml =
    closeVar && isFiniteNum(closeVar.trades)
      ? `<p class="rsi2-bt-variant">종가 진입 변형: <strong>${closeVar.trades.toLocaleString("ko-KR")}건</strong> · 승률 <strong>${Number(closeVar.win_rate_pct).toFixed(1)}%</strong> · 평균 <strong class="${pctClass(closeVar.avg_ret_pct)}">${fmtPct(closeVar.avg_ret_pct, 2)}</strong></p>`
      : "";

  const byYear = doc.by_year && typeof doc.by_year === "object" ? Object.entries(doc.by_year).sort((a, b) => a[0].localeCompare(b[0])) : [];
  const yearCardsHtml = byYear
    .map(
      ([yr, yv]) => `
      <div class="rsi2-year-cell">
        <div class="rsi2-year-head"><strong>${esc(yr)}</strong><span>${Number(yv.trades || 0).toLocaleString("ko-KR")}건</span></div>
        <div class="rsi2-year-stat">승률 ${Number(yv.win_rate_pct || 0).toFixed(1)}% · <span class="${pctClass(yv.avg_ret_pct)}">${fmtPct(yv.avg_ret_pct, 2)}</span></div>
      </div>`
    )
    .join("");

  const caveats = Array.isArray(doc.caveats) ? doc.caveats.filter((c) => typeof c === "string" && c.trim()) : [];
  const disclaimer = doc.disclaimer || "과거 데이터 백테스트 · 미래 수익 보장 아님 · 투자 조언 아님";

  sec.innerHTML = `
    <div class="card rsi2-bt-card">
      <div class="section-head compact rsi2-bt-head">
        <h2 id="rsi2-bt-title">📉 RSI-2 눌림목 (200·2·10·5) — 한국장 ${esc(String(years))}년 백테스트</h2>
        <div class="rsi2-bt-meta">
          <span class="hint">기준 ${esc(winTo)}</span>
          <span class="badge ${confBadgeCls}">${esc(confLabel)}</span>
        </div>
      </div>
      <p class="rsi2-bt-rule">200일선 위 + RSI(2) ≤ 10 매수 → 5일선 돌파 청산 · 최대 10일 · 손절 −7% · 비용 0.23%p</p>
      <div class="rsi2-bt-kpis">
        <div class="rsi2-kpi">
          <span class="rsi2-kpi-lbl">승률</span>
          <strong class="rsi2-kpi-val">${winRateVal}</strong>
        </div>
        <div class="rsi2-kpi">
          <span class="rsi2-kpi-lbl">평균 수익률</span>
          <strong class="rsi2-kpi-val ${pctClass(res.avg_ret_pct)}">${esc(avgRetStr)} <span class="rsi2-kpi-sub">/ 거래</span></strong>
        </div>
        <div class="rsi2-kpi">
          <span class="rsi2-kpi-lbl">MDD</span>
          <strong class="rsi2-kpi-val text-down">${esc(mddStr)}</strong>
        </div>
        <div class="rsi2-kpi">
          <span class="rsi2-kpi-lbl">평균 보유</span>
          <strong class="rsi2-kpi-val">${esc(holdStr)}</strong>
        </div>
      </div>
      <details class="inline-fold rsi2-bt-fold">
        <summary>연도별 · 청산사유 · 민감도</summary>
        <div class="inline-fold-body">
          <div class="rsi2-exit-grid">
            <div class="rsi2-exit-cell"><span>5일선 청산</span><strong>${isFiniteNum(er.ma5_pct) ? er.ma5_pct.toFixed(1) : "—"}%</strong></div>
            <div class="rsi2-exit-cell"><span>손절(−7%)</span><strong>${isFiniteNum(er.stop_pct) ? er.stop_pct.toFixed(1) : "—"}%</strong></div>
            <div class="rsi2-exit-cell"><span>보유상한(10일)</span><strong>${isFiniteNum(er.max_hold_pct) ? er.max_hold_pct.toFixed(1) : "—"}%</strong></div>
          </div>
          ${closeVarHtml}
          ${yearCardsHtml ? `<div class="rsi2-year-grid">${yearCardsHtml}</div>` : ""}
        </div>
      </details>
      ${caveats.length ? `<p class="hint rsi2-bt-foot">${esc(caveats.join(" · "))}</p>` : ""}
      <p class="hint rsi2-bt-foot">${esc(disclaimer)} · 기준 ${esc(winTo)}</p>
    </div>
  `;
  sec.classList.remove("hidden");
}
