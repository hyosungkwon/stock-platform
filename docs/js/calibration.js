import { state } from "./state.js";
import { esc, fmtNum, fmtPct, pctClass } from "./utils.js";

const BUCKET_DEFS = [
  ["5", "5점"],
  ["6", "6점"],
  ["7", "7점"],
  ["8", "8점+"],
];

const HORIZON_LABELS = {
  "5d": "5일",
  "10d": "10일",
  "20d": "20일",
};

// 로컬 상태만 유지 (localStorage 저장 없음)
let calHorizon = "5d";

function syncHorizonButtons() {
  document.querySelectorAll("#calibration-horizon-group [data-cal-horizon]").forEach((btn) => {
    const active = btn.dataset.calHorizon === calHorizon;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
}

export function bindCalibrationEvents() {
  document.querySelectorAll("#calibration-horizon-group [data-cal-horizon]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = btn.dataset.calHorizon;
      if (!HORIZON_LABELS[next]) return;
      calHorizon = next;
      syncHorizonButtons();
      renderCalibrationSection();
    });
  });
}

export function renderCalibrationSection() {
  const sec = document.getElementById("calibration-section");
  const bucketsEl = document.getElementById("calibration-buckets");
  const verdictEl = document.getElementById("calibration-verdict");
  const doc = state.signalPerf;

  if (!sec || !bucketsEl || !verdictEl) return;

  const byScore = doc?.by_score;
  if (!byScore || typeof byScore !== "object") {
    sec.classList.add("hidden");
    bucketsEl.innerHTML = "";
    verdictEl.textContent = "";
    return;
  }

  const hasAnyBucket = BUCKET_DEFS.some(([k]) => byScore[k] && typeof byScore[k] === "object");
  if (!hasAnyBucket) {
    sec.classList.add("hidden");
    bucketsEl.innerHTML = "";
    verdictEl.textContent = "";
    return;
  }

  sec.classList.remove("hidden");
  syncHorizonButtons();

  const minN = Number(doc.calibration_meta?.min_n || 5);
  const hKey = HORIZON_LABELS[calHorizon] ? calHorizon : "5d";
  const hLabel = HORIZON_LABELS[hKey];

  bucketsEl.innerHTML = BUCKET_DEFS.map(([key, label]) => {
    const row = byScore[key] || {};
    const ev = Number(row[`evaluated_${hKey}`] ?? 0);
    const hit = row[`hit_rate_${hKey}_pct`];
    const avg = row[`avg_ret_${hKey}_pct`];
    const insufficient = ev < minN || hit == null || avg == null;

    if (insufficient) {
      return `
        <div class="calibration-bucket is-low" data-cal-bucket="${esc(key)}">
          <div class="calibration-bucket-head">
            <strong class="calibration-bucket-score">${esc(label)}</strong>
            <span class="calibration-bucket-n">표본 ${ev}건</span>
          </div>
          <div class="calibration-bucket-stat is-muted">표본 부족(${ev}건)</div>
        </div>`;
    }

    const retCls = pctClass(avg);
    return `
      <div class="calibration-bucket" data-cal-bucket="${esc(key)}">
        <div class="calibration-bucket-head">
          <strong class="calibration-bucket-score">${esc(label)}</strong>
          <span class="calibration-bucket-n">${ev}건</span>
        </div>
        <div class="calibration-bucket-stat">
          <span>${esc(hLabel)} 적중 <strong>${fmtNum(hit, 1)}%</strong></span>
          <span class="calibration-sep" aria-hidden="true">·</span>
          <span>평균 <strong class="${retCls}">${fmtPct(avg, 2)}</strong></span>
        </div>
      </div>`;
  }).join("");

  const isMonotonic = Boolean(doc.calibration_meta?.monotonic);
  const verdictTxt = isMonotonic
    ? "점수가 높을수록 5일 기대수익이 높습니다"
    : "점수와 성과가 단조롭지 않습니다 — 표본을 더 모읍니다";
  verdictEl.className = `calibration-verdict ${isMonotonic ? "is-mono" : "is-flat"}`;
  verdictEl.textContent = verdictTxt;
}

export function renderDetailReliabilityBadge(sig) {
  const el = document.getElementById("detail-reliability-badge");
  if (!el) return;

  const byTicker = state.signalPerf?.by_ticker;
  const entry = sig && byTicker && typeof byTicker === "object"
    ? (byTicker[String(sig.code)] || byTicker[sig.ticker] || null)
    : null;

  if (!entry || typeof entry !== "object") {
    el.classList.add("hidden");
    el.innerHTML = "";
    el.removeAttribute("title");
    return;
  }

  el.classList.remove("hidden");
  const ev5 = Number(entry.evaluated_5d ?? 0);
  const grade = entry.grade;
  const hit5 = entry.hit_rate_5d_pct;
  const avg5 = entry.avg_ret_5d_pct;

  if (grade && hit5 != null) {
    const pillCls = grade === "A" ? "badge-emerald" : grade === "B" ? "badge-amber" : "badge-muted";
    el.innerHTML = `
      <span class="badge ${pillCls}">신뢰 ${esc(grade)}</span>
      <span class="detail-reliability-text">5일 적중 <strong>${fmtNum(hit5, 1)}%</strong> (${ev5}건)</span>`;
    el.title = avg5 != null
      ? `5일 평균 수익 ${fmtPct(avg5, 2)} · 누적 ${Number(entry.count || ev5)}건`
      : `누적 ${Number(entry.count || ev5)}건`;
  } else {
    el.innerHTML = `
      <span class="badge badge-muted">신뢰 —</span>
      <span class="detail-reliability-text">표본 부족(${ev5}건)</span>`;
    el.title = `5일 채점 표본 ${ev5}건 (최소 5건 이상부터 등급 산출)`;
  }
}
