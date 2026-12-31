import { WL_DEFAULT_LIMIT } from "./constants.js";
import { findSignal, loadMySim, state } from "./state.js";
import { clampPct, esc, evaluateFreshness, firstSentence, flagLabel, fmtKstDateTime, fmtKstStampFull, fmtNum, fmtPct, fmtPrice, fmtRelativeTime, getSimStrategyExitBounds, heatColor, humanizeSignalText, kstMarketPhase, pctClass, scoreBadgeStyle, snapshotTradingInfo, usMarketPhase, usSessionKstLabel, winRateParts } from "./utils.js";
import { fmtMonthDayWeekday } from "./krx_holidays.js";
import { openTicker, pinPriority } from "./nav.js";
import { renderWatchCardMcLine, updateWatchlistMcNote } from "./montecarlo.js";
import { renderWatchCardRsi2Line, updateWatchlistRsi2Note } from "./rsi2.js";

export function computeMarketSummary() {
  const market = state.market || {};
  const sigDoc = state.signalsDoc || {};
  const signals = sigDoc.signals || [];
  const total = signals.length;
  const buyCnt = signals.filter((s) => (s.final_score ?? 0) >= 5).length;
  const sellCnt = signals.filter((s) => (s.final_score ?? 0) <= -5).length;
  const midCnt = Math.max(0, total - buyCnt - sellCnt);
  return {
    indices: market.indices || [],
    regimes: sigDoc.market || market.regimes || {},
    tops: market.top_candidates || [],
    total,
    buyCnt,
    midCnt,
    sellCnt,
  };
}

export function renderBreadthSummary(summary = computeMarketSummary()) {
  const { total, buyCnt, midCnt, sellCnt } = summary;
  const sec = document.getElementById("breadth-section");
  if (!total || !sec) {
    if (sec) sec.classList.add("hidden");
    return;
  }
  sec.classList.remove("hidden");

  const buyPct = (buyCnt / total) * 100;
  const midPct = (midCnt / total) * 100;
  const sellPct = (sellCnt / total) * 100;

  const barEl = document.getElementById("breadth-bar");
  if (barEl) {
    barEl.innerHTML = `
      <div class="breadth-seg breadth-seg-buy" style="width:${buyPct.toFixed(1)}%" title="매수 우위 ${buyCnt}종목"></div>
      <div class="breadth-seg breadth-seg-mid" style="width:${midPct.toFixed(1)}%" title="관망 ${midCnt}종목"></div>
      <div class="breadth-seg breadth-seg-sell" style="width:${sellPct.toFixed(1)}%" title="매도 우위 ${sellCnt}종목"></div>`;
  }

  const legendEl = document.getElementById("breadth-legend");
  if (legendEl) {
    legendEl.innerHTML = `
      <span><strong class="text-up">매수</strong> ${buyCnt} (${buyPct.toFixed(0)}%)</span>
      <span><strong>관망</strong> ${midCnt} (${midPct.toFixed(0)}%)</span>
      <span><strong class="text-down">매도</strong> ${sellCnt} (${sellPct.toFixed(0)}%)</span>`;
  }

  const jumpBtn = document.getElementById("breadth-jump");
  if (jumpBtn) {
    jumpBtn.textContent = buyCnt > 0 ? `매수신호 ${buyCnt}종목 보기 →` : `전체 ${total}종목 보기 →`;
    jumpBtn.dataset.jumpFilter = buyCnt > 0 ? "buy" : "all";
  }
}

export function getWatchlistStatus(w) {
  const p = Number(w.price);
  const hasPrice = Number.isFinite(p) && p > 0;
  const dist1 = hasPrice && w.buy1 ? (p / w.buy1 - 1) * 100 : null;
  const dist2 = hasPrice && w.buy2 ? (p / w.buy2 - 1) * 100 : null;

  if (w.holding === true && hasPrice && w.tpPrice > 0 && p >= w.tpPrice) {
    return { cls: "wl-tp", badge: `<span class="badge badge-up">🟥 익절 도달</span>`, dist1, dist2, isNear: true };
  }
  if (w.holding === true && hasPrice && w.slPrice > 0 && p <= w.slPrice) {
    return { cls: "wl-sl", badge: `<span class="badge badge-down">🟦 손절 도달</span>`, dist1, dist2, isNear: true };
  }
  if (hasPrice && w.buy2 && p <= w.buy2) {
    return { cls: "wl-hit", badge: `<span class="badge badge-emerald">🟢 매수권</span>`, dist1, dist2, isNear: true };
  }
  if (hasPrice && w.buy1 && p <= w.buy1) {
    return { cls: "wl-hit", badge: `<span class="badge badge-emerald">🟡 매수 진입</span>`, dist1, dist2, isNear: true };
  }
  if (dist1 !== null && dist1 <= 3.0) {
    // '매수 근접'은 신호 등급(매수/관망/매도)과 다른 축이다. 가격선까지의 거리만 말한다(P1).
    return { cls: "wl-near", badge: `<span class="badge badge-amber" title="현재가가 1차 매수선까지 3% 이내 — 신호 등급과는 별개">📍 가격선 근접</span>`, dist1, dist2, isNear: true };
  }
  return { cls: "", badge: "", dist1, dist2, isNear: false };
}

