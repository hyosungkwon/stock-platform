/**
 * docs/js/compare.js — 2~3종목 나란히 비교 모달 + 포트폴리오 편중·상관관계 진단 UI (Phase 13-3).
 */

import { findSignal, getWatchlistMap, state } from "./state.js";
import { destroyChart, esc, fmtNum, fmtPct, fmtPrice, fmtShortDate, openSheet, pctClass, winRateParts } from "./utils.js";
import { ensureBacktest, ensureChartsFor, ensureTickerDetail } from "./lazy.js";
import { analyzePortfolioDiagnostics, calcNormalizedSeries, MAX_COMPARE } from "./compare_core.js";

const COMPARE_COLORS = ["#38bdf8", "#f87171", "#34d399"];

export function isInCompare(ticker) {
  return (state.compareTickers || []).includes(ticker);
}

export function syncDetailCompareBtn(ticker) {
  const btn = document.getElementById("detail-compare-btn");
  if (!btn) return;
  const active = isInCompare(ticker);
  btn.classList.toggle("active", active);
  btn.setAttribute("aria-pressed", String(active));
  btn.textContent = active ? "⚖ 비교 중" : "⚖ 비교";
}

export function renderCompareBar() {
  const bar = document.getElementById("compare-bar");
  const listEl = document.getElementById("compare-bar-chips");
  const openBtn = document.getElementById("compare-open-btn");
  if (!bar || !listEl) return;

  const tickers = state.compareTickers || [];
  if (!tickers.length) {
    bar.classList.add("hidden");
    listEl.innerHTML = "";
    return;
  }

  bar.classList.remove("hidden");
  listEl.innerHTML = tickers
    .map((t) => {
      const sig = findSignal(t);
      const label = sig ? sig.name : t;
      return `<button type="button" class="compare-pill" data-cmp-remove="${esc(t)}" title="비교에서 제거">${esc(label)} ✕</button>`;
    })
    .join("");

  listEl.querySelectorAll("[data-cmp-remove]").forEach((btn) => {
    btn.addEventListener("click", () => toggleCompareTicker(btn.dataset.cmpRemove));
  });

  if (openBtn) {
    openBtn.disabled = tickers.length < 2;
    openBtn.textContent = tickers.length >= 2 ? `비교 보기 (${tickers.length})` : `1종목 더 담기 (${tickers.length}/${MAX_COMPARE})`;
  }
}

export function toggleCompareTicker(ticker) {
  if (!ticker) return;
  const cur = Array.isArray(state.compareTickers) ? [...state.compareTickers] : [];
  const idx = cur.indexOf(ticker);
  if (idx >= 0) {
    cur.splice(idx, 1);
  } else {
    if (cur.length >= MAX_COMPARE) {
      cur.shift();
    }
    cur.push(ticker);
  }
  state.compareTickers = cur;
  renderCompareBar();
  if (state.selectedTicker) syncDetailCompareBtn(state.selectedTicker);
}

export function clearCompareTickers() {
  state.compareTickers = [];
  renderCompareBar();
  if (state.selectedTicker) syncDetailCompareBtn(state.selectedTicker);
}

