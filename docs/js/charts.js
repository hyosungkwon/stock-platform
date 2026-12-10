import { state } from "./state.js";
import { calcBB, calcDrawdown, calcMACD, calcRSI, calcSMA, destroyChart, fmtPrice, fmtShortDate } from "./utils.js";

export function renderStockCharts(sig, wlMatch) {
  if (typeof Chart === "undefined") return;
  const rawSeries = state.chartsDoc?.tickers?.[sig.ticker];
  if (!rawSeries || !rawSeries.c || !rawSeries.c.length) {
    destroyChart("price");
    destroyChart("sub");
    return;
  }

  const fullDates = rawSeries.d;
  const fullCloses = rawSeries.c;

  // 지표는 전체 1년 시계열로 먼저 계산 후 선택 기간(3M/6M/1Y)만 슬라이스
  const bb = calcBB(fullCloses, 20, 2);
  const ma5 = calcSMA(fullCloses, 5);
  const ma20 = calcSMA(fullCloses, 20);
  const ma60 = calcSMA(fullCloses, 60);
  const rsi = calcRSI(fullCloses, 14);
  const macdObj = calcMACD(fullCloses, 12, 26, 9);
  const ddFull = calcDrawdown(fullCloses);

  const start = Math.max(0, fullCloses.length - state.rangeDays);
  const rawDates = fullDates.slice(start);
  const labels = rawDates.map(fmtShortDate);
  const closes = fullCloses.slice(start);

  const datasets = [
    {
      label: "종가",
      data: closes,
      borderColor: "#38bdf8",
      backgroundColor: "rgba(56, 189, 248, 0.08)",
      borderWidth: 2,
      pointRadius: 0,
      fill: true,
      tension: 0.12,
    },
  ];

  if (state.showBB) {
    datasets.push(
      {
        label: "BB 상단",
        data: bb.upper.slice(start),
        borderColor: "rgba(248, 113, 113, 0.55)",
        borderWidth: 1,
        borderDash: [4, 4],
        pointRadius: 0,
        fill: false,
      },
      {
        label: "BB 하단",
        data: bb.lower.slice(start),
        borderColor: "rgba(96, 165, 250, 0.65)",
        borderWidth: 1,
        borderDash: [4, 4],
        pointRadius: 0,
        fill: false,
      }
    );
  }

  if (state.showMA) {
    datasets.push(
      {
        label: "MA5",
        data: ma5.slice(start),
        borderColor: "#fbbf24",
        borderWidth: 1.2,
        pointRadius: 0,
        fill: false,
      },
      {
        label: "MA20",
        data: ma20.slice(start),
        borderColor: "#a78bfa",
        borderWidth: 1.2,
        pointRadius: 0,
        fill: false,
      },
      {
        label: "MA60",
        data: ma60.slice(start),
        borderColor: "#34d399",
        borderWidth: 1.2,
        pointRadius: 0,
        fill: false,
      }
    );
  }

  if (state.showLevels && wlMatch) {
    if (wlMatch.buy1) {
      datasets.push({
        label: "1차 매수선",
        data: new Array(closes.length).fill(wlMatch.buy1),
        borderColor: "rgba(52, 211, 153, 0.85)",
        borderWidth: 1.3,
        borderDash: [6, 3],
        pointRadius: 0,
        fill: false,
      });
    }
    if (wlMatch.buy2) {
      datasets.push({
        label: "2차 매수선",
        data: new Array(closes.length).fill(wlMatch.buy2),
        borderColor: "rgba(16, 185, 129, 0.6)",
        borderWidth: 1.2,
        borderDash: [3, 3],
        pointRadius: 0,
        fill: false,
      });
    }
    if (wlMatch.holding === true && wlMatch.tpPrice > 0) {
      datasets.push({
        label: "익절선",
        data: new Array(closes.length).fill(wlMatch.tpPrice),
        borderColor: "rgba(248, 113, 113, 0.85)",
        borderWidth: 1.3,
        borderDash: [6, 3],
        pointRadius: 0,
        fill: false,
      });
    }
    if (wlMatch.holding === true && wlMatch.slPrice > 0) {
      datasets.push({
        label: "손절선",
        data: new Array(closes.length).fill(wlMatch.slPrice),
        borderColor: "rgba(96, 165, 250, 0.85)",
        borderWidth: 1.3,
        borderDash: [6, 3],
        pointRadius: 0,
        fill: false,
      });
    }
  }

  destroyChart("price");
  state.charts.price = new Chart(document.getElementById("price-chart"), {
    type: "line",
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: state.showLegend, labels: { color: "#94a3b8", boxWidth: 10, font: { size: 11 } } },
        tooltip: {
          callbacks: {
            // 축에는 MM/DD만 있어 연도를 알 수 없었다(P2) — 툴팁에는 연도까지 보여 준다.
            title: (items) => {
              const raw = rawDates[items?.[0]?.dataIndex];
              return raw ? `${raw.slice(0, 4)}-${raw.slice(4, 6)}-${raw.slice(6, 8)}` : "";
            },
            label: (ctx) => `${ctx.dataset.label}: ${fmtPrice(ctx.parsed.y, sig.currency)}`,
          },
        },
      },
      scales: {
        x: {
          ticks: {
            color: "#64748b",
            maxTicksLimit: 7,
            font: { size: 10 },
            // 첫 눈금과 해가 바뀌는 눈금에는 연도를 붙인다(예: "25/12").
            callback(value, index) {
              const raw = rawDates[index];
              if (!raw) return "";
              const prev = rawDates[index - 1];
              const yearChanged = prev && prev.slice(0, 4) !== raw.slice(0, 4);
              return index === 0 || yearChanged ? `${raw.slice(2, 4)}/${raw.slice(4, 6)}` : fmtShortDate(raw);
            },
          },
          grid: { color: "rgba(35,48,71,0.4)" },
        },
        y: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
      },
    },
  });

  // Sub-chart (RSI, MACD, or Drawdown)
  destroyChart("sub");
  const subCaption = document.getElementById("subchart-caption");
  if (state.subChart === "rsi") {
    subCaption.textContent = "과매도 30 / 과매수 70";
    const rsiSlice = rsi.slice(start);
    state.charts.sub = new Chart(document.getElementById("sub-chart"), {
      type: "line",
      data: {
        labels,
        datasets: [
          { label: "RSI(14)", data: rsiSlice, borderColor: "#f59e0b", borderWidth: 1.8, pointRadius: 0 },
          { label: "70", data: new Array(labels.length).fill(70), borderColor: "rgba(248,113,113,0.45)", borderDash: [4, 4], borderWidth: 1, pointRadius: 0 },
          { label: "30", data: new Array(labels.length).fill(30), borderColor: "rgba(96,165,250,0.45)", borderDash: [4, 4], borderWidth: 1, pointRadius: 0 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
          y: { min: 0, max: 100, ticks: { color: "#94a3b8", stepSize: 20, font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
        },
      },
    });
  } else if (state.subChart === "macd") {
    subCaption.textContent = "MACD / Signal / Histogram";
    const mSlice = macdObj.macd.slice(start);
    const sSlice = macdObj.signal.slice(start);
    const hSlice = macdObj.hist.slice(start);
    state.charts.sub = new Chart(document.getElementById("sub-chart"), {
      data: {
        labels,
        datasets: [
          {
            type: "bar",
            label: "Hist",
            data: hSlice,
            backgroundColor: hSlice.map((v) => (v >= 0 ? "rgba(239,68,68,0.45)" : "rgba(59,130,246,0.45)")),
          },
          { type: "line", label: "MACD", data: mSlice, borderColor: "#38bdf8", borderWidth: 1.6, pointRadius: 0 },
          { type: "line", label: "Signal", data: sSlice, borderColor: "#f59e0b", borderWidth: 1.3, pointRadius: 0 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } } },
        scales: {
          x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
          y: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
        },
      },
    });
  } else {
    const ddSlice = ddFull.slice(start);
    const curDd = ddSlice[ddSlice.length - 1] ?? 0;
    const maxDd = Math.min(...ddSlice);
    subCaption.textContent = `현재 ${curDd.toFixed(1)}% · 기간 최대 낙폭 ${maxDd.toFixed(1)}%`;
    state.charts.sub = new Chart(document.getElementById("sub-chart"), {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "고점 대비 낙폭 (%)",
            data: ddSlice,
            borderColor: "#60a5fa",
            backgroundColor: "rgba(59, 130, 246, 0.18)",
            borderWidth: 1.6,
            pointRadius: 0,
            fill: true,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (ctx) => `낙폭: ${Number(ctx.parsed.y).toFixed(2)}%`,
            },
          },
        },
        scales: {
          x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
          y: {
            max: 0,
            ticks: { color: "#94a3b8", font: { size: 10 }, callback: (v) => `${v}%` },
            grid: { color: "rgba(35,48,71,0.4)" },
          },
        },
      },
    });
  }
}