export function renderWatchlistSection() {
  const wlRaw = (state.signalsDoc && state.signalsDoc.watchlist) || [];
  const wlGrid = document.getElementById("watchlist-grid");
  const countBadge = document.getElementById("wl-count-badge");
  const moreWrap = document.getElementById("wl-more-wrap");
  const moreBtn = document.getElementById("wl-toggle-more");

  if (countBadge) countBadge.textContent = `${wlRaw.length}`;
  if (!wlRaw.length) {
    wlGrid.innerHTML = `<div class="card hint">등록된 감시 종목이 없습니다.</div>`;
    if (moreWrap) moreWrap.classList.add("hidden");
    return;
  }

  let items = wlRaw.map((w) => {
    const sig = findSignal(w.ticker || `${w.code}.KS`);
    const st = getWatchlistStatus(w);
    return {
      ...w,
      bb_upper: w.bb_upper ?? sig?.bb_upper ?? sig?.daily?.snapshot?.bb_upper ?? null,
      _st: st,
    };
  });

  if (state.wlFilter === "near") {
    items = items.filter((w) => w._st.isNear || (w._st.dist1 !== null && w._st.dist1 <= 5.0));
  } else if (state.wlFilter === "value") {
    items = items.filter((w) => (w.final_score ?? 0) >= 3 || (typeof w.rsi === "number" && w.rsi < 45));
  } else if (state.wlFilter === "holding") {
    items = items.filter((w) => w.holding === true);
  } else if (state.wlFilter === "overbought") {
    items = items.filter((w) => typeof w.rsi === "number" && w.rsi >= 65);
  }

  const wlCmp = (a, b) => {
    const pa = pinPriority(a.ticker || `${a.code}.KS`, a.holding === true);
    const pb = pinPriority(b.ticker || `${b.code}.KS`, b.holding === true);
    if (pa !== pb) return pa - pb;
    if (state.wlSort === "near_buy1") return (a._st.dist1 ?? 999) - (b._st.dist1 ?? 999);
    if (state.wlSort === "score") return (b.final_score ?? 0) - (a.final_score ?? 0);
    if (state.wlSort === "pct_desc") return (b.price_pct_1d ?? -999) - (a.price_pct_1d ?? -999);
    if (state.wlSort === "rsi_asc") return (a.rsi ?? 99) - (b.rsi ?? 99);
    return 0;
  };
  items.sort(wlCmp);

  if (!items.length) {
    wlGrid.innerHTML = `<div class="card hint">선택한 조건에 해당하는 감시 종목이 없습니다.</div>`;
    if (moreWrap) moreWrap.classList.add("hidden");
    return;
  }

  const canCollapse = state.wlFilter === "all" && items.length > WL_DEFAULT_LIMIT;
  const visible = canCollapse && !state.wlExpanded ? items.slice(0, WL_DEFAULT_LIMIT) : items;

  wlGrid.innerHTML = visible
    .map((w) => {
      const { cls, badge, dist1 } = w._st;
      const score = w.final_score ?? 0;
      const holdIcon = w.holding === true ? "💼 " : "";
      const distTxt =
        dist1 !== null
          ? `<span class="${pctClass(dist1)}">(${dist1 >= 0 ? "▲" : "▼"}${Math.abs(dist1).toFixed(1)}%)</span>`
          : "";
      const cardTitle = `${w.name} (${w.code})${w.buy2 ? ` · 2차 ${fmtNum(w.buy2)}원` : ""}`;

      // 라벨 없는 미니 게이지 트랙 (현재가 위치 + 1차 매수선 tick)
      let gaugeHtml = "";
      const lows = [w.buy2, w.bb_lower, w.price].filter((v) => Number.isFinite(Number(v)) && v > 0);
      const highs = [w.bb_upper, w.buy1, w.price].filter((v) => Number.isFinite(Number(v)) && v > 0);
      if (lows.length && highs.length && w.price) {
        const lo = Math.min(...lows);
        const hi = Math.max(...highs);
        if (hi > lo) {
          const posPct = clampPct(((w.price - lo) / (hi - lo)) * 100);
          const buy1Pct = w.buy1 ? clampPct(((w.buy1 - lo) / (hi - lo)) * 100) : null;
          gaugeHtml = `
            <div class="wl-gauge">
              <div class="wl-gauge-track">
                <div class="wl-gauge-fill" style="width:${posPct.toFixed(1)}%"></div>
                ${buy1Pct !== null ? `<div class="wl-gauge-tick" style="left:${buy1Pct.toFixed(1)}%" title="1차 매수선 ${fmtNum(w.buy1)}원"></div>` : ""}
                <div class="wl-gauge-marker" style="left:${posPct.toFixed(1)}%" title="현재가 ${fmtNum(w.price)}원"></div>
              </div>
            </div>`;
        }
      }

      const brief = state.stockAiBriefs?.briefs?.[String(w.code)];
      const aiFull = brief?.summary ? humanizeSignalText(brief.summary) : "";
      const aiFirst = aiFull ? firstSentence(aiFull).replace(/^[\u{1F300}-\u{1FAFF}\u2600-\u27BF\uFE0F\s]+/u, "") : "";
      const aiLine = aiFirst
        ? `<div class="wl-ai-line" title="${esc(aiFull)}">${esc(aiFirst)}</div>`
        : "";
      // P1: 상단 2줄에 점수·RSI와 함께 ATR·수급 배지를 붙인다(신호 문장에 묻히던 핵심 지표를 위로).
      const sig = findSignal(w.ticker || `${w.code}.KS`);
      const snap = sig?.daily?.snapshot || {};
      const atrPct = Number.isFinite(Number(snap.atr_ratio)) && snap.atr_ratio != null ? Number(snap.atr_ratio) * 100 : null;
      const flow = state.investorFlow?.items?.[String(w.code)];
      const instStreak = Number(flow?.institution_streak);
      const frnStreak = Number(flow?.foreign_streak);
      const flowBadge = Number.isFinite(instStreak) && instStreak >= 3
        ? `<span class="wl-flow wl-flow-up" title="기관 ${instStreak}일 연속 순매수">🏛 기관 ${instStreak}일</span>`
        : Number.isFinite(frnStreak) && frnStreak >= 3
        ? `<span class="wl-flow wl-flow-up" title="외국인 ${frnStreak}일 연속 순매수">🌐 외인 ${frnStreak}일</span>`
        : Number.isFinite(instStreak) && instStreak <= -3
        ? `<span class="wl-flow wl-flow-down" title="기관 ${Math.abs(instStreak)}일 연속 순매도">🏛 기관 ${instStreak}일</span>`
        : "";
      const atrBadge = atrPct != null
        ? `<span class="wl-atr ${atrPct > 3.5 ? "text-amber" : ""}" title="스냅샷 ATR(간이) ${atrPct.toFixed(1)}%">ATR ${atrPct.toFixed(1)}%</span>`
        : "";
      const mcLine = renderWatchCardMcLine(w.ticker || `${w.code}.KS`);
      const rsi2Line = renderWatchCardRsi2Line(w.ticker || `${w.code}.KS`);

      return `
        <div class="wl-card ${cls}" data-open-ticker="${esc(w.ticker || `${w.code}.KS`)}" title="${esc(cardTitle)}">
          <div class="wl-row-1">
            <div class="wl-title-wrap">
              <span class="wl-name">${holdIcon}${esc(w.name)}</span>
            </div>
            ${badge}
          </div>
          <div class="wl-row-2">
            <div class="wl-price-wrap">
              <strong class="wl-price">${fmtPrice(w.price, w.currency || "KRW")}</strong>
              <span class="wl-pct ${pctClass(w.price_pct_1d)}">${fmtPct(w.price_pct_1d)}</span>
            </div>
            <span class="wl-meta"><strong class="wl-score ${score > 0 ? "text-up" : score < 0 ? "text-down" : ""}">${score > 0 ? "+" : ""}${score}점</strong> · RSI ${fmtNum(w.rsi, 1)}</span>
          </div>
          <div class="wl-row-3">
            <span class="wl-buy1">매수선 <strong>${fmtNum(w.buy1)}</strong> ${distTxt}</span>
            <span class="wl-badges">${atrBadge}${flowBadge}</span>
          </div>
          ${mcLine}
          ${rsi2Line}
          ${aiLine}
          ${gaugeHtml}
        </div>`;
    })
    .join("");

  updateWatchlistMcNote(wlGrid.querySelector(".wl-mc-line") !== null);
  updateWatchlistRsi2Note();

  wlGrid.querySelectorAll("[data-open-ticker]").forEach((el) => {
    el.addEventListener("click", () => openTicker(el.dataset.openTicker));
  });

  if (moreWrap && moreBtn) {
    if (canCollapse) {
      moreWrap.classList.remove("hidden");
      const remain = items.length - WL_DEFAULT_LIMIT;
      moreBtn.textContent = state.wlExpanded ? `감시 종목 접기 (상위 ${WL_DEFAULT_LIMIT}개만)` : `나머지 ${remain}종목 모두 펼치기 (전체 ${items.length}개)`;
    } else {
      moreWrap.classList.add("hidden");
    }
  }
}

