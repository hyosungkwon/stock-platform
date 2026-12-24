import { DEFAULT_SIM_SETTINGS, GH_SIM_CFG_API, REASON_META } from "./constants.js";
import { appActions, findSignal, getStoredPat, saveSimSettings, state } from "./state.js";
import { b64utf8, buildTpSlGaugeHtml, calcMACD, calcRSI, calcSMA, copyTextFeedback, decodeB64Utf8, destroyChart, esc, fmtKrw, fmtKrwCompact, fmtKstDateShort, fmtKstDateTime, fmtNextRefreshKst, fmtNum, fmtPct, fmtPrice, fmtShortDate, getSimStrategyExitBounds, nowKstIso, pctClass, scoreBadgeStyle, winRateParts } from "./utils.js";
import { openTicker } from "./nav.js";
import { ensureChartsFor } from "./lazy.js";
import { openSimOrderModal, renderSimOrdersLog } from "./orders.js";
import { startSnapshotSyncPolling } from "./watchlist.js";

export function switchSimSub(sub) {
  state.simSubTab = sub;
  document.querySelectorAll("#sim-subnav [data-sim-sub]").forEach((btn) => {
    const on = btn.dataset.simSub === sub;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-selected", String(on));
  });
  document.querySelectorAll(".sim-panel").forEach((el) =>
    el.classList.toggle("active", el.id === `sim-panel-${sub}`)
  );
  if (sub === "summary" && state.sim) {
    renderSimCharts();
  }
}

export function engineBadgeHtml(engine) {
  const id = engine?.id;
  if (id === "github_actions") {
    return `<span class="badge badge-muted">🔄 GitHub Actions · ${esc(engine.schedule || "평일 30분")}</span>`;
  }
  if (id === "pickle_live") {
    return `<span class="badge badge-amber">⚡ 피클 실시간 · ${esc(engine.schedule || "5분")}</span>`;
  }
  return `<span class="badge badge-muted">⚙ 엔진 미상</span>`;
}

export function renderSimStrategy() {
  const sim = state.sim;
  const card = document.getElementById("sim-strategy-card");
  const detail = document.getElementById("sim-strategy-detail");
  if (!sim || !card) return;

  const hasV2 = sim.sim_version >= 2 && sim.strategy;
  const st = hasV2
    ? sim.strategy
    : {
        name: "신호 편입 기본 전략",
        universe: "signals.json 35종목",
        initial_capital_krw: sim.initial_capital_krw || 10000000,
        max_positions: 5,
        position_weight_pct: 18.0,
        min_cash_krw: 400000,
        buy: [{ code: "ENTRY_SCORE", label: "종합 점수 ≥ 5" }],
        sell: [
          { code: "EXIT_SCORE", label: "점수 ≤ -5" },
          { code: "EXIT_STOP", label: "손절 -7%" },
          { code: "EXIT_TAKE", label: "익절 +15%" },
        ],
        fee_policy: { buy_bps: 1.5, sell_bps: 1.5, tax_bps_kr: 20, tax_bps_us: 0 },
      };

  const buyTxt = (st.buy || []).map((r) => esc(r.label)).join(" · ") || "종합 점수 ≥ 5";
  const sellTxt = (st.sell || []).filter((r) => !(r.code === "EXIT_TRAILING" && Number(r.value) === 0)).map((r) => esc(r.label)).join(" · ");
  const capMan = Math.round((st.initial_capital_krw || 10000000) / 10000);
  const perMan = Math.round(((st.initial_capital_krw || 10000000) * ((st.position_weight_pct || 18) / 100)) / 10000);
  const fp = st.fee_policy || {};
  const feePct = ((fp.buy_bps ?? 1.5) / 100).toFixed(3);
  const taxPct = ((fp.tax_bps_kr ?? 20) / 100).toFixed(2);
  const legacyTag = !hasV2 ? ` <span class="badge badge-amber">구 스냅샷 · 다음 갱신 후 표시</span>` : "";

  card.innerHTML = `
    <div class="strategy-head">
      <h2>🧭 이 모의투자는 이렇게 돌아갑니다</h2>
      <div>${engineBadgeHtml(sim.engine)}${legacyTag}</div>
    </div>
    <div class="strategy-rows">
      <div class="strategy-row"><span class="strategy-row-label">매수</span><span class="strategy-row-val">${buyTxt}</span></div>
      <div class="strategy-row"><span class="strategy-row-label">매도</span><span class="strategy-row-val">${sellTxt}</span></div>
      <div class="strategy-row"><span class="strategy-row-label">자금</span><span class="strategy-row-val">${fmtNum(capMan)}만 원 · 최대 ${st.max_positions || 5}종목 · 1종목 ${st.position_weight_pct || 18}% (${fmtNum(perMan)}만)</span></div>
      <div class="strategy-row"><span class="strategy-row-label">비용</span><span class="strategy-row-val">수수료 ${feePct}% · 거래세 ${taxPct}%(국내)${fp.note ? ` · ${esc(fp.note)}` : ""}</span></div>
    </div>
    <div class="strategy-actions">
      <button type="button" class="btn-secondary" data-go-sim-sub="strategy">⚙ 규칙·설정</button>
    </div>`;

  card.querySelectorAll("[data-go-sim-sub]").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchSimSub(btn.dataset.goSimSub);
      document.getElementById("sim-panel-strategy")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });

  if (detail) {
    detail.innerHTML = `
      <h3 class="card-title">📋 현재 자동 정산 전략 상세 (${esc(st.name || "기본 전략")})</h3>
      <div class="strategy-rows">
        <div class="strategy-row"><span class="strategy-row-label">대상</span><span class="strategy-row-val">${esc(st.universe || "signals.json 35종목")} · 최소 잔여현금 ${fmtKrw(st.min_cash_krw || 400000)}${Number(st.max_order_krw) > 0 ? ` · 1회 수동상한 ${fmtKrw(st.max_order_krw)}` : ""}</span></div>
        <div class="strategy-row"><span class="strategy-row-label">매수</span><span class="strategy-row-val">${(st.buy || []).map((r) => `<span class="badge badge-reason-buy">${esc(r.label)}</span>`).join("")}</span></div>
        <div class="strategy-row"><span class="strategy-row-label">매도</span><span class="strategy-row-val">${(st.sell || []).map((r) => `<span class="badge badge-muted">${esc(r.label)}</span>`).join("")}</span></div>
        <div class="strategy-row"><span class="strategy-row-label">수수료</span><span class="strategy-row-val">매수 ${fp.buy_bps ?? 1.5}bps · 매도 ${fp.sell_bps ?? 1.5}bps · 국내 거래세 ${fp.tax_bps_kr ?? 20}bps · 미국 세금 ${fp.tax_bps_us ?? 0}bps</span></div>
      </div>`;
  }
}

export function renderSimPickle() {
  const wrap = document.getElementById("sim-pickle-section");
  if (!wrap) return;
  const pk = state.simPickle;
  if (!pk || pk.virtual !== true) {
    wrap.innerHTML = `<div class="pickle-notice">⚡ 피클 실시간 모의투자는 비공개로 운용 중입니다(웹 미게시 · 필요하면 공개로 전환).</div>`;
    return;
  }
  const recent = (pk.trades || []).slice(0, 10);
  wrap.innerHTML = `
    <div class="card strategy-card" style="border-color:rgba(251,191,36,0.4)">
      <div class="strategy-head">
        <h2>⚡ 피클 실시간 모의투자 (공개 스냅샷)</h2>
        ${engineBadgeHtml(pk.engine || { id: "pickle_live", schedule: "5분" })}
      </div>
      <div class="kpi-grid" style="margin-bottom:8px">
        <div class="kpi-card"><span>총자산</span><strong>${fmtKrw(pk.sim_total_krw)}</strong></div>
        <div class="kpi-card"><span>수익률</span><strong class="${pctClass(pk.return_pct)}">${fmtPct(pk.return_pct)}</strong></div>
      </div>
      <div class="hint">최근 체결 ${recent.length}건 · 업데이트 ${fmtKstDateTime(pk.generated_at)}</div>
    </div>`;
}

