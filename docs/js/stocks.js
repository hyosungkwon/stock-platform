import { appActions, findSignal, getWatchlistMap, state } from "./state.js";
import { FUTURE_2035_FILTER } from "./constants.js";
import { buildTpSlGaugeHtml, clampPct, esc, flagLabel, fmtFreshStamp, fmtKrw, fmtKstTimeOnly, fmtNextRefreshTimeOnly, fmtNum, fmtPct, fmtPrice, getSimStrategyExitBounds, humanizeSignalText, MODEL_LABEL, pctClass, scoreBadgeStyle, snapshotTradingInfo } from "./utils.js";
import { fmtMonthDayWeekday } from "./krx_holidays.js";
import { future2035NoteText, openTicker, pinPriority, syncHash } from "./nav.js";
import { ensureAlertsData, ensureBacktest, ensureChart, ensureTickerDetail } from "./lazy.js";
import { renderStockCharts, runMonteCarlo } from "./charts.js";
import { renderDetailMonteCarlo } from "./montecarlo.js";
import { getRsi2Item, isRsi2Signal, renderDetailRsi2Card, renderStockRowRsi2Badge } from "./rsi2.js";
import { renderDetailAiCard } from "./ai.js";
import { openSuggestLevelsModal } from "./watchlist.js";
import { findSimPosition, openSimOrderModal, updateSimOrderPreview } from "./orders.js";

function future2035TickerSet() {
  const doc = state.future2035Doc;
  const set = new Set();
  if (!doc || !Array.isArray(doc.tickers)) return set;
  for (const t of doc.tickers) {
    if (!t) continue;
    if (t.symbol) set.add(String(t.symbol));
    if (t.code) set.add(String(t.code));
  }
  return set;
}