export function renderIndexCardHtml(idx) {
  const dec = idx.key === "USDKRW" || idx.key === "US10Y" || idx.key === "VIX" ? 2 : 1;
  const unitSuffix = idx.unit === "KRW" ? "원" : idx.unit === "%" ? "%" : "";
  return `
    <div class="index-card">
      <div class="index-name">
        <span>${esc(idx.name)}</span>
        <span class="${pctClass(idx.change_pct_1w)}">1W ${fmtPct(idx.change_pct_1w)}</span>
      </div>
      <div class="index-val">${fmtNum(idx.price, dec)}${unitSuffix}</div>
      <div class="index-chg ${pctClass(idx.change_pct_1d)}"><span class="index-chg-lbl">1D</span> ${fmtPct(idx.change_pct_1d)}</div>
    </div>`;
}

export function renderTopCandidates(el, tops, limit = 10) {
  if (!el) return;
  const slice = (tops || []).slice(0, limit);
  if (!slice.length) {
    el.innerHTML = `<div class="card hint">표시할 종목이 없습니다.</div>`;
    return;
  }
  el.innerHTML = slice
    .map(
      (c, idx) => `
      <div class="stock-row" data-open-ticker="${esc(c.ticker)}">
        <div class="row-left">
          <div class="row-title">
            <span class="text-muted">${idx + 1}.</span>
            <span>${esc(c.name)}</span>
            <span class="row-code">${esc(c.code)}</span>
          </div>
          <div class="row-sub">
            <span>${esc(c.status)}</span>
            <span>· RSI ${fmtNum(c.rsi, 1)}</span>
          </div>
        </div>
        <div class="row-right">
          <div class="row-price">${fmtPrice(c.price, c.currency)}</div>
          <div class="row-meta">
            <span class="${pctClass(c.price_pct_1d)}">${fmtPct(c.price_pct_1d)}</span>
            <span class="score-pill" style="${scoreBadgeStyle(c.final_score)}">${c.final_score > 0 ? "+" : ""}${c.final_score}</span>
          </div>
        </div>
      </div>`
    )
    .join("");

  el.querySelectorAll("[data-open-ticker]").forEach((node) => {
    node.addEventListener("click", () => openTicker(node.dataset.openTicker));
  });
}

/** 국내·미국 장 상태 시계 — 국내+해외 유니버스에서 지금 어느 시장이 열려 있는지 명확히. */
export function renderMarketClock() {
  const el = document.getElementById("market-clock");
  if (!el) return;
  const krPhase = kstMarketPhase();
  const usPhase = usMarketPhaseSafe();
  const KR_TXT = { pre: "장 시작 전", live: "장중", closed: "장 마감", weekend: "주말 휴장", holiday: "휴장일" };
  const US_TXT = { pre: "개장 전", live: "장중", closed: "마감", weekend: "주말 휴장" };
  const dot = (phase) => (phase === "live" ? "🟢" : phase === "weekend" ? "⚪" : "⚫");
  const fresh = evaluateFreshness(state.meta?.generated_at || state.signalsDoc?.generated_at);
  const freshBadge = fresh.label
    ? `<span class="mkt-chip mkt-freshness${fresh.isStaleLive ? " is-stale" : ""}" id="market-freshness-badge">${esc(fresh.label)}</span>`
    : "";
  el.innerHTML = `
    <span class="mkt-chip"><b>${dot(krPhase)} 🇰🇷 국내</b> ${esc(KR_TXT[krPhase] || "")} <span class="text-dim">· 09:00~15:30</span></span>
    <span class="mkt-sep" aria-hidden="true">|</span>
    <span class="mkt-chip"><b>${dot(usPhase)} 🇺🇸 미국</b> ${esc(US_TXT[usPhase] || "")} <span class="text-dim">· ${esc(usSessionKstLabel())} (KST)</span></span>
    ${freshBadge}`;
}

function usMarketPhaseSafe() {
  try {
    return usMarketPhase();
  } catch {
    return "closed";
  }
}

export function renderBriefTab() {
  if (!state.market) return;
  const summary = computeMarketSummary();

  // ① 핵심 4지표 + 전체 시트
  const idxGrid = document.getElementById("indices-grid");
  if (idxGrid) {
    idxGrid.innerHTML = summary.indices.slice(0, 4).map(renderIndexCardHtml).join("");
  }
  const idxSheetGrid = document.getElementById("indices-sheet-grid");
  if (idxSheetGrid) {
    idxSheetGrid.innerHTML = summary.indices.map(renderIndexCardHtml).join("");
  }
  const idxSheetBtn = document.getElementById("indices-open-sheet");
  if (idxSheetBtn) {
    idxSheetBtn.textContent = `지수 전체 ${summary.indices.length} ▾`;
  }

  // ② 시장 흐름 3칩 인라인
  const regimesEl = document.getElementById("regimes-chips");
  if (regimesEl) {
    const regimeNames = ["KOSPI", "KOSDAQ", "SPY"];
    const trendInfo = (trend) => {
      if (trend === "bullish") return { txt: "강세", cls: "text-up" };
      if (trend === "bearish") return { txt: "약세", cls: "text-down" };
      if (trend === "overbought") return { txt: "과열", cls: "text-amber" };
      return { txt: "중립", cls: "text-muted" };
    };
    regimesEl.innerHTML = regimeNames
      .map((name) => {
        const r = summary.regimes[name] || {};
        const ti = trendInfo(r.trend);
        const title = `${r.description || name} (RSI ${fmtNum(r.index_rsi, 1)})`;
        return `
          <div class="regime-chip" title="${esc(title)}">
            <span class="regime-chip-name">${esc(name)}</span>
            <span class="regime-chip-trend ${ti.cls}">${ti.txt}</span>
          </div>`;
      })
      .join("");
  }

  // ③ 신호 분포 1줄
  renderBreadthSummary(summary);

  // ④ 지금 살 만한 후보 (국내 기본 · 5행 · 사유 한 줄)
  renderTopPicks();

  // ⑤ 오늘 이슈: 관심 종목 공시·수급·왜 움직였나 (P1: 요약 탭 승격)
  renderTodayIssues();

  // ⑥ 섹터 히트맵 · 신호 상위 TOP 10 (관심 탭에서 요약으로 이동)
  renderSectorHeatmap();
  const secBadge = document.getElementById("sector-count-badge");
  if (secBadge && state.market?.sectors) {
    const cnt = state.sectorMarket === "us" ? (state.market.sectors.us || []).length : (state.market.sectors.kr || []).length;
    secBadge.textContent = String(cnt);
  }
  renderTopCandidates(document.getElementById("top-signals"), summary.tops, 10);

  // ⑦ 검증·통계(접힘): 성적표 · 캘리브레이션 · 매수선 규칙 검증
  renderSignalPerformanceCard();
  renderBuylineBacktestCard();

  // ⑧ 오늘 확인할 액션 피드 (맨 위 · 8건)
  renderActionFeed();
}