export function renderSimStats() {
  const el = document.getElementById("sim-stats-strip");
  const sim = state.sim;
  if (!el || !sim) return;
  const st = sim.stats || null;
  const lastHist = (state.simHistory?.points || []).slice(-1)[0] || null;
  // 승률은 표본(청산 거래 수)이 5건 미만이면 % 대신 건수만 같은 크기로 보여 준다(P0-3).
  const wr = winRateParts(st?.win_rate_pct, st?.closed_trades);
  // 승률·평균은 스냅샷에 남는 최근 60건 창 기준이고, 실현손익·청산 건수는 전체 원장 누적이다.
  const windowMax = Number(st?.window?.trades_max || 60);
  const windowTruncated = st?.window?.truncated === true;
  const winTitle = [wr.title, windowTruncated ? `청산이 ${windowMax}건을 넘어 승률·평균은 최근 ${windowMax}건 기준입니다` : ""]
    .filter(Boolean)
    .join(" · ");
  const winTxt = winTitle ? `<span title="${esc(winTitle)}">${esc(wr.text)}</span>` : esc(wr.text);
  const holdTxt = st && st.avg_hold_days != null ? `${st.avg_hold_days.toFixed(1)}일` : "—";
  // 실현손익은 전체 원장 누적(stats.realized_pnl_krw_total)을 쓴다 — 창 밖 거래 손익도 포함한다.
  const closedTotal = Number(st?.closed_trades_total ?? st?.closed_trades ?? 0);
  const realVal = st && closedTotal > 0 ? Number(st.realized_pnl_krw_total ?? st.realized_pnl_krw) : null;
  const realTxt = realVal != null ? `${realVal >= 0 ? "+" : ""}${fmtKrw(realVal)}` : "—";
  const otherPnl = Number(lastHist?.other_pnl_krw || 0);
  const realTitle =
    realVal != null
      ? `매도 ${closedTotal}건 전체의 세후 손익 합계(수수료·거래세 반영)${
          windowTruncated
            ? ` · 청산 ${closedTotal}건 누적(승률·평균은 최근 ${windowMax}건 창 기준)`
            : ""
        }${Math.abs(otherPnl) >= 1000 ? ` · 환율·반올림 등 기타 ${otherPnl >= 0 ? "+" : ""}${fmtKrw(otherPnl)}` : ""}`
      : "";
  const mddTxt = st && st.mdd_pct != null ? `${Number(st.mdd_pct).toFixed(2)}%` : "—";
  const engTxt = sim.engine?.id === "pickle_live" ? "피클 5분" : sim.engine?.id === "github_actions" ? "Actions 30분" : "—";

  el.innerHTML = `
    <div class="stat-chip"><span>승률</span><strong>${winTxt}</strong></div>
    <div class="stat-chip"><span>평균 보유일</span><strong>${holdTxt}</strong></div>
    <div class="stat-chip" title="${esc(realTitle)}"><span>실현손익 (확정)</span><strong class="${realVal != null ? pctClass(realVal) : ""}">${realTxt}</strong></div>
    <div class="stat-chip"><span>최대낙폭 (MDD)</span><strong class="${st && st.mdd_pct < 0 ? "text-down" : ""}">${mddTxt}</strong></div>
    <div class="stat-chip"><span>정산 엔진</span><strong>${engTxt}</strong></div>`;
}

export function renderSimTrades() {
  const sim = state.sim;
  if (!sim) return;
  const trEl = document.getElementById("sim-trades");
  const moreWrap = document.getElementById("sim-trades-more-wrap");
  const moreBtn = document.getElementById("sim-trades-more-btn");
  const allTrades = (sim.trades || []).slice(0, 60);
  const trades =
    state.simTradeFilter === "ALL"
      ? allTrades
      : allTrades.filter((t) => t.action === state.simTradeFilter);

  if (!trades.length) {
    const genDate = sim.generated_at ? fmtKstDateShort(sim.generated_at) : "";
    const genDateTxt = genDate ? `${genDate} 정산 기준 아직 거래 없음` : "아직 거래 없음";
    trEl.innerHTML = `<div class="card hint">${genDateTxt} — 종목 상세에서 [모의 매수]로 시작하거나 다음 갱신(${fmtNextRefreshKst()})을 기다려 주세요.</div>`;
    if (moreWrap) moreWrap.classList.add("hidden");
    return;
  }

  const shown = trades.slice(0, state.simTradesLimit);
  trEl.innerHTML = shown
    .map((t) => {
      const isBuy = t.action === "BUY";
      const rm = REASON_META[t.reason_code] || { label: isBuy ? "매수 편입" : "매도 청산", cls: isBuy ? "badge-reason-buy" : "badge-reason-stop" };
      const atStr = t.at ? String(t.at).slice(5, 16).replace("T", " ") : esc(t.date);
      const sigBits = [];
      if (t.signal && t.signal.final_score != null) {
        sigBits.push(`점수 ${t.signal.final_score > 0 ? "+" : ""}${t.signal.final_score}`);
      }
      if (t.signal && t.signal.composite != null) {
        sigBits.push(`종합 ${Number(t.signal.composite).toFixed(1)}`);
      }
      if (t.signal && t.signal.rsi != null) {
        sigBits.push(`RSI ${Number(t.signal.rsi).toFixed(1)}`);
      }

      const costBits = [];
      if (t.fee_krw != null) costBits.push(`수수료 ${fmtKrw(t.fee_krw)}`);
      if (!isBuy && t.tax_krw != null && t.tax_krw > 0) costBits.push(`거래세 ${fmtKrw(t.tax_krw)}`);
      if (!isBuy && t.net_pnl_krw != null) {
        costBits.push(`세후 손익 <strong class="${pctClass(t.net_pnl_krw)}">${t.net_pnl_krw >= 0 ? "+" : ""}${fmtKrw(t.net_pnl_krw)}</strong>`);
      }
      if (!isBuy && t.hold_days != null) costBits.push(`보유 ${t.hold_days}일`);

      return `
        <div class="trade-row">
          <div class="trade-top">
            <div>
              <div class="row-title">
                <span class="badge ${isBuy ? "badge-up" : "badge-down"}">${isBuy ? "매수" : "매도"}</span>
                <span>${esc(t.name)}</span>
                <span class="badge ${rm.cls}">${esc(rm.label)}</span>
              </div>
              <div class="trade-meta-line" style="margin-top:4px">
                <span>${esc(atStr)}</span>
                ${sigBits.length ? `<span>· ${sigBits.join(" · ")}</span>` : ""}
              </div>
              ${costBits.length ? `<div class="trade-meta-line" style="margin-top:2px">${costBits.join(" · ")}</div>` : ""}
            </div>
            <div class="row-right">
              <div class="row-price">${fmtKrw(t.amount_krw)}</div>
              <div class="row-sub" style="justify-content:flex-end">${fmtNum(t.shares)}주 @ ${fmtPrice(t.price, t.currency)}</div>
            </div>
          </div>
          ${
            t.reason
              ? `<details class="trade-reason-detail">
                  <summary>사유 전문 보기</summary>
                  <div class="trade-reason-body">${esc(t.reason)}</div>
                </details>`
              : ""
          }
        </div>`;
    })
    .join("");

  if (moreWrap && moreBtn) {
    if (trades.length > shown.length) {
      moreWrap.classList.remove("hidden");
      const rem = Math.min(20, trades.length - shown.length);
      moreBtn.textContent = `${rem}건 더 보기 (${shown.length}/${trades.length}건 표시)`;
    } else {
      moreWrap.classList.add("hidden");
    }
  }
}