export async function openCompareModal(triggerEl = null) {
  const tickers = (state.compareTickers || []).slice(0, MAX_COMPARE);
  if (tickers.length < 2) return;

  openSheet("compare-modal", triggerEl);
  const tableEl = document.getElementById("compare-table-wrap");
  const statusEl = document.getElementById("compare-status");
  if (statusEl) statusEl.textContent = "차트·지표 데이터를 불러오는 중…";
  if (tableEl) tableEl.innerHTML = "";

  const sigs = tickers.map((t) => findSignal(t)).filter(Boolean);
  await Promise.all([
    ensureChartsFor(tickers),
    ...sigs.map((s) => ensureTickerDetail(s)),
    ...tickers.map((t) => ensureBacktest(t)),
  ]);

  if (statusEl) statusEl.textContent = `최근 1년 정규화 수익률(0% 출발) · ${sigs.length}종목 비교`;

  // 1) 정규화 수익률 겹쳐 그리기 차트
  const canvas = document.getElementById("compare-chart");
  if (canvas && typeof Chart !== "undefined") {
    destroyChart("compare");
    const chartData = sigs.map((s) => state.chartsDoc?.tickers?.[s.ticker] || null);
    const minLen = Math.min(...chartData.map((c) => (c?.c?.length || 0)).filter((n) => n > 0));
    const refDates = (chartData.find((c) => c?.d?.length >= minLen)?.d || []).slice(-minLen).map(fmtShortDate);

    if (minLen >= 10) {
      const datasets = sigs.map((s, i) => {
        const ch = chartData[i];
        const slice = ch?.c ? ch.c.slice(-minLen) : [];
        return {
          label: s.name,
          data: calcNormalizedSeries(slice),
          borderColor: COMPARE_COLORS[i % COMPARE_COLORS.length],
          borderWidth: 2,
          pointRadius: 0,
          tension: 0.15,
        };
      });
      state.charts.compare = new Chart(canvas, {
        type: "line",
        data: { labels: refDates, datasets },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          interaction: { mode: "index", intersect: false },
          plugins: {
            legend: { labels: { color: "#cbd5e1", boxWidth: 10, font: { size: 11 } } },
            tooltip: {
              callbacks: {
                label: (ctx) => `${ctx.dataset.label}: ${fmtPct(ctx.parsed.y, 1)}`,
              },
            },
          },
          scales: {
            x: { ticks: { color: "#8598b0", maxTicksLimit: 6, font: { size: 11 } }, grid: { display: false } },
            y: {
              ticks: { color: "#8598b0", font: { size: 11 }, callback: (v) => `${v > 0 ? "+" : ""}${v}%` },
              grid: { color: "rgba(148,163,184,0.12)" },
            },
          },
        },
      });
    }
  }

  // 2) 핵심 지표 나란히 비교 표
  if (tableEl) {
    const wlMap = getWatchlistMap();
    const btMap = state.backtestStrategies?.tickers || {};
    const rows = [
      ["현재가", (s) => fmtPrice(s.price, s.currency)],
      ["일간 등락", (s) => `<span class="${pctClass(s.price_pct_1d)}">${fmtPct(s.price_pct_1d, 2)}</span>`],
      ["신호 점수", (s) => `<strong>${s.final_score > 0 ? "+" : ""}${s.final_score}점</strong>`],
      ["종합 품질", (s) => (s.composite != null ? `${fmtNum(s.composite, 1)} / 100` : "—")],
      ["RSI(14)", (s) => fmtNum(s.rsi, 1)],
      [
        "52주 위치",
        (s) => {
          const c = state.chartsDoc?.tickers?.[s.ticker]?.c;
          if (!c || c.length < 10) return "—";
          const lo = Math.min(...c);
          const hi = Math.max(...c);
          return hi > lo ? `${Math.round(((s.price - lo) / (hi - lo)) * 100)}%` : "—";
        },
      ],
      [
        "검증 승률",
        (s) => {
          // 표본(검증 구간 거래 수)을 같은 칸에 병기하고, 5건 미만이면 % 대신 건수만 보여 준다(P0-3).
          const bt = btMap[s.ticker];
          const strat = bt?.[bt?.better || "pullback"];
          const n = strat?.test?.trades;
          const wr = winRateParts(bt?.test_win_rate_pct, n);
          return wr.title ? `<span title="${esc(wr.title)}">${esc(wr.text)}</span>` : esc(wr.text);
        },
      ],
      [
        "1차 매수선",
        (s) => {
          const w = wlMap.get(String(s.code));
          const b1 = w?.buy1 || btMap[s.ticker]?.recommended?.buy1;
          if (!b1 || !s.price) return "—";
          const dist = ((s.price / b1) - 1) * 100;
          return `<span class="${pctClass(dist)}">${fmtPct(dist, 1)}</span>`;
        },
      ],
    ];

    tableEl.innerHTML = `
      <table class="compare-table">
        <thead>
          <tr>
            <th>항목</th>
            ${sigs
              .map(
                (s, i) =>
                  `<th><span class="cmp-dot" style="background:${COMPARE_COLORS[i % COMPARE_COLORS.length]}"></span>${esc(s.name)}</th>`
              )
              .join("")}
          </tr>
        </thead>
        <tbody>
          ${rows
            .map(
              ([lbl, fn]) => `
            <tr>
              <th>${lbl}</th>
              ${sigs.map((s) => `<td>${fn(s)}</td>`).join("")}
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`;
  }
}

export async function renderPortfolioDiagnostics(containerId, positions) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const list = Array.isArray(positions) ? positions : [];
  if (list.length < 2) {
    el.classList.add("hidden");
    el.innerHTML = "";
    return;
  }

  const tickers = list.map((p) => p.ticker).filter(Boolean);
  await ensureChartsFor(tickers);

  const sigMap = new Map();
  for (const s of state.signalsDoc?.signals || []) {
    sigMap.set(s.ticker, s);
  }
  const chartsMap = state.chartsDoc?.tickers || {};
  const diag = analyzePortfolioDiagnostics(list, sigMap, chartsMap);
  if (diag.count < 2) {
    el.classList.add("hidden");
    el.innerHTML = "";
    return;
  }

  const warns = [];
  if (diag.sectorWarn && diag.topSector) {
    warns.push(`<span class="badge badge-amber">⚠ ${esc(diag.topSector.sector)} ${diag.topSector.weightPct}% 편중</span>`);
  }
  if (diag.corrWarn && diag.pairs[0]) {
    warns.push(`<span class="badge badge-amber">⚠ 고상관 r=${diag.pairs[0].r.toFixed(2)}</span>`);
  }
  if (!warns.length) {
    warns.push(`<span class="badge badge-emerald">분산 양호</span>`);
  }

  const namedSectors = diag.sectors.filter((s) => s.sector !== "국내 기타" && s.sector !== "미국 기타");
  const sectorTags = namedSectors
    .slice(0, 4)
    .map((s) => `<span class="diag-chip">${esc(s.sector)} <strong>${s.weightPct}%</strong></span>`)
    .join("");

  const pairRows = diag.pairs
    .slice(0, 3)
    .map((p) => {
      const cls = p.r >= 0.7 ? "text-up" : p.r <= 0.2 ? "text-emerald" : "text-muted";
      return `
        <div class="diag-pair-row">
          <span>${esc(p.nameA)} ↔ ${esc(p.nameB)}</span>
          <strong class="${cls}">r = ${p.r.toFixed(2)}</strong>
        </div>`;
    })
    .join("");

  el.classList.remove("hidden");
  el.innerHTML = `
    <div class="section-head compact">
      <h3 class="card-title" style="margin-bottom:0">🧭 포트폴리오 편중 · 상관관계</h3>
      <div class="diag-warns">${warns.join("")}</div>
    </div>
    <div class="diag-market-bar">
      <span>🇰🇷 국내 <strong>${diag.krWeightPct}%</strong></span>
      <div class="diag-bar-track" aria-label="국내·미국 비중">
        <div class="diag-bar-kr" style="width:${diag.krWeightPct}%"></div>
      </div>
      <span>🇺🇸 미국 <strong>${diag.usWeightPct}%</strong></span>
    </div>
    <div class="diag-sector-row">${sectorTags}</div>
    ${
      pairRows
        ? `<div class="diag-pairs"><div class="hint">1년 일간수익률 상관계수 상위${diag.avgCorr != null ? ` (평균 r=${diag.avgCorr.toFixed(2)})` : ""}</div>${pairRows}</div>`
        : ""
    }`;
}