// ── P1: 지금 살 만한 후보 (국내 기본 / 미국 토글 · 5행 · 사유 한 줄) ──
// 추천 엔진 v2(P2)는 docs/data/market.json 에 top_picks: { kr: [...], us: [...], rule_note } 를
// 내려 준다. 그 값이 있으면 그것을 그대로 쓰고, 없으면(P1 기간) 지금 점수로 즉석 계산한다.
function pickReasonFromSignal(sig, wlMap) {
  const snap = sig?.daily?.snapshot || {};
  const bits = [];
  const flow = state.investorFlow?.items?.[String(sig.code)];
  if (flow) {
    if (typeof flow.institution_streak === "number" && flow.institution_streak >= 3) bits.push(`기관 ${flow.institution_streak}일 연속 순매수`);
    else if (typeof flow.foreign_streak === "number" && flow.foreign_streak >= 3) bits.push(`외인 ${flow.foreign_streak}일 연속 순매수`);
  }
  const atrPct = snap.atr_ratio != null ? Number(snap.atr_ratio) * 100 : null;
  if (atrPct != null && Number.isFinite(atrPct)) bits.push(`ATR ${atrPct.toFixed(1)}%`);
  if (sig?.rsi != null) bits.push(`RSI ${fmtNum(sig.rsi, 0)}`);
  if (snap.vol_ratio != null) bits.push(`거래량 ${fmtNum(snap.vol_ratio, 2)}배`);
  for (const fl of (sig?.flags || []).slice(0, 1)) bits.push(flagLabel(fl));
  const w = wlMap?.get(String(sig?.code));
  if (w && w.buy1 && sig?.price) {
    const dist = ((sig.price / w.buy1) - 1) * 100;
    if (dist <= 3) bits.push(`1차 매수선까지 ${dist >= 0 ? "-" : "+"}${Math.abs(dist).toFixed(1)}%`);
  }
  return bits.join(" · ");
}

export function getTopPickRows(marketKey = state.picksMarket || "KR") {
  const mk = marketKey === "US" ? "US" : "KR";
  const backend = state.market?.top_picks;
  const key = mk === "KR" ? "kr" : "us";
  const fromBackend = backend && Array.isArray(backend[key]) ? backend[key] : null;
  if (fromBackend && fromBackend.length) {
    return { rows: fromBackend.slice(0, 5), source: "backend", ruleNote: backend.rule_note || "" };
  }
  const wlMap = new Map(((state.signalsDoc && state.signalsDoc.watchlist) || []).map((w) => [String(w.code), w]));
  const all = ((state.signalsDoc && state.signalsDoc.signals) || []).filter((s) => s.market === mk);
  const eligible = all.filter((s) => (s.final_score ?? 0) >= 5 && !(s.flags || []).includes("falling_knife"));
  const pool = eligible.length >= 3 ? eligible : all.filter((s) => (s.final_score ?? 0) > 0);
  const sorted = [...pool].sort((a, b) => {
    const fa = a.final_score ?? 0, fb = b.final_score ?? 0;
    if (fb !== fa) return fb - fa;
    const ca = Number(a.composite ?? 0), cb = Number(b.composite ?? 0);
    if (cb !== ca) return cb - ca;
    return (a.rsi ?? 50) - (b.rsi ?? 50);
  });
  const rows = sorted.slice(0, 5).map((s) => ({
    ticker: s.ticker,
    code: s.code,
    name: s.name,
    price: s.price,
    currency: s.currency,
    price_pct_1d: s.price_pct_1d,
    final_score: s.final_score,
    composite: s.composite,
    rsi: s.rsi,
    reason: pickReasonFromSignal(s, wlMap),
  }));
  return { rows, source: "local", ruleNote: "" };
}

export function renderTopPicks() {
  const el = document.getElementById("top-candidates");
  const noteEl = document.getElementById("picks-note");
  if (!el) return;
  const mk = state.picksMarket === "US" ? "US" : "KR";
  document.querySelectorAll("#picks-market-seg [data-picks-market]").forEach((b) => {
    const on = b.dataset.picksMarket === mk;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  });
  const { rows, source, ruleNote } = getTopPickRows(mk);
  if (noteEl) {
    const info = snapshotTradingInfo(state.meta?.generated_at);
    const asOf = info?.asOfDate ? fmtMonthDayWeekday(info.asOfDate) : "";
    const srcTxt = source === "backend" ? `오늘의 추천 TOP ${rows.length < 3 ? rows.length : 3} · ${ruleNote || "추천 엔진 v2 규칙 적용"}` : "점수·종합 순 (P1 잠정 규칙 · v2 규칙은 P2 반영)";
    noteEl.textContent = `${asOf ? `기준 ${asOf} 종가 · ` : ""}${srcTxt}`;
  }
  if (!rows.length) {
    el.innerHTML = `<div class="card hint">표시할 후보가 없습니다.</div>`;
    return;
  }
  el.innerHTML = rows
    .map((c, idx) => {
      const reason = humanizeSignalText(c.reason || "");
      return `
      <div class="stock-row pick-row" data-open-ticker="${esc(c.ticker)}">
        <div class="row-left">
          <div class="row-title">
            <span class="pick-rank">${idx + 1}</span>
            <span>${esc(c.name)}</span>
            <span class="row-code">${esc(c.code)}</span>
          </div>
          <div class="row-sub pick-reason">${esc(reason || "점수 상위 후보")}</div>
        </div>
        <div class="row-right">
          <div class="row-price">${fmtPrice(c.price, c.currency)}</div>
          <div class="row-meta">
            <span class="${pctClass(c.price_pct_1d)}">${fmtPct(c.price_pct_1d)}</span>
            <span class="score-pill" style="${scoreBadgeStyle(c.final_score)}">${c.final_score > 0 ? "+" : ""}${c.final_score}</span>
          </div>
        </div>
      </div>`;
    })
    .join("");

  el.querySelectorAll("[data-open-ticker]").forEach((node) => {
    node.addEventListener("click", () => openTicker(node.dataset.openTicker));
  });
}

