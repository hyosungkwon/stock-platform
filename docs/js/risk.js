import { openTicker } from "./nav.js";
import { state } from "./state.js";
import { esc, fmtKstDateTime } from "./utils.js";

function formatAsOfStamp(iso) {
  if (!iso) return "—";
  const txt = fmtKstDateTime(iso);
  return txt.replace(/^업데이트\s*/, "");
}

export function renderRiskSection() {
  const sec = document.getElementById("risk-section");
  const summaryEl = document.getElementById("risk-summary");
  const warnEl = document.getElementById("risk-warnings");
  const rebEl = document.getElementById("risk-rebalance");
  const footEl = document.getElementById("risk-footnote");
  const doc = state.risk;

  if (!sec || !summaryEl || !warnEl || !rebEl || !footEl) return;
  if (!doc || typeof doc !== "object") {
    sec.classList.add("hidden");
    return;
  }

  sec.classList.remove("hidden");

  // 1) summary_lines 3줄 (1줄 노출 + 2~3줄 2칸 지표 그리드: 390px 1열 → 480px+ 2열)
  const lines = Array.isArray(doc.summary_lines) ? doc.summary_lines : [];
  const line0 = String(lines[0] || "—");
  const line1 = String(lines[1] || "포트폴리오 변동성 —");
  const line2 = String(lines[2] || "상위 상관 —");
  summaryEl.innerHTML = `
    <div class="risk-lead-line">${esc(line0)}</div>
    <div class="risk-metrics-grid">
      <div class="risk-metric-cell">
        <span class="risk-metric-lbl">변동성</span>
        <strong class="risk-metric-val">${esc(line1)}</strong>
      </div>
      <div class="risk-metric-cell">
        <span class="risk-metric-lbl">상관 · 집중</span>
        <strong class="risk-metric-val">${esc(line2)}</strong>
      </div>
    </div>
  `;

  // 2) 경고 최대 3줄 (없으면 '특이 집중 없음' 1줄)
  const warnings = Array.isArray(doc.warnings) ? doc.warnings.slice(0, 3) : [];
  if (!warnings.length) {
    warnEl.innerHTML = `<div class="risk-warn-row is-ok">특이 집중 없음</div>`;
  } else {
    warnEl.innerHTML = warnings
      .map((w) => {
        const isWarn = String(w?.level || "info") === "warn";
        const cls = isWarn ? "is-warn" : "is-info";
        const tag = isWarn ? "주의" : "참고";
        return `<div class="risk-warn-row ${cls}"><span class="risk-tag">${tag}</span><span class="risk-warn-text">${esc(w?.text || "")}</span></div>`;
      })
      .join("");
  }

  // 3) 리밸런싱 제안 최대 3줄 (축소=파랑 · 확대=빨강 · CASH=회색 · 44px 터치)
  const rebs = Array.isArray(doc.rebalance) ? doc.rebalance.slice(0, 3) : [];
  if (!rebs.length) {
    rebEl.innerHTML = `<div class="risk-reb-empty">목표 비중 대비 큰 괴리(3% 이상) 없음</div>`;
  } else {
    rebEl.innerHTML = rebs
      .map((item) => {
        const ticker = String(item?.ticker || "");
        const action = String(item?.action || "");
        const text = String(item?.text || "");
        const isCash = ticker === "CASH";
        const toneCls = isCash ? "is-cash" : action === "확대" ? "is-up" : "is-down";
        const badgeTxt = isCash ? "현금" : action === "확대" ? "확대" : "축소";
        if (isCash || !ticker) {
          return `<div class="risk-reb-row ${toneCls}"><span class="risk-reb-badge">${esc(badgeTxt)}</span><span class="risk-reb-text">${esc(text)}</span></div>`;
        }
        return `<button type="button" class="risk-reb-row is-clickable ${toneCls}" data-risk-ticker="${esc(ticker)}"><span class="risk-reb-badge">${esc(badgeTxt)}</span><span class="risk-reb-text">${esc(text)}</span><span class="risk-reb-arrow" aria-hidden="true">›</span></button>`;
      })
      .join("");

    rebEl.querySelectorAll("[data-risk-ticker]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tk = btn.dataset.riskTicker;
        if (tk) openTicker(tk);
      });
    });
  }

  // 4) 각주 1줄
  const asOfRaw = doc.as_of?.sim_generated_at || doc.generated_at || "";
  footEl.textContent = `제안일 뿐이며 자동 주문은 발생하지 않습니다 · 기준 ${formatAsOfStamp(asOfRaw)}`;
}