export function getFilteredSignals() {
  const list = (state.signalsDoc && state.signalsDoc.signals) || [];
  const wlMap = getWatchlistMap();
  const q = state.search.trim().toLowerCase();
  const futureSet = state.filter === FUTURE_2035_FILTER ? future2035TickerSet() : null;

  let out = list.filter((s) => {
    const snap = s.daily?.snapshot || {};
    if (state.marketFilter === "KR" && s.market !== "KR") return false;
    if (state.marketFilter === "US" && s.market !== "US") return false;
    if (state.filter === "watchlist" && !wlMap.has(String(s.code))) return false;
    if (state.filter === "fav" && !state.favorites.has(s.ticker)) return false;
    if (state.filter === "KR" && s.market !== "KR") return false;
    if (state.filter === "US" && s.market !== "US") return false;
    if (state.filter === "buy" && (s.final_score ?? 0) < 5) return false;
    if (state.filter === "rsi2" && !isRsi2Signal(s.ticker)) return false;
    if (futureSet && !futureSet.has(String(s.ticker)) && !futureSet.has(String(s.code))) return false;
    if (state.filter === "aligned" && !snap.bullish_align) return false;
    if (state.filter === "oversold" && !(typeof s.rsi === "number" && s.rsi < 30)) return false;
    if (state.filter === "overbought" && !(typeof s.rsi === "number" && s.rsi > 70)) return false;
    if (state.filter === "breakout" && !snap.breakout_52w) return false;
    if (state.filter === "vol_surge" && !snap.vol_surge) return false;
    if (q) {
      const hay = `${s.name} ${s.ticker} ${s.code}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  out = [...out];
  const distBuy1 = (s) => {
    const w = wlMap.get(String(s.code));
    if (!w || !w.buy1 || !s.price) return 9999;
    return (s.price / w.buy1 - 1) * 100;
  };
  out.sort((a, b) => {
    const pa = pinPriority(a.ticker, wlMap.get(String(a.code))?.holding === true);
    const pb = pinPriority(b.ticker, wlMap.get(String(b.code))?.holding === true);
    if (pa !== pb) return pa - pb;
    if (state.sort === "score") return (b.final_score ?? 0) - (a.final_score ?? 0) || (a.rsi ?? 50) - (b.rsi ?? 50);
    if (state.sort === "rsi_asc") return (a.rsi ?? 99) - (b.rsi ?? 99);
    if (state.sort === "pct_desc") return (b.price_pct_1d ?? -999) - (a.price_pct_1d ?? -999);
    if (state.sort === "atr_desc") return (b.daily?.snapshot?.atr_ratio ?? -1) - (a.daily?.snapshot?.atr_ratio ?? -1);
    if (state.sort === "near_buy1") return distBuy1(a) - distBuy1(b);
    if (state.sort === "rsi2_asc") {
      const ra = getRsi2Item(a.ticker)?.rsi2;
      const rb = getRsi2Item(b.ticker)?.rsi2;
      const va = typeof ra === "number" && Number.isFinite(ra) ? ra : 999;
      const vb = typeof rb === "number" && Number.isFinite(rb) ? rb : 999;
      return va - vb;
    }
    return 0;
  });
  return out;
}

export function stepSelectedStock(delta, scrollTop = false) {
  const items = getFilteredSignals();
  if (!items.length) return;
  const idx = items.findIndex((s) => s.ticker === state.selectedTicker);
  const nextIdx = idx < 0 ? 0 : (idx + delta + items.length) % items.length;
  state.selectedTicker = items[nextIdx].ticker;
  syncHash(false);
  renderStockList();
  renderStockDetail();
  if (scrollTop) window.scrollTo({ top: 0, behavior: "auto" });
}

export function syncMarketSeg() {
  const list = (state.signalsDoc && state.signalsDoc.signals) || [];
  const kr = list.filter((s) => s.market === "KR").length;
  const us = list.filter((s) => s.market === "US").length;
  const setTxt = (id, txt) => {
    const el = document.getElementById(id);
    if (el) el.textContent = txt;
  };
  setTxt("mkt-count-all", `${kr + us}`);
  setTxt("mkt-count-kr", `${kr}`);
  setTxt("mkt-count-us", `${us}`);
  document.querySelectorAll("#stock-market-seg [data-market-filter]").forEach((btn) => {
    const on = btn.dataset.marketFilter === state.marketFilter;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-pressed", String(on));
  });
}

export function renderStockList() {
  const listEl = document.getElementById("stock-list");
  const countEl = document.getElementById("stock-count");
  const total = ((state.signalsDoc && state.signalsDoc.signals) || []).length;
  const items = getFilteredSignals();
  const wlMap = getWatchlistMap();
  syncMarketSeg();

  if (countEl) {
    const marketTxt = state.marketFilter === "ALL" ? "" : state.marketFilter === "KR" ? " 🇰🇷" : " 🇺🇸";
    countEl.textContent = state.search.trim()
      ? `${total} → ${items.length}${marketTxt}`
      : `${items.length} / ${total}종목${marketTxt}`;
  }

  const noteEl = document.getElementById("stock-future-note");
  if (noteEl) {
    const futureOn = state.filter === FUTURE_2035_FILTER && Boolean(state.future2035Doc);
    noteEl.textContent = futureOn ? future2035NoteText() : "";
    noteEl.classList.toggle("hidden", !futureOn);
  }

  if (!items.length) {
    listEl.innerHTML = `<div class="card hint">조건에 맞는 종목이 없습니다.</div>`;
    const moreWrap0 = document.getElementById("stock-list-more-wrap");
    if (moreWrap0) moreWrap0.classList.add("hidden");
    return;
  }

  if (!state.selectedTicker || !findSignal(state.selectedTicker)) {
    state.selectedTicker = items[0].ticker;
  } else if (!items.some((s) => s.ticker === state.selectedTicker)) {
    // 시장/조건 필터로 현재 상세 종목이 목록에서 빠지면 첫 종목으로 이동(상세가 따로 놀지 않게)
    state.selectedTicker = items[0].ticker;
    syncHash(false);
    renderStockDetail();
  }

  const limit = Math.max(20, Number(state.listLimit) || 40);
  const shown = items.slice(0, limit);

  listEl.innerHTML = shown
    .map((s) => {
      const isSel = s.ticker === state.selectedTicker;
      const star = state.favorites.has(s.ticker) ? "⭐ " : "";
      const wlTag = wlMap.has(String(s.code)) ? "🎯 " : "";
      const rsi2Badge = renderStockRowRsi2Badge(s.ticker);
      return `
        <div class="stock-row ${isSel ? "selected" : ""}" data-ticker="${esc(s.ticker)}">
          <div class="row-left">
            <div class="row-title">${star}${wlTag}${esc(s.name)}${rsi2Badge}</div>
            <div class="row-sub">
              <span>${esc(s.ticker)}</span>
              <span>· RSI ${fmtNum(s.rsi, 1)}</span>
            </div>
          </div>
          <div class="row-right">
            <div class="row-price">${fmtPrice(s.price, s.currency)}</div>
            <div class="row-meta">
              <span class="${pctClass(s.price_pct_1d)}">${fmtPct(s.price_pct_1d)}</span>
              <span class="score-pill" style="${scoreBadgeStyle(s.final_score)}">${s.final_score > 0 ? "+" : ""}${s.final_score}</span>
            </div>
          </div>
        </div>`;
    })
    .join("");

  listEl.querySelectorAll("[data-ticker]").forEach((el) => {
    el.addEventListener("click", () => {
      state.listScrollTop = window.scrollY;
      openTicker(el.dataset.ticker);
    });
  });

  const moreWrap = document.getElementById("stock-list-more-wrap");
  const moreBtn = document.getElementById("stock-list-more-btn");
  if (moreWrap && moreBtn) {
    if (items.length > shown.length) {
      moreWrap.classList.remove("hidden");
      moreBtn.textContent = `더 보기 (${shown.length} / ${items.length}종목)`;
    } else {
      moreWrap.classList.add("hidden");
    }
  }
}

export function renderPeriodReturnsAnd52W(sig) {
  const retEl = document.getElementById("detail-returns");
  const r52El = document.getElementById("detail-range-52w");
  const closes = state.chartsDoc?.tickers?.[sig.ticker]?.c;

  if (!closes || closes.length < 6) {
    if (retEl) retEl.innerHTML = "";
    if (r52El) r52El.classList.add("hidden");
    return;
  }

  const last = closes[closes.length - 1];
  const calcRet = (daysAgo) => {
    const idx = Math.max(0, closes.length - 1 - daysAgo);
    const base = closes[idx];
    if (!base || base <= 0) return null;
    return (last / base - 1) * 100;
  };

  const periods = [
    ["1주(5D)", calcRet(5)],
    ["1개월(21D)", calcRet(21)],
    ["3개월(63D)", calcRet(63)],
    ["1년(1Y)", calcRet(closes.length - 1)],
  ];

  if (retEl) {
    retEl.innerHTML = periods
      .map(
        ([label, val]) => `
        <div class="ret-pill">
          <span>${label}</span>
          <strong class="${pctClass(val)}">${fmtPct(val, 1)}</strong>
        </div>`
      )
      .join("");
  }

  if (r52El) {
    const lo = Math.min(...closes);
    const hi = Math.max(...closes);
    const pos = hi > lo ? clampPct(((last - lo) / (hi - lo)) * 100) : 50;
    const fromHi = hi > 0 ? (last / hi - 1) * 100 : 0;
    r52El.classList.remove("hidden");
    r52El.innerHTML = `
      <div class="range52-head">
        <span>52주 가격 위치 <strong>${pos.toFixed(0)}%</strong></span>
        <span class="${pctClass(fromHi)}">고점 대비 ${fmtPct(fromHi, 1)}</span>
      </div>
      <div class="range52-track">
        <div class="range52-dot" style="left:${pos.toFixed(1)}%"></div>
      </div>
      <div class="range52-foot">
        <span>저점 ${fmtPrice(lo, sig.currency)}</span>
        <span>고점 ${fmtPrice(hi, sig.currency)}</span>
      </div>`;
  }
}

export async function renderStockDetail() {
  const sig = findSignal(state.selectedTicker);
  if (!sig) return;

  // 목록에는 가벼운 필드만 있으므로, 상세(요인·근거·전체 스냅샷)·차트·백테스트는
  // 필요할 때 한 번만 받아 sig/state에 병합한다(전체 유니버스 초기 로딩 절감).
  const detailWrap = document.getElementById("stock-detail");
  if (!sig.__detailLoaded) {
    if (detailWrap) {
      detailWrap.classList.add("is-loading");
      detailWrap.setAttribute("aria-busy", "true");
    }
    try {
      await Promise.all([ensureTickerDetail(sig), ensureChart(sig.ticker), ensureBacktest(sig.ticker), ensureAlertsData()]);
    } finally {
      if (detailWrap) {
        detailWrap.classList.remove("is-loading");
        detailWrap.removeAttribute("aria-busy");
      }
    }
    if (state.selectedTicker !== sig.ticker) return; // 그새 다른 종목을 열었으면 중단
  }

  document.getElementById("detail-name").textContent = sig.name;
  document.getElementById("detail-ticker").textContent = sig.ticker;
  document.getElementById("detail-market").textContent = sig.market === "KR" ? "🇰🇷 국내" : "🇺🇸 미국";
  document.getElementById("detail-price").textContent = fmtPrice(sig.price, sig.currency);

  const pctEl = document.getElementById("detail-pct");
  pctEl.textContent = fmtPct(sig.price_pct_1d);
  pctEl.className = `detail-pct ${pctClass(sig.price_pct_1d)}`;

  const favBtn = document.getElementById("fav-toggle-btn");
  const isFav = state.favorites.has(sig.ticker);
  favBtn.textContent = isFav ? "★" : "☆";
  favBtn.classList.toggle("active", isFav);
  appActions.syncDetailCompareBtn?.(sig.ticker);

  // Phase 5.7/6.2 + P1 휴장일 표기: 휴장일 스냅샷이면 "최근 거래일 종가 기준"임을 적고, 종목별 as_of 가 있으면 함께 노출한다.
  const freshEl = document.getElementById("detail-freshness");
  if (freshEl) {
    const genIso = state.signalsDoc?.generated_at || state.meta?.generated_at;
    const tinfo = snapshotTradingInfo(genIso);
    const asOfField = sig.as_of || state.meta?.as_of || sig.daily?.snapshot?.as_of || "";
    if (tinfo && tinfo.isHoliday) {
      const asOfTxt = fmtMonthDayWeekday(asOfField || tinfo.asOfDate);
      freshEl.innerHTML = `<span>🕒 <strong>${esc(asOfTxt)} 종가 기준</strong> <span class="text-amber">휴장일 스냅샷</span></span><span>· ${esc(fmtFreshStamp(genIso))} 갱신 · 다음 ${esc(fmtNextRefreshTimeOnly())}</span>`;
    } else {
      const asOfBit = asOfField ? ` · 기준일 ${esc(String(asOfField).slice(0, 10))}` : "";
      freshEl.innerHTML = `<span>🕒 기준 <strong>${esc(fmtFreshStamp(genIso))}</strong>${asOfBit}</span><span>· 다음 ${esc(fmtNextRefreshTimeOnly())}</span>`;
    }
  }

  // Phase 16-B: 종목별 사후 신뢰 등급 배지 (by_ticker에 있을 때만 표시)
  appActions.renderDetailReliabilityBadge?.(sig);

  renderPeriodReturnsAnd52W(sig);

  // Watchlist bar (간결 1줄: 1차·2차 기준선, 익절/손절은 툴팁)
  const wlMatch = ((state.signalsDoc && state.signalsDoc.watchlist) || []).find(
    (w) => String(w.code) === String(sig.code)
  );
  const wlBar = document.getElementById("detail-watchlist-bar");
  if (wlMatch) {
    const holdIcon = wlMatch.holding === true ? "💼 " : "";
    // 현재가 대비 매수선까지의 거리(음수 = 아래). 백테스트 카드의 (-7.2%) 와 같은 표기로 맞춘다.
    const dist1 = sig.price && wlMatch.buy1 ? ` (${fmtPct((wlMatch.buy1 / sig.price - 1) * 100, 1)})` : "";
    const tpText = wlMatch.tpPrice ? `${fmtNum(wlMatch.tpPrice)}원` : wlMatch.tp_pct != null ? `+${wlMatch.tp_pct}%` : "—";
    const slText = wlMatch.slPrice ? `${fmtNum(wlMatch.slPrice)}원` : wlMatch.sl_pct != null ? `${wlMatch.sl_pct}%` : "—";
    wlBar.classList.remove("hidden");
    wlBar.title = `익절 ${tpText} / 손절 ${slText}`;
    wlBar.innerHTML = `
      <span>${holdIcon}🎯 <strong>매수선</strong></span>
      <span>1차 <strong>${fmtNum(wlMatch.buy1)}</strong>${dist1}</span>
      <span>2차 <strong>${fmtNum(wlMatch.buy2)}</strong></span>`;
  } else {
    wlBar.classList.add("hidden");
  }

  // Score card
  const scoreEl = document.getElementById("detail-score");
  scoreEl.textContent = `${sig.final_score > 0 ? "+" : ""}${sig.final_score}`;
  scoreEl.className = `score-num ${sig.final_score > 0 ? "text-up" : sig.final_score < 0 ? "text-down" : ""}`;

  const statusEl = document.getElementById("detail-status");
  statusEl.textContent = sig.status;
  statusEl.setAttribute("style", scoreBadgeStyle(sig.final_score));

  document.getElementById("detail-daily-score").textContent = `${sig.daily?.score ?? 0}점`;
  document.getElementById("detail-weekly-score").textContent = sig.weekly?.valid
    ? `${sig.weekly.score}점`
    : "데이터 부족";
  document.getElementById("detail-tf").textContent = sig.tf_agreement || "—";

  // Condition tags (최대 2개)
  const snap = sig.daily?.snapshot || {};
  const tags = [];
  if (snap.bullish_align) tags.push(`<span class="badge badge-up">이평 정배열</span>`);
  if (snap.vol_surge) tags.push(`<span class="badge badge-amber">거래량 급등 ${fmtNum(snap.vol_ratio, 1)}x</span>`);
  if (snap.breakout_52w) tags.push(`<span class="badge badge-emerald">52주 신고가</span>`);
  if (snap.high_volatility) tags.push(`<span class="badge badge-down">고변동성</span>`);
  if (sig.rsi < 30) tags.push(`<span class="badge badge-up">RSI 과매도</span>`);
  if (sig.rsi > 70) tags.push(`<span class="badge badge-down">RSI 과매수</span>`);
  document.getElementById("detail-tags").innerHTML = tags.slice(0, 2).join("");

  // Phase 7.2.3: 보유/감시 위치 게이지
  renderDetailPosGauge(sig, wlMatch);

  // Phase 7.2.4: 목표가·손절가 예상 손익 시뮬레이터
  renderDetailSimCalculator(sig);

  // Per-Stock AI Brief + Live Gemini Card (§6.5)
  renderDetailAiCard(sig, wlMatch);

  // Multi-Factor Scoreboard (§5.6-F + §6.2-D)
  renderMultiFactorCard(sig);

  // Strategy Backtest & Recommended Buy Levels (§7.3.4)
  renderDetailBacktestCard(sig, wlMatch);

  // Per-Stock Buyline Walk-Forward Validation (Phase 15-1)
  renderDetailBuylineCard(sig);

  // Per-Stock Public News Headlines (Phase 13-4)
  renderDetailNewsCard(sig);

  // Phase 21 (쓰론 1단계): "왜 움직였나" 3줄 요약 · 최근 공시 · 외인/기관 수급
  renderDetailEventCards(sig);

  // Metrics grid: 핵심 4개 노출 + 나머지 4개 <details>
  // P1: ATR 이 두 가지로 보이던 혼선 완화 — 여기는 "스냅샷 ATR(간이)"임을 라벨·툴팁으로 명시한다.
  // (정식 TR14 ATR 은 검증·백테스트의 추천선/매수선 기준에서 "ATR(14일)"로 표기 · P2에서 정의 통일 예정)
  const coreMetrics = [
    ["RSI", fmtNum(snap.rsi, 1)],
    ["MACD", `${fmtNum(snap.macd, 1)}`],
    ["거래량 배수", `${fmtNum(snap.vol_ratio, 2)}x`],
    ['ATR 변동성<sup class="metric-q" title="스냅샷 ATR(간이) — 최근 2일 종가 레인지 평균으로 계산한 변동성입니다. 검증·백테스트의 정식 ATR(14일, True Range)과 계산이 달라 값이 다를 수 있습니다.">?</sup>', `${fmtNum((snap.atr_ratio || 0) * 100, 2)}%`],
  ];
  const extraMetrics = [
    ["MACD Signal", fmtNum(snap.macd_signal, 2)],
    ["Stoch K / D", `${fmtNum(snap.stoch_k, 1)} / ${fmtNum(snap.stoch_d, 1)}`],
    ["볼린저 상단", fmtPrice(snap.bb_upper, sig.currency)],
    ["볼린저 중심", fmtPrice(snap.bb_sma, sig.currency)],
    ["볼린저 하단", fmtPrice(snap.bb_lower, sig.currency)],
  ];
  const renderMetricItems = (arr) =>
    arr.map(([k, v]) => `<div class="metric-item"><span>${k}</span><strong>${v}</strong></div>`).join("");
  // (metric-q 툴팁은 title 속성으로 전체 설명을 보여 준다 — 위 coreMetrics 4번째 항목)
  document.getElementById("detail-metrics").innerHTML = renderMetricItems(coreMetrics);
  const moreMetricsEl = document.getElementById("detail-metrics-more");
  if (moreMetricsEl) moreMetricsEl.innerHTML = renderMetricItems(extraMetrics);

  // Signal reasons: 상위 3줄 노출 + 나머지 <details>
  const reasonItems = [];
  if (sig.factors && typeof sig.factors === "object") {
    const fLabels = { trend: "추세", volume: "거래량", rs: "상대강도", rr: "손익비", momentum: "모멘텀", risk: "리스크" };
    for (const fk of Object.keys(sig.factors)) {
      const fNotes = sig.factors[fk]?.notes || [];
      if (fNotes.length) {
        reasonItems.push(`[${fLabels[fk] || fk}] ${humanizeSignalText(fNotes[0])}`);
      }
    }
  }
  for (const line of sig.signals || []) {
    if (!String(line).startsWith("[mf_v1]")) reasonItems.push(humanizeSignalText(line));
  }
  const topReasons = reasonItems.slice(0, 3);
  const restReasons = reasonItems.slice(3);
  document.getElementById("detail-reasons").innerHTML = topReasons
    .map((line) => `<li>${esc(line)}</li>`)
    .join("");
  const reasonsFold = document.getElementById("detail-reasons-fold");
  const reasonsMoreEl = document.getElementById("detail-reasons-more");
  const reasonsSummary = document.getElementById("detail-reasons-summary");
  if (reasonsFold && reasonsMoreEl) {
    if (restReasons.length) {
      reasonsFold.classList.remove("hidden");
      if (reasonsSummary) reasonsSummary.textContent = "근거 전체 보기";
      reasonsMoreEl.innerHTML = restReasons.map((line) => `<li>${esc(line)}</li>`).join("");
    } else {
      reasonsFold.classList.add("hidden");
    }
  }

  // Charts
  renderStockCharts(sig, wlMatch);

  // Phase 17-A: 서버 몬테카를로 목표·손절 도달 확률
  renderDetailMonteCarlo(sig);

  // Phase 17-C-3: RSI-2 눌림목 상세 접이식 카드
  renderDetailRsi2Card(sig);

  // If Monte Carlo details is open, refresh it for new ticker
  if (document.getElementById("mc-details").open) {
    runMonteCarlo(sig);
  }

  const mobileName = document.getElementById("detail-mobile-name");
  if (mobileName) mobileName.textContent = sig.name;
}

export function renderMultiFactorCard(sig) {
  const card = document.getElementById("detail-mf-card");
  if (!card) return;
  if (!sig.factors || typeof sig.factors !== "object") {
    card.classList.add("hidden");
    return;
  }
  card.classList.remove("hidden");

  const model = state.scoreModel;
  const weights = model?.weights || {};
  const comp = Number(sig.composite ?? 50);
  const badge = document.getElementById("mf-model-badge");
  if (badge) badge.textContent = MODEL_LABEL; // P1: 내부 코드 mf_v1 대신 한국어 라벨

  const legEl = document.getElementById("mf-legacy-note");
  if (legEl) {
    // 구모델 점수는 참고용이다(P0-3): 현 종합 점수와 산식이 달라 같은 화면에서 크기를 비교하면 오해된다.
    if (sig.final_score_legacy != null) {
      legEl.textContent = `구모델 ${sig.final_score_legacy > 0 ? "+" : ""}${sig.final_score_legacy} (2026-11 이전 산식 · 현 종합 점수와 다른 척도)`;
      legEl.title = "구모델은 일봉 점수 기반 예전 산식입니다. 지금 판단 기준은 위 종합 점수(0~100)와 현재 점수입니다.";
    } else {
      legEl.textContent = "";
      legEl.removeAttribute("title");
    }
  }

  const headEl = document.getElementById("mf-header-summary");
  if (headEl) {
    const scoreCls = comp >= 75 ? "text-up" : comp <= 25 ? "text-down" : "";
    headEl.innerHTML = `
      <div>
        <span class="mf-comp-score ${scoreCls}">종합 ${comp.toFixed(1)}</span>
        <span class="mf-comp-max">/ 100</span>
      </div>
      <span class="hint">${esc(sig.status)}</span>`;
  }

  const factorDefs = [
    ["trend", "추세·눌림목"],
    ["volume", "거래량·수급"],
    ["rs", "상대강도"],
    ["rr", "손익비"],
    ["momentum", "모멘텀"],
    ["risk", "변동성안정"],
  ];

  const barsEl = document.getElementById("mf-bars");
  if (barsEl) {
    barsEl.innerHTML = factorDefs
      .map(([k, label]) => {
        const f = sig.factors[k] || {};
        const sc = clampPct(Number(f.score ?? 50));
        const w = weights[k] != null ? Number(weights[k]) : Number(f.weight ?? 0);
        const wTitle = w > 0 ? `${label} (가중치 ${Math.round(w * 100)}%)` : label;
        const fillColor =
          sc >= 70
            ? "linear-gradient(90deg,#f87171,#ef4444)"
            : sc <= 35
            ? "linear-gradient(90deg,#60a5fa,#3b82f6)"
            : "linear-gradient(90deg,#38bdf8,#818cf8)";
        return `
          <div class="mf-bar-row" title="${esc(wTitle)}">
            <span class="mf-bar-label">${label}</span>
            <div class="mf-bar-track"><div class="mf-bar-fill" style="width:${sc.toFixed(1)}%;background:${fillColor}"></div></div>
            <span class="mf-bar-val">${Math.round(sc)}</span>
          </div>`;
      })
      .join("");
  }

  const hiLines = [];
  const rr = sig.risk_reward;
  if (rr && rr.rr != null) {
    hiLines.push(
      `⚖️ 손익비 <strong>${Number(rr.rr).toFixed(2)}</strong> (지지 ${fmtPrice(rr.support, sig.currency)} / 저항 ${fmtPrice(rr.resistance, sig.currency)})`
    );
  }
  const rs = sig.relative_strength;
  if (rs && rs.rel_20 != null) {
    const secBit =
      rs.sector && rs.sector_rel_20 != null
        ? ` · ${esc(rs.sector)} 대비 <strong class="${pctClass(rs.sector_rel_20)}">${fmtPct(rs.sector_rel_20, 1)}p</strong>`
        : "";
    hiLines.push(
      `📈 ${esc(rs.index || "지수")} 대비 20일 <strong class="${pctClass(rs.rel_20)}">${fmtPct(rs.rel_20, 1)}p</strong>${rs.rel_60 != null ? ` · 60일 ${fmtPct(rs.rel_60, 1)}p` : ""}${secBit}`
    );
  }
  const volNote = (sig.factors.volume?.notes || [])[0];
  if (volNote) hiLines.push(`📊 ${esc(volNote)}`);

  const hiEl = document.getElementById("mf-highlights");
  if (hiEl) {
    hiEl.innerHTML = hiLines.map((l) => `<div>${l}</div>`).join("");
  }

  const flagMeta = {
    pullback_in_uptrend: ["badge-emerald", "✅ 상승 추세 눌림목"],
    volume_confirmed: ["badge-emerald", "✅ 거래량 동반"],
    near_52w_high: ["badge-up", "🚀 52주 고점 근접"],
    falling_knife: ["badge-down", "⚠ 하락 추세 급락"],
    fake_rebound: ["badge-amber", "⚠ 거짓 반등(거래량 미동반)"],
    volume_divergence: ["badge-down", "⚠ 하락 거래량 급증"],
    overheated: ["badge-amber", "🔥 단기 과열"],
  };
  const flagsEl = document.getElementById("mf-flags");
  if (flagsEl) {
    flagsEl.innerHTML = (sig.flags || [])
      .slice(0, 2)
      .map((fl) => {
        const [cls, txt] = flagMeta[fl] || ["badge-muted", flagLabel(fl)];
        return `<span class="badge ${cls}">${txt}</span>`;
      })
      .join("");
  }
}

export function renderDetailPosGauge(sig, wlMatch) {
  const box = document.getElementById("detail-pos-gauge");
  if (!box || !sig) return;
  const pos = findSimPosition(sig.ticker);
  const cur = Number(sig.price);
  if (!Number.isFinite(cur) || cur <= 0) {
    box.classList.add("hidden");
    return;
  }

  if (pos && Number(pos.avg_price) > 0) {
    const { slPct, tpPct } = getSimStrategyExitBounds();
    const sl = Number(pos.avg_price) * (1 + slPct / 100);
    const tp = Number(pos.avg_price) * (1 + tpPct / 100);
    const toTp = ((tp / cur) - 1) * 100;
    const toSl = ((sl / cur) - 1) * 100;
    box.classList.remove("hidden");
    box.innerHTML = `
      <div class="detail-pos-gauge-meta">
        <span>목표까지 <strong class="text-up">${fmtPct(toTp, 1)}</strong></span>
        <span>손절까지 <strong class="text-down">${fmtPct(toSl, 1)}</strong></span>
      </div>
      ${buildTpSlGaugeHtml(cur, sl, tp, sig.currency)}`;
    return;
  }

  if (wlMatch && wlMatch.holding === true && wlMatch.tpPrice > 0 && wlMatch.slPrice > 0) {
    const toTp = ((wlMatch.tpPrice / cur) - 1) * 100;
    const toSl = ((wlMatch.slPrice / cur) - 1) * 100;
    box.classList.remove("hidden");
    box.innerHTML = `
      <div class="detail-pos-gauge-meta">
        <span>목표까지 <strong class="text-up">${fmtPct(toTp, 1)}</strong></span>
        <span>손절까지 <strong class="text-down">${fmtPct(toSl, 1)}</strong></span>
      </div>
      ${buildTpSlGaugeHtml(cur, Number(wlMatch.slPrice), Number(wlMatch.tpPrice), sig.currency)}`;
    return;
  }

  if (wlMatch && wlMatch.buy1 > 0 && wlMatch.buy2 > 0 && wlMatch.buy1 > wlMatch.buy2) {
    const ratio = Math.max(0, Math.min(1, (cur - wlMatch.buy2) / (wlMatch.buy1 - wlMatch.buy2)));
    const pct = (ratio * 100).toFixed(1);
    box.classList.remove("hidden");
    box.innerHTML = `
      <div class="detail-pos-gauge-meta">
        <span>2차 ${fmtPrice(wlMatch.buy2, sig.currency)}</span>
        <span>1차 ${fmtPrice(wlMatch.buy1, sig.currency)}</span>
      </div>
      <div class="pos-tp-sl-gauge" title="2차선~1차선 구간 위치 ${Math.round(ratio * 100)}%">
        <div class="pos-tp-sl-fill is-safe" style="width:${pct}%"></div>
        <div class="pos-tp-sl-dot" style="left:${pct}%"></div>
      </div>`;
    return;
  }

  box.classList.add("hidden");
}

export function renderDetailSimCalculator(sig) {
  const details = document.getElementById("detail-sim-card");
  const body = document.getElementById("detail-sim-calc-body");
  const hintEl = document.getElementById("sim-calc-summary-hint");
  if (!details || !body || !sig || !Number(sig.price)) return;

  const pos = findSimPosition(sig.ticker);
  const cur = Number(sig.price);
  const avg = pos && Number(pos.avg_price) > 0 ? Number(pos.avg_price) : cur;
  const currency = sig.currency || "KRW";
  const fx = currency === "KRW" ? 1 : Number(state.sim?.usdkrw || state.market?.usdkrw || 1400);
  const { slPct, tpPct } = getSimStrategyExitBounds();
  const fp = state.sim?.strategy?.fee_policy || { buy_bps: 1.5, sell_bps: 1.5, tax_bps_kr: 20, tax_bps_us: 0 };
  const sellBps = Number(fp.sell_bps ?? 1.5);
  const taxBps = sig.market === "KR" || currency === "KRW" ? Number(fp.tax_bps_kr ?? 20) : Number(fp.tax_bps_us ?? 0);
  const sellCostFactor = 1 - sellBps / 10000 - taxBps / 10000;
  const atr = Number(sig.daily?.snapshot?.atr || 0);

  const defQty = pos ? Number(pos.shares) : Math.max(1, Math.floor(1800000 / Math.max(1, cur * fx)));
  const maxCashQty = Math.max(1, Math.floor(Number(state.sim?.sim_cash_krw || 10000000) / Math.max(1, cur * fx)));
  const maxQty = pos ? Math.max(pos.shares, maxCashQty) : maxCashQty;
  const minP = Math.max(currency === "KRW" ? 1 : 0.01, Number((cur * 0.7).toFixed(currency === "KRW" ? 0 : 2)));
  const maxP = Number((cur * 1.3).toFixed(currency === "KRW" ? 0 : 2));
  const stepP = currency === "KRW" ? (cur >= 100000 ? 500 : cur >= 10000 ? 100 : 10) : 0.5;
  const defTp = Math.min(maxP, Math.max(minP + stepP, Number((avg * (1 + tpPct / 100)).toFixed(currency === "KRW" ? 0 : 2))));
  const defSl = Math.max(minP, Math.min(defTp - stepP, Number((avg * (1 + slPct / 100)).toFixed(currency === "KRW" ? 0 : 2))));

  if (hintEl) hintEl.textContent = pos ? `보유 ${pos.shares}주 기준` : "열기";

  body.innerHTML = `
    <div class="sim-calc-grid">
      <div class="sim-calc-row">
        <div class="sim-calc-row-head">
          <span>수량 (기준가 ${fmtPrice(avg, currency)})</span>
          <span class="hint">최대 ${fmtNum(maxQty)}주</span>
        </div>
        <input type="number" id="calc-qty" min="1" max="${maxQty}" step="1" value="${defQty}" />
      </div>
      <div class="sim-calc-row">
        <div class="sim-calc-row-head">
          <span>목표가</span>
          <strong id="calc-tp-label" class="text-up">${fmtPrice(defTp, currency)}</strong>
        </div>
        <input type="range" id="calc-tp" min="${minP}" max="${maxP}" step="${stepP}" value="${defTp}" />
      </div>
      <div class="sim-calc-row">
        <div class="sim-calc-row-head">
          <span>손절가</span>
          <strong id="calc-sl-label" class="text-down">${fmtPrice(defSl, currency)}</strong>
        </div>
        <input type="range" id="calc-sl" min="${minP}" max="${maxP}" step="${stepP}" value="${defSl}" />
      </div>
      <div class="sim-calc-kpis" id="calc-kpis"></div>
      <div class="wl-btn-row">
        <button type="button" id="calc-order-btn" class="btn-primary btn-compact" data-sim-order="${pos ? "SELL" : "BUY"}">이 값으로 주문</button>
        <span class="hint">슬라이더는 로컬 시뮬레이션(저장 안 됨)</span>
      </div>
    </div>`;

  const recalc = () => {
    const qty = Math.max(1, Number(document.getElementById("calc-qty")?.value) || 1);
    let tpVal = Number(document.getElementById("calc-tp")?.value) || defTp;
    let slVal = Number(document.getElementById("calc-sl")?.value) || defSl;
    if (slVal >= tpVal) {
      slVal = Math.max(minP, tpVal - stepP);
      const slEl = document.getElementById("calc-sl");
      if (slEl) slEl.value = slVal;
    }
    const tpLbl = document.getElementById("calc-tp-label");
    const slLbl = document.getElementById("calc-sl-label");
    if (tpLbl) tpLbl.textContent = `${fmtPrice(tpVal, currency)} (${fmtPct((tpVal / avg - 1) * 100, 1)})`;
    if (slLbl) slLbl.textContent = `${fmtPrice(slVal, currency)} (${fmtPct((slVal / avg - 1) * 100, 1)})`;

    const expProfit = Math.round(qty * (tpVal - avg) * fx * sellCostFactor);
    const expLoss = Math.round(qty * (slVal - avg) * fx * sellCostFactor);
    const riskGap = Math.abs(avg - slVal);
    const rrTxt = riskGap > 0 ? ((tpVal - avg) / riskGap).toFixed(2) : "—";
    const atrTxt = atr > 0 ? `${(Math.abs(tpVal - avg) / atr).toFixed(2)}x` : "—";
    const kpisEl = document.getElementById("calc-kpis");
    if (kpisEl) {
      kpisEl.innerHTML = `
        <div class="metric-item"><span>예상 수익 (세후)</span><strong class="${pctClass(expProfit)}">${expProfit >= 0 ? "+" : ""}${fmtKrw(expProfit)}</strong></div>
        <div class="metric-item"><span>예상 손실 (세후)</span><strong class="${pctClass(expLoss)}">${expLoss >= 0 ? "+" : ""}${fmtKrw(expLoss)}</strong></div>
        <div class="metric-item"><span>손익비 (R:R)</span><strong>${rrTxt}</strong></div>
        <div class="metric-item"><span>ATR 대비 이동</span><strong>${atrTxt}</strong></div>`;
    }
  };

  recalc();
  document.getElementById("calc-qty")?.addEventListener("input", recalc);
  document.getElementById("calc-tp")?.addEventListener("input", recalc);
  document.getElementById("calc-sl")?.addEventListener("input", recalc);
  document.getElementById("calc-order-btn")?.addEventListener("click", (e) => {
    const qty = Math.max(1, Number(document.getElementById("calc-qty")?.value) || 1);
    openSimOrderModal(sig.ticker, pos ? "SELL" : "BUY", e.currentTarget);
    const qtyEl = document.getElementById("ord-qty");
    if (qtyEl) qtyEl.value = String(qty);
    updateSimOrderPreview();
  });
}

export function renderDetailBacktestCard(sig, wlMatch) {
  const card = document.getElementById("detail-backtest-card");
  if (!card || !sig) return;
  const btDoc = state.backtestStrategies;
  const entry = btDoc?.tickers?.[sig.ticker];
  if (!entry || !entry.recommended) {
    card.classList.add("hidden");
    card.innerHTML = "";
    return;
  }

  const pb = entry.pullback || {};
  const bo = entry.breakout || {};
  const rec = entry.recommended;
  const cur = Number(sig.price || entry.price || 0);
  const currency = sig.currency || entry.currency || "KRW";
  const d1 = cur > 0 ? ((rec.buy1 / cur) - 1) * 100 : null;
  const d2 = cur > 0 ? ((rec.buy2 / cur) - 1) * 100 : null;
  const win = btDoc.window || {};
  const winTxt = win.from && win.to ? `${win.bars || 90}일 · ${String(win.from).slice(5)}~${String(win.to).slice(5)}` : `${win.bars || 90}일`;
  const isLowConf = rec.confidence === "낮음";

  // Phase 9.3: 검증 구간 승률 + 지수 대비 초과수익 1줄(카드 높이 ≤190px 유지)
  const chosenTest = (entry.better === "breakout" ? bo.test : pb.test) || null;
  const testTrades = Number(chosenTest?.trades || 0);
  const testFrom = win.test?.from ? String(win.test.from).slice(5) : "";
  const testTo = win.test?.to ? String(win.test.to).slice(5) : "";
  const testRange = testFrom && testTo ? `${testFrom}~${testTo}` : "검증 구간";
  const testWinTxt = entry.test_win_rate_pct != null
    ? `검증 승률 <strong>${fmtNum(entry.test_win_rate_pct, 0)}%</strong>(${testTrades}건)`
    : "검증 표본 없음";
  const benchKey = currency === "KRW" ? "KR" : "US";
  const benchLabel = btDoc.benchmarks?.[benchKey] || (benchKey === "KR" ? "KOSPI" : "S&P 500");
  const benchTxt = entry.bench_pct != null
    ? ` · ${esc(benchLabel)} ${fmtPct(entry.bench_pct, 1)} 대비 <strong class="${pctClass(entry.excess_pct)}">${entry.excess_pct != null ? fmtPct(entry.excess_pct, 1) + "p" : "—"}</strong>`
    : "";

  const stratLine = (label, st, isBetter) => `
    <div class="bt-strat-row">
      <span class="bt-strat-label">${label}</span>
      <span class="bt-strat-stats">승률 ${fmtNum(st.win_rate_pct, 0)}% · 기대 ${fmtPct(st.expectancy_pct, 1)} · MDD ${fmtPct(st.mdd_pct, 1)} · ${st.trades ?? 0}건</span>
      ${isBetter ? `<span class="badge badge-emerald">추천</span>` : ""}
    </div>`;

  const lowConfBadge = isLowConf ? `<span class="badge badge-muted">표본 부족</span>` : "";

  card.classList.remove("hidden");
  card.innerHTML = `
    <div class="section-head compact">
      <h3 class="card-title" style="margin-bottom:0">📊 전략 백테스트 ${lowConfBadge}</h3>
      <span class="hint">${esc(winTxt)}</span>
    </div>
    <div class="bt-strat-rows">
      ${stratLine("눌림목", pb, entry.better === "pullback")}
      ${stratLine("돌파", bo, entry.better === "breakout")}
    </div>
    <div class="bt-test-line" title="앞 ${Math.round((win.split || 0.6) * 100)}%는 학습, 뒤는 검증 구간입니다.">
      🧪 ${esc(testRange)} ${testWinTxt}${benchTxt}
    </div>
    <div class="bt-rec-box">
      <div>🎯 <strong>추천선</strong> 1차 <strong>${fmtPrice(rec.buy1, currency)}</strong>(${d1 !== null ? fmtPct(d1, 1) : "—"}) · 2차 <strong>${fmtPrice(rec.buy2, currency)}</strong>(${d2 !== null ? fmtPct(d2, 1) : "—"})</div>
      <div class="bt-rec-basis" title="${esc(rec.basis || "")}">목표 +${rec.tp_pct}% / 손절 ${rec.sl_pct}% · ${esc(rec.basis || "")}</div>
      <div class="bt-actions-row">
        <button type="button" id="bt-apply-rec-btn" class="btn-secondary btn-compact ${isLowConf ? "btn-muted-warn" : ""}" title="${isLowConf ? "전략 표본 부족 — 확인 후 MA20·ATR 추천선 적용 가능" : "watchlist.json에 추천 매수선 반영"}">추천선 적용</button>
        <button type="button" id="bt-sim-buy-btn" class="btn-primary btn-compact" data-sim-order="BUY">모의 매수</button>
      </div>
    </div>`;

  card.querySelector("#bt-apply-rec-btn")?.addEventListener("click", (e) => {
    openSuggestLevelsModal([sig.ticker], e.currentTarget);
  });
  card.querySelector("#bt-sim-buy-btn")?.addEventListener("click", (e) => {
    openSimOrderModal(sig.ticker, "BUY", e.currentTarget);
  });
}

export function renderDetailBuylineCard(sig) {
  const card = document.getElementById("detail-buyline-card");
  if (!card || !sig) return;
  const doc = state.buylineBacktest;
  const entry = doc?.tickers?.[String(sig.code)] || doc?.tickers?.[sig.ticker];
  if (!entry || (!entry.buy1 && !entry.buy2)) {
    card.classList.add("hidden");
    card.innerHTML = "";
    return;
  }

  const fmtRow = (label, blk) => {
    const ent = Number(blk?.entries || 0);
    const wr = blk?.win_rate_pct != null ? `${fmtNum(blk.win_rate_pct, 0)}%` : "—";
    const exp = blk?.expectancy_pct != null ? fmtPct(blk.expectancy_pct, 1) : "—";
    const conf = blk?.confidence || "낮음";
    return `
      <div class="detail-buyline-row">
        <span class="detail-buyline-lbl">${label}</span>
        <span class="detail-buyline-val">진입 <strong>${ent}건</strong> · 승률 <strong>${wr}</strong> · 기대 <strong class="${pctClass(blk?.expectancy_pct)}">${exp}</strong> · 신뢰도 ${esc(conf)}</span>
      </div>`;
  };

  card.classList.remove("hidden");
  card.innerHTML = `
    <div class="section-head compact">
      <h3 class="card-title" style="margin-bottom:0">🎯 매수선 규칙 검증</h3>
      <span class="hint" title="정식 TR(True Range) 14일 ATR 기준">최근 ${Number(doc.window?.eval_bars || 240)}봉 · ATR(14일)</span>
    </div>
    <div class="detail-buyline-rows">
      ${fmtRow("1차선", entry.buy1)}
      ${fmtRow("2차선", entry.buy2)}
    </div>`;
}

export function renderDetailNewsCard(sig) {
  const card = document.getElementById("detail-news-card");
  if (!card || !sig) return;
  const items = Array.isArray(sig.news) ? sig.news.slice(0, 3) : [];
  if (!items.length) {
    card.classList.add("hidden");
    card.innerHTML = "";
    return;
  }
  card.classList.remove("hidden");
  card.innerHTML = `
    <div class="section-head compact">
      <h3 class="card-title" style="margin-bottom:0">📰 최신 관련 뉴스</h3>
      <span class="hint">${items.length}건</span>
    </div>
    <ul class="detail-news-list">
      ${items
        .map(
          (n) => `
        <li>
          <a class="detail-news-link" href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">
            <span class="detail-news-title">${esc(n.title)}</span>
            <span class="detail-news-meta">${esc([n.source, n.published].filter(Boolean).join(" · "))}</span>
          </a>
        </li>`
        )
        .join("")}
    </ul>`;
}

// ── Phase 21 (쓰론 벤치마킹 1단계): "왜 움직였나" 3줄 요약 · 최근 공시 · 외인/기관 수급 ──
// 데이터 파일(alerts_events.json · dart_disclosures.json · investor_flow.json)이 없으면
// 카드를 조용히 숨긴다(빈 카드 금지). 공개 데이터 요약이며 투자 권유가 아니다.
const THRONE_EVENT_LABELS = {
  ma20_cross_up: "20일선 상향 돌파",
  ma20_cross_down: "20일선 하향 돌파",
  surge: "급등",
  drop: "급락",
  vol_surge: "거래량 급증",
  dart: "공시",
};
const THRONE_EVENT_BADGE = {
  ma20_cross_up: "badge-up",
  ma20_cross_down: "badge-down",
  surge: "badge-up",
  drop: "badge-down",
  vol_surge: "badge-amber",
  dart: "badge-emerald",
};

function fmtThroneStamp(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  try {
    const parts = new Intl.DateTimeFormat("ko-KR", {
      timeZone: "Asia/Seoul",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(d);
    const get = (t) => parts.find((p) => p.type === t)?.value || "";
    return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")} KST`;
  } catch {
    return String(iso).slice(0, 16).replace("T", " ");
  }
}

export function renderDetailEventCards(sig) {
  renderDetailEventCard(sig);
  renderDetailDartCard(sig);
  renderDetailFlowCard(sig);
}

export function renderDetailEventCard(sig) {
  const card = document.getElementById("detail-event-card");
  if (!card || !sig) return;
  const doc = state.alertsEvents;
  const events = doc && Array.isArray(doc.events)
    ? doc.events.filter((e) => e && String(e.code) === String(sig.code))
    : [];
  if (!events.length) {
    card.classList.add("hidden");
    card.innerHTML = "";
    return;
  }
  const shown = [...events]
    .sort((a, b) => String(b.detected_at || "").localeCompare(String(a.detected_at || "")))
    .slice(0, 3);
  card.classList.remove("hidden");
  card.innerHTML = `
    <div class="section-head compact">
      <h3 class="card-title" style="margin-bottom:0">⚡ 왜 움직였나</h3>
      <span class="hint">최근 이벤트 ${shown.length}건 · 공개 데이터 요약</span>
    </div>
    <ul class="detail-event-list">
      ${shown
        .map((ev) => {
          const label = THRONE_EVENT_LABELS[ev.type] || ev.type || "이벤트";
          const pctTxt = ev.price_pct_1d != null ? ` ${fmtPct(ev.price_pct_1d)}` : "";
          const lines = Array.isArray(ev.summary?.lines) ? ev.summary.lines.slice(0, 3) : [];
          const dartUrl = ev.signals?.dart?.[0]?.url;
          const dartNm = ev.signals?.dart?.[0]?.report_nm || "공시 원문";
          return `
        <li class="detail-event-item">
          <div class="detail-event-head">
            <span class="badge ${THRONE_EVENT_BADGE[ev.type] || "badge-muted"}">${esc(label)}${esc(pctTxt)}</span>
            <span class="detail-event-time">${esc(fmtThroneStamp(ev.detected_at))}</span>
          </div>
          <ol class="detail-event-lines">
            ${lines.map((line) => `<li>${esc(humanizeSignalText(line))}</li>`).join("")}
          </ol>
          ${dartUrl ? `<a class="detail-event-dart" href="${esc(dartUrl)}" target="_blank" rel="noopener noreferrer">📑 ${esc(dartNm)}</a>` : ""}
        </li>`;
        })
        .join("")}
    </ul>
    <div class="detail-neg-note">공개 데이터(시세·수급·공시·뉴스) 요약 · 투자 권유 아님</div>`;
}

export function renderDetailDartCard(sig) {
  const card = document.getElementById("detail-dart-card");
  if (!card || !sig) return;
  const entry = state.dartDisclosures?.items?.[String(sig.code)];
  const items = Array.isArray(entry?.disclosures) ? entry.disclosures.slice(0, 5) : [];
  if (!items.length) {
    card.classList.add("hidden");
    card.innerHTML = "";
    return;
  }
  card.classList.remove("hidden");
  card.innerHTML = `
    <div class="section-head compact">
      <h3 class="card-title" style="margin-bottom:0">📑 최근 공시</h3>
      <span class="hint">Open DART · ${items.length}건</span>
    </div>
    <ul class="detail-news-list">
      ${items
        .map(
          (d) => `
        <li>
          <a class="detail-news-link" href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">
            <span class="detail-news-title">${esc(d.report_nm)}</span>
            <span class="detail-news-meta">${esc([d.rcept_dt, d.flr_nm].filter(Boolean).join(" · "))}</span>
          </a>
        </li>`
        )
        .join("")}
    </ul>`;
}

export function renderDetailFlowCard(sig) {
  const card = document.getElementById("detail-flow-card");
  if (!card || !sig) return;
  const it = state.investorFlow?.items?.[String(sig.code)];
  if (!it) {
    card.classList.add("hidden");
    card.innerHTML = "";
    return;
  }
  const signed = (v) => {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
    const n = Number(v);
    return `${n > 0 ? "+" : ""}${fmtNum(n, 0)}주`;
  };
  const rawBiz = String(it.bizdate || "");
  const biz = /^\d{8}$/.test(rawBiz) ? `${rawBiz.slice(0, 4)}-${rawBiz.slice(4, 6)}-${rawBiz.slice(6, 8)}` : rawBiz;
  card.classList.remove("hidden");
  card.innerHTML = `
    <div class="section-head compact">
      <h3 class="card-title" style="margin-bottom:0">🌐 외인·기관 수급</h3>
      <span class="hint">${esc(biz)} 기준 · 장 마감 후 갱신</span>
    </div>
    <div class="detail-flow-grid">
      <div class="detail-flow-item"><span>외국인 (당일)</span><strong class="${pctClass(it.foreign_net)}">${esc(signed(it.foreign_net))}</strong></div>
      <div class="detail-flow-item"><span>기관 (당일)</span><strong class="${pctClass(it.institution_net)}">${esc(signed(it.institution_net))}</strong></div>
      <div class="detail-flow-item"><span>개인 (당일)</span><strong class="${pctClass(it.individual_net)}">${esc(signed(it.individual_net))}</strong></div>
      <div class="detail-flow-item"><span>외국인 5일 누적</span><strong class="${pctClass(it.foreign_5d_net)}">${esc(signed(it.foreign_5d_net))}</strong></div>
      <div class="detail-flow-item"><span>기관 5일 누적</span><strong class="${pctClass(it.institution_5d_net)}">${esc(signed(it.institution_5d_net))}</strong></div>
      ${it.foreign_hold_ratio != null ? `<div class="detail-flow-item"><span>외국인 보유율</span><strong>${esc(fmtNum(it.foreign_hold_ratio, 2))}%</strong></div>` : ""}
    </div>`;
}