// ── P1: 오늘 이슈 — 관심(감시) 종목의 공시 · 수급 · 왜 움직였나 3줄 요약 ──
function issueEventLabel(type) {
  return { ma20_cross_up: "20일선 상향 돌파", ma20_cross_down: "20일선 하향 돌파", surge: "급등", drop: "급락", vol_surge: "거래량 급증", dart: "공시" }[type] || "이벤트";
}

export function renderTodayIssues() {
  const sec = document.getElementById("sec-issues");
  const el = document.getElementById("today-issues");
  if (!sec || !el) return;
  const wl = (state.signalsDoc && state.signalsDoc.watchlist) || [];
  const wlByCode = new Map(wl.map((w) => [String(w.code), w]));
  const items = [];
  const seen = new Set();
  const add = (it) => {
    const key = `${it.kind}:${it.ticker}:${it.text.slice(0, 30)}`;
    if (seen.has(key)) return;
    seen.add(key);
    items.push(it);
  };

  // 1) 이벤트(왜 움직였나) — 최근 감지순, 3줄 요약 첫 줄 위주
  const events = Array.isArray(state.alertsEvents?.events) ? state.alertsEvents.events : [];
  const recentEvents = [...events]
    .sort((a, b) => String(b.detected_at || "").localeCompare(String(a.detected_at || "")))
    .slice(0, 30);
  for (const ev of recentEvents) {
    if (ev.type === "dart") continue; // 공시는 아래 DART 카드에서 자세히 보여 준다
    const lines = Array.isArray(ev.summary?.lines) ? ev.summary.lines : [];
    const line = lines[0] || `${issueEventLabel(ev.type)}${ev.price_pct_1d != null ? ` (${fmtPct(ev.price_pct_1d)})` : ""}`;
    add({
      kind: "event",
      priority: 2,
      ticker: ev.ticker || `${ev.code}.KS`,
      name: ev.name || ev.code,
      badge: `<span class="badge badge-amber">⚡ ${esc(issueEventLabel(ev.type))}</span>`,
      text: humanizeSignalText(line),
      sub: ev.detected_at ? fmtKstDateTime(ev.detected_at).replace(/^업데이트\s*/, "") : "",
    });
  }

  // 2) DART 최근 공시 (감시 종목)
  const dartItems = state.dartDisclosures?.items || {};
  for (const [code, entry] of Object.entries(dartItems)) {
    const list = Array.isArray(entry?.disclosures) ? entry.disclosures : [];
    if (!list.length) continue;
    const top = list[0];
    const watched = wlByCode.has(String(code));
    add({
      kind: "dart",
      priority: watched ? 1 : 3,
      ticker: wlByCode.get(String(code))?.ticker || `${code}.KS`,
      name: entry.name || top.corp_name || code,
      badge: `<span class="badge badge-emerald">📑 공시</span>`,
      text: `최근 공시 · ${top.report_nm}${list.length > 1 ? ` 외 ${list.length - 1}건` : ""}`,
      sub: [top.rcept_dt ? String(top.rcept_dt).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3") : "", top.flr_nm || ""].filter(Boolean).join(" · "),
      url: top.url || "",
    });
  }

  // 3) 수급 (감시 종목 중 연속 순매수·순매도 · 5일 동반)
  const flowItems = state.investorFlow?.items || {};
  const flowRows = [];
  for (const [code, f] of Object.entries(flowItems)) {
    const ins = Number(f.institution_streak), frn = Number(f.foreign_streak);
    const ins5 = Number(f.institution_5d_net), frn5 = Number(f.foreign_5d_net);
    let text = "";
    if (Number.isFinite(ins) && ins >= 3) text = `기관 ${ins}일 연속 순매수`;
    else if (Number.isFinite(frn) && frn >= 3) text = `외국인 ${frn}일 연속 순매수`;
    else if (Number.isFinite(ins5) && Number.isFinite(frn5) && ins5 > 0 && frn5 > 0) text = "외인·기관 5일 동반 순매수";
    else if (Number.isFinite(ins) && ins <= -3) text = `기관 ${Math.abs(ins)}일 연속 순매도`;
    else if (Number.isFinite(frn) && frn <= -3) text = `외국인 ${Math.abs(frn)}일 연속 순매도`;
    if (!text) continue;
    flowRows.push({
      kind: "flow",
      priority: wlByCode.has(String(code)) ? 2 : 4,
      ticker: wlByCode.get(String(code))?.ticker || `${code}.KS`,
      name: f.name || code,
      badge: `<span class="badge badge-muted">🌐 수급</span>`,
      text,
      sub: f.bizdate ? `${String(f.bizdate).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3")} 기준` : "",
      magnitude: Math.abs(Number(ins) || 0) + Math.abs(Number(frn) || 0),
    });
  }
  flowRows.sort((a, b) => b.priority - a.priority || b.magnitude - a.magnitude);
  for (const r of flowRows.slice(0, 6)) add(r);

  // 세 갈래(이벤트 · 공시 · 수급)가 한 갈래에 밀리지 않게 골고루 담는다: 이벤트 3 · 공시 3 · 수급 2.
  const byKind = (k, n) => items.filter((it) => it.kind === k).sort((a, b) => a.priority - b.priority).slice(0, n);
  const top = [...byKind("event", 3), ...byKind("dart", 3), ...byKind("flow", 2)].slice(0, 8);
  if (!top.length) {
    sec.classList.add("hidden");
    el.innerHTML = "";
    return;
  }
  sec.classList.remove("hidden");
  el.innerHTML = top
    .map(
      (it) => `
      <button type="button" class="issue-row" data-open-ticker="${esc(it.ticker)}">
        <div class="issue-head">
          <strong class="issue-name">${esc(it.name)}</strong>
          ${it.badge}
          <span class="issue-sub">${esc(it.sub || "")}</span>
        </div>
        <div class="issue-text">${esc(it.text)}</div>
      </button>`
    )
    .join("");
  el.querySelectorAll("[data-open-ticker]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tk = btn.dataset.openTicker;
      if (findSignal(tk)) openTicker(tk);
    });
  });
}

