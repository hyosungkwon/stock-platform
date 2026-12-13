// Phase 17-A: 서버 몬테카를로 목표·손절 도달 확률 UI (관심 카드 1줄 · 종목 상세 2칸 지표)
import { state } from "./state.js";
import { esc, fmtKstDateTime, fmtPct } from "./utils.js";

export const MONTECARLO_DATA_URL = "data/montecarlo.json";
export const MC_DISCLAIMER_FULL = "과거 변동성 기반 시뮬레이션 · 미래 예측·투자 조언 아님";
export const MC_DISCLAIMER_SHORT = "과거 변동성 기반(투자 조언 아님)";

function isFiniteNum(v) {
  return typeof v === "number" && Number.isFinite(v);
}

export function getMcItem(ticker) {
  if (!ticker || !state.montecarlo || !state.montecarlo.items) return null;
  const item = state.montecarlo.items[ticker];
  if (!item || !isFiniteNum(item.target_hit_prob) || !isFiniteNum(item.stop_hit_prob)) {
    return null;
  }
  return item;
}

/**
 * 관심 탭 카드(wl-row-3 아래) 1줄 HTML.
 * 유효 확률이 없으면 빈 문자열 반환(빈 줄·"데이터 없음" 금지).
 */
export function renderWatchCardMcLine(ticker) {
  const item = getMcItem(ticker);
  if (!item) return "";
  const tProb = Math.round(item.target_hit_prob);
  const sProb = Math.round(item.stop_hit_prob);
  const tPctStr = isFiniteNum(item.target_pct) ? fmtPct(item.target_pct, 1) : "목표";
  const sPctStr = isFiniteNum(item.stop_pct) ? fmtPct(item.stop_pct, 1) : "손절";
  const horizon = state.montecarlo?.horizon_days || 20;
  const nPaths = state.montecarlo?.n_paths || 10000;
  const tip = `목표 ${tPctStr} / 손절 ${sPctStr} · ${nPaths.toLocaleString("ko-KR")}경로 ${horizon}거래일 · ${MC_DISCLAIMER_SHORT}`;
  return `<div class="wl-mc-line" title="${esc(tip)}">🎯 목표 먼저 <b class="text-up">${tProb}%</b> · 손절 먼저 <b class="text-down">${sProb}%</b></div>`;
}

/**
 * 관심 탭 하단 면책 1줄(#wl-mc-note) 표시/숨김.
 */
export function updateWatchlistMcNote(hasVisibleMc) {
  const el = document.getElementById("wl-mc-note");
  if (!el) return;
  if (!hasVisibleMc || !state.montecarlo) {
    el.classList.add("hidden");
    return;
  }
  el.textContent = `목표·손절 확률은 ${MC_DISCLAIMER_FULL}`;
  el.classList.remove("hidden");
}

/**
 * 종목 상세 #mc-details summary 배지("서버 10,000회") + #mc-server-probs 2칸 지표 렌더.
 * montecarlo.json 부재 또는 해당 종목 확률 null 시 전부 숨김(콘솔 에러 0).
 */
export function renderDetailMonteCarlo(sig) {
  const badge = document.getElementById("mc-server-badge");
  const box = document.getElementById("mc-server-probs");
  if (!box && !badge) return;

  const item = sig ? getMcItem(sig.ticker) : null;
  if (!item) {
    if (badge) badge.classList.add("hidden");
    if (box) {
      box.classList.add("hidden");
      box.innerHTML = "";
    }
    return;
  }

  const nPaths = state.montecarlo?.n_paths || 10000;
  const horizon = state.montecarlo?.horizon_days || 20;
  if (badge) {
    badge.textContent = `서버 ${nPaths.toLocaleString("ko-KR")}회`;
    badge.classList.remove("hidden");
  }

  if (box) {
    const tPct = isFiniteNum(item.target_pct) ? fmtPct(item.target_pct, 1) : "";
    const sPct = isFiniteNum(item.stop_pct) ? fmtPct(item.stop_pct, 1) : "";
    const med = isFiniteNum(item.median_20d_pct) ? fmtPct(item.median_20d_pct, 1) : "—";
    const var95 = isFiniteNum(item.var_95_20d_pct) ? fmtPct(item.var_95_20d_pct, 1) : "—";
    const stamp = state.montecarlo?.generated_at ? fmtKstDateTime(state.montecarlo.generated_at, false) : "";
    const metaParts = [
      `${horizon}일 중앙값 ${med}`,
      `5% VaR ${var95}`,
      ...(stamp ? [`기준 ${stamp}`] : []),
      MC_DISCLAIMER_SHORT,
    ];

    box.innerHTML = `
      <div class="mc-server-grid">
        <div class="mc-server-cell">
          <span class="mc-server-lbl">목표 ${esc(tPct)} 먼저</span>
          <strong class="mc-server-val text-up">${item.target_hit_prob.toFixed(1)}%</strong>
        </div>
        <div class="mc-server-cell">
          <span class="mc-server-lbl">손절 ${esc(sPct)} 먼저</span>
          <strong class="mc-server-val text-down">${item.stop_hit_prob.toFixed(1)}%</strong>
        </div>
      </div>
      <p class="hint mc-server-meta">${esc(metaParts.join(" · "))}</p>
    `;
    box.classList.remove("hidden");
  }
}