export function renderSimCharts() {
  const sim = state.sim;
  if (!sim || typeof Chart === "undefined") return;
  const positions = sim.positions || [];

  destroyChart("simAlloc");
  const allocLabels = ["현금", ...positions.map((p) => p.name)];
  const allocVals = [sim.sim_cash_krw, ...positions.map((p) => p.eval_krw)];
  const palette = ["#475569", "#38bdf8", "#f87171", "#34d399", "#fbbf24", "#a78bfa", "#fb7185"];
  // 콜드 스타트(보유 0종목): 도넛 하나(전액 현금)만 남으니 크기를 줄이고 가운데에 요약을 쓴다.
  const isColdAlloc = positions.length === 0;
  const allocWrap = document.getElementById("sim-alloc-wrap");
  if (allocWrap) allocWrap.classList.toggle("is-cold", isColdAlloc);
  const centerEl = document.getElementById("sim-alloc-center");
  if (centerEl) {
    centerEl.innerHTML = isColdAlloc
      ? `<strong>현금 100%</strong><span>${fmtKrwCompact(sim.sim_cash_krw)}</span>`
      : `<strong>${positions.length}종목</strong><span>현금 ${fmtNum(sim.cash_weight_pct, 0)}%</span>`;
  }
  const allocBadge = document.getElementById("sim-alloc-badge");
  if (allocBadge) allocBadge.textContent = isColdAlloc ? "보유 0종목" : "";
  const allocNote = document.getElementById("sim-alloc-note");
  if (allocNote) {
    allocNote.textContent = isColdAlloc
      ? "아직 모의 포지션이 없습니다. 첫 자동 매수가 체결되면 종목별 비중이 여기에 나타납니다."
      : "";
  }
  state.charts.simAlloc = new Chart(document.getElementById("sim-alloc-chart"), {
    type: "doughnut",
    data: {
      labels: allocLabels,
      datasets: [{ data: allocVals, backgroundColor: palette.slice(0, allocLabels.length), borderWidth: 0 }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: "62%",
      plugins: {
        legend: { display: !isColdAlloc, position: "bottom", labels: { color: "#cbd5e1", boxWidth: 10, font: { size: 11 } } },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const total = allocVals.reduce((a, b) => a + b, 0) || 1;
              const pct = ((ctx.parsed / total) * 100).toFixed(1);
              return `${ctx.label}: ${fmtKrw(ctx.parsed)} (${pct}%)`;
            },
          },
        },
      },
    },
  });

  destroyChart("simEquity");
  const histPts = state.simHistory?.points || [];
  const rawCurve = histPts.length >= 2 ? histPts : (sim.equity_curve || []);
  const eqCard = document.getElementById("sim-equity-card");
  const eqNote = document.getElementById("sim-equity-note");
  const chartsGrid = document.getElementById("sim-charts-grid");
  const splitEl = document.getElementById("sim-pnl-split");

  // 손익 3분할 (항등식: 합계 = 실현 + 평가)
  const initCap = Number(state.simHistory?.initial_capital_krw || sim.initial_capital_krw || 10000000);
  const lastHist = histPts.length ? histPts[histPts.length - 1] : null;
  if (splitEl) {
    const totalPnl = lastHist ? (lastHist.sim_total_krw - initCap) : Math.round(Number(sim.sim_total_krw || initCap) - initCap);
    const unreal = lastHist ? Number(lastHist.unrealized_pnl_krw) : 0;
    // 실현손익 = 전체 원장 누적(통계 칩과 같은 값). 예전에는 이력 역산값이라 화면마다 달랐다(P0-4).
    const real =
      sim.stats && Number(sim.stats.closed_trades_total ?? sim.stats.closed_trades ?? 0) > 0
        ? Number(sim.stats.realized_pnl_krw_total ?? sim.stats.realized_pnl_krw)
        : lastHist
          ? Number(lastHist.realized_pnl_krw)
          : 0;
    // 잔차(환율·원 미만 반올림) — 항등식을 유지하려고 따로 표기한다.
    const other = lastHist && lastHist.other_pnl_krw != null ? Number(lastHist.other_pnl_krw) : totalPnl - real - unreal;
    const showOther = Math.abs(other) >= 1000;
    splitEl.innerHTML = `
      <div class="pnl-split-item" title="매도 거래의 세후 손익 합계 누적(수수료·거래세 반영, 창 밖 거래 포함)">
        <span>실현손익</span>
        <strong class="${pctClass(real)}">${real >= 0 ? "+" : ""}${fmtKrw(real)}</strong>
      </div>
      <div class="pnl-split-item" title="보유 종목 평가손익 (매입 수수료 차감)">
        <span>평가손익</span>
        <strong class="${pctClass(unreal)}">${unreal >= 0 ? "+" : ""}${fmtKrw(unreal)}</strong>
      </div>
      ${
        showOther
          ? `<div class="pnl-split-item" title="환율(USD/KRW) 변동·원 미만 반올림에서 생긴 차이">
        <span>기타(환율·반올림)</span>
        <strong class="${pctClass(other)}">${other >= 0 ? "+" : ""}${fmtKrw(other)}</strong>
      </div>`
          : ""
      }
      <div class="pnl-split-item" title="검산: 실현(${fmtKrw(real)}) + 평가(${fmtKrw(unreal)})${showOther ? ` + 기타(${fmtKrw(other)})` : ""} = ${fmtKrw(totalPnl)}">
        <span>합계</span>
        <strong class="${pctClass(totalPnl)}">${totalPnl >= 0 ? "+" : ""}${fmtKrw(totalPnl)}</strong>
      </div>`;
  }

  if (rawCurve.length < 2) {
    if (eqCard) eqCard.classList.add("hidden");
    if (chartsGrid) chartsGrid.classList.add("single-col");
    if (eqNote) {
      const curPt = rawCurve[0];
      eqNote.classList.remove("hidden");
      eqNote.innerHTML = curPt
        ? `📈 <strong>자산 곡선 대기 중</strong> — ${esc(curPt.date)} 기준 ${fmtKrw(curPt.sim_total_krw)}(${fmtPct(curPt.return_pct)})<br>`
          + `<span class="text-muted">다음 정산(${esc(fmtNextRefreshKst())})에 두 번째 점이 기록되면 곡선이 그려집니다. 기준선은 초기 자본 ${fmtKrw(initCap)}입니다.</span>`
        : "📈 자산 곡선은 정산이 2회 이상 쌓이면 표시됩니다.";
    }
    return;
  }

  if (eqCard) eqCard.classList.remove("hidden");
  if (chartsGrid) chartsGrid.classList.remove("single-col");
  if (eqNote) eqNote.classList.add("hidden");

  const days = Number(state.simEqDays || 0);
  const curve = days > 0 && rawCurve.length > days ? rawCurve.slice(-days) : rawCurve;
  const isPct = state.simEqMode === "pct";
  const seriesData = curve.map((c) =>
    isPct ? Number((((c.sim_total_krw / initCap) - 1) * 100).toFixed(2)) : c.sim_total_krw
  );
  const baseData = new Array(curve.length).fill(isPct ? 0 : initCap);

  state.charts.simEquity = new Chart(document.getElementById("sim-equity-chart"), {
    type: "line",
    data: {
      labels: curve.map((c) => c.date.slice(5)),
      datasets: [
        {
          label: isPct ? "누적 수익률 (%)" : "가상 총자산",
          data: seriesData,
          borderColor: "#34d399",
          backgroundColor: "rgba(52, 211, 153, 0.12)",
          borderWidth: 2,
          fill: true,
          pointRadius: curve.length <= 5 ? 4 : 1,
        },
        {
          label: isPct ? "기준선 (0%)" : "초기 자본",
          data: baseData,
          borderColor: "rgba(148, 163, 184, 0.5)",
          borderWidth: 1.2,
          borderDash: [5, 4],
          pointRadius: 0,
          fill: false,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const v = ctx.parsed.y;
              if (isPct) return `${ctx.dataset.label}: ${v > 0 ? "+" : ""}${Number(v).toFixed(2)}%`;
              const r = initCap > 0 ? ((v / initCap - 1) * 100).toFixed(2) : "0.00";
              return `${ctx.dataset.label}: ${fmtKrw(v)} (${Number(r) > 0 ? "+" : ""}${r}%)`;
            },
          },
        },
      },
      scales: {
        x: { ticks: { color: "#64748b", font: { size: 10 } }, grid: { display: false } },
        y: {
          position: isPct ? "right" : "left",
          ticks: {
            color: "#94a3b8",
            font: { size: 10 },
            callback: (v) => (isPct ? `${v}%` : fmtKrwCompact(v)),
          },
          grid: { color: "rgba(35,48,71,0.4)" },
        },
      },
    },
  });
}