export function renderActionFeed() {
  const sec = document.getElementById("action-feed-section");
  const listEl = document.getElementById("action-feed-list");
  const cntEl = document.getElementById("action-feed-count");
  if (!sec || !listEl) return;

  const actions = [];
  const seen = new Set();
  const addItem = (item) => {
    if (!item?.ticker || seen.has(item.ticker)) return;
    seen.add(item.ticker);
    actions.push(item);
  };

  // 1) 관심종목 중 매수선 도달 또는 ±2.5% 근접
  const wl = state.signalsDoc?.watchlist || [];
  for (const w of wl) {
    const p = Number(w.price);
    const b1 = Number(w.buy1);
    const b2 = Number(w.buy2);
    if (!Number.isFinite(p) || p <= 0 || !Number.isFinite(b1) || b1 <= 0) continue;
    const ticker = w.ticker || `${w.code}.KS`;
    const dist1 = ((p / b1) - 1) * 100;
    if (b2 > 0 && p <= b2) {
      addItem({
        priority: 1, order: 0,
        ticker,
        name: w.name,
        badge: `<span class="badge badge-emerald">2차 매수권</span>`,
        detail: `${fmtPrice(p, w.currency || "KRW")} · 2차선 ${fmtNum(b2)} (${fmtPct(((p / b2) - 1) * 100, 1)})`,
      });
    } else if (p <= b1) {
      addItem({
        priority: 1, order: 1,
        ticker,
        name: w.name,
        badge: `<span class="badge badge-emerald">1차 매수 진입</span>`,
        detail: `${fmtPrice(p, w.currency || "KRW")} · 1차선 ${fmtNum(b1)} (${fmtPct(dist1, 1)})`,
      });
    } else if (dist1 <= 2.5) {
      const d1 = Math.abs(dist1) < 0.05 ? 0 : dist1;   // -0.0% 부호 정리
      addItem({
        priority: 2, order: 0,
        ticker,
        name: w.name,
        badge: `<span class="badge badge-amber">매수선 근접</span>`,
        detail: `${fmtPrice(p, w.currency || "KRW")} · 1차선까지 ${d1 > 0 ? "+" : ""}${d1.toFixed(1)}%`,
      });
    }
  }

  // 2) 공식 / 내 모의투자 보유 중 익절·손절 근접 — 항상 최우선(priority 0)
  //    익절 근접 문턱은 목표의 25%(최소 3%p): 목표 +15%면 +11.25%부터 = JYP Ent. +11.7% 가 맨 위에 온다.
  const { slPct, tpPct } = getSimStrategyExitBounds();
  const nearTpPct = tpPct - Math.max(3, Math.abs(tpPct) * 0.25);
  const nearSlPct = slPct + 3;
  const allPositions = [
    ...(state.sim?.positions || []).map((p) => ({ ...p, _src: "공식" })),
    ...((loadMySim()?.positions || []).map((p) => ({ ...p, _src: "내 계좌" }))),
  ];
  for (const pos of allPositions) {
    const sig = findSignal(pos.ticker);
    const cur = Number(sig?.price ?? pos.current_price);
    const avg = Number(pos.avg_price);
    if (!Number.isFinite(cur) || !Number.isFinite(avg) || avg <= 0) continue;
    const ret = ((cur / avg) - 1) * 100;
    if (ret >= tpPct) {
      addItem({
        priority: 0, order: 0,
        ticker: pos.ticker,
        name: pos.name || sig?.name || pos.ticker,
        badge: `<span class="badge badge-up">🟥 익절 도달 · ${pos._src}</span>`,
        detail: `수익 ${fmtPct(ret, 1)} (목표 +${tpPct}%) · ${fmtPrice(cur, sig?.currency || pos.currency || "KRW")}`,
      });
    } else if (ret >= nearTpPct) {
      addItem({
        priority: 0, order: 1,
        ticker: pos.ticker,
        name: pos.name || sig?.name || pos.ticker,
        badge: `<span class="badge badge-up">익절 근접 · ${pos._src}</span>`,
        detail: `수익 ${fmtPct(ret, 1)} (목표 +${tpPct}%까지 ${(tpPct - ret).toFixed(1)}%p) · ${fmtPrice(cur, sig?.currency || pos.currency || "KRW")}`,
      });
    } else if (ret <= slPct) {
      addItem({
        priority: 0, order: 0,
        ticker: pos.ticker,
        name: pos.name || sig?.name || pos.ticker,
        badge: `<span class="badge badge-down">🟦 손절 도달 · ${pos._src}</span>`,
        detail: `손익 ${fmtPct(ret, 1)} (손절 ${slPct}%) · ${fmtPrice(cur, sig?.currency || pos.currency || "KRW")}`,
      });
    } else if (ret <= nearSlPct) {
      addItem({
        priority: 0, order: 2,
        ticker: pos.ticker,
        name: pos.name || sig?.name || pos.ticker,
        badge: `<span class="badge badge-down">손절 주의 · ${pos._src}</span>`,
        detail: `손익 ${fmtPct(ret, 1)} (손절 ${slPct}%) · ${fmtPrice(cur, sig?.currency || pos.currency || "KRW")}`,
      });
    }
  }

  // 3) 강세 신호(≥6점) + 52주 신고가 / 거래량 급등
  const signals = state.signalsDoc?.signals || [];
  const hot = signals
    .filter((s) => (s.final_score ?? 0) >= 6 && (s.daily?.snapshot?.breakout_52w || s.daily?.snapshot?.vol_surge))
    .sort((a, b) => (b.final_score ?? 0) - (a.final_score ?? 0));
  for (const s of hot.slice(0, 3)) {
    const tag = s.daily?.snapshot?.breakout_52w ? "52주 돌파" : "거래량 급등";
    addItem({
      priority: 3,
      ticker: s.ticker,
      name: s.name,
      badge: `<span class="badge badge-up">${tag} · +${s.final_score}점</span>`,
      detail: `${fmtPrice(s.price, s.currency)} (${fmtPct(s.price_pct_1d, 1)}) · RSI ${fmtNum(s.rsi, 1)}`,
    });
  }

  actions.sort((a, b) => a.priority - b.priority || (a.order ?? 9) - (b.order ?? 9));
  const top = actions.slice(0, 8); // P1: 5건 → 8건 (보유 익절·손절 근접이 위로)
  if (!top.length) {
    sec.classList.add("hidden");
    listEl.innerHTML = "";
    return;
  }

  sec.classList.remove("hidden");
  if (cntEl) cntEl.textContent = actions.length > top.length ? `${top.length}건 / 전체 ${actions.length}건` : `${top.length}건`;
  listEl.innerHTML = top
    .map(
      (item) => `
      <button type="button" class="action-feed-row" data-open-ticker="${esc(item.ticker)}">
        <div class="action-feed-left">
          <div class="action-feed-top">
            <strong class="action-feed-name">${esc(item.name)}</strong>
            ${item.badge}
          </div>
          <div class="action-feed-sub">${esc(item.detail)}</div>
        </div>
        <span class="action-feed-arrow" aria-hidden="true">→</span>
      </button>`
    )
    .join("");

  listEl.querySelectorAll("[data-open-ticker]").forEach((btn) => {
    btn.addEventListener("click", () => openTicker(btn.dataset.openTicker));
  });
}