export function runMonteCarlo(sig) {
  if (typeof Chart === "undefined") return;
  const raw = state.chartsDoc?.tickers?.[sig.ticker];
  if (!raw || !raw.c || raw.c.length < 30) return;

  const closes = raw.c;
  const logRets = [];
  for (let i = 1; i < closes.length; i++) {
    if (closes[i - 1] > 0 && closes[i] > 0) {
      logRets.push(Math.log(closes[i] / closes[i - 1]));
    }
  }
  if (logRets.length < 20) return;

  const s0 = closes[closes.length - 1];
  const days = 30;
  const nSims = 200;
  const p10 = [s0], p50 = [s0], p90 = [s0];
  const current = new Array(nSims).fill(s0);

  for (let d = 1; d <= days; d++) {
    for (let k = 0; k < nSims; k++) {
      const r = logRets[Math.floor(Math.random() * logRets.length)];
      current[k] = current[k] * Math.exp(r);
    }
    const sorted = [...current].sort((a, b) => a - b);
    p10.push(sorted[Math.floor(nSims * 0.1)]);
    p50.push(sorted[Math.floor(nSims * 0.5)]);
    p90.push(sorted[Math.floor(nSims * 0.9)]);
  }

  const end10 = p10[days], end50 = p50[days], end90 = p90[days];
  document.getElementById("mc-stats").innerHTML = `
    <div class="metric-item"><span>보수적 (P10)</span><strong class="text-down">${fmtPrice(end10, sig.currency)}</strong></div>
    <div class="metric-item"><span>중앙값 (P50)</span><strong>${fmtPrice(end50, sig.currency)}</strong></div>
    <div class="metric-item"><span>낙관적 (P90)</span><strong class="text-up">${fmtPrice(end90, sig.currency)}</strong></div>`;

  destroyChart("mc");
  const labels = Array.from({ length: days + 1 }, (_, i) => `+${i}일`);
  state.charts.mc = new Chart(document.getElementById("mc-chart"), {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "P90", data: p90, borderColor: "rgba(248,113,113,0.7)", borderWidth: 1.4, pointRadius: 0 },
        { label: "P50 (중앙)", data: p50, borderColor: "#38bdf8", borderWidth: 2, pointRadius: 0 },
        { label: "P10", data: p10, borderColor: "rgba(96,165,250,0.7)", borderWidth: 1.4, pointRadius: 0 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } } },
      scales: {
        x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
        y: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
      },
    },
  });
}