export function renderSimTab() {
  const sim = state.sim;
  if (!sim) return;

  renderSimStrategy();
  renderSimPickle();
  renderSimStats();

  const kpis = [
    ["가상 총자산", fmtKrw(sim.sim_total_krw), `초기 ${fmtKrw(sim.initial_capital_krw)}`, ""],
    ["가용 현금", fmtKrw(sim.sim_cash_krw), `비중 ${fmtNum(sim.cash_weight_pct, 1)}%`, ""],
    ["주식 평가액", fmtKrw(sim.sim_stock_krw), `보유 ${(sim.positions || []).length}종목`, ""],
    ["누적 수익률", fmtPct(sim.return_pct), `${sim.sim_pnl_krw >= 0 ? "+" : ""}${fmtKrw(sim.sim_pnl_krw)}`, pctClass(sim.return_pct)],
  ];
  document.getElementById("sim-kpis").innerHTML = kpis
    .map(
      ([label, val, sub, cls]) => `
      <div class="kpi-card">
        <span>${label}</span>
        <strong class="${cls}">${val}</strong>
        <div class="kpi-sub text-muted">${sub}</div>
      </div>`
    )
    .join("");

  document.getElementById("sim-usdkrw-note").textContent = `적용 환율 ${fmtNum(sim.usdkrw, 1)}원`;

  // 보유 종목 리스트 (평단/현재/수익률/보유일 4개 + 최근 BUY 진입 사유 1줄, ≤96px)
  const posEl = document.getElementById("sim-positions");
  const positions = sim.positions || [];
  const latestBuyReason = new Map();
  for (const tr of sim.trades || []) {
    if (tr && tr.action === "BUY" && tr.ticker && !latestBuyReason.has(tr.ticker)) {
      latestBuyReason.set(tr.ticker, tr.reason || (REASON_META[tr.reason_code]?.label || ""));
    }
  }
  if (!positions.length) {
    posEl.innerHTML = `<div class="card hint">현재 모의 보유 종목이 없습니다.</div>`;
  } else {
    const { slPct, tpPct } = getSimStrategyExitBounds();
    posEl.innerHTML = positions
      .map((p) => {
        const liveSig = findSignal(p.ticker);
        const scoreBadge =
          liveSig && typeof liveSig.final_score === "number"
            ? `<span class="score-pill" style="${scoreBadgeStyle(liveSig.final_score)}">${liveSig.final_score > 0 ? "+" : ""}${liveSig.final_score}</span>`
            : "";
        const holdTxt = p.hold_days != null ? `${p.hold_days}일` : "0일";
        const entryReason = latestBuyReason.get(p.ticker) || "";
        const slPrice = Number(p.avg_price) * (1 + slPct / 100);
        const tpPrice = Number(p.avg_price) * (1 + tpPct / 100);
        const gaugeHtml = buildTpSlGaugeHtml(Number(p.current_price), slPrice, tpPrice, p.currency);
        return `
          <div class="stock-row sim-pos-row" data-open-ticker="${esc(p.ticker)}">
            <div class="row-left">
              <div class="row-title">${esc(p.name)} ${scoreBadge}</div>
              <div class="row-sub">
                <span>평단 ${fmtPrice(p.avg_price, p.currency)}</span>
                <span>· 현재 ${fmtPrice(p.current_price, p.currency)}</span>
                <span>· ${holdTxt}</span>
              </div>
              ${entryReason ? `<div class="sim-pos-reason" title="${esc(entryReason)}">↳ ${esc(entryReason)}</div>` : ""}
              ${gaugeHtml}
            </div>
            <div class="sim-pos-right-wrap">
              <div class="row-right">
                <div class="row-price ${pctClass(p.return_pct)}">${fmtPct(p.return_pct)}</div>
                <div class="row-meta">
                  <span class="text-muted">${fmtKrw(p.eval_krw)}</span>
                </div>
              </div>
              <button type="button" class="icon-btn sim-pos-menu-btn" data-sim-order="SELL" data-ord-ticker="${esc(p.ticker)}" title="가상 매도/매수 주문" aria-label="${esc(p.name)} 주문">⋯</button>
            </div>
          </div>`;
      })
      .join("");
    posEl.querySelectorAll("[data-open-ticker]").forEach((el) => {
      el.addEventListener("click", (e) => {
        if (e.target.closest("[data-sim-order]")) return;
        if (findSignal(el.dataset.openTicker)) openTicker(el.dataset.openTicker);
      });
    });
    posEl.querySelectorAll("[data-sim-order]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        openSimOrderModal(btn.dataset.ordTicker, btn.dataset.simOrder || "SELL", btn);
      });
    });
  }

  renderSimOrdersLog();
  renderSimTrades();
  renderSimCharts();
  appActions.renderPortfolioDiagnostics?.("sim-diag-card", sim.positions || []);
  renderSimSettingsUI();
  renderExactBacktestCard();
}

export function buildSimConfigPayload(s, resetToken = "") {
  const maxOrder = Math.max(0, Math.round(Number(s.max_order_krw ?? DEFAULT_SIM_SETTINGS.max_order_krw)));
  return {
    initial_capital_krw: Number(s.initial_capital_krw),
    max_positions: Number(s.max_positions),
    position_weight_pct: Number(s.position_weight_pct),
    min_cash_krw: 400000,
    max_order_krw: maxOrder,
    buy_score: Number(s.buy_score),
    cold_start_buy_score: 1,
    sell_score: -Math.abs(Number(s.buy_score)),
    take_profit_pct: Number(s.take_profit_pct),
    stop_loss_pct: Number(s.stop_loss_pct),
    trailing_stop_pct: Number(s.trailing_stop_pct),
    min_rr: 0.0,
    reset_token: String(resetToken || ""),
    fee_policy: s.fee_enabled
      ? { buy_bps: 1.5, sell_bps: 1.5, tax_bps_kr: 20, tax_bps_us: 0, note: "토스증권 KRX 정규장 기준(원 미만 절사)" }
      : { buy_bps: 0, sell_bps: 0, tax_bps_kr: 0, tax_bps_us: 0, note: "수수료·세금 미반영" },
  };
}

function setSimCfgFeedback(msg, kind = "ok") {
  const el = document.getElementById("sim-cfg-feedback");
  if (!el) return;
  if (!msg) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  el.classList.remove("hidden", "is-error", "is-info");
  if (kind === "error") el.classList.add("is-error");
  else if (kind === "info") el.classList.add("is-info");
  el.textContent = msg;
}