export function renderSignalPerformanceCard() {
  const sec = document.getElementById("signal-perf-section");
  const modeEl = document.getElementById("signal-perf-mode");
  const gridEl = document.getElementById("signal-perf-grid");
  const recEl = document.getElementById("signal-perf-recent");
  const doc = state.signalPerf;
  if (!sec || !gridEl) return;

  const s5 = doc?.summary?.["5d"];
  const s10 = doc?.summary?.["10d"];
  const s20 = doc?.summary?.["20d"];
  if (!doc || (!s5?.count && !s10?.count && !s20?.count)) {
    sec.classList.add("hidden");
    return;
  }

  sec.classList.remove("hidden");
  if (modeEl) {
    const liveN = Number(doc.live_summary?.tracked || 0);
    const base = doc.mode === "live"
      ? `실전 누적 · ${doc.live_summary?.evaluated_5d || 0}건 채점`
      : `최근 60일 검증 · 실전 ${liveN}건 추적 중`;
    modeEl.textContent = base;
  }

  const horizons = [
    ["5거래일", s5],
    ["10거래일", s10],
    ["20거래일", s20],
  ];
  gridEl.innerHTML = horizons
    .map(([label, h]) => {
      const cnt = Number(h?.count || 0);
      const hitTxt = h?.hit_rate_pct != null ? `${fmtNum(h.hit_rate_pct, 1)}%` : "—";
      const retTxt = h?.avg_ret_pct != null ? fmtPct(h.avg_ret_pct, 1) : "—";
      const excTxt = h?.avg_excess_pct != null ? `지수 ${fmtPct(h.avg_excess_pct, 1)}p` : "";
      return `
        <div class="signal-perf-col">
          <span class="signal-perf-lbl">${label} (${cnt}건)</span>
          <strong class="signal-perf-hit">${hitTxt}</strong>
          <span class="signal-perf-sub ${pctClass(h?.avg_ret_pct)}">평균 ${retTxt}${excTxt ? ` · ${excTxt}` : ""}</span>
        </div>`;
    })
    .join("");

  // P1: by_source(매수신호 vs 매수선 도달)와 실제 표본 기간을 같은 카드에 노출한다.
  const periodEl = document.getElementById("signal-perf-period");
  if (periodEl) {
    const dates = (doc.recent || []).map((r) => String(r.date || "")).filter(Boolean).sort();
    const journal = Array.isArray(doc.journal) ? doc.journal : [];
    const jd = journal.map((j) => String(j.date || "")).filter(Boolean).sort();
    const from = dates[0] || jd[0] || "";
    const to = dates[dates.length - 1] || jd[jd.length - 1] || "";
    const bySrc = doc.by_source || {};
    const parts = [];
    if (from || to) parts.push(`표본 기간 ${from} ~ ${to} · 최근 채점 ${dates.length}일`);
    for (const k of ["buy_signal", "buyline_hit", "daily_pick"]) {
      const b = bySrc[k];
      if (b && b.count) {
        parts.push(`${b.label || k} ${fmtNum(b.hit_rate_5d_pct, 1)}% (${b.count}건 · 평균 ${fmtPct(b.avg_ret_5d_pct, 1)})`);
      }
    }
    parts.push(`5거래일 뒤 상승 비율 · 표본 ${fmtNum(s5?.count ?? 0)}건 (일별 점수≥5 신호 전체 기준 · 하루 1종목 추천은 별도 집계)`);
    periodEl.textContent = parts.join(" · ");
  }

  if (recEl) {
    const recent = (doc.recent || []).slice(0, 3);
    if (!recent.length) {
      recEl.innerHTML = "";
    } else {
      recEl.innerHTML = recent
        .map((r) => {
          const srcTag = r.source === "buyline_hit" ? "매수선" : r.source === "daily_pick" ? "하루 1종목" : "신호";
          return `
            <button type="button" class="signal-perf-row" data-open-ticker="${esc(r.ticker)}">
              <span class="signal-perf-name">${esc(r.name)} <span class="text-dim">${esc(String(r.date || "").slice(5))} · ${srcTag}</span></span>
              <span class="signal-perf-val ${pctClass(r.ret_5d)}">5D ${fmtPct(r.ret_5d, 1)}${r.excess_5d != null ? ` <span class="text-dim">(${fmtPct(r.excess_5d, 1)}p)</span>` : ""}</span>
            </button>`;
        })
        .join("");
      recEl.querySelectorAll("[data-open-ticker]").forEach((btn) => {
        btn.addEventListener("click", () => openTicker(btn.dataset.openTicker));
      });
    }
  }
}