export async function saveSimConfigToGithub({ triggerReset = false } = {}) {
  const pat = getStoredPat();
  if (!pat) {
    setSimCfgFeedback("먼저 상단 ⚙ 관심종목 관리에서 GitHub PAT(Contents: Read & Write)를 저장해 주세요.", "error");
    return false;
  }
  const saveBtn = document.getElementById("bt-save-gh-btn");
  const resetBtn = document.getElementById("bt-reset-gh-btn");
  if (saveBtn) saveBtn.disabled = true;
  if (resetBtn) resetBtn.disabled = true;
  setSimCfgFeedback(triggerReset ? "GitHub sim_config.json에 초기화 토큰을 기록하는 중…" : "GitHub sim_config.json에 전략 설정을 저장하는 중…", "info");

  try {
    const attemptPut = async (retryCount) => {
      let sha = null;
      let prevToken = "";
      const getRes = await fetch(GH_SIM_CFG_API, {
        headers: { Authorization: `Bearer ${pat}`, Accept: "application/vnd.github+json" },
        cache: "no-store",
      });
      if (getRes.ok) {
        const data = await getRes.json();
        sha = data.sha || null;
        try {
          const parsed = JSON.parse(decodeB64Utf8(data.content || ""));
          if (parsed && typeof parsed.reset_token === "string") prevToken = parsed.reset_token;
        } catch {
          /* ignore */
        }
      } else if (getRes.status !== 404) {
        throw new Error(`기존 설정 조회 실패 (HTTP ${getRes.status})`);
      }

      const nextToken = triggerReset ? nowKstIso() : prevToken;
      const payload = buildSimConfigPayload(state.simSettings, nextToken);
      const body = {
        message: triggerReset
          ? `chore(sim): web cold-start reset (${nextToken})`
          : `chore(sim): update sim_config.json from web`,
        content: b64utf8(JSON.stringify(payload, null, 2) + "\n"),
      };
      if (sha) body.sha = sha;

      const putRes = await fetch(GH_SIM_CFG_API, {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${pat}`,
          Accept: "application/vnd.github+json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify(body),
      });
      if (putRes.status === 409 && retryCount < 1) {
        return attemptPut(retryCount + 1);
      }
      if (!putRes.ok) {
        const errJson = await putRes.json().catch(() => ({}));
        throw new Error(errJson.message || `HTTP ${putRes.status}`);
      }
      return nextToken;
    };

    const tokenUsed = await attemptPut(0);
    setSimCfgFeedback(
      triggerReset
        ? `✅ 초기화 토큰(${tokenUsed})을 sim_config.json에 저장했습니다. GitHub Actions 정산이 자동 실행됩니다(~1분).`
        : "✅ 전략 설정을 GitHub sim_config.json에 저장했습니다. GitHub Actions 정산이 자동 실행됩니다(~1분).",
      "ok"
    );
    startSnapshotSyncPolling(state.meta?.generated_at || null);
    return true;
  } catch (err) {
    setSimCfgFeedback(`저장 실패: ${err.message}`, "error");
    return false;
  } finally {
    if (saveBtn) saveBtn.disabled = false;
    if (resetBtn) resetBtn.disabled = false;
  }
}

export function renderSimSettingsUI() {
  const root = document.getElementById("sim-settings-root");
  if (!root) return;
  const s = state.simSettings;
  const maxOrderVal = Number(s.max_order_krw ?? DEFAULT_SIM_SETTINGS.max_order_krw);

  root.innerHTML = `
    <div class="section-head" style="margin-bottom:4px">
      <h3 class="card-title" style="margin-bottom:0">⚙ 전략 설정 · 로컬 백테스트</h3>
      <span class="hint">브라우저 저장 · 환율 ${fmtNum(state.market?.usdkrw || 1400, 1)}원 고정</span>
    </div>
    <div class="sim-form-grid">
      <div class="sim-field">
        <div class="sim-field-head"><span>초기 자금 (원)</span><strong id="set-cap-val">${fmtKrw(s.initial_capital_krw)}</strong></div>
        <div class="sim-preset-row">
          ${[10000000, 50000000, 100000000].map((v) => `<button type="button" class="chip ${Number(s.initial_capital_krw) === v ? "active" : ""}" data-cap-preset="${v}">${v / 10000 >= 10000 ? `${v / 100000000}억` : `${fmtNum(v / 10000)}만`}</button>`).join("")}
        </div>
        <input type="number" id="set-cap-input" min="1000000" max="1000000000" step="1000000" value="${Number(s.initial_capital_krw)}" />
      </div>

      <div class="sim-field">
        <div class="sim-field-head"><span>1회 투자 비중</span><strong id="set-weight-val">${s.position_weight_pct}%</strong></div>
        <input type="range" id="set-weight" min="10" max="35" step="1" value="${s.position_weight_pct}" />
        <span class="hint">종목당 예산 약 ${fmtKrw(Math.round((s.initial_capital_krw * s.position_weight_pct) / 100))}</span>
      </div>

      <div class="sim-field">
        <div class="sim-field-head"><span>최대 보유 종목 수</span><strong>${s.max_positions}종목</strong></div>
        <div class="sim-preset-row">
          ${[3, 5, 8].map((n) => `<button type="button" class="chip ${Number(s.max_positions) === n ? "active" : ""}" data-maxpos="${n}">${n}종목</button>`).join("")}
        </div>
      </div>

      <div class="sim-field">
        <div class="sim-field-head"><span>1회 수동 주문 상한</span><strong id="set-maxorder-val">${maxOrderVal > 0 ? fmtKrw(maxOrderVal) : "무제한 (0원)"}</strong></div>
        <div class="sim-preset-row">
          ${[[1000000, "100만"], [3000000, "300만"], [5000000, "500만"], [0, "무제한"]].map(([v, lbl]) => `<button type="button" class="chip ${maxOrderVal === v ? "active" : ""}" data-maxorder="${v}">${lbl}</button>`).join("")}
        </div>
        <input type="number" id="set-maxorder-input" min="0" max="1000000000" step="500000" value="${maxOrderVal}" />
      </div>

      <div class="sim-field">
        <div class="sim-field-head"><span>매수 기준 점수 (근사)</span><strong id="set-buy-val">≥ ${s.buy_score}점</strong></div>
        <input type="range" id="set-buy" min="-10" max="10" step="1" value="${s.buy_score}" />
        <span class="hint">매도 점수 이탈 기준: ≤ ${-Math.abs(s.buy_score)}점</span>
      </div>

      <div class="sim-field">
        <div class="sim-field-head"><span>목표 익절</span><strong id="set-tp-val">+${s.take_profit_pct}%</strong></div>
        <input type="range" id="set-tp" min="3" max="30" step="1" value="${s.take_profit_pct}" />
      </div>

      <div class="sim-field">
        <div class="sim-field-head"><span>손절 라인</span><strong id="set-sl-val">${s.stop_loss_pct}%</strong></div>
        <input type="range" id="set-sl" min="-15" max="-2" step="1" value="${s.stop_loss_pct}" />
      </div>

      <div class="sim-field">
        <div class="sim-field-head"><span>트레일링 스톱</span><strong>${s.trailing_stop_pct > 0 ? `고점 대비 -${s.trailing_stop_pct}%` : "미사용 (0%)"}</strong></div>
        <div class="sim-preset-row">
          ${[0, 3, 5, 8].map((n) => `<button type="button" class="chip ${Number(s.trailing_stop_pct) === n ? "active" : ""}" data-trail="${n}">${n === 0 ? "끔" : `-${n}%`}</button>`).join("")}
        </div>
      </div>

      <div class="sim-field">
        <div class="sim-field-head"><span>유니버스 · 수수료</span><strong>${s.fee_enabled ? "수수료·세금 반영" : "비용 0원"}</strong></div>
        <div class="sim-preset-row">
          ${[["all", "전체"], ["KR", "국내"], ["US", "미국"], ["watchlist", "감시"]].map(([k, lbl]) => `<button type="button" class="chip ${s.universe === k ? "active" : ""}" data-univ="${k}">${lbl}</button>`).join("")}
        </div>
        <label class="toggle-chk" style="margin-top:4px"><input type="checkbox" id="set-fee" ${s.fee_enabled ? "checked" : ""} /> 토스 수수료(0.015%) · 국내 거래세(0.20%) 반영</label>
      </div>
    </div>

    <div class="sim-btn-row">
      <button type="button" id="bt-run-btn" class="btn-primary">▶ 이 설정으로 백테스트</button>
      <button type="button" id="bt-save-gh-btn" class="btn-primary">💾 GitHub sim_config.json 저장</button>
      <button type="button" id="bt-reset-local-btn" class="btn-secondary">↺ 기본값 초기화 (로컬)</button>
      <button type="button" id="bt-copy-json-btn" class="btn-secondary">📋 설정 JSON 복사</button>
      <button type="button" id="bt-copy-link-btn" class="btn-secondary">🔗 설정 링크 복사</button>
    </div>
    <div id="sim-cfg-feedback" class="wl-feedback hidden" role="status" aria-live="polite"></div>

    <div class="sim-reset-box">
      <div><strong>🔄 GitHub Actions 엔진 콜드 스타트 (레포 초기화)</strong> — 웹에서 바로 초기화 토큰을 발급·저장하거나 PC에서 아래 명령을 실행하면 다음 정산에서 포지션·거래가 0부터 새로 시작됩니다.</div>
      <div class="code-cmd">python scripts/reset_sim.py --token now --commit</div>
      <div class="sim-btn-row" style="margin-top:6px">
        <button type="button" id="bt-reset-gh-btn" class="btn-secondary">🔄 웹에서 초기화 실행 (PAT)</button>
        <button type="button" id="bt-copy-reset-cmd" class="btn-secondary">📋 초기화 명령 복사</button>
      </div>
    </div>`;

  root.querySelectorAll("[data-cap-preset]").forEach((b) => {
    b.addEventListener("click", () => {
      state.simSettings.initial_capital_krw = Number(b.dataset.capPreset);
      saveSimSettings();
      renderSimSettingsUI();
    });
  });
  document.getElementById("set-cap-input")?.addEventListener("change", (e) => {
    const v = Math.max(1000000, Math.min(1000000000, Number(e.target.value) || 10000000));
    state.simSettings.initial_capital_krw = v;
    saveSimSettings();
    renderSimSettingsUI();
  });
  document.getElementById("set-weight")?.addEventListener("input", (e) => {
    state.simSettings.position_weight_pct = Number(e.target.value);
    saveSimSettings();
    document.getElementById("set-weight-val").textContent = `${state.simSettings.position_weight_pct}%`;
  });
  root.querySelectorAll("[data-maxpos]").forEach((b) => {
    b.addEventListener("click", () => {
      state.simSettings.max_positions = Number(b.dataset.maxpos);
      saveSimSettings();
      renderSimSettingsUI();
    });
  });
  root.querySelectorAll("[data-maxorder]").forEach((b) => {
    b.addEventListener("click", () => {
      state.simSettings.max_order_krw = Number(b.dataset.maxorder);
      saveSimSettings();
      renderSimSettingsUI();
    });
  });
  document.getElementById("set-maxorder-input")?.addEventListener("change", (e) => {
    const raw = Number(e.target.value);
    const v = Number.isFinite(raw) ? Math.max(0, Math.min(1000000000, Math.round(raw))) : DEFAULT_SIM_SETTINGS.max_order_krw;
    state.simSettings.max_order_krw = v;
    saveSimSettings();
    renderSimSettingsUI();
  });
  document.getElementById("set-buy")?.addEventListener("input", (e) => {
    state.simSettings.buy_score = Number(e.target.value);
    saveSimSettings();
    document.getElementById("set-buy-val").textContent = `≥ ${state.simSettings.buy_score}점`;
  });
  document.getElementById("set-tp")?.addEventListener("input", (e) => {
    state.simSettings.take_profit_pct = Number(e.target.value);
    saveSimSettings();
    document.getElementById("set-tp-val").textContent = `+${state.simSettings.take_profit_pct}%`;
  });
  document.getElementById("set-sl")?.addEventListener("input", (e) => {
    state.simSettings.stop_loss_pct = Number(e.target.value);
    saveSimSettings();
    document.getElementById("set-sl-val").textContent = `${state.simSettings.stop_loss_pct}%`;
  });
  root.querySelectorAll("[data-trail]").forEach((b) => {
    b.addEventListener("click", () => {
      state.simSettings.trailing_stop_pct = Number(b.dataset.trail);
      saveSimSettings();
      renderSimSettingsUI();
    });
  });
  root.querySelectorAll("[data-univ]").forEach((b) => {
    b.addEventListener("click", () => {
      state.simSettings.universe = b.dataset.univ;
      saveSimSettings();
      renderSimSettingsUI();
    });
  });
  document.getElementById("set-fee")?.addEventListener("change", (e) => {
    state.simSettings.fee_enabled = e.target.checked;
    saveSimSettings();
    renderSimSettingsUI();
  });

  document.getElementById("bt-run-btn")?.addEventListener("click", () => runLocalBacktest());
  document.getElementById("bt-save-gh-btn")?.addEventListener("click", () => saveSimConfigToGithub({ triggerReset: false }));
  document.getElementById("bt-reset-local-btn")?.addEventListener("click", () => {
    state.simSettings = { ...DEFAULT_SIM_SETTINGS };
    saveSimSettings();
    renderSimSettingsUI();
    const resBox = document.getElementById("sim-bt-result");
    if (resBox) resBox.classList.add("hidden");
    destroyChart("simBt");
  });
  document.getElementById("bt-copy-json-btn")?.addEventListener("click", (e) => {
    const txt = JSON.stringify(buildSimConfigPayload(state.simSettings), null, 2);
    copyTextFeedback(txt, e.currentTarget, "✅ JSON 복사됨");
  });
  document.getElementById("bt-copy-link-btn")?.addEventListener("click", (e) => {
    const encoded = btoa(JSON.stringify(state.simSettings));
    const url = `${window.location.origin}${window.location.pathname}?simcfg=${encodeURIComponent(encoded)}#sim`;
    copyTextFeedback(url, e.currentTarget, "✅ 링크 복사됨");
  });
  let resetArmTimer = null;
  document.getElementById("bt-reset-gh-btn")?.addEventListener("click", (e) => {
    const btn = e.currentTarget;
    if (btn.dataset.armed === "1") {
      clearTimeout(resetArmTimer);
      btn.dataset.armed = "0";
      btn.textContent = "🔄 웹에서 초기화 실행 (PAT)";
      saveSimConfigToGithub({ triggerReset: true });
      return;
    }
    btn.dataset.armed = "1";
    btn.textContent = "⚠ 정말 초기화? 한 번 더 클릭";
    clearTimeout(resetArmTimer);
    resetArmTimer = setTimeout(() => {
      btn.dataset.armed = "0";
      btn.textContent = "🔄 웹에서 초기화 실행 (PAT)";
    }, 5000);
  });
  document.getElementById("bt-copy-reset-cmd")?.addEventListener("click", (e) => {
    copyTextFeedback("python scripts/reset_sim.py --token now --commit", e.currentTarget, "✅ 명령 복사됨");
  });
}

export async function runLocalBacktest() {
  const resBox = document.getElementById("sim-bt-result");
  if (!resBox || !state.chartsDoc?.tickers || !state.signalsDoc?.signals) return;
  const t0 = performance.now();

  const cfg = state.simSettings;
  const usdkrw = Number(state.market?.usdkrw || 1400);
  const wlCodes = new Set((state.signalsDoc.watchlist || []).map((w) => String(w.code)));

  // 유니버스 확장 이후: 차트는 종목을 열 때만 받으므로, 백테스트 직전에 필요한 만큼만 모아 온다.
  const candidateSigs = state.signalsDoc.signals.filter((sig) => {
    if (cfg.universe === "KR") return sig.market === "KR";
    if (cfg.universe === "US") return sig.market === "US";
    if (cfg.universe === "watchlist") return wlCodes.has(String(sig.code));
    return true;
  });
  resBox.classList.remove("hidden");
  resBox.innerHTML = `<div class="hint">1년 차트 데이터 준비 중… (${candidateSigs.length}종목)</div>`;
  const readyTickers = new Set(
    await ensureChartsFor(candidateSigs.map((s) => s.ticker), (done, total) => {
      if (total > 0) resBox.innerHTML = `<div class="hint">1년 차트 데이터 준비 중… ${done} / ${total}</div>`;
    })
  );
  const universeSigs = candidateSigs.filter((sig) => readyTickers.has(sig.ticker));

  if (!universeSigs.length) {
    resBox.classList.remove("hidden");
    resBox.innerHTML = `<div class="hint">선택한 유니버스에 1년 차트 데이터가 있는 종목이 없습니다.</div>`;
    return;
  }

  // 종목별 지표 사전 계산 (결정적 · 빠른 연산)
  const seriesMap = universeSigs.map((sig) => {
    const raw = state.chartsDoc.tickers[sig.ticker];
    const c = raw.c;
    const d = raw.d;
    const ma5 = calcSMA(c, 5);
    const ma20 = calcSMA(c, 20);
    const rsi = calcRSI(c, 14);
    const macd = calcMACD(c, 12, 26, 9);
    const scores = new Array(c.length).fill(0);
    for (let i = 20; i < c.length; i++) {
      let sum = 0;
      if (ma5[i] != null && ma20[i] != null) sum += ma5[i] > ma20[i] ? 1 : -1;
      if (ma20[i] != null) sum += c[i] > ma20[i] ? 1 : -1;
      if (macd.hist[i] != null) sum += macd.hist[i] > 0 ? 2 : -2;
      if (rsi[i] != null) {
        if (rsi[i] < 30) sum += 2;
        else if (rsi[i] < 45) sum += 1;
        else if (rsi[i] > 70) sum -= 2;
      }
      let hi20 = 0;
      for (let j = i - 19; j <= i; j++) if (c[j] > hi20) hi20 = c[j];
      if (hi20 > 0 && c[i] >= hi20 * 0.99) sum += 1;
      scores[i] = Math.max(-10, Math.min(10, Math.round((sum * 10) / 7)));
    }
    return { sig, c, d, scores, len: c.length };
  });

  const minLen = Math.min(...seriesMap.map((s) => s.len));
  const startIdx = Math.min(60, Math.max(21, minLen - 10));
  const initCap = Number(cfg.initial_capital_krw);
  const maxPos = Number(cfg.max_positions);
  const weightPct = Number(cfg.position_weight_pct);
  const buyScore = Number(cfg.buy_score);
  const sellScore = -Math.abs(buyScore);
  const tpPct = Number(cfg.take_profit_pct);
  const slPct = Number(cfg.stop_loss_pct);
  const trailPct = Number(cfg.trailing_stop_pct);
  const buyBps = cfg.fee_enabled ? 1.5 : 0;
  const sellBps = cfg.fee_enabled ? 1.5 : 0;
  const taxKrBps = cfg.fee_enabled ? 20 : 0;

  let cash = initCap;
  const held = new Map();
  const tradeLog = [];
  const eqLabels = [];
  const eqStrat = [];
  const eqBh = [];

  // 동일가중 바이앤홀드 기준가
  const bhBase = seriesMap.map((s) => s.c[s.len - minLen + startIdx]);

  let peakEq = initCap;
  let maxDd = 0;

  for (let step = startIdx; step < minLen; step++) {
    const offset = minLen - 1 - step;
    const dateStr = seriesMap[0].d[seriesMap[0].len - 1 - offset] || `${step}`;

    // 1) 매도 점검
    for (const [ticker, pos] of [...held.entries()]) {
      const sObj = pos.sObj;
      const idx = sObj.len - 1 - offset;
      const curP = sObj.c[idx];
      const sc = sObj.scores[idx];
      pos.peak = Math.max(pos.peak, curP);
      const ret = ((curP / pos.avg) - 1) * 100;
      const drop = ((curP / pos.peak) - 1) * 100;

      let reason = "";
      if (ret <= slPct) reason = `손절 (${ret.toFixed(1)}%)`;
      else if (ret >= tpPct) reason = `익절 (${ret.toFixed(1)}%)`;
      else if (trailPct > 0 && drop <= -trailPct) reason = `트레일링 (${drop.toFixed(1)}%)`;
      else if (sc <= sellScore) reason = `점수 이탈 (${sc})`;

      if (reason) {
        const fx = sObj.sig.currency === "KRW" ? 1 : usdkrw;
        const proceeds = pos.shares * curP * fx;
        const fee = Math.floor((proceeds * sellBps) / 10000);
        const tax = sObj.sig.market === "KR" ? Math.floor((proceeds * taxKrBps) / 10000) : 0;
        const netPnl = Math.round(proceeds - pos.basisKrw - pos.entryFee - fee - tax);
        cash += proceeds - fee - tax;
        tradeLog.push({
          date: fmtShortDate(dateStr),
          action: "SELL",
          name: sObj.sig.name,
          price: curP,
          currency: sObj.sig.currency,
          reason,
          netPnl,
          holdDays: step - pos.entryStep,
        });
        held.delete(ticker);
      }
    }

    // 2) 매수 점검
    if (held.size < maxPos && cash >= 400000) {
      const cands = [];
      for (const sObj of seriesMap) {
        if (held.has(sObj.sig.ticker)) continue;
        const idx = sObj.len - 1 - offset;
        const sc = sObj.scores[idx];
        if (sc >= buyScore) cands.push({ sObj, sc, price: sObj.c[idx] });
      }
      cands.sort((a, b) => b.sc - a.sc);
      const perBudget = initCap * (weightPct / 100);
      for (const cand of cands) {
        if (held.size >= maxPos || cash < 400000) break;
        const fx = cand.sObj.sig.currency === "KRW" ? 1 : usdkrw;
        const unitKrw = cand.price * fx;
        if (unitKrw <= 0) continue;
        const budget = Math.min(perBudget, cash);
        let shares = Math.floor(budget / unitKrw);
        while (shares > 0) {
          const sp = shares * unitKrw;
          const fe = Math.floor((sp * buyBps) / 10000);
          if (sp + fe <= cash) break;
          shares -= 1;
        }
        if (shares <= 0) continue;
        const spent = shares * unitKrw;
        const fee = Math.floor((spent * buyBps) / 10000);
        cash -= spent + fee;
        held.set(cand.sObj.sig.ticker, {
          sObj: cand.sObj,
          shares,
          avg: cand.price,
          peak: cand.price,
          basisKrw: spent,
          entryFee: fee,
          entryStep: step,
        });
        tradeLog.push({
          date: fmtShortDate(dateStr),
          action: "BUY",
          name: cand.sObj.sig.name,
          price: cand.price,
          currency: cand.sObj.sig.currency,
          reason: `근사 점수 ${cand.sc} ≥ ${buyScore}`,
          netPnl: null,
          holdDays: null,
        });
      }
    }

    // 3) 일간 평가액 기록
    let stockVal = 0;
    for (const pos of held.values()) {
      const idx = pos.sObj.len - 1 - offset;
      const fx = pos.sObj.sig.currency === "KRW" ? 1 : usdkrw;
      stockVal += pos.shares * pos.sObj.c[idx] * fx;
    }
    const totalEq = cash + stockVal;
    if (totalEq > peakEq) peakEq = totalEq;
    const dd = peakEq > 0 ? ((totalEq / peakEq) - 1) * 100 : 0;
    if (dd < maxDd) maxDd = dd;

    // 동일가중 B&H
    let bhSum = 0;
    for (let i = 0; i < seriesMap.length; i++) {
      const idx = seriesMap[i].len - 1 - offset;
      bhSum += bhBase[i] > 0 ? seriesMap[i].c[idx] / bhBase[i] : 1;
    }
    const bhEq = initCap * (bhSum / seriesMap.length);

    eqLabels.push(fmtShortDate(dateStr));
    eqStrat.push(Math.round(totalEq));
    eqBh.push(Math.round(bhEq));
  }

  const elapsedMs = Math.round(performance.now() - t0);
  const finalEq = eqStrat[eqStrat.length - 1] ?? initCap;
  const finalBh = eqBh[eqBh.length - 1] ?? initCap;
  const stratRet = ((finalEq / initCap) - 1) * 100;
  const bhRet = ((finalBh / initCap) - 1) * 100;
  const sells = tradeLog.filter((t) => t.action === "SELL");
  const wins = sells.filter((t) => (t.netPnl || 0) > 0).length;
  const winRate = sells.length ? (wins / sells.length) * 100 : null;
  const avgHold = sells.length ? sells.reduce((a, b) => a + (b.holdDays || 0), 0) / sells.length : null;

  resBox.classList.remove("hidden");
  resBox.innerHTML = `
    <div class="section-head" style="margin-bottom:8px">
      <h3 class="card-title" style="margin-bottom:0">📊 로컬 백테스트 결과 (근사 점수 기반)</h3>
      <span class="badge badge-muted">${universeSigs.length}종목 · ${eqLabels.length}거래일 · ${elapsedMs}ms</span>
    </div>
    <div class="hint" style="margin-bottom:10px">※ 1년 종가 기반 <strong>근사 점수</strong>(MA·MACD·RSI·20일 고점 정규화) 및 고정 환율(${fmtNum(usdkrw, 1)}원) 시뮬레이션입니다.</div>
    <div class="kpi-grid">
      <div class="kpi-card"><span>전략 수익률</span><strong class="${pctClass(stratRet)}">${fmtPct(stratRet)}</strong><div class="kpi-sub text-muted">최종 ${fmtKrw(finalEq)}</div></div>
      <div class="kpi-card"><span>동일가중 B&amp;H 대비</span><strong class="${pctClass(stratRet - bhRet)}">${fmtPct(stratRet - bhRet)}</strong><div class="kpi-sub text-muted">B&amp;H ${fmtPct(bhRet)}</div></div>
      <div class="kpi-card"><span>승률 · 거래수</span><strong>${esc(winRateParts(winRate, sells.length).text)}</strong><div class="kpi-sub text-muted">총 ${tradeLog.length}회 매매</div></div>
      <div class="kpi-card"><span>최대낙폭 · 평균보유</span><strong class="text-down">${maxDd.toFixed(1)}%</strong><div class="kpi-sub text-muted">${avgHold != null ? `평균 ${avgHold.toFixed(1)}거래일` : "청산 없음"}</div></div>
    </div>
    <div class="chart-wrap sim-chart-wrap" style="margin-bottom:12px">
      <canvas id="sim-bt-chart"></canvas>
    </div>
    <h4 class="card-title" style="font-size:13px">최근 매매 일지 (최신 30건)</h4>
    <div class="bt-table-wrap">
      <table class="bt-table">
        <thead><tr><th>날짜</th><th>종목</th><th>구분</th><th>가격</th><th>사유</th><th>세후손익</th></tr></thead>
        <tbody>
          ${
            tradeLog.length
              ? [...tradeLog]
                  .reverse()
                  .slice(0, 30)
                  .map(
                    (t) => `
                <tr>
                  <td>${esc(t.date)}</td>
                  <td>${esc(t.name)}</td>
                  <td><span class="badge ${t.action === "BUY" ? "badge-up" : "badge-down"}">${t.action === "BUY" ? "매수" : "매도"}</span></td>
                  <td>${fmtPrice(t.price, t.currency)}</td>
                  <td>${esc(t.reason)}</td>
                  <td class="${t.netPnl != null ? pctClass(t.netPnl) : "text-muted"}">${t.netPnl != null ? `${t.netPnl >= 0 ? "+" : ""}${fmtKrw(t.netPnl)}` : "—"}</td>
                </tr>`
                  )
                  .join("")
              : `<tr><td colspan="6" class="text-muted">설정한 조건에서 발생한 매매가 없습니다. 매수 기준 점수를 낮춰 보세요.</td></tr>`
          }
        </tbody>
      </table>
    </div>`;

  if (typeof Chart !== "undefined") {
    destroyChart("simBt");
    state.charts.simBt = new Chart(document.getElementById("sim-bt-chart"), {
      type: "line",
      data: {
        labels: eqLabels,
        datasets: [
          { label: "전략 자산", data: eqStrat, borderColor: "#38bdf8", backgroundColor: "rgba(56,189,248,0.1)", borderWidth: 2, pointRadius: 0, fill: true },
          { label: "동일가중 B&H", data: eqBh, borderColor: "#94a3b8", borderWidth: 1.4, borderDash: [5, 4], pointRadius: 0, fill: false },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } },
          tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${fmtKrw(ctx.parsed.y)}` } },
        },
        scales: {
          x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
          y: { ticks: { color: "#94a3b8", font: { size: 10 }, callback: (v) => fmtKrwCompact(v) }, grid: { color: "rgba(35,48,71,0.4)" } },
        },
      },
    });
  }
}

export function renderExactBacktestCard() {
  const card = document.getElementById("sim-exact-bt-card");
  if (!card) return;
  const bt = state.exactBacktest;
  if (!bt) {
    card.classList.add("hidden");
    return;
  }
  card.classList.remove("hidden");
  card.innerHTML = `
    <div class="section-head" style="margin-bottom:8px">
      <h3 class="card-title" style="margin-bottom:0">🧪 최근 정확 백테스트 (mf_v1 서버 실행)</h3>
      <span class="badge badge-emerald">${esc(bt.model || "mf_v1")} · ${fmtKstDateTime(bt.generated_at)}</span>
    </div>
    <div class="kpi-grid" style="margin-bottom:8px">
      <div class="kpi-card"><span>총수익률</span><strong class="${pctClass(bt.return_pct)}">${fmtPct(bt.return_pct)}</strong></div>
      <div class="kpi-card"><span>승률</span><strong>${esc(winRateParts(bt.win_rate_pct, bt.closed_trades).text)}</strong></div>
      <div class="kpi-card"><span>최대낙폭</span><strong class="text-down">${fmtPct(bt.mdd_pct)}</strong></div>
      <div class="kpi-card"><span>청산 거래</span><strong>${fmtNum(bt.closed_trades)}건</strong></div>
    </div>
    <div class="code-cmd">python scripts/backtest_multifactor.py --config sim_config.json</div>`;
}