export function renderBuylineBacktestCard() {
  const sec = document.getElementById("buyline-backtest-section");
  const titleEl = document.getElementById("buyline-bt-title");
  const linesEl = document.getElementById("buyline-bt-lines");
  const footEl = document.getElementById("buyline-bt-footnote");
  const sensMeta = document.getElementById("buyline-sens-meta");
  const sensGrid = document.getElementById("buyline-sens-grid");
  const doc = state.buylineBacktest;
  if (!sec || !linesEl) return;

  const b1 = doc?.summary?.buy1;
  const b2 = doc?.summary?.buy2;
  if (!doc || !b1 || !b2 || (!b1.all?.entries && !b2.all?.entries)) {
    sec.classList.add("hidden");
    return;
  }

  sec.classList.remove("hidden");
  const win = doc.window || {};
  const bars = Number(win.bars || 360);
  const evalBars = Number(win.eval_bars || Math.max(0, bars - Number(win.warmup || 120)));
  const trainPct = Math.round(Number(win.split || 0.6) * 100);
  const testPct = Math.max(0, 100 - trainPct);

  if (titleEl) {
    titleEl.textContent = `🎯 매수선 규칙 검증 (최근 ${bars}봉(검증 ${evalBars}봉) · 학습 ${trainPct}/검증 ${testPct})`;
  }

  const fmtLine = (label, blk) => {
    const all = blk?.all || {};
    const test = blk?.test || {};
    const ent = Number(all.entries || 0);
    // 표본이 적으면 % 대신 건수만 같은 크기로 보여 준다(P0-3).
    const wr = winRateParts(all.win_rate_pct, ent);
    const wrTxt = wr.title ? `<span title="${esc(wr.title)}">${esc(wr.text)}</span>` : esc(wr.text);
    const expTxt = all.expectancy_pct != null ? `${fmtPct(all.expectancy_pct, 1)}/건` : "—";
    const teExpTxt = test.expectancy_pct != null ? fmtPct(test.expectancy_pct, 1) : "—";
    return `
      <div class="buyline-bt-row">
        <span class="buyline-bt-lbl">${label}</span>
        <span class="buyline-bt-stat">진입 <strong>${ent}건</strong> · 승률 <strong>${wrTxt}</strong> · 기대 <strong class="${pctClass(all.expectancy_pct)}">${expTxt}</strong> · 검증 구간 기대 <strong class="${pctClass(test.expectancy_pct)}">${teExpTxt}</strong></span>
      </div>`;
  };

  linesEl.innerHTML = `${fmtLine("1차선", b1)}${fmtLine("2차선", b2)}`;

  if (footEl) {
    const ex = b1.all?.excess_pct ?? b1.test?.excess_pct;
    const exTxt = ex != null ? ` · 지수 대비 ${fmtPct(ex, 1)}p` : "";
    footEl.textContent = `진입 = 다음 봉 저가가 매수선 터치 · 손절 우선 · 수수료·세금 반영${exTxt}`;
  }

  const chosen = doc.chosen || {};
  if (sensMeta) {
    sensMeta.textContent = `선택 조합: MA${chosen.ma_window ?? 20} · ATR×${chosen.atr_mult ?? 1.5} · 점수≥${chosen.min_score ?? 5} (${chosen.basis || "train 기준"})`;
  }
  if (sensGrid) {
    const rows = Array.isArray(doc.sensitivity) ? doc.sensitivity : [];
    sensGrid.innerHTML = rows
      .map((r) => {
        const isChosen =
          Number(r.ma_window) === Number(chosen.ma_window) &&
          Number(r.atr_mult) === Number(chosen.atr_mult) &&
          Number(r.min_score) === Number(chosen.min_score);
        const trExp = r.train?.expectancy_pct;
        const teExp = r.test?.expectancy_pct;
        return `
          <div class="buyline-sens-item${isChosen ? " is-chosen" : ""}">
            <div class="buyline-sens-head">
              <strong>MA${r.ma_window}</strong>
              ${isChosen ? `<span class="badge badge-emerald">선택</span>` : ""}
            </div>
            <div class="buyline-sens-param">ATR×${r.atr_mult} · ≥${r.min_score}점</div>
            <div class="buyline-sens-metric"><span>학습</span><strong class="${pctClass(trExp)}">${trExp != null ? fmtPct(trExp, 1) : "—"}</strong></div>
            <div class="buyline-sens-metric"><span>검증</span><strong class="${pctClass(teExp)}">${teExp != null ? fmtPct(teExp, 1) : "—"}</strong></div>
          </div>`;
      })
      .join("");
  }
}

export function renderWatchTab() {
  if (!state.market && !state.signalsDoc) return;
  renderWatchlistSection();
  const bulkBtn = document.getElementById("wl-suggest-all-btn");
  if (bulkBtn) {
    const hasBt = Boolean(state.backtestStrategies && state.backtestStrategies.tickers);
    bulkBtn.classList.toggle("hidden", !hasBt);
  }
  // P1: 섹터 히트맵 · 신호 상위 TOP 10 은 요약 탭으로 이동했다(renderBriefTab 이 그린다).
}

export function renderSectorHeatmap() {
  const sectors = (state.market && state.market.sectors) || { us: [], kr: [] };
  const grid = document.getElementById("sector-heatmap");
  const rawItems = state.sectorMarket === "us" ? sectors.us || [] : sectors.kr || [];

  if (!rawItems.length) {
    grid.innerHTML = `<div class="card hint">섹터 데이터가 없습니다.</div>`;
    return;
  }

  const tf = state.sectorTf;
  const scale = tf === "m1" ? 15.0 : tf === "w1" ? 8.0 : 4.0;
  const items = [...rawItems].sort((a, b) => (b[tf] ?? -999) - (a[tf] ?? -999));

  grid.innerHTML = items
    .map((s) => {
      const sub = state.sectorMarket === "us" ? s.symbol : s.sector;
      const clickAttr = s.ticker ? `data-open-ticker="${esc(s.ticker)}"` : "";
      const mainVal = s[tf];
      const secondary =
        tf === "d1"
          ? `1W ${fmtPct(s.w1, 1)} · 1M ${fmtPct(s.m1, 1)}`
          : tf === "w1"
          ? `1D ${fmtPct(s.d1, 1)} · 1M ${fmtPct(s.m1, 1)}`
          : `1D ${fmtPct(s.d1, 1)} · 1W ${fmtPct(s.w1, 1)}`;
      return `
        <div class="heat-tile" style="background:${heatColor(mainVal, scale)}" ${clickAttr}>
          <div class="heat-top">
            <span class="heat-name">${esc(s.name)}</span>
            <span class="heat-sub">${esc(sub)}</span>
          </div>
          <div class="heat-pct">${fmtPct(mainVal)}</div>
          <div class="heat-w1">${secondary}</div>
        </div>`;
    })
    .join("");

  grid.querySelectorAll("[data-open-ticker]").forEach((el) => {
    el.addEventListener("click", () => {
      const t = el.dataset.openTicker;
      if (findSignal(t)) openTicker(t);
    });
  });
}

export function renderOptionalCards(aiBrief) {
  if (aiBrief && aiBrief.summary) {
    const sec = document.getElementById("ai-brief-section");
    const textEl = document.getElementById("ai-brief-text");
    const metaEl = document.getElementById("ai-brief-meta");
    const moreBtn = document.getElementById("ai-brief-more");
    if (sec) sec.classList.remove("hidden");
    if (textEl) {
      textEl.textContent = aiBrief.summary;
      textEl.classList.add("clamp-2");
    }
    if (moreBtn) moreBtn.textContent = "전문 보기 ▾";
    if (metaEl) {
      // AI 코멘트는 하루 1회 생성된다(P0-2). 생성 시각과 경과 시간을 함께 적고,
      // 3시간 넘게 지난 코멘트는 '오래된 코멘트'로 표시해 현재 시세와 혼동하지 않게 한다.
      const provider = aiBrief.provider ? aiBrief.provider.toUpperCase() : "AI";
      const stamp = fmtKstStampFull(aiBrief.generated_at);
      const ago = fmtRelativeTime(aiBrief.generated_at);
      const ageMin = aiBrief.generated_at ? (Date.now() - new Date(aiBrief.generated_at).getTime()) / 60000 : NaN;
      const stale = Number.isFinite(ageMin) && ageMin >= 180;
      const tinfo = snapshotTradingInfo(state.meta?.generated_at);
      const asOfTxt = tinfo?.isHoliday && tinfo.asOfDate ? ` · ${esc(fmtMonthDayWeekday(tinfo.asOfDate))} 종가 기준` : "";
      metaEl.innerHTML = `${esc(provider)} · ${esc(stamp)}${ago ? ` · ${esc(ago)}` : ""}${asOfTxt}${
        stale ? ' · <span class="text-amber">오래된 코멘트</span>' : ""
      }`;
      metaEl.title = "AI 시장 브리핑은 하루 1회 생성됩니다 · 생성 시각과 경과 시간을 표시합니다";
    }
  }
}
