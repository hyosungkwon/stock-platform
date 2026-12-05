(() => {
  "use strict";

  const FAV_KEY = "stock_platform_favorites_v1";
  const SIM_SETTINGS_KEY = "stock_platform_sim_settings_v1";
  const GH_PAT_KEY = "stock_platform_gh_pat_v1";
  const GEMINI_KEY_STORAGE = "stock_platform_gemini_key_v1";
  const GEMINI_LIVE_MODEL = "gemini-3.6-flash";
  const GH_REPO = "hyosungkwon/stock-platform";
  const GH_WL_PATH = "watchlist.json";
  const GH_WL_API = `https://api.github.com/repos/${GH_REPO}/contents/${GH_WL_PATH}`;
  const GH_ORDERS_PATH = "sim_orders.json";
  const GH_ORDERS_API = `https://api.github.com/repos/${GH_REPO}/contents/${GH_ORDERS_PATH}`;
  const GH_ORDERS_LOG = "data/sim_orders_log.json";
  const GH_DISPATCH_API = `https://api.github.com/repos/${GH_REPO}/actions/workflows/snapshot.yml/dispatches`;
  const WL_DEFAULT_LIMIT = 4;
  const WL_MAX_CAP = 35;
  const WL_WARN_CAP = 30;

  const DEFAULT_SIM_SETTINGS = {
    initial_capital_krw: 10000000,
    position_weight_pct: 18,
    max_positions: 5,
    buy_score: 5,
    take_profit_pct: 15,
    stop_loss_pct: -7,
    trailing_stop_pct: 0,
    fee_enabled: true,
    universe: "all",
  };

  const state = {
    meta: null,
    market: null,
    signalsDoc: null,
    chartsDoc: null,
    sim: null,
    simHistory: null,
    simPickle: null,
    activeTab: "market",
    simSubTab: "summary",
    simEqDays: 65,
    simEqMode: "krw",
    simTradesLimit: 20,
    simSettings: loadSimSettings(),
    exactBacktest: null,
    backtestStrategies: null,
    scoreModel: null,
    stockAiBriefs: null,
    simOrdersLog: null,
    sectorMarket: "us",
    sectorTf: "d1",
    wlFilter: "all",
    wlSort: "near_buy1",
    wlExpanded: false,
    favFirst: true,
    filter: "all",
    sort: "score",
    search: "",
    selectedTicker: null,
    stockView: "list",
    listScrollTop: 0,
    rangeDays: 252,
    subChart: "rsi",
    showBB: true,
    showMA: true,
    showLevels: true,
    showLegend: false,
    simTradeFilter: "ALL",
    favorites: loadFavorites(),
    charts: {
      price: null,
      sub: null,
      mc: null,
      simAlloc: null,
      simEquity: null,
      simBt: null,
    },
  };

  // ── 유틸리티 ──────────────────────────────────────────────────
  function loadFavorites() {
    try {
      const raw = localStorage.getItem(FAV_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return new Set(Array.isArray(arr) ? arr : []);
    } catch {
      return new Set();
    }
  }

  function saveFavorites() {
    try {
      localStorage.setItem(FAV_KEY, JSON.stringify([...state.favorites]));
    } catch {
      /* ignore storage errors */
    }
  }

  function loadSimSettings() {
    let base = { ...DEFAULT_SIM_SETTINGS };
    try {
      const raw = localStorage.getItem(SIM_SETTINGS_KEY);
      if (raw) base = { ...base, ...JSON.parse(raw) };
    } catch {
      /* ignore */
    }
    try {
      const params = new URLSearchParams(window.location.search);
      const q = params.get("simcfg");
      if (q) base = { ...base, ...JSON.parse(atob(q)) };
    } catch {
      /* ignore */
    }
    return base;
  }

  function saveSimSettings() {
    try {
      localStorage.setItem(SIM_SETTINGS_KEY, JSON.stringify(state.simSettings));
    } catch {
      /* ignore */
    }
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtNum(val, dec = 0) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    return Number(val).toLocaleString("ko-KR", {
      minimumFractionDigits: dec,
      maximumFractionDigits: dec,
    });
  }

  function fmtPrice(val, currency = "KRW") {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    if (currency === "KRW") return `${fmtNum(Math.round(val), 0)}원`;
    return `$${fmtNum(val, 2)}`;
  }

  function fmtKrw(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    return `${fmtNum(Math.round(val), 0)}원`;
  }

  function fmtKrwCompact(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    const n = Number(val);
    if (Math.abs(n) >= 10000) return `${fmtNum(Math.round(n / 10000), 0)}만`;
    return fmtNum(Math.round(n), 0);
  }

  function fmtPct(val, dec = 2) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    const n = Number(val);
    return `${n > 0 ? "+" : ""}${n.toFixed(dec)}%`;
  }

  function pctClass(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "text-muted";
    if (Number(val) > 0) return "text-up";
    if (Number(val) < 0) return "text-down";
    return "text-muted";
  }

  function scoreBadgeStyle(score) {
    if (score >= 8) return "background:rgba(239,68,68,0.22);color:#fca5a5;border:1px solid rgba(239,68,68,0.45);";
    if (score >= 5) return "background:rgba(251,146,60,0.2);color:#fdba74;border:1px solid rgba(251,146,60,0.4);";
    if (score <= -8) return "background:rgba(59,130,246,0.24);color:#93c5fd;border:1px solid rgba(59,130,246,0.5);";
    if (score <= -5) return "background:rgba(59,130,246,0.16);color:#93c5fd;border:1px solid rgba(59,130,246,0.35);";
    return "background:rgba(148,163,184,0.14);color:#cbd5e1;border:1px solid rgba(148,163,184,0.25);";
  }

  function fmtRelativeTime(iso) {
    if (!iso) return "";
    const ms = Date.now() - new Date(iso).getTime();
    if (!Number.isFinite(ms) || ms < 0) return "";
    const mins = Math.floor(ms / 60000);
    if (mins < 1) return "방금 전";
    if (mins < 60) return `${mins}분 전`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}시간 전`;
    return `${Math.floor(hrs / 24)}일 전`;
  }

  function fmtKstTimeOnly(iso) {
    if (!iso) return "—";
    try {
      return new Date(iso).toLocaleString("ko-KR", {
        timeZone: "Asia/Seoul",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      });
    } catch {
      return "—";
    }
  }

  function fmtNextRefreshTimeOnly() {
    const iso = state.meta?.generated_at || state.sim?.generated_at;
    if (!iso) return "—";
    try {
      return fmtKstTimeOnly(new Date(new Date(iso).getTime() + 30 * 60000).toISOString());
    } catch {
      return "—";
    }
  }

  function fmtKstDateTime(iso, withRel = false) {
    if (!iso) return "갱신 시각 없음";
    try {
      const d = new Date(iso);
      const base = d.toLocaleString("ko-KR", {
        timeZone: "Asia/Seoul",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      });
      const rel = withRel ? fmtRelativeTime(iso) : "";
      return rel ? `↻ ${base} KST (${rel})` : `업데이트 ${base} KST`;
    } catch {
      return `업데이트 ${iso}`;
    }
  }

  function fmtShortDate(yymmdd) {
    if (!yymmdd || yymmdd.length !== 6) return yymmdd || "";
    return `${yymmdd.slice(2, 4)}/${yymmdd.slice(4, 6)}`;
  }

  function heatColor(pct, scale = 4.0) {
    if (pct === null || pct === undefined || !Number.isFinite(Number(pct))) {
      return "rgba(51, 65, 85, 0.55)";
    }
    const v = Number(pct);
    const intensity = Math.min(Math.abs(v) / scale, 1.0);
    if (v > 0.05) {
      const alpha = 0.18 + intensity * 0.48;
      return `rgba(239, 68, 68, ${alpha.toFixed(2)})`;
    }
    if (v < -0.05) {
      const alpha = 0.18 + intensity * 0.48;
      return `rgba(59, 130, 246, ${alpha.toFixed(2)})`;
    }
    return "rgba(51, 65, 85, 0.55)";
  }

  function clampPct(val) {
    if (!Number.isFinite(val)) return 50;
    return Math.max(0, Math.min(100, val));
  }

  // ── 차트 지표 계산 (utils/indicators.py 동일 공식) ─────────────
  function calcSMA(arr, win) {
    const out = new Array(arr.length).fill(null);
    let sum = 0;
    for (let i = 0; i < arr.length; i++) {
      sum += arr[i];
      if (i >= win) sum -= arr[i - win];
      if (i >= win - 1) out[i] = sum / win;
    }
    return out;
  }

  function calcEMA(arr, span) {
    const out = new Array(arr.length).fill(null);
    if (!arr.length) return out;
    const k = 2 / (span + 1);
    let ema = arr[0];
    out[0] = ema;
    for (let i = 1; i < arr.length; i++) {
      ema = arr[i] * k + ema * (1 - k);
      out[i] = ema;
    }
    return out;
  }

  function calcBB(arr, win = 20, mult = 2) {
    const upper = new Array(arr.length).fill(null);
    const mid = new Array(arr.length).fill(null);
    const lower = new Array(arr.length).fill(null);
    for (let i = win - 1; i < arr.length; i++) {
      let sum = 0;
      for (let j = i - win + 1; j <= i; j++) sum += arr[j];
      const mean = sum / win;
      let sq = 0;
      for (let j = i - win + 1; j <= i; j++) sq += (arr[j] - mean) ** 2;
      const std = Math.sqrt(sq / (win - 1));
      mid[i] = mean;
      upper[i] = mean + std * mult;
      lower[i] = mean - std * mult;
    }
    return { upper, mid, lower };
  }

  function calcRSI(arr, period = 14) {
    const out = new Array(arr.length).fill(null);
    const gains = [0];
    const losses = [0];
    for (let i = 1; i < arr.length; i++) {
      const d = arr[i] - arr[i - 1];
      gains.push(d > 0 ? d : 0);
      losses.push(d < 0 ? -d : 0);
    }
    for (let i = period; i < arr.length; i++) {
      let g = 0, l = 0;
      for (let j = i - period + 1; j <= i; j++) {
        g += gains[j];
        l += losses[j];
      }
      g /= period;
      l /= period;
      if (l === 0) out[i] = g === 0 ? 50 : 100;
      else out[i] = 100 - 100 / (1 + g / l);
    }
    return out;
  }

  function calcMACD(arr, fast = 12, slow = 26, smooth = 9) {
    const emaFast = calcEMA(arr, fast);
    const emaSlow = calcEMA(arr, slow);
    const macd = arr.map((_, i) => emaFast[i] - emaSlow[i]);
    const signal = calcEMA(macd, smooth);
    const hist = macd.map((v, i) => v - signal[i]);
    return { macd, signal, hist };
  }

  function calcDrawdown(arr) {
    const out = [];
    let peak = -Infinity;
    for (let i = 0; i < arr.length; i++) {
      const v = arr[i];
      if (v > peak) peak = v;
      out.push(peak > 0 ? ((v / peak - 1) * 100) : 0);
    }
    return out;
  }

  // ── URL Hash 동기화 & 탭 전환 ────────────────────────────────
  function updateTopbarHeightVar() {
    const topbar = document.querySelector(".topbar");
    if (topbar) {
      document.documentElement.style.setProperty("--topbar-h", `${topbar.offsetHeight}px`);
    }
  }

  function setStockView(view) {
    state.stockView = view;
    const tab = document.getElementById("tab-stocks");
    if (tab) {
      tab.classList.toggle("view-list", view === "list");
      tab.classList.toggle("view-detail", view === "detail");
    }
    const nameEl = document.getElementById("detail-mobile-name");
    if (nameEl) {
      nameEl.textContent = findSignal(state.selectedTicker)?.name || "종목";
    }
  }

  function syncHash(push = false) {
    const target =
      state.activeTab === "stocks" && state.stockView === "detail" && state.selectedTicker
        ? `#stocks/${encodeURIComponent(state.selectedTicker)}`
        : `#${state.activeTab}`;
    if (window.location.hash !== target) {
      if (push) history.pushState(null, "", target);
      else history.replaceState(null, "", target);
    }
  }

  function backToStockList(opts = {}) {
    setStockView("list");
    renderStockList();
    if (opts.updateHash !== false) syncHash(false);
    requestAnimationFrame(() => {
      window.scrollTo({ top: state.listScrollTop || 0, behavior: "auto" });
    });
  }

  function applyHashFromLocation() {
    const raw = (window.location.hash || "").replace(/^#/, "");
    if (!raw) return false;
    const [tab, param] = raw.split("/");
    if (!["market", "watch", "stocks", "sim"].includes(tab)) return false;
    if (tab === "stocks") {
      if (param) {
        const decoded = decodeURIComponent(param);
        if (findSignal(decoded)) {
          openTicker(decoded, { push: false });
          return true;
        }
      }
      switchTab("stocks", { updateHash: false, scroll: false });
      backToStockList({ updateHash: false });
      return true;
    }
    switchTab(tab, { updateHash: false });
    return true;
  }

  function switchTab(tab, opts = {}) {
    state.activeTab = tab;
    document.querySelectorAll(".tab-panel").forEach((el) => {
      el.classList.toggle("active", el.id === `tab-${tab}`);
    });
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      const isAct = btn.dataset.tab === tab;
      btn.classList.toggle("active", isAct);
      btn.setAttribute("aria-selected", String(isAct));
    });
    if (tab === "watch") {
      renderWatchTab();
    } else if (tab === "stocks") {
      if (!state.selectedTicker) setStockView("list");
      else if (state.selectedTicker) renderStockDetail();
    } else if (tab === "sim") {
      renderSimTab();
    }
    if (opts.updateHash !== false) syncHash(!!opts.push);
    if (opts.scroll !== false) window.scrollTo({ top: 0, behavior: "instant" });
  }

  function openTicker(ticker, opts = {}) {
    state.selectedTicker = ticker;
    setStockView("detail");
    switchTab("stocks", { updateHash: false, scroll: false });
    renderStockList();
    renderStockDetail();
    window.scrollTo({ top: 0, behavior: "auto" });
    if (opts.push !== false) syncHash(true);
    else syncHash(false);
  }

  const EXTRA_FILTER_LABELS = {
    KR: "🇰🇷 국내",
    US: "🇺🇸 미국",
    aligned: "🧭 정배열",
    oversold: "💧 과매도",
    breakout: "🚀 신고가",
    vol_surge: "⚡ 거래량급등",
    overbought: "🔥 과매수",
  };

  function syncStockFilterChips() {
    const isExtra = Boolean(EXTRA_FILTER_LABELS[state.filter]);
    const extraChip = document.getElementById("stock-extra-chip");
    if (extraChip) {
      if (isExtra) {
        extraChip.dataset.filter = state.filter;
        extraChip.textContent = EXTRA_FILTER_LABELS[state.filter];
        extraChip.classList.remove("hidden");
      } else {
        extraChip.classList.add("hidden");
      }
    }
    document.querySelectorAll("#stock-filter-chips .chip[data-filter]").forEach((c) => {
      const on = !c.classList.contains("hidden") && c.dataset.filter === state.filter;
      c.classList.toggle("active", on);
      c.setAttribute("aria-pressed", String(on));
    });
    document.querySelectorAll("#stock-filter-sheet-grid [data-extra-filter]").forEach((c) => {
      const on = c.dataset.extraFilter === state.filter;
      c.classList.toggle("active", on);
      c.setAttribute("aria-pressed", String(on));
    });
  }

  function pinPriority(ticker, holding) {
    if (!state.favFirst) return 0;
    if (state.favorites.has(ticker)) return 0;
    if (holding === true) return 1;
    return 2;
  }

  function syncPinFavButtons() {
    ["wl-pin-fav-btn", "stock-pin-fav-btn"].forEach((id) => {
      const btn = document.getElementById(id);
      if (!btn) return;
      btn.classList.toggle("active", state.favFirst);
      btn.setAttribute("aria-pressed", String(state.favFirst));
    });
  }

  function isKstMarketHours(now = new Date()) {
    try {
      const parts = new Intl.DateTimeFormat("en-US", {
        timeZone: "Asia/Seoul",
        weekday: "short",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).formatToParts(now);
      const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
      const wd = map.weekday;
      if (wd === "Sat" || wd === "Sun") return false;
      const hm = Number(map.hour) * 60 + Number(map.minute);
      return hm >= 7 * 60 + 30 && hm <= 16 * 60;
    } catch {
      return true;
    }
  }

  function updateTopbarFreshness(iso) {
    const el = document.getElementById("updated-at");
    if (!el) return;
    if (!iso) {
      el.classList.remove("stale");
      el.textContent = "↻ 스냅샷 다시 불러오기";
      return;
    }
    const base = fmtKstTimeOnly(iso);
    const next = fmtNextRefreshTimeOnly();
    if (!isKstMarketHours()) {
      el.classList.remove("stale");
      const baseDt = fmtKstDateTime(iso).replace(/^업데이트\s*/, "").replace(/\s*KST$/, "");
      el.textContent = `🕒 기준 ${baseDt} · 장 마감`;
      return;
    }
    const ageMin = (Date.now() - new Date(iso).getTime()) / 60000;
    const isStale = Number.isFinite(ageMin) && ageMin > 40;
    el.classList.toggle("stale", isStale);
    el.textContent = isStale
      ? `🕒 기준 ${base} · 다음 ${next} · 오래됨, 새로고침 권장`
      : `🕒 기준 ${base} · 다음 ${next}`;
  }

  function jumpToStockFilter(filterKey) {
    state.filter = filterKey;
    state.search = "";
    const searchEl = document.getElementById("stock-search");
    if (searchEl) searchEl.value = "";
    syncStockFilterChips();
    const items = getFilteredSignals();
    if (items.length && !items.some((s) => s.ticker === state.selectedTicker)) {
      state.selectedTicker = items[0].ticker;
    }
    setStockView("list");
    switchTab("stocks", { push: true });
    renderStockList();
    renderStockDetail();
  }

  // ── 시트 / 모달 공통 제어 ────────────────────────────────────
  let _sheetTrigger = null;

  function openSheet(id, triggerEl = null) {
    const el = document.getElementById(id);
    if (!el) return;
    _sheetTrigger = triggerEl || document.activeElement;
    el.classList.remove("hidden");
    const focusable = el.querySelector("input:not([disabled]), select:not([disabled]), button:not([disabled])");
    if (focusable) focusable.focus();
  }

  function closeSheet(id) {
    const el = document.getElementById(id);
    if (!el || el.classList.contains("hidden")) return;
    el.classList.add("hidden");
    if (_sheetTrigger && typeof _sheetTrigger.focus === "function") {
      _sheetTrigger.focus();
    }
    _sheetTrigger = null;
  }

  // ── TAB 1 (요약) & TAB 2 (관심) 공통 데이터 ──────────────────
  function computeMarketSummary() {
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

  function renderBreadthSummary(summary = computeMarketSummary()) {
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

  function getWatchlistStatus(w) {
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
      return { cls: "wl-near", badge: `<span class="badge badge-amber">⚡ 매수 근접</span>`, dist1, dist2, isNear: true };
    }
    return { cls: "", badge: "", dist1, dist2, isNear: false };
  }

  function renderWatchlistSection() {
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
        const aiLine = brief?.summary
          ? `<div class="wl-ai-line" title="${esc(brief.summary)}">${esc(firstSentence(brief.summary))}</div>`
          : "";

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
            </div>
            ${aiLine}
            ${gaugeHtml}
          </div>`;
      })
      .join("");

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

  function renderIndexCardHtml(idx) {
    const dec = idx.key === "USDKRW" || idx.key === "US10Y" || idx.key === "VIX" ? 2 : 1;
    const unitSuffix = idx.unit === "KRW" ? "원" : idx.unit === "%" ? "%" : "";
    return `
      <div class="index-card">
        <div class="index-name">
          <span>${esc(idx.name)}</span>
          <span class="${pctClass(idx.change_pct_1w)}">1W ${fmtPct(idx.change_pct_1w)}</span>
        </div>
        <div class="index-val">${fmtNum(idx.price, dec)}${unitSuffix}</div>
        <div class="index-chg ${pctClass(idx.change_pct_1d)}">${fmtPct(idx.change_pct_1d)}</div>
      </div>`;
  }

  function renderTopCandidates(el, tops, limit = 10) {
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

  function renderBriefTab() {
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

    // ④ 매수 후보 3행
    renderTopCandidates(document.getElementById("top-candidates"), summary.tops, 3);
  }

  function renderWatchTab() {
    if (!state.market && !state.signalsDoc) return;
    const summary = computeMarketSummary();
    renderWatchlistSection();
    const bulkBtn = document.getElementById("wl-suggest-all-btn");
    if (bulkBtn) {
      const hasBt = Boolean(state.backtestStrategies && state.backtestStrategies.tickers);
      bulkBtn.classList.toggle("hidden", !hasBt);
    }
    renderSectorHeatmap();
    const secBadge = document.getElementById("sector-count-badge");
    if (secBadge && state.market?.sectors) {
      const cnt = state.sectorMarket === "us" ? (state.market.sectors.us || []).length : (state.market.sectors.kr || []).length;
      secBadge.textContent = String(cnt);
    }
    renderTopCandidates(document.getElementById("top-signals"), summary.tops, 10);
  }

  function renderSectorHeatmap() {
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

  // ── TAB 2: 종목 리스트 & 상세 ────────────────────────────────
  function getWatchlistMap() {
    const map = new Map();
    ((state.signalsDoc && state.signalsDoc.watchlist) || []).forEach((w) => {
      map.set(String(w.code), w);
    });
    return map;
  }

  function findSignal(ticker) {
    const list = (state.signalsDoc && state.signalsDoc.signals) || [];
    return list.find((s) => s.ticker === ticker) || null;
  }

  function getFilteredSignals() {
    const list = (state.signalsDoc && state.signalsDoc.signals) || [];
    const wlMap = getWatchlistMap();
    const q = state.search.trim().toLowerCase();

    let out = list.filter((s) => {
      const snap = s.daily?.snapshot || {};
      if (state.filter === "watchlist" && !wlMap.has(String(s.code))) return false;
      if (state.filter === "fav" && !state.favorites.has(s.ticker)) return false;
      if (state.filter === "KR" && s.market !== "KR") return false;
      if (state.filter === "US" && s.market !== "US") return false;
      if (state.filter === "buy" && (s.final_score ?? 0) < 5) return false;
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
      return 0;
    });
    return out;
  }

  function stepSelectedStock(delta, scrollTop = false) {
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

  function renderStockList() {
    const listEl = document.getElementById("stock-list");
    const countEl = document.getElementById("stock-count");
    const total = ((state.signalsDoc && state.signalsDoc.signals) || []).length;
    const items = getFilteredSignals();
    const wlMap = getWatchlistMap();

    if (countEl) {
      countEl.textContent = state.search.trim()
        ? `${total} → ${items.length}`
        : `${items.length} / ${total}종목`;
    }

    if (!items.length) {
      listEl.innerHTML = `<div class="card hint">조건에 맞는 종목이 없습니다.</div>`;
      return;
    }

    if (!state.selectedTicker || !findSignal(state.selectedTicker)) {
      state.selectedTicker = items[0].ticker;
    }

    listEl.innerHTML = items
      .map((s) => {
        const isSel = s.ticker === state.selectedTicker;
        const star = state.favorites.has(s.ticker) ? "⭐ " : "";
        const wlTag = wlMap.has(String(s.code)) ? "🎯 " : "";
        return `
          <div class="stock-row ${isSel ? "selected" : ""}" data-ticker="${esc(s.ticker)}">
            <div class="row-left">
              <div class="row-title">${star}${wlTag}${esc(s.name)}</div>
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
  }

  function renderPeriodReturnsAnd52W(sig) {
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

  function renderStockDetail() {
    const sig = findSignal(state.selectedTicker);
    if (!sig) return;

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

    // Phase 5.7/6.2: 점수 신선도 표시 (간결 1줄)
    const freshEl = document.getElementById("detail-freshness");
    if (freshEl) {
      const genIso = state.signalsDoc?.generated_at || state.meta?.generated_at;
      freshEl.innerHTML = `<span>🕒 기준 <strong>${esc(fmtKstTimeOnly(genIso))}</strong></span><span>· 다음 ${esc(fmtNextRefreshTimeOnly())}</span>`;
    }

    renderPeriodReturnsAnd52W(sig);

    // Watchlist bar (간결 1줄: 1차·2차 기준선, 익절/손절은 툴팁)
    const wlMatch = ((state.signalsDoc && state.signalsDoc.watchlist) || []).find(
      (w) => String(w.code) === String(sig.code)
    );
    const wlBar = document.getElementById("detail-watchlist-bar");
    if (wlMatch) {
      const holdIcon = wlMatch.holding === true ? "💼 " : "";
      const dist1 = sig.price && wlMatch.buy1 ? ` (${fmtPct((sig.price / wlMatch.buy1 - 1) * 100, 1)})` : "";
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

    // Metrics grid: 핵심 4개 노출 + 나머지 4개 <details>
    const coreMetrics = [
      ["RSI", fmtNum(snap.rsi, 1)],
      ["MACD", `${fmtNum(snap.macd, 1)}`],
      ["거래량 배수", `${fmtNum(snap.vol_ratio, 2)}x`],
      ["ATR 변동성", `${fmtNum((snap.atr_ratio || 0) * 100, 2)}%`],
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
          reasonItems.push(`[${fLabels[fk] || fk}] ${fNotes[0]}`);
        }
      }
    }
    for (const line of sig.signals || []) {
      if (!String(line).startsWith("[mf_v1]")) reasonItems.push(line);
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

    // If Monte Carlo details is open, refresh it for new ticker
    if (document.getElementById("mc-details").open) {
      runMonteCarlo(sig);
    }

    const mobileName = document.getElementById("detail-mobile-name");
    if (mobileName) mobileName.textContent = sig.name;
  }

  function renderMultiFactorCard(sig) {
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
    if (badge) badge.textContent = sig.score_model || model?.model || "mf_v1";

    const legEl = document.getElementById("mf-legacy-note");
    if (legEl) {
      legEl.textContent =
        sig.final_score_legacy != null
          ? `구모델 ${sig.final_score_legacy > 0 ? "+" : ""}${sig.final_score_legacy}`
          : "";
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
      pullback_in_uptrend: ["badge-emerald", "✅ 정배열 눌림목"],
      volume_confirmed: ["badge-emerald", "✅ 거래량 동반"],
      near_52w_high: ["badge-up", "🚀 52주 고점 근접"],
      falling_knife: ["badge-down", "⚠ 낙폭과대(역배열)"],
      fake_rebound: ["badge-amber", "⚠ 거래량 미동반"],
      volume_divergence: ["badge-down", "⚠ 하락 거래량 급증"],
      overheated: ["badge-amber", "🔥 단기 과열 주의"],
    };
    const flagsEl = document.getElementById("mf-flags");
    if (flagsEl) {
      flagsEl.innerHTML = (sig.flags || [])
        .slice(0, 2)
        .map((fl) => {
          const [cls, txt] = flagMeta[fl] || ["badge-muted", fl];
          return `<span class="badge ${cls}">${txt}</span>`;
        })
        .join("");
    }
  }

  function destroyChart(key) {
    if (state.charts[key]) {
      state.charts[key].destroy();
      state.charts[key] = null;
    }
  }

  function renderStockCharts(sig, wlMatch) {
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
    const labels = fullDates.slice(start).map(fmtShortDate);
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
              label: (ctx) => `${ctx.dataset.label}: ${fmtPrice(ctx.parsed.y, sig.currency)}`,
            },
          },
        },
        scales: {
          x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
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

  function runMonteCarlo(sig) {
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

  // ── TAB 3: 모의투자 렌더링 ───────────────────────────────────
  const REASON_META = {
    ENTRY_SCORE: { label: "종합 점수 편입", cls: "badge-reason-buy" },
    ENTRY_RR: { label: "손익비 통과 편입", cls: "badge-reason-buy" },
    ENTRY_COLDSTART: { label: "최초 시드 편입", cls: "badge-reason-cold" },
    MANUAL_BUY: { label: "수동 매수", cls: "badge-reason-buy" },
    MANUAL_SELL: { label: "수동 매도", cls: "badge-reason-trailing" },
    EXIT_SCORE: { label: "점수 이탈", cls: "badge-reason-score" },
    EXIT_STOP: { label: "손절", cls: "badge-reason-stop" },
    EXIT_TAKE: { label: "익절", cls: "badge-reason-take" },
    EXIT_TRAILING: { label: "트레일링 스톱", cls: "badge-reason-trailing" },
  };

  function switchSimSub(sub) {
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

  function engineBadgeHtml(engine) {
    const id = engine?.id;
    if (id === "github_actions") {
      return `<span class="badge badge-muted">🔄 GitHub Actions · ${esc(engine.schedule || "평일 30분")}</span>`;
    }
    if (id === "pickle_live") {
      return `<span class="badge badge-amber">⚡ 피클 실시간 · ${esc(engine.schedule || "5분")}</span>`;
    }
    return `<span class="badge badge-muted">⚙ 엔진 미상</span>`;
  }

  function renderSimStrategy() {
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
          <div class="strategy-row"><span class="strategy-row-label">대상</span><span class="strategy-row-val">${esc(st.universe || "signals.json 35종목")} · 최소 잔여현금 ${fmtKrw(st.min_cash_krw || 400000)}</span></div>
          <div class="strategy-row"><span class="strategy-row-label">매수</span><span class="strategy-row-val">${(st.buy || []).map((r) => `<span class="badge badge-reason-buy">${esc(r.label)}</span>`).join("")}</span></div>
          <div class="strategy-row"><span class="strategy-row-label">매도</span><span class="strategy-row-val">${(st.sell || []).map((r) => `<span class="badge badge-muted">${esc(r.label)}</span>`).join("")}</span></div>
          <div class="strategy-row"><span class="strategy-row-label">수수료</span><span class="strategy-row-val">매수 ${fp.buy_bps ?? 1.5}bps · 매도 ${fp.sell_bps ?? 1.5}bps · 국내 거래세 ${fp.tax_bps_kr ?? 20}bps · 미국 세금 ${fp.tax_bps_us ?? 0}bps</span></div>
        </div>`;
    }
  }

  function renderSimPickle() {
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

  function getSimStrategyExitBounds() {
    const sellRules = state.sim?.strategy?.sell || [];
    const stopRule = sellRules.find((r) => r.code === "EXIT_STOP");
    const takeRule = sellRules.find((r) => r.code === "EXIT_TAKE");
    const slPct = Number.isFinite(Number(stopRule?.value))
      ? Number(stopRule.value)
      : Number(state.simSettings?.stop_loss_pct ?? DEFAULT_SIM_SETTINGS.stop_loss_pct);
    const tpPct = Number.isFinite(Number(takeRule?.value))
      ? Number(takeRule.value)
      : Number(state.simSettings?.take_profit_pct ?? DEFAULT_SIM_SETTINGS.take_profit_pct);
    return { slPct, tpPct };
  }

  function buildTpSlGaugeHtml(cur, sl, tp, currency = "KRW") {
    if (!Number.isFinite(cur) || !Number.isFinite(sl) || !Number.isFinite(tp) || tp <= sl) return "";
    const ratio = Math.max(0, Math.min(1, (cur - sl) / (tp - sl)));
    const pct = (ratio * 100).toFixed(1);
    const cls = ratio <= 0.2 ? "is-danger" : ratio >= 0.75 ? "is-safe" : "is-mid";
    const title = `손절 ${fmtPrice(sl, currency)} · 현재 ${fmtPrice(cur, currency)} · 목표 ${fmtPrice(tp, currency)} (위치 ${Math.round(ratio * 100)}/100)`;
    return `
      <div class="pos-tp-sl-gauge" title="${esc(title)}">
        <div class="pos-tp-sl-fill ${cls}" style="width:${pct}%"></div>
        <div class="pos-tp-sl-dot" style="left:${pct}%"></div>
      </div>`;
  }

  function renderDetailPosGauge(sig, wlMatch) {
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

  function renderDetailSimCalculator(sig) {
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

  function renderSimStats() {
    const el = document.getElementById("sim-stats-strip");
    const sim = state.sim;
    if (!el || !sim) return;
    const st = sim.stats || null;
    const lastHist = (state.simHistory?.points || []).slice(-1)[0] || null;
    const winTxt = st && st.win_rate_pct != null ? `${st.win_rate_pct.toFixed(1)}% (${st.closed_trades}건)` : "—";
    const holdTxt = st && st.avg_hold_days != null ? `${st.avg_hold_days.toFixed(1)}일` : "—";
    const realVal = lastHist ? lastHist.realized_pnl_krw : (st && st.closed_trades > 0 ? st.realized_pnl_krw : null);
    const realTxt = realVal != null ? `${realVal >= 0 ? "+" : ""}${fmtKrw(realVal)}` : "—";
    const realTitle = st ? `최근 60건 창 기준: ${st.realized_pnl_krw >= 0 ? "+" : ""}${fmtKrw(st.realized_pnl_krw)}` : "";
    const mddTxt = st && st.mdd_pct != null ? `${Number(st.mdd_pct).toFixed(2)}%` : "—";
    const engTxt = sim.engine?.id === "pickle_live" ? "피클 5분" : sim.engine?.id === "github_actions" ? "Actions 30분" : "—";

    el.innerHTML = `
      <div class="stat-chip"><span>승률</span><strong>${winTxt}</strong></div>
      <div class="stat-chip"><span>평균 보유일</span><strong>${holdTxt}</strong></div>
      <div class="stat-chip" title="${esc(realTitle)}"><span>실현손익 (항등식)</span><strong class="${realVal != null ? pctClass(realVal) : ""}">${realTxt}</strong></div>
      <div class="stat-chip"><span>최대낙폭 (MDD)</span><strong class="${st && st.mdd_pct < 0 ? "text-down" : ""}">${mddTxt}</strong></div>
      <div class="stat-chip"><span>정산 엔진</span><strong>${engTxt}</strong></div>`;
  }

  function fmtNextRefreshKst() {
    const iso = state.meta?.generated_at || state.sim?.generated_at;
    if (!iso) return "다음 30분 정산";
    try {
      const next = new Date(new Date(iso).getTime() + 30 * 60000);
      return next.toLocaleString("ko-KR", {
        timeZone: "Asia/Seoul",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }) + " KST";
    } catch {
      return "다음 30분 정산";
    }
  }

  function renderSimTrades() {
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
      trEl.innerHTML = `<div class="card hint">오늘(KST) 정산에서 체결 없음 · 다음 갱신 ${fmtNextRefreshKst()}</div>`;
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

  function renderSimCharts() {
    const sim = state.sim;
    if (!sim || typeof Chart === "undefined") return;
    const positions = sim.positions || [];

    destroyChart("simAlloc");
    const allocLabels = ["현금", ...positions.map((p) => p.name)];
    const allocVals = [sim.sim_cash_krw, ...positions.map((p) => p.eval_krw)];
    const palette = ["#475569", "#38bdf8", "#f87171", "#34d399", "#fbbf24", "#a78bfa", "#fb7185"];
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
          legend: { position: "bottom", labels: { color: "#cbd5e1", boxWidth: 10, font: { size: 11 } } },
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
      const unreal = lastHist ? Number(lastHist.unrealized_pnl_krw) : totalPnl;
      const real = lastHist ? Number(lastHist.realized_pnl_krw) : 0;
      const win60 = sim.stats?.realized_pnl_krw ?? 0;
      splitEl.innerHTML = `
        <div class="pnl-split-item" title="최근 60건 창 기준: ${win60 >= 0 ? "+" : ""}${fmtKrw(win60)}">
          <span>실현손익</span>
          <strong class="${pctClass(real)}">${real >= 0 ? "+" : ""}${fmtKrw(real)}</strong>
        </div>
        <div class="pnl-split-item">
          <span>평가손익</span>
          <strong class="${pctClass(unreal)}">${unreal >= 0 ? "+" : ""}${fmtKrw(unreal)}</strong>
        </div>
        <div class="pnl-split-item" title="검산: 실현(${fmtKrw(real)}) + 평가(${fmtKrw(unreal)}) = ${fmtKrw(real + unreal)}">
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
        eqNote.textContent = curPt
          ? `📈 누적 자산 추이는 내일부터 표시됩니다 (${curPt.date} · 현재 ${fmtKrw(curPt.sim_total_krw)}, ${fmtPct(curPt.return_pct)})`
          : "📈 누적 자산 추이는 내일부터 표시됩니다.";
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

  function renderSimTab() {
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
    renderSimSettingsUI();
    renderExactBacktestCard();
  }

  // ── Phase 5.5: 모의투자 설정 · 로컬 백테스트 · 초기화 ────────
  function buildSimConfigPayload(s) {
    return {
      initial_capital_krw: Number(s.initial_capital_krw),
      max_positions: Number(s.max_positions),
      position_weight_pct: Number(s.position_weight_pct),
      min_cash_krw: 400000,
      buy_score: Number(s.buy_score),
      sell_score: -Math.abs(Number(s.buy_score)),
      take_profit_pct: Number(s.take_profit_pct),
      stop_loss_pct: Number(s.stop_loss_pct),
      trailing_stop_pct: Number(s.trailing_stop_pct),
      min_rr: 0.0,
      fee_policy: s.fee_enabled
        ? { buy_bps: 1.5, sell_bps: 1.5, tax_bps_kr: 20, tax_bps_us: 0 }
        : { buy_bps: 0, sell_bps: 0, tax_bps_kr: 0, tax_bps_us: 0 },
    };
  }

  function copyTextFeedback(text, btn, okLabel) {
    const done = () => {
      const orig = btn.textContent;
      btn.textContent = okLabel;
      setTimeout(() => { btn.textContent = orig; }, 1600);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => {
        window.prompt("아래 내용을 복사하세요:", text);
      });
    } else {
      window.prompt("아래 내용을 복사하세요:", text);
    }
  }

  function renderSimSettingsUI() {
    const root = document.getElementById("sim-settings-root");
    if (!root) return;
    const s = state.simSettings;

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
        <button type="button" id="bt-reset-local-btn" class="btn-secondary">↺ 기본값 초기화 (로컬)</button>
        <button type="button" id="bt-copy-json-btn" class="btn-secondary">📋 설정 JSON 복사</button>
        <button type="button" id="bt-copy-link-btn" class="btn-secondary">🔗 설정 링크 복사</button>
      </div>

      <div class="sim-reset-box">
        <div><strong>🔄 GitHub Actions 엔진 콜드 스타트 (레포 초기화)</strong> — 아래 명령을 PC에서 실행해 푸시하면 다음 30분 정산에서 포지션·거래가 0부터 새로 시작됩니다.</div>
        <div class="code-cmd">python scripts/reset_sim.py --token now --commit</div>
        <div><button type="button" id="bt-copy-reset-cmd" class="btn-secondary">📋 초기화 명령 복사</button></div>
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
    document.getElementById("bt-copy-reset-cmd")?.addEventListener("click", (e) => {
      copyTextFeedback("python scripts/reset_sim.py --token now --commit", e.currentTarget, "✅ 명령 복사됨");
    });
  }

  function runLocalBacktest() {
    const resBox = document.getElementById("sim-bt-result");
    if (!resBox || !state.chartsDoc?.tickers || !state.signalsDoc?.signals) return;
    const t0 = performance.now();

    const cfg = state.simSettings;
    const usdkrw = Number(state.market?.usdkrw || 1400);
    const wlCodes = new Set((state.signalsDoc.watchlist || []).map((w) => String(w.code)));

    const universeSigs = state.signalsDoc.signals.filter((sig) => {
      if (!state.chartsDoc.tickers[sig.ticker]?.c?.length) return false;
      if (cfg.universe === "KR") return sig.market === "KR";
      if (cfg.universe === "US") return sig.market === "US";
      if (cfg.universe === "watchlist") return wlCodes.has(String(sig.code));
      return true;
    });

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
        <div class="kpi-card"><span>승률 · 거래수</span><strong>${winRate != null ? `${winRate.toFixed(1)}%` : "—"}</strong><div class="kpi-sub text-muted">청산 ${sells.length}건 · 총 ${tradeLog.length}회</div></div>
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

  function renderExactBacktestCard() {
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
        <div class="kpi-card"><span>승률</span><strong>${bt.win_rate_pct != null ? `${bt.win_rate_pct}%` : "—"}</strong></div>
        <div class="kpi-card"><span>최대낙폭</span><strong class="text-down">${fmtPct(bt.mdd_pct)}</strong></div>
        <div class="kpi-card"><span>청산 거래</span><strong>${fmtNum(bt.closed_trades)}건</strong></div>
      </div>
      <div class="code-cmd">python scripts/backtest_multifactor.py --config sim_config.json</div>`;
  }

  // ── Phase 7.3.4: 종목 상세 백테스트 카드 & 추천 매수선 1클릭 적용 ──
  function renderDetailBacktestCard(sig, wlMatch) {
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

  let _suggestCandidates = [];

  function setSuggestFeedback(msg, kind = "ok") {
    const el = document.getElementById("wl-suggest-feedback");
    if (!el) return;
    if (!msg) { el.classList.add("hidden"); el.textContent = ""; return; }
    el.classList.remove("hidden", "is-error", "is-info");
    if (kind === "error") el.classList.add("is-error");
    else if (kind === "info") el.classList.add("is-info");
    el.textContent = msg;
  }

  function openSuggestLevelsModal(tickersFilter = null, triggerEl = null) {
    const btTickers = state.backtestStrategies?.tickers || {};
    const wlList = (state.signalsDoc && state.signalsDoc.watchlist) || [];
    const wlByCode = new Map(wlList.map((w) => [String(w.code), w]));

    const rows = [];
    if (Array.isArray(tickersFilter) && tickersFilter.length) {
      for (const t of tickersFilter) {
        const bt = btTickers[t];
        if (!bt || !bt.recommended) continue;
        const curWl = wlByCode.get(String(bt.code)) || null;
        rows.push({ ticker: t, bt, curWl, checked: true });
      }
    } else {
      for (const w of wlList) {
        const t = w.ticker || `${w.code}.KS`;
        const bt = btTickers[t];
        if (!bt || !bt.recommended) continue;
        const needsFix = !w.buy1 || w.buy1 >= bt.price || w.buy1 !== bt.recommended.buy1;
        rows.push({ ticker: t, bt, curWl: w, checked: needsFix });
      }
    }

    _suggestCandidates = rows;
    const listEl = document.getElementById("wl-suggest-list");
    const lowEl = document.getElementById("wl-suggest-lowconf");
    const applyBtn = document.getElementById("wl-suggest-apply-btn");
    const patBtn = document.getElementById("wl-suggest-pat-btn");

    const lowCount = rows.filter((r) => r.bt.recommended?.confidence === "낮음").length;
    if (lowEl) {
      if (lowCount > 0) {
        lowEl.classList.remove("hidden");
        lowEl.textContent = `ℹ ${lowCount}개 종목은 최근 90일 전략 표본이 부족하지만, 현재가·MA20·ATR 기준 추천선(현재가 아래)으로 안전하게 갱신할 수 있습니다.`;
      } else {
        lowEl.classList.add("hidden");
      }
    }

    if (listEl) {
      if (!rows.length) {
        listEl.innerHTML = `<div class="hint">적용할 추천 매수선 데이터가 없습니다.</div>`;
      } else {
        listEl.innerHTML = rows
          .map((r, i) => {
            const curP = r.bt.price;
            const curB1 = r.curWl ? fmtNum(r.curWl.buy1) : "미등록";
            const curB2 = r.curWl ? fmtNum(r.curWl.buy2) : "—";
            const rec = r.bt.recommended;
            const warnAbove = r.curWl && curP && r.curWl.buy1 >= curP ? ` <span class="text-up">(현재가 위)</span>` : "";
            return `
              <label class="wl-suggest-row">
                <input type="checkbox" data-sug-idx="${i}" ${r.checked ? "checked" : ""} />
                <div class="wl-manage-info">
                  <strong>${esc(r.bt.name)} <span class="wl-code">${esc(r.bt.code)}</span> · 현재 ${fmtPrice(curP, r.bt.currency)}${warnAbove}</strong>
                  <span class="wl-manage-sub">기존 ${curB1} / ${curB2} → <strong>추천 ${fmtPrice(rec.buy1, r.bt.currency)} / ${fmtPrice(rec.buy2, r.bt.currency)}</strong> (익절 +${rec.tp_pct}% · 손절 ${rec.sl_pct}%)</span>
                </div>
              </label>`;
          })
          .join("");
      }
    }

    const hasPat = Boolean(getStoredPat());
    if (patBtn) patBtn.classList.toggle("hidden", hasPat);
    if (applyBtn) applyBtn.disabled = !hasPat || !rows.length;
    setSuggestFeedback(hasPat ? "" : "GitHub PAT를 연결하면 추천 매수선을 watchlist.json에 바로 커밋할 수 있습니다.", hasPat ? "ok" : "info");

    openSheet("wl-suggest-modal", triggerEl);
  }

  async function applySelectedSuggestedLevels() {
    const pat = getStoredPat();
    if (!pat) {
      setSuggestFeedback("먼저 GitHub PAT를 연결하세요.", "error");
      return;
    }
    const checkedIndices = [...document.querySelectorAll("#wl-suggest-list [data-sug-idx]:checked")].map((el) =>
      Number(el.dataset.sugIdx)
    );
    const selected = checkedIndices.map((i) => _suggestCandidates[i]).filter(Boolean);
    if (!selected.length) {
      setSuggestFeedback("적용할 종목을 1개 이상 선택하세요.", "error");
      return;
    }

    const applyBtn = document.getElementById("wl-suggest-apply-btn");
    if (applyBtn) applyBtn.disabled = true;
    setSuggestFeedback("GitHub에서 최신 watchlist.json 조회 중…", "info");

    try {
      const getRes = await fetch(`${GH_WL_API}?ref=main&t=${Date.now()}`, {
        headers: { Authorization: `Bearer ${pat}`, Accept: "application/vnd.github+json" },
      });
      if (!getRes.ok) throw new Error(`watchlist.json 조회 실패 (${getRes.status})`);
      const payload = await getRes.json();
      const doc = JSON.parse(decodeB64Utf8(payload.content));
      const list = (doc.watchlist || []).map(sanitizeWatchItem);
      const byCode = new Map(list.map((w) => [String(w.code), w]));

      for (const item of selected) {
        const rec = item.bt.recommended;
        const code = String(item.bt.code);
        const existing = byCode.get(code);
        if (existing) {
          existing.buy1 = rec.buy1;
          existing.buy2 = rec.buy2;
          if (rec.tp_pct != null) existing.tp_pct = rec.tp_pct;
          if (rec.sl_pct != null) existing.sl_pct = rec.sl_pct;
        } else if (list.length < WL_MAX_CAP) {
          const added = sanitizeWatchItem({
            code,
            name: item.bt.name,
            buy1: rec.buy1,
            buy2: rec.buy2,
            tp_pct: rec.tp_pct ?? 2.5,
            sl_pct: rec.sl_pct ?? -2,
            surgePct: 3,
            dropPct: -2.5,
          });
          list.push(added);
          byCode.set(code, added);
        }
      }

      const updatedDoc = { updated_at: nowKstIso(), watchlist: list };
      const namesTxt = selected.slice(0, 3).map((s) => s.bt.name).join(", ") + (selected.length > 3 ? ` 외 ${selected.length - 3}건` : "");
      const putRes = await fetch(GH_WL_API, {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${pat}`,
          Accept: "application/vnd.github+json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message: `feat(watchlist): 추천 매수선 적용 (${namesTxt})`,
          content: b64utf8(JSON.stringify(updatedDoc, null, 2) + "\n"),
          sha: payload.sha,
          branch: "main",
        }),
      });
      if (putRes.status === 409) throw new Error("409 충돌: 다른 커밋이 먼저 반영되었습니다. 다시 시도하세요.");
      if (!putRes.ok) throw new Error(`저장 실패 (${putRes.status})`);
      const out = await putRes.json();
      const shaShort = out.commit?.sha ? out.commit.sha.slice(0, 7) : "";
      setSuggestFeedback(`✅ 추천 매수선 ${selected.length}종목 적용 완료${shaShort ? ` (${shaShort})` : ""} — 약 1분 뒤 스냅샷 및 n8n 알림에 반영됩니다.`, "ok");
      startSnapshotSyncPolling(state.meta?.generated_at || "");
    } catch (err) {
      setSuggestFeedback(err.message || "추천선 적용에 실패했습니다.", "error");
    } finally {
      if (applyBtn) applyBtn.disabled = false;
    }
  }

  // ── Phase 7.1.7: 웹 모의 매수·매도 주문 (PAT + sim_orders.json) ──
  const simOrderState = {
    ticker: "",
    code: "",
    name: "",
    currency: "KRW",
    market: "KR",
    price: 0,
    action: "BUY",
    pollTimer: null,
  };

  function setSimOrderFeedback(msg, kind = "ok") {
    const el = document.getElementById("sim-order-feedback");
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

  function renderSimOrdersLog() {
    const sec = document.getElementById("sim-orders-log-section");
    const listEl = document.getElementById("sim-orders-log-list");
    const badgeEl = document.getElementById("sim-queue-badge");
    if (!sec || !listEl) return;
    const results = (state.simOrdersLog && state.simOrdersLog.results) || [];
    const q = state.sim?.queue;
    if (badgeEl && q) {
      badgeEl.textContent = `대기 ${q.pending ?? 0} · 오늘 체결 ${q.filled_today ?? 0} · 거절 ${q.rejected_today ?? 0}`;
    }
    if (!results.length) {
      sec.classList.add("hidden");
      return;
    }
    sec.classList.remove("hidden");
    listEl.innerHTML = results
      .slice(0, 5)
      .map((r) => {
        const ok = r.status === "FILLED";
        const isBuy = r.action === "BUY";
        const badgeCls = ok ? "badge-emerald" : "badge-up";
        const badgeTxt = ok ? "체결" : `거절(${r.reason_code || "ERR"})`;
        const tsTxt = r.ts ? String(r.ts).slice(5, 16).replace("T", " ") : "";
        const amtTxt = r.amount_krw ? fmtKrw(r.amount_krw) : "";
        return `
          <div class="trade-row">
            <div class="trade-top">
              <div>
                <div class="row-title">
                  <span class="badge ${isBuy ? "badge-up" : "badge-down"}">${isBuy ? "매수" : "매도"}</span>
                  <span>${esc(r.name || r.code)}</span>
                  <span class="badge ${badgeCls}">${esc(badgeTxt)}</span>
                </div>
                <div class="trade-meta-line" style="margin-top:3px">
                  <span>${esc(tsTxt)}</span>
                  <span>· ${esc(r.message || "")}</span>
                </div>
              </div>
              <div class="row-right">
                <div class="row-price">${amtTxt || `${r.qty ?? 0}주`}</div>
                ${r.fill_price ? `<div class="row-sub" style="justify-content:flex-end">${fmtNum(r.qty)}주 @ ${fmtNum(r.fill_price)}</div>` : ""}
              </div>
            </div>
          </div>`;
      })
      .join("");
  }

  function findSimPosition(ticker) {
    return ((state.sim && state.sim.positions) || []).find((p) => p.ticker === ticker) || null;
  }

  function updateSimOrderPreview() {
    const prevEl = document.getElementById("sim-order-preview");
    if (!prevEl) return;
    const qtyRaw = Number(document.getElementById("ord-qty")?.value);
    const priceInput = document.getElementById("ord-price")?.value?.trim();
    const pos = findSimPosition(simOrderState.ticker);
    const qty = simOrderState.action === "SELL" && qtyRaw === 0 ? (pos ? Number(pos.shares) : 0) : qtyRaw;
    const unit = priceInput ? Number(priceInput) : simOrderState.price;
    if (!Number.isFinite(qty) || qty <= 0 || !Number.isFinite(unit) || unit <= 0) {
      prevEl.textContent = simOrderState.action === "SELL" && !pos
        ? "보유 중인 포지션이 없습니다."
        : "수량과 가격을 입력하면 예상 금액·수수료가 표시됩니다.";
      return;
    }
    const fx = simOrderState.currency === "KRW" ? 1 : Number(state.sim?.usdkrw || state.market?.usdkrw || 1400);
    const amountKrw = Math.round(qty * unit * fx);
    const fp = state.sim?.strategy?.fee_policy || { buy_bps: 1.5, sell_bps: 1.5, tax_bps_kr: 20, tax_bps_us: 0 };
    const bps = simOrderState.action === "BUY" ? Number(fp.buy_bps ?? 1.5) : Number(fp.sell_bps ?? 1.5);
    const fee = Math.floor((amountKrw * bps) / 10000);
    const taxBps = simOrderState.action === "SELL"
      ? (simOrderState.market === "KR" || simOrderState.currency === "KRW" ? Number(fp.tax_bps_kr ?? 20) : Number(fp.tax_bps_us ?? 0))
      : 0;
    const tax = Math.floor((amountKrw * taxBps) / 10000);
    const taxTxt = tax > 0 ? ` · 예상 거래세 ${fmtKrw(tax)}` : "";
    prevEl.textContent = `예상 금액 ${fmtKrw(amountKrw)} · 예상 수수료 ${fmtKrw(fee)}${taxTxt}`;
  }

  function syncSimOrderActionUI() {
    document.querySelectorAll("#sim-order-action-group [data-ord-action]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.ordAction === simOrderState.action);
    });
    const sellAllBtn = document.getElementById("ord-sell-all-btn");
    if (sellAllBtn) sellAllBtn.classList.toggle("hidden", simOrderState.action !== "SELL");
    const pos = findSimPosition(simOrderState.ticker);
    const qtyEl = document.getElementById("ord-qty");
    if (qtyEl) {
      if (simOrderState.action === "BUY") {
        const fx = simOrderState.currency === "KRW" ? 1 : Number(state.sim?.usdkrw || state.market?.usdkrw || 1400);
        const unitKrw = simOrderState.price * fx;
        const cap = Number(state.sim?.initial_capital_krw || 10000000);
        const weightPct = Number(state.sim?.strategy?.position_weight_pct || 18);
        const budget = Math.min(cap * (weightPct / 100), Number(state.sim?.sim_cash_krw || cap));
        qtyEl.value = unitKrw > 0 ? Math.max(1, Math.floor(budget / unitKrw)) : 1;
      } else {
        qtyEl.value = pos ? Number(pos.shares) : 0;
      }
    }
    updateSimOrderPreview();
  }

  function openSimOrderModal(ticker, defaultAction = "BUY", triggerEl = null) {
    const sig = findSignal(ticker);
    const pos = findSimPosition(ticker);
    if (!sig && !pos) return;
    simOrderState.ticker = ticker;
    simOrderState.code = String(sig?.code || pos?.code || ticker);
    simOrderState.name = String(sig?.name || pos?.name || ticker);
    simOrderState.currency = String(sig?.currency || pos?.currency || "KRW");
    simOrderState.market = String(sig?.market || pos?.market || "KR");
    simOrderState.price = Number(sig?.price || pos?.current_price || 0);
    simOrderState.action = defaultAction === "SELL" ? "SELL" : "BUY";

    const infoEl = document.getElementById("sim-order-stock-info");
    if (infoEl) {
      const cashTxt = state.sim ? `가용 현금 ${fmtKrw(state.sim.sim_cash_krw)}` : "";
      const holdTxt = pos ? ` · 보유 ${fmtNum(pos.shares)}주` : "";
      infoEl.innerHTML = `
        <strong>${esc(simOrderState.name)} <span class="wl-code">${esc(simOrderState.code)}</span> · ${fmtPrice(simOrderState.price, simOrderState.currency)}</strong>
        <span class="hint">${cashTxt}${holdTxt}</span>`;
    }

    const priceEl = document.getElementById("ord-price");
    if (priceEl) priceEl.value = "";
    const noteEl = document.getElementById("ord-note");
    if (noteEl) noteEl.value = "";

    const hasPat = Boolean(getStoredPat());
    const patBtn = document.getElementById("ord-open-pat-btn");
    const submitBtn = document.getElementById("ord-submit-btn");
    if (patBtn) patBtn.classList.toggle("hidden", hasPat);
    if (submitBtn) submitBtn.disabled = !hasPat;
    if (!hasPat) {
      setSimOrderFeedback("GitHub PAT가 설정되지 않았습니다. [PAT 연결하기]로 먼저 연결하세요.", "info");
    } else {
      setSimOrderFeedback("");
    }

    syncSimOrderActionUI();
    openSheet("sim-order-modal", triggerEl);
  }

  function trimOrdersLocal(orders, maxOrders = 200) {
    if (orders.length <= maxOrders) return orders;
    let drop = orders.length - maxOrders;
    const keep = new Array(orders.length).fill(true);
    for (let i = 0; i < orders.length && drop > 0; i++) {
      if (orders[i]?.processed === true) { keep[i] = false; drop -= 1; }
    }
    for (let i = 0; i < orders.length && drop > 0; i++) {
      if (keep[i]) { keep[i] = false; drop -= 1; }
    }
    return orders.filter((_, idx) => keep[idx]);
  }

  function pollOrderResult(orderId) {
    if (simOrderState.pollTimer) clearTimeout(simOrderState.pollTimer);
    let tries = 0;
    const check = async () => {
      tries += 1;
      try {
        const logDoc = await fetchOptionalJson(GH_ORDERS_LOG, true);
        if (logDoc && Array.isArray(logDoc.results)) {
          const hit = logDoc.results.find((r) => r.id === orderId);
          if (hit) {
            state.simOrdersLog = logDoc;
            if (hit.status === "FILLED") {
              setSimOrderFeedback(`✅ 체결 완료: ${hit.name} ${hit.qty}주 (${fmtKrw(hit.amount_krw)})`, "ok");
            } else {
              setSimOrderFeedback(`⚠ 거절 (${hit.reason_code || "REJECTED"}): ${hit.message || ""}`, "error");
            }
            await loadAllData(true);
            return;
          }
        }
      } catch {
        /* ignore */
      }
      if (tries < 6) {
        simOrderState.pollTimer = setTimeout(check, 20000);
      } else {
        setSimOrderFeedback("⏳ 아직 정산 전입니다. 잠시 뒤 상단 시각을 탭해 새로고침하세요.", "info");
      }
    };
    simOrderState.pollTimer = setTimeout(check, 20000);
  }

  async function submitSimOrder({ action, code, name, qty, price, note }) {
    const pat = getStoredPat();
    if (!pat) {
      setSimOrderFeedback("먼저 GitHub PAT를 연결하세요.", "error");
      return false;
    }
    const submitBtn = document.getElementById("ord-submit-btn");
    if (submitBtn) submitBtn.disabled = true;
    setSimOrderFeedback("sim_orders.json에 가상 주문 기록 중…", "info");

    const rand4 = Math.random().toString(16).slice(2, 6).padEnd(4, "0");
    const newOrder = {
      id: `web-${Date.now()}-${rand4}`,
      ts: nowKstIso(),
      action,
      code,
      name,
      qty,
      price: price && Number(price) > 0 ? Number(price) : null,
      source: "web",
      note: String(note || "").trim().slice(0, 40),
      processed: false,
    };

    const putOnce = async () => {
      const getRes = await fetch(`${GH_ORDERS_API}?ref=main&t=${Date.now()}`, {
        headers: { Authorization: `Bearer ${pat}`, Accept: "application/vnd.github+json" },
      });
      let doc = { schema: 1, updated_at: nowKstIso(), orders: [] };
      let sha = null;
      if (getRes.status === 200) {
        const payload = await getRes.json();
        sha = payload.sha;
        const parsed = JSON.parse(decodeB64Utf8(payload.content));
        if (parsed && parsed.schema === 1 && Array.isArray(parsed.orders)) {
          doc = parsed;
        }
      } else if (getRes.status !== 404) {
        throw new Error(`주문 큐 조회 실패 (${getRes.status})`);
      }

      doc.updated_at = nowKstIso();
      doc.orders = trimOrdersLocal([...doc.orders, newOrder], 200);
      const body = {
        message: `feat(orders): web ${action} ${code} x${qty}`,
        content: b64utf8(JSON.stringify(doc, null, 2) + "\n"),
        branch: "main",
      };
      if (sha) body.sha = sha;

      return fetch(GH_ORDERS_API, {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${pat}`,
          Accept: "application/vnd.github+json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify(body),
      });
    };

    try {
      let res = await putOnce();
      if (res.status === 409) {
        res = await putOnce();
      }
      if (res.status === 409) {
        throw new Error("다른 커밋과 충돌했습니다(409). 잠시 뒤 다시 시도하세요.");
      }
      if (!res.ok) {
        throw new Error(`주문 접수 실패 (${res.status}) — PAT Contents 권한을 확인하세요.`);
      }

      // 즉시 스냅샷 실행 시도 (403이면 최대 30분 뒤 자동 체결 안내)
      let dispatchOk = false;
      try {
        const dRes = await fetch(GH_DISPATCH_API, {
          method: "POST",
          headers: {
            Authorization: `Bearer ${pat}`,
            Accept: "application/vnd.github+json",
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ ref: "main" }),
        });
        dispatchOk = dRes.status === 204 || dRes.ok;
      } catch {
        dispatchOk = false;
      }

      setSimOrderFeedback(
        dispatchOk
          ? `⏳ 접수됨 (${newOrder.id}) · 약 1~2분 뒤 체결 결과를 확인합니다…`
          : `⏳ 접수됨 (${newOrder.id}) · Actions 권한 없음 — 최대 30분 뒤 자동 체결`,
        "ok"
      );
      pollOrderResult(newOrder.id);
      return true;
    } catch (err) {
      setSimOrderFeedback(err.message || "가상 주문 접수에 실패했습니다.", "error");
      return false;
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  }

  // ── Phase 6.5: 종목별 AI 코멘트 & 브라우저 실시간 Gemini 분석 ──
  function firstSentence(text) {
    const clean = String(text || "").replace(/\s+/g, " ").trim();
    if (!clean) return "";
    const m = clean.match(/^.+?[.!?。](?:\s|$)/);
    return m ? m[0].trim() : clean;
  }

  function getStoredGeminiKey() {
    try {
      return (localStorage.getItem(GEMINI_KEY_STORAGE) || "").trim();
    } catch {
      return "";
    }
  }

  function setStoredGeminiKey(key) {
    try {
      if (key) localStorage.setItem(GEMINI_KEY_STORAGE, key.trim());
      else localStorage.removeItem(GEMINI_KEY_STORAGE);
    } catch {
      /* ignore */
    }
  }

  function maskGeminiKey(key) {
    if (!key) return "";
    if (key.length <= 8) return "••••";
    return `${key.slice(0, 4)}••••${key.slice(-4)}`;
  }

  function liveAiCacheKey(ticker) {
    const gen = state.signalsDoc?.generated_at || state.meta?.generated_at || "na";
    return `live_ai_${ticker}_${gen}`;
  }

  function loadLiveAiCache(ticker) {
    try {
      const raw = sessionStorage.getItem(liveAiCacheKey(ticker));
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function saveLiveAiCache(ticker, payload) {
    try {
      sessionStorage.setItem(liveAiCacheKey(ticker), JSON.stringify(payload));
    } catch {
      /* ignore */
    }
  }

  function buildLiveAiPrompt(sig, wlMatch) {
    const snap = sig.daily?.snapshot || {};
    const factors = sig.factors || {};
    const fVal = (k) => (factors[k]?.score != null ? Math.round(factors[k].score) : "N/A");
    const closes = state.chartsDoc?.tickers?.[sig.ticker]?.c || [];
    let pos52 = "N/A";
    if (closes.length >= 2 && sig.price) {
      const lo = Math.min(...closes);
      const hi = Math.max(...closes);
      if (hi > lo) pos52 = Math.round(((sig.price - lo) / (hi - lo)) * 100);
    }
    const rr = sig.risk_reward || {};
    const buy1 = wlMatch?.buy1 ? fmtPrice(wlMatch.buy1, sig.currency) : "미설정";
    const buy2 = wlMatch?.buy2 ? fmtPrice(wlMatch.buy2, sig.currency) : "미설정";
    const tp = wlMatch?.tpPrice ? fmtPrice(wlMatch.tpPrice, sig.currency) : wlMatch?.tp_pct != null ? `+${wlMatch.tp_pct}%` : "미설정";
    const sl = wlMatch?.slPrice ? fmtPrice(wlMatch.slPrice, sig.currency) : wlMatch?.sl_pct != null ? `${wlMatch.sl_pct}%` : "미설정";
    const genAt = state.signalsDoc?.generated_at || state.meta?.generated_at || "N/A";

    return `아래는 '지금 이 순간'의 스냅샷이다. 4~6문장으로 한국어 분석을 써라.
형식:
1) 결론 한 줄 (매수 우위 / 관망 / 매도 우위 중 하나 + 이유 1개)
2) 근거 2~3개 (반드시 아래 수치를 인용: 점수, RSI, 거래량 배수, 지지/저항, 상대강도)
3) 리스크 1개 (이 판단이 틀릴 조건)
4) 오늘 할 일 1줄 (예: '1,305,000원 분할 대기' / '관찰만')
금지: 목표가 단정, 수익 보장 표현, 없는 뉴스·공시 언급

[종목] ${sig.name} (${sig.code}, ${sig.market})
[가격] ${fmtPrice(sig.price, sig.currency)} (${fmtPct(sig.price_pct_1d)}) · 52주 위치 ${pos52}%
[점수] final_score ${sig.final_score} · composite ${sig.composite ?? "N/A"}/100 · 판정 ${sig.status}
[MF] 추세 ${fVal("trend")} 거래량 ${fVal("volume")} 상대강도 ${fVal("rs")} 손익비 ${fVal("rr")} 모멘텀 ${fVal("momentum")} 리스크 ${fVal("risk")}
[지표] RSI ${fmtNum(snap.rsi, 1)} · MACD ${fmtNum(snap.macd, 2)}/${fmtNum(snap.macd_signal, 2)} · 볼린저 ${fmtPrice(snap.bb_lower, sig.currency)}~${fmtPrice(snap.bb_upper, sig.currency)} · 거래량배수 ${fmtNum(snap.vol_ratio, 2)}x · ATR ${fmtNum((snap.atr_ratio || 0) * 100, 2)}%
[지지/저항] ${rr.support ? fmtPrice(rr.support, sig.currency) : "N/A"} / ${rr.resistance ? fmtPrice(rr.resistance, sig.currency) : "N/A"} · RR ${rr.rr != null ? Number(rr.rr).toFixed(2) : "N/A"}
[감시 기준선] 1차 ${buy1} · 2차 ${buy2} · 익절 ${tp} · 손절 ${sl}
[스냅샷 시각] ${genAt}`;
  }

  function parseLiveAiBlocks(rawText) {
    const txt = String(rawText || "").trim();
    if (!txt) return null;
    const labels = ["결론", "근거", "리스크", "오늘 할 일"];
    const rx = /(?:^|\n)\s*\*{0,2}\s*([1-4])\s*[).]\s*\*{0,2}\s*/g;
    const matches = [...txt.matchAll(rx)];
    if (matches.length < 3) return null;
    const blocks = [];
    for (let i = 0; i < matches.length; i++) {
      const num = Number(matches[i][1]);
      const start = matches[i].index + matches[i][0].length;
      const end = i + 1 < matches.length ? matches[i + 1].index : txt.length;
      const body = txt.slice(start, end).replace(/^\*{1,2}([^*\n]+)\*{1,2}\s*[:：-]?\s*/, "").trim();
      if (body) blocks.push({ title: labels[num - 1] || `${num}`, body });
    }
    return blocks.length >= 3 ? blocks : null;
  }

  function renderLiveAiOutput(liveBox, sig, wlMatch, stateObj) {
    if (!liveBox) return;
    if (!stateObj) {
      liveBox.classList.add("hidden");
      liveBox.innerHTML = "";
      return;
    }
    liveBox.classList.remove("hidden");
    if (stateObj.loading) {
      liveBox.innerHTML = `
        <div class="ai-live-head">
          <span class="badge badge-amber">⏳ 분석 중… (최대 30초)</span>
        </div>`;
      return;
    }
    if (stateObj.error) {
      liveBox.innerHTML = `
        <div class="ai-live-head">
          <span class="badge badge-up">⚠ 실시간 분석 실패</span>
          <button type="button" class="btn-secondary btn-compact" id="ai-live-retry-btn">다시 시도</button>
        </div>
        <div class="ai-live-err">${esc(stateObj.error)}</div>`;
      liveBox.querySelector("#ai-live-retry-btn")?.addEventListener("click", () => {
        runLiveGeminiAnalysis(sig, wlMatch, true);
      });
      return;
    }
    const blocks = parseLiveAiBlocks(stateObj.text);
    const bodyHtml = blocks
      ? `<div class="ai-live-blocks">${blocks
          .map((b) => `<div class="ai-live-block"><strong>${esc(b.title)}</strong>${esc(b.body)}</div>`)
          .join("")}</div>`
      : `<div class="ai-live-raw">${esc(stateObj.text)}</div>`;
    const ts = stateObj.at ? fmtKstTimeOnly(stateObj.at) : "";
    liveBox.innerHTML = `
      <div class="ai-live-head">
        <span class="badge badge-up">🔴 방금 분석${ts ? ` · ${esc(ts)}` : ""}</span>
        <button type="button" class="btn-secondary btn-compact" id="ai-live-rerun-btn">다시 분석</button>
      </div>
      ${bodyHtml}`;
    liveBox.querySelector("#ai-live-rerun-btn")?.addEventListener("click", () => {
      runLiveGeminiAnalysis(sig, wlMatch, true);
    });
  }

  async function runLiveGeminiAnalysis(sig, wlMatch, forceRefresh = false) {
    const key = getStoredGeminiKey();
    const liveBox = document.getElementById("detail-ai-live");
    if (!key) {
      openGeminiKeyModal(document.getElementById("ai-key-open-btn"));
      return;
    }
    if (!forceRefresh) {
      const cached = loadLiveAiCache(sig.ticker);
      if (cached && cached.text) {
        renderLiveAiOutput(liveBox, sig, wlMatch, cached);
        return;
      }
    }

    const runBtn = document.getElementById("ai-live-run-btn");
    if (runBtn) runBtn.disabled = true;
    renderLiveAiOutput(liveBox, sig, wlMatch, { loading: true });

    const prompt = buildLiveAiPrompt(sig, wlMatch);
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${GEMINI_LIVE_MODEL}:generateContent`;

    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 30000);
      const signal = typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function"
        ? AbortSignal.timeout(30000)
        : controller.signal;
      let res;
      try {
        res = await fetch(url, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "x-goog-api-key": key,
          },
          body: JSON.stringify({
            systemInstruction: {
              parts: [{ text: "당신은 한국 주식 단기 트레이딩 분석가입니다. 제공된 수치만 근거로 쓰고, 없는 사실은 만들지 않습니다. 투자 권유가 아니라 점검 항목으로 서술합니다." }],
            },
            contents: [{ role: "user", parts: [{ text: prompt }] }],
            generationConfig: { temperature: 0.35, topP: 0.9, maxOutputTokens: 1024 },
          }),
          signal,
        });
      } finally {
        clearTimeout(timer);
      }

      if (res.status === 400 || res.status === 403) {
        throw new Error(`Gemini API 키 오류 또는 권한 거부 (${res.status}) — 키를 다시 확인하세요.`);
      }
      if (res.status === 404) {
        throw new Error(`모델명 오류 (${GEMINI_LIVE_MODEL}, 404) — 잠시 후 다시 확인하세요.`);
      }
      if (res.status === 429) {
        throw new Error("Gemini API 요청 한도 초과 (429) — 잠시 후 다시 시도하세요.");
      }
      if (res.status >= 500) {
        throw new Error(`Gemini 서버 일시 오류 (${res.status}) — 잠시 후 다시 시도하세요.`);
      }
      if (!res.ok) {
        throw new Error(`실시간 분석 요청 실패 (${res.status}).`);
      }

      const data = await res.json();
      const parts = data?.candidates?.[0]?.content?.parts || [];
      const text = parts.map((p) => String(p.text || "")).join("").trim();
      if (!text) throw new Error("Gemini 응답이 비어 있습니다. 다시 시도하세요.");

      const saved = { text, at: new Date().toISOString() };
      saveLiveAiCache(sig.ticker, saved);
      if (state.selectedTicker === sig.ticker) {
        renderLiveAiOutput(liveBox, sig, wlMatch, saved);
      }
    } catch (err) {
      const msg =
        err?.name === "TimeoutError" || err?.name === "AbortError"
          ? "응답 시간 초과(30초) — 잠시 후 다시 시도하세요."
          : err?.message || "실시간 분석 호출 중 오류가 발생했습니다.";
      if (state.selectedTicker === sig.ticker) {
        renderLiveAiOutput(liveBox, sig, wlMatch, { error: msg });
      }
    } finally {
      if (runBtn) runBtn.disabled = false;
    }
  }

  function renderDetailAiCard(sig, wlMatch) {
    const card = document.getElementById("detail-ai-card");
    if (!card || !sig) return;

    const brief = state.stockAiBriefs?.briefs?.[String(sig.code)] || null;
    const stanceEl = document.getElementById("detail-ai-stance");
    const timeEl = document.getElementById("detail-ai-time");
    const briefEl = document.getElementById("detail-ai-brief");
    const liveBox = document.getElementById("detail-ai-live");
    const actionsEl = document.getElementById("detail-ai-actions");

    const stanceMap = {
      buy: ["badge-up", "🔴 매수 우위"],
      watch: ["badge-muted", "⚪ 관망"],
      reduce: ["badge-down", "🔵 매도 우위"],
    };

    if (brief && brief.summary) {
      const [cls, label] = stanceMap[brief.stance] || stanceMap.watch;
      if (stanceEl) {
        stanceEl.className = `badge ${cls}`;
        stanceEl.textContent = label;
      }
      if (timeEl) timeEl.textContent = brief.generated_at ? fmtKstTimeOnly(brief.generated_at) : "";
      if (briefEl) briefEl.textContent = brief.summary;
    } else {
      if (stanceEl) {
        stanceEl.className = "badge badge-muted";
        stanceEl.textContent = "대기";
      }
      if (timeEl) timeEl.textContent = "";
      if (briefEl) briefEl.textContent = "AI 코멘트 준비 중 — 실시간 분석을 눌러보세요";
    }

    const cached = loadLiveAiCache(sig.ticker);
    renderLiveAiOutput(liveBox, sig, wlMatch, cached);

    if (actionsEl) {
      const hasKey = Boolean(getStoredGeminiKey());
      if (!hasKey) {
        actionsEl.innerHTML = `
          <span class="ai-key-prompt">Gemini API 키를 넣으면 실시간 분석이 켜집니다</span>
          <button type="button" class="btn-primary btn-compact" id="ai-key-open-btn">키 입력</button>`;
        actionsEl.querySelector("#ai-key-open-btn")?.addEventListener("click", (e) => {
          openGeminiKeyModal(e.currentTarget);
        });
      } else {
        actionsEl.innerHTML = `
          <button type="button" class="btn-primary btn-compact" id="ai-live-run-btn">🤖 실시간 AI 정밀 분석</button>
          <button type="button" class="btn-secondary btn-compact" id="ai-key-open-btn">🔑 키 관리</button>`;
        actionsEl.querySelector("#ai-live-run-btn")?.addEventListener("click", () => {
          runLiveGeminiAnalysis(sig, wlMatch, false);
        });
        actionsEl.querySelector("#ai-key-open-btn")?.addEventListener("click", (e) => {
          openGeminiKeyModal(e.currentTarget);
        });
      }
    }
  }

  function renderGeminiKeyModalState() {
    const key = getStoredGeminiKey();
    const statusEl = document.getElementById("gemini-key-status");
    const clearBtn = document.getElementById("gemini-key-clear-btn");
    const input = document.getElementById("gemini-key-input");
    if (statusEl) {
      statusEl.textContent = key ? `저장된 키: ${maskGeminiKey(key)}` : "저장된 키 없음";
    }
    if (clearBtn) clearBtn.classList.toggle("hidden", !key);
    if (input) {
      input.value = "";
      input.placeholder = key ? `저장됨 (${maskGeminiKey(key)}) — 교체 시 입력` : "Gemini API 키 (AIza…)";
    }
  }

  function openGeminiKeyModal(triggerEl) {
    const fb = document.getElementById("gemini-key-feedback");
    if (fb) fb.classList.add("hidden");
    renderGeminiKeyModalState();
    openSheet("gemini-key-modal", triggerEl);
  }

  // ── Phase 6.4: 관심종목 웹 편집 (PAT + GitHub Contents API) ──
  const wlEditor = {
    connected: false,
    sha: null,
    updatedAt: "",
    orig: [],
    draft: [],
    editIndex: -1,
    pollTimer: null,
  };

  function getStoredPat() {
    try {
      return (localStorage.getItem(GH_PAT_KEY) || "").trim();
    } catch {
      return "";
    }
  }

  function setStoredPat(pat) {
    try {
      if (pat) localStorage.setItem(GH_PAT_KEY, pat.trim());
      else localStorage.removeItem(GH_PAT_KEY);
    } catch {
      /* ignore */
    }
  }

  function maskPat(pat) {
    if (!pat) return "";
    const prefix = pat.startsWith("github_pat_") ? "github_pat_" : pat.startsWith("ghp_") ? "ghp_" : pat.slice(0, 4);
    const tail = pat.length > 8 ? pat.slice(-4) : "";
    return `${prefix}••••${tail}`;
  }

  function b64utf8(str) {
    const bytes = new TextEncoder().encode(str);
    let bin = "";
    bytes.forEach((b) => {
      bin += String.fromCharCode(b);
    });
    return btoa(bin);
  }

  function decodeB64Utf8(b64) {
    const bin = atob(String(b64 || "").replace(/\n/g, ""));
    const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
    return new TextDecoder().decode(bytes);
  }

  function nowKstIso() {
    const kst = new Date(Date.now() + 9 * 3600000);
    return kst.toISOString().slice(0, 19) + "+09:00";
  }

  function sanitizeWatchItem(raw) {
    const item = {
      code: String(raw.code ?? "").trim(),
      name: String(raw.name ?? "").trim(),
      buy1: Number(raw.buy1),
      buy2: Number(raw.buy2),
      tp_pct: Number(raw.tp_pct ?? 2.5),
      sl_pct: Number(raw.sl_pct ?? -2),
      surgePct: Number(raw.surgePct ?? 3),
      dropPct: Number(raw.dropPct ?? -2.5),
    };
    if (raw.holding === true) item.holding = true;
    else if (raw.holding === false) item.holding = false;
    if (raw.tpPrice != null && raw.tpPrice !== "" && Number.isFinite(Number(raw.tpPrice)) && Number(raw.tpPrice) > 0) {
      item.tpPrice = Number(raw.tpPrice);
    }
    if (raw.slPrice != null && raw.slPrice !== "" && Number.isFinite(Number(raw.slPrice)) && Number(raw.slPrice) > 0) {
      item.slPrice = Number(raw.slPrice);
    }
    return item;
  }

  function setWlFeedback(msg, kind = "ok") {
    const el = document.getElementById("wl-modal-feedback");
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

  function computeWatchDiff(origList, draftList) {
    const origMap = new Map(origList.map((x) => [x.code, x]));
    const draftMap = new Map(draftList.map((x) => [x.code, x]));
    const diffs = [];
    for (const d of draftList) {
      const o = origMap.get(d.code);
      if (!o) {
        diffs.push({
          type: "add",
          text: `+ ${d.name} ${d.code} · 1차 ${fmtNum(d.buy1)} / 2차 ${fmtNum(d.buy2)}${d.holding ? " · 보유" : ""}`,
          short: `${d.name} 추가`,
        });
      } else if (JSON.stringify(sanitizeWatchItem(o)) !== JSON.stringify(sanitizeWatchItem(d))) {
        diffs.push({
          type: "mod",
          text: `~ ${d.name} ${d.code} · 1차 ${fmtNum(o.buy1)}→${fmtNum(d.buy1)}, 2차 ${fmtNum(o.buy2)}→${fmtNum(d.buy2)}`,
          short: `${d.name} 수정`,
        });
      }
    }
    for (const o of origList) {
      if (!draftMap.has(o.code)) {
        diffs.push({
          type: "del",
          text: `− ${o.name} ${o.code}`,
          short: `${o.name} 삭제`,
        });
      }
    }
    return diffs;
  }

  function renderWlEditorState() {
    const pat = getStoredPat();
    const statusEl = document.getElementById("wl-gh-status");
    const metaEl = document.getElementById("wl-gh-meta");
    const patInput = document.getElementById("wl-pat-input");
    const clearBtn = document.getElementById("wl-pat-clear-btn");

    if (statusEl) {
      if (wlEditor.connected) {
        statusEl.textContent = "🔗 연결됨 (hyosungkwon)";
        statusEl.className = "badge badge-emerald";
      } else {
        statusEl.textContent = "⚠ 연결 안 됨";
        statusEl.className = "badge badge-muted";
      }
    }
    if (metaEl) {
      if (wlEditor.connected) {
        const up = wlEditor.updatedAt ? fmtKstDateTime(wlEditor.updatedAt).replace(/^업데이트\s*/, "") : "—";
        metaEl.textContent = `토큰 ${maskPat(pat)} · 감시 ${wlEditor.draft.length}/${WL_MAX_CAP} · updated_at ${up}`;
      } else {
        metaEl.textContent = pat
          ? `저장된 토큰(${maskPat(pat)}) — [연결 확인]을 눌러 watchlist.json을 불러오세요.`
          : "PAT를 입력하면 브라우저에서 watchlist.json을 바로 커밋할 수 있습니다.";
      }
    }
    if (patInput && wlEditor.connected) {
      patInput.value = "";
      patInput.placeholder = `연결됨 (${maskPat(pat)}) — 새 토큰으로 교체 시 입력`;
    } else if (patInput) {
      patInput.placeholder = "PAT (ghp_… / github_pat_…)";
    }
    if (clearBtn) clearBtn.classList.toggle("hidden", !pat);

    // Cap badge & warning
    const count = wlEditor.draft.length;
    const capBadge = document.getElementById("wl-cap-badge");
    const capWarn = document.getElementById("wl-cap-warn");
    if (capBadge) {
      capBadge.textContent = `${count} / ${WL_MAX_CAP}`;
      capBadge.className = `badge ${count >= WL_MAX_CAP ? "badge-up" : count >= WL_WARN_CAP ? "badge-amber" : "badge-muted"}`;
    }
    if (capWarn) {
      if (count >= WL_MAX_CAP) {
        capWarn.classList.remove("hidden");
        capWarn.classList.add("is-danger");
        capWarn.textContent = `감시 종목이 상한(${WL_MAX_CAP}개)에 도달했습니다. 35개를 넘으면 스냅샷 검증이 실패하므로 추가 저장이 차단됩니다.`;
      } else if (count >= WL_WARN_CAP) {
        capWarn.classList.remove("hidden", "is-danger");
        capWarn.textContent = `감시 종목이 ${count}개입니다. 35개 상한 및 signals.json 200KB 용량 제한에 유의하세요.`;
      } else {
        capWarn.classList.add("hidden");
      }
    }

    // Diff preview
    const diffs = computeWatchDiff(wlEditor.orig, wlEditor.draft);
    const diffSec = document.getElementById("wl-diff-section");
    const diffCnt = document.getElementById("wl-diff-count");
    const diffList = document.getElementById("wl-diff-list");
    const saveBtn = document.getElementById("wl-save-gh-btn");
    if (diffSec && diffList) {
      if (diffs.length) {
        diffSec.classList.remove("hidden");
        if (diffCnt) diffCnt.textContent = `${diffs.length}건`;
        diffList.innerHTML = diffs
          .map((d) => `<li class="wl-diff-${d.type}">${esc(d.text)}</li>`)
          .join("");
        if (saveBtn) saveBtn.disabled = !wlEditor.connected || count > WL_MAX_CAP;
      } else {
        diffSec.classList.add("hidden");
      }
    }

    // List of items
    const listEl = document.getElementById("wl-manage-list");
    if (listEl) {
      if (!wlEditor.draft.length) {
        listEl.innerHTML = `<div class="hint">등록된 감시 종목이 없습니다.</div>`;
      } else {
        listEl.innerHTML = wlEditor.draft
          .map((item, idx) => {
            const holdTxt = item.holding === true ? " · 💼 보유" : "";
            return `
              <div class="wl-manage-row">
                <div class="wl-manage-info">
                  <strong>${esc(item.name)} <span class="wl-code">${esc(item.code)}</span></strong>
                  <span class="wl-manage-sub">1차 ${fmtNum(item.buy1)} / 2차 ${fmtNum(item.buy2)} · 익절 +${item.tp_pct}% / 손절 ${item.sl_pct}%${holdTxt}</span>
                </div>
                <div class="wl-manage-btns">
                  <button type="button" class="btn-secondary btn-compact" data-wl-edit="${idx}">수정</button>
                  <button type="button" class="btn-secondary btn-compact" data-wl-del="${idx}">삭제</button>
                </div>
              </div>`;
          })
          .join("");
        listEl.querySelectorAll("[data-wl-edit]").forEach((btn) => {
          btn.addEventListener("click", () => populateWlForm(Number(btn.dataset.wlEdit)));
        });
        listEl.querySelectorAll("[data-wl-del]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const idx = Number(btn.dataset.wlDel);
            if (idx >= 0 && idx < wlEditor.draft.length) {
              wlEditor.draft.splice(idx, 1);
              if (wlEditor.editIndex === idx) resetWlForm();
              renderWlEditorState();
            }
          });
        });
      }
    }
  }

  function resetWlForm() {
    wlEditor.editIndex = -1;
    const form = document.getElementById("wl-edit-form");
    if (form) form.reset();
    const codeEl = document.getElementById("wlf-code");
    if (codeEl) codeEl.disabled = false;
    const titleEl = document.getElementById("wl-form-title");
    if (titleEl) titleEl.textContent = "새 감시 종목 추가";
    const submitBtn = document.getElementById("wlf-submit-btn");
    if (submitBtn) submitBtn.textContent = "목록에 추가";
    document.getElementById("wlf-cancel-edit")?.classList.add("hidden");
  }

  function populateWlForm(idx) {
    const item = wlEditor.draft[idx];
    if (!item) return;
    wlEditor.editIndex = idx;
    document.getElementById("wlf-code").value = item.code;
    document.getElementById("wlf-code").disabled = true;
    document.getElementById("wlf-name").value = item.name;
    document.getElementById("wlf-buy1").value = item.buy1;
    document.getElementById("wlf-buy2").value = item.buy2;
    document.getElementById("wlf-tp-pct").value = item.tp_pct ?? 2.5;
    document.getElementById("wlf-sl-pct").value = item.sl_pct ?? -2;
    document.getElementById("wlf-surge").value = item.surgePct ?? 3;
    document.getElementById("wlf-drop").value = item.dropPct ?? -2.5;
    document.getElementById("wlf-holding").checked = item.holding === true;
    document.getElementById("wlf-tp-price").value = item.tpPrice ?? "";
    document.getElementById("wlf-sl-price").value = item.slPrice ?? "";
    const titleEl = document.getElementById("wl-form-title");
    if (titleEl) titleEl.textContent = `종목 수정 (${item.name})`;
    const submitBtn = document.getElementById("wlf-submit-btn");
    if (submitBtn) submitBtn.textContent = "수정 반영";
    document.getElementById("wlf-cancel-edit")?.classList.remove("hidden");
    document.getElementById("wlf-name")?.focus();
  }

  function readAndValidateWlForm() {
    let code = String(document.getElementById("wlf-code").value || "").trim();
    if (!/^\d{6}$/.test(code)) code = code.toUpperCase();
    const validCode = /^\d{6}$/.test(code) || /^[A-Z][A-Z.\-]{0,9}$/.test(code);
    if (!validCode) return { error: "종목코드는 국내 6자리 숫자(예: 000660) 또는 미국 티커(예: NVDA)여야 합니다." };

    const name = String(document.getElementById("wlf-name").value || "").trim();
    if (!name || name.length > 20) return { error: "종목명은 1~20자로 입력하세요." };

    const buy1 = Number(document.getElementById("wlf-buy1").value);
    const buy2 = Number(document.getElementById("wlf-buy2").value);
    if (!Number.isFinite(buy1) || buy1 <= 0) return { error: "1차 매수선은 0보다 큰 숫자여야 합니다." };
    if (!Number.isFinite(buy2) || buy2 <= 0) return { error: "2차 매수선은 0보다 큰 숫자여야 합니다." };
    if (buy2 > buy1) return { error: "2차 매수선은 1차 매수선 이하(buy2 ≤ buy1)여야 합니다." };

    const tp_pct = Number(document.getElementById("wlf-tp-pct").value);
    const sl_pct = Number(document.getElementById("wlf-sl-pct").value);
    if (!Number.isFinite(tp_pct) || tp_pct <= 0 || tp_pct > 50) return { error: "익절(%)은 0 초과 50 이하로 입력하세요." };
    if (!Number.isFinite(sl_pct) || sl_pct < -50 || sl_pct >= 0) return { error: "손절(%)은 -50 이상 0 미만으로 입력하세요." };

    const surgeRaw = document.getElementById("wlf-surge").value;
    const dropRaw = document.getElementById("wlf-drop").value;
    const surgePct = surgeRaw === "" ? 3 : Number(surgeRaw);
    const dropPct = dropRaw === "" ? -2.5 : Number(dropRaw);
    if (!Number.isFinite(surgePct) || !Number.isFinite(dropPct)) return { error: "급등/급락 알림 수치를 확인하세요." };

    const holding = document.getElementById("wlf-holding").checked;
    const tpPriceRaw = document.getElementById("wlf-tp-price").value.trim();
    const slPriceRaw = document.getElementById("wlf-sl-price").value.trim();
    const item = { code, name, buy1, buy2, tp_pct, sl_pct, surgePct, dropPct };
    if (holding) item.holding = true;
    if (tpPriceRaw !== "") {
      const v = Number(tpPriceRaw);
      if (!Number.isFinite(v) || v <= 0) return { error: "목표(익절)가는 0보다 큰 숫자여야 합니다." };
      item.tpPrice = v;
    }
    if (slPriceRaw !== "") {
      const v = Number(slPriceRaw);
      if (!Number.isFinite(v) || v <= 0) return { error: "손절가는 0보다 큰 숫자여야 합니다." };
      item.slPrice = v;
    }
    return { item };
  }

  async function fetchWatchlistFromGithub(pat, preserveDraft = false) {
    setWlFeedback("GitHub에서 watchlist.json 불러오는 중…", "info");
    document.getElementById("wl-conflict-box")?.classList.add("hidden");
    try {
      const res = await fetch(`${GH_WL_API}?ref=main&t=${Date.now()}`, {
        headers: {
          Authorization: `Bearer ${pat}`,
          Accept: "application/vnd.github+json",
        },
      });
      if (res.status === 401) throw new Error("토큰이 유효하지 않거나 만료되었습니다 (401).");
      if (res.status === 404) throw new Error("토큰에 저장소 접근 권한이 없거나 파일을 찾을 수 없습니다 (404).");
      if (res.status === 403) {
        const rem = res.headers.get("X-RateLimit-Remaining");
        throw new Error(`권한 부족 또는 API 한도 초과 (403${rem !== null ? `, 남은 호출 ${rem}` : ""}).`);
      }
      if (!res.ok) throw new Error(`GitHub 응답 오류 (${res.status}).`);

      const payload = await res.json();
      const doc = JSON.parse(decodeB64Utf8(payload.content));
      const cleanList = (doc.watchlist || []).map(sanitizeWatchItem);
      wlEditor.connected = true;
      wlEditor.sha = payload.sha;
      wlEditor.updatedAt = doc.updated_at || "";
      wlEditor.orig = cleanList.map((x) => ({ ...x }));
      if (!preserveDraft) {
        wlEditor.draft = cleanList.map((x) => ({ ...x }));
      }
      setStoredPat(pat);
      setWlFeedback(`연결 완료 — 감시 종목 ${cleanList.length}/${WL_MAX_CAP}개 불러옴`, "ok");
      renderWlEditorState();
      return true;
    } catch (err) {
      wlEditor.connected = false;
      setWlFeedback(err.message || "GitHub 연결에 실패했습니다.", "error");
      renderWlEditorState();
      return false;
    }
  }

  function startSnapshotSyncPolling(prevGeneratedAt) {
    if (wlEditor.pollTimer) clearTimeout(wlEditor.pollTimer);
    const box = document.getElementById("wl-sync-box");
    const msg = document.getElementById("wl-sync-msg");
    if (box) box.classList.remove("hidden");
    if (msg) msg.textContent = "⏳ 스냅샷 반영 중… (약 1분 · 자동 확인 대기)";

    let attempt = 0;
    const poll = async () => {
      attempt += 1;
      try {
        const latestMeta = await fetchJson("data/meta.json", true);
        if (latestMeta?.generated_at && latestMeta.generated_at !== prevGeneratedAt) {
          if (msg) msg.textContent = `✅ 스냅샷 반영 완료 (${fmtKstTimeOnly(latestMeta.generated_at)} KST)`;
          await loadAllData(true);
          return;
        }
      } catch {
        /* ignore transient fetch error */
      }
      if (attempt < 2) {
        if (msg) msg.textContent = `⏳ 스냅샷 반영 확인 중… (${attempt}/2회 확인, 1분 후 재확인)`;
        wlEditor.pollTimer = setTimeout(poll, 60000);
      } else {
        if (msg) msg.textContent = "⏳ 아직 반영 전입니다. 잠시 뒤 상단 시각을 탭해 새로고침하세요.";
      }
    };
    wlEditor.pollTimer = setTimeout(poll, 60000);
  }

  async function saveWatchlistToGithub() {
    const pat = getStoredPat();
    if (!pat || !wlEditor.connected || !wlEditor.sha) {
      setWlFeedback("먼저 GitHub PAT를 연결 확인하세요.", "error");
      return;
    }
    if (wlEditor.draft.length > WL_MAX_CAP) {
      setWlFeedback(`감시 종목은 최대 ${WL_MAX_CAP}개까지만 저장할 수 있습니다.`, "error");
      return;
    }
    const diffs = computeWatchDiff(wlEditor.orig, wlEditor.draft);
    if (!diffs.length) {
      setWlFeedback("변경된 항목이 없습니다.", "info");
      return;
    }

    const saveBtn = document.getElementById("wl-save-gh-btn");
    if (saveBtn) saveBtn.disabled = true;
    setWlFeedback("GitHub에 watchlist.json 커밋 중…", "info");
    document.getElementById("wl-conflict-box")?.classList.add("hidden");

    const updatedAt = nowKstIso();
    const doc = {
      updated_at: updatedAt,
      watchlist: wlEditor.draft.map(sanitizeWatchItem),
    };
    const summaryText = diffs
      .slice(0, 3)
      .map((d) => d.short)
      .join(", ") + (diffs.length > 3 ? ` 외 ${diffs.length - 3}건` : "");

    try {
      const res = await fetch(GH_WL_API, {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${pat}`,
          Accept: "application/vnd.github+json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message: `feat(watchlist): 웹에서 종목 편집 (${summaryText})`,
          content: b64utf8(JSON.stringify(doc, null, 2) + "\n"),
          sha: wlEditor.sha,
          branch: "main",
        }),
      });
      if (res.status === 409) {
        document.getElementById("wl-conflict-box")?.classList.remove("hidden");
        setWlFeedback("409 충돌: 다른 커밋이 먼저 반영되었습니다. 아래에서 선택하세요.", "error");
        return;
      }
      if (res.status === 401 || res.status === 403) {
        throw new Error(`저장 권한 오류 (${res.status}) — Contents: Read and write 권한을 확인하세요.`);
      }
      if (!res.ok) throw new Error(`커밋 실패 (${res.status})`);

      const out = await res.json();
      wlEditor.sha = out.content?.sha || wlEditor.sha;
      wlEditor.updatedAt = updatedAt;
      wlEditor.orig = doc.watchlist.map((x) => ({ ...x }));
      wlEditor.draft = doc.watchlist.map((x) => ({ ...x }));
      const shaShort = out.commit?.sha ? out.commit.sha.slice(0, 7) : "";
      setWlFeedback(`✅ watchlist.json 커밋 완료${shaShort ? ` (${shaShort})` : ""} — 약 1분 뒤 스냅샷이 자동 갱신됩니다.`, "ok");
      renderWlEditorState();
      startSnapshotSyncPolling(state.meta?.generated_at || "");
    } catch (err) {
      setWlFeedback(err.message || "저장에 실패했습니다. 편집 내용은 유지됩니다.", "error");
    } finally {
      if (saveBtn) saveBtn.disabled = false;
    }
  }

  async function dispatchSnapshotWorkflow() {
    const pat = getStoredPat();
    if (!pat) {
      setWlFeedback("먼저 PAT를 연결하세요.", "info");
      return;
    }
    const msg = document.getElementById("wl-sync-msg");
    try {
      const res = await fetch(GH_DISPATCH_API, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${pat}`,
          Accept: "application/vnd.github+json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ ref: "main" }),
      });
      if (res.status === 204 || res.ok) {
        if (msg) msg.textContent = "🚀 스냅샷 워크플로 실행 요청됨 — 약 1분 뒤 자동 반영됩니다.";
        setWlFeedback("스냅샷 워크플로를 수동 트리거했습니다.", "ok");
      } else if (res.status === 403 || res.status === 404) {
        setWlFeedback("토큰에 Actions 권한이 없습니다. 자동 반영(1분)을 기다리세요.", "info");
      } else {
        setWlFeedback(`수동 실행 응답(${res.status}) — 자동 반영(1분)을 기다리세요.`, "info");
      }
    } catch {
      setWlFeedback("네트워크 오류로 수동 실행을 건너뛰었습니다. 자동 반영(1분)을 기다리세요.", "info");
    }
  }

  function openWatchlistModal(triggerEl) {
    const fallbackList = ((state.signalsDoc && state.signalsDoc.watchlist) || []).map(sanitizeWatchItem);
    if (!wlEditor.connected) {
      wlEditor.orig = fallbackList.map((x) => ({ ...x }));
      wlEditor.draft = fallbackList.map((x) => ({ ...x }));
    }
    resetWlForm();
    setWlFeedback("");
    document.getElementById("wl-conflict-box")?.classList.add("hidden");
    renderWlEditorState();
    openSheet("wl-manage-modal", triggerEl);

    const pat = getStoredPat();
    if (pat && !wlEditor.connected) {
      fetchWatchlistFromGithub(pat, false);
    }
  }

  function buildTelegramAddSentence() {
    const code = (document.getElementById("wlf-code")?.value || "035720").trim();
    const name = (document.getElementById("wlf-name")?.value || "카카오").trim();
    const buy1 = document.getElementById("wlf-buy1")?.value || "30400";
    const buy2 = document.getElementById("wlf-buy2")?.value || "29800";
    const tp = document.getElementById("wlf-tp-pct")?.value || "2.5";
    const sl = document.getElementById("wlf-sl-pct")?.value || "-2";
    const hold = document.getElementById("wlf-holding")?.checked ? "보유 중" : "보유 아님";
    return `관심종목 추가해줘 — ${code} ${name} / 1차 ${fmtNum(buy1)} / 2차 ${fmtNum(buy2)} / 익절 +${tp}% / 손절 ${sl}% / ${hold}`;
  }

  function buildTelegramDelSentence() {
    const code = (document.getElementById("wlf-code")?.value || wlEditor.draft[0]?.code || "042660").trim();
    const name = (document.getElementById("wlf-name")?.value || wlEditor.draft[0]?.name || "한화오션").trim();
    return `관심종목 삭제해줘 — ${code} ${name}`;
  }

  // ── 이벤트 바인딩 ────────────────────────────────────────────
  function bindEvents() {
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetTab = btn.dataset.tab;
        if (targetTab === "stocks" && state.activeTab === "stocks" && state.stockView === "detail") {
          backToStockList();
          return;
        }
        switchTab(targetTab, { push: true });
      });
    });

    document.getElementById("stock-back-btn")?.addEventListener("click", () => backToStockList());
    document.getElementById("m-prev-btn")?.addEventListener("click", () => stepSelectedStock(-1, true));
    document.getElementById("m-next-btn")?.addEventListener("click", () => stepSelectedStock(1, true));
    window.addEventListener("resize", updateTopbarHeightVar);

    const refreshEl = document.getElementById("updated-at");
    if (refreshEl) {
      refreshEl.addEventListener("click", () => loadAllData(true));
    }

    // Phase 6.1: 요약 탭 지수 시트 · AI 브리핑 접기 · 신호 점프 · 시트 닫기
    document.getElementById("indices-open-sheet")?.addEventListener("click", (e) => {
      openSheet("indices-sheet", e.currentTarget);
    });

    document.getElementById("ai-brief-more")?.addEventListener("click", (e) => {
      const txt = document.getElementById("ai-brief-text");
      if (!txt) return;
      const clamped = txt.classList.toggle("clamp-2");
      e.currentTarget.textContent = clamped ? "전문 보기 ▾" : "접기 ▴";
    });

    document.getElementById("breadth-jump")?.addEventListener("click", (e) => {
      jumpToStockFilter(e.currentTarget.dataset.jumpFilter || "buy");
    });

    document.getElementById("picks-open-stocks")?.addEventListener("click", () => {
      jumpToStockFilter("all");
    });

    // Phase 6.4: 관심종목 웹 편집 모달 바인딩
    document.getElementById("wl-manage-btn")?.addEventListener("click", (e) => {
      openWatchlistModal(e.currentTarget);
    });

    document.getElementById("wl-pat-check-btn")?.addEventListener("click", () => {
      const typed = (document.getElementById("wl-pat-input")?.value || "").trim();
      const pat = typed || getStoredPat();
      if (!pat) {
        setWlFeedback("PAT를 먼저 입력하세요.", "error");
        return;
      }
      fetchWatchlistFromGithub(pat, false);
    });

    document.getElementById("wl-pat-clear-btn")?.addEventListener("click", () => {
      setStoredPat("");
      wlEditor.connected = false;
      wlEditor.sha = null;
      const input = document.getElementById("wl-pat-input");
      if (input) input.value = "";
      setWlFeedback("브라우저에 저장된 PAT 연결을 해제했습니다.", "info");
      renderWlEditorState();
    });

    document.getElementById("wl-edit-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const res = readAndValidateWlForm();
      if (res.error) {
        setWlFeedback(res.error, "error");
        return;
      }
      const item = res.item;
      if (wlEditor.editIndex >= 0) {
        wlEditor.draft[wlEditor.editIndex] = item;
        setWlFeedback(`${item.name} 수정이 대기 목록에 반영되었습니다. [GitHub에 커밋·저장]을 누르세요.`, "ok");
      } else {
        if (wlEditor.draft.length >= WL_MAX_CAP) {
          setWlFeedback(`감시 종목은 최대 ${WL_MAX_CAP}개까지 등록할 수 있습니다.`, "error");
          return;
        }
        if (wlEditor.draft.some((x) => x.code.toUpperCase() === item.code.toUpperCase())) {
          setWlFeedback(`종목코드 ${item.code}는 이미 감시 목록에 있습니다.`, "error");
          return;
        }
        wlEditor.draft.push(item);
        setWlFeedback(`${item.name} 추가가 대기 목록에 반영되었습니다. [GitHub에 커밋·저장]을 누르세요.`, "ok");
      }
      resetWlForm();
      renderWlEditorState();
    });

    document.getElementById("wlf-cancel-edit")?.addEventListener("click", () => resetWlForm());
    document.getElementById("wl-save-gh-btn")?.addEventListener("click", () => saveWatchlistToGithub());
    document.getElementById("wl-discard-btn")?.addEventListener("click", () => {
      wlEditor.draft = wlEditor.orig.map((x) => ({ ...x }));
      resetWlForm();
      setWlFeedback("로컬 변경 내용을 되돌렸습니다.", "info");
      renderWlEditorState();
    });

    document.getElementById("wl-conflict-reload")?.addEventListener("click", () => {
      const pat = getStoredPat();
      if (pat) fetchWatchlistFromGithub(pat, false);
    });

    document.getElementById("wl-conflict-retry")?.addEventListener("click", async () => {
      const pat = getStoredPat();
      if (!pat) return;
      const ok = await fetchWatchlistFromGithub(pat, true);
      if (ok) await saveWatchlistToGithub();
    });

    document.getElementById("wl-dispatch-btn")?.addEventListener("click", () => dispatchSnapshotWorkflow());

    document.getElementById("wl-copy-tg-add")?.addEventListener("click", (e) => {
      copyTextFeedback(buildTelegramAddSentence(), e.currentTarget, "✅ 추가 문장 복사됨");
    });

    document.getElementById("wl-copy-tg-del")?.addEventListener("click", (e) => {
      copyTextFeedback(buildTelegramDelSentence(), e.currentTarget, "✅ 삭제 문장 복사됨");
    });

    // Phase 7.3.3: 추천 매수선 일괄 적용 모달 바인딩
    document.getElementById("wl-suggest-all-btn")?.addEventListener("click", (e) => {
      openSuggestLevelsModal(null, e.currentTarget);
    });
    document.getElementById("wl-suggest-apply-btn")?.addEventListener("click", () => {
      applySelectedSuggestedLevels();
    });
    document.getElementById("wl-suggest-pat-btn")?.addEventListener("click", (e) => {
      closeSheet("wl-suggest-modal");
      openWatchlistModal(e.currentTarget);
    });

    // Phase 7.1.7: 웹 모의 주문 모달 바인딩
    document.getElementById("detail-sim-buy-btn")?.addEventListener("click", (e) => {
      if (state.selectedTicker) openSimOrderModal(state.selectedTicker, "BUY", e.currentTarget);
    });

    document.querySelectorAll("#sim-order-action-group [data-ord-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        simOrderState.action = btn.dataset.ordAction;
        syncSimOrderActionUI();
      });
    });

    document.getElementById("ord-qty")?.addEventListener("input", updateSimOrderPreview);
    document.getElementById("ord-price")?.addEventListener("input", updateSimOrderPreview);

    document.getElementById("ord-sell-all-btn")?.addEventListener("click", () => {
      const qtyEl = document.getElementById("ord-qty");
      if (qtyEl) qtyEl.value = "0";
      updateSimOrderPreview();
    });

    document.getElementById("ord-open-pat-btn")?.addEventListener("click", (e) => {
      closeSheet("sim-order-modal");
      openWatchlistModal(e.currentTarget);
    });

    document.getElementById("sim-order-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const qtyRaw = Number(document.getElementById("ord-qty")?.value);
      const priceRaw = document.getElementById("ord-price")?.value?.trim();
      const note = document.getElementById("ord-note")?.value || "";
      if (!Number.isInteger(qtyRaw) || qtyRaw < 0) {
        setSimOrderFeedback("수량은 0 이상의 정수여야 합니다.", "error");
        return;
      }
      if (simOrderState.action === "BUY" && qtyRaw <= 0) {
        setSimOrderFeedback("매수 수량은 1 이상이어야 합니다.", "error");
        return;
      }
      let priceVal = null;
      if (priceRaw) {
        priceVal = Number(priceRaw);
        if (!Number.isFinite(priceVal) || priceVal <= 0) {
          setSimOrderFeedback("지정가는 0보다 큰 숫자여야 합니다.", "error");
          return;
        }
      }
      await submitSimOrder({
        action: simOrderState.action,
        code: simOrderState.code,
        name: simOrderState.name,
        qty: qtyRaw,
        price: priceVal,
        note,
      });
    });

    // Phase 6.5-b: Gemini API 키 모달 바인딩
    document.getElementById("gemini-key-save-btn")?.addEventListener("click", () => {
      const val = (document.getElementById("gemini-key-input")?.value || "").trim();
      const fb = document.getElementById("gemini-key-feedback");
      if (!val) {
        if (fb) {
          fb.className = "wl-feedback is-error";
          fb.textContent = "Gemini API 키를 입력하세요.";
        }
        return;
      }
      setStoredGeminiKey(val);
      renderGeminiKeyModalState();
      if (fb) {
        fb.className = "wl-feedback";
        fb.textContent = "✅ 키가 이 브라우저에 저장되었습니다.";
      }
      if (state.selectedTicker) renderStockDetail();
    });

    document.getElementById("gemini-key-clear-btn")?.addEventListener("click", () => {
      setStoredGeminiKey("");
      renderGeminiKeyModalState();
      const fb = document.getElementById("gemini-key-feedback");
      if (fb) {
        fb.className = "wl-feedback is-info";
        fb.textContent = "저장된 Gemini API 키를 삭제했습니다.";
      }
      if (state.selectedTicker) renderStockDetail();
    });

    document.querySelectorAll("[data-close-sheet]").forEach((btn) => {
      btn.addEventListener("click", () => closeSheet(btn.dataset.closeSheet));
    });

    document.querySelectorAll(".sheet-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) closeSheet(backdrop.id);
      });
    });

    // Watchlist filter/sort/expand
    document.querySelectorAll("#wl-filter-chips .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.wlFilter = chip.dataset.wlFilter;
        document.querySelectorAll("#wl-filter-chips .chip").forEach((c) => {
          const on = c.dataset.wlFilter === state.wlFilter;
          c.classList.toggle("active", on);
          c.setAttribute("aria-pressed", String(on));
        });
        renderWatchlistSection();
      });
    });

    const wlSortEl = document.getElementById("wl-sort");
    if (wlSortEl) {
      wlSortEl.addEventListener("change", (e) => {
        state.wlSort = e.target.value;
        renderWatchlistSection();
      });
    }

    const wlMoreBtn = document.getElementById("wl-toggle-more");
    if (wlMoreBtn) {
      wlMoreBtn.addEventListener("click", () => {
        state.wlExpanded = !state.wlExpanded;
        renderWatchlistSection();
      });
    }

    // Sector market & timeframe
    document.querySelectorAll("[data-sector-mkt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.sectorMarket = btn.dataset.sectorMkt;
        document.querySelectorAll("[data-sector-mkt]").forEach((b) =>
          b.classList.toggle("active", b.dataset.sectorMkt === state.sectorMarket)
        );
        renderSectorHeatmap();
      });
    });

    document.querySelectorAll("[data-sector-tf]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.sectorTf = btn.dataset.sectorTf;
        document.querySelectorAll("[data-sector-tf]").forEach((b) =>
          b.classList.toggle("active", b.dataset.sectorTf === state.sectorTf)
        );
        renderSectorHeatmap();
      });
    });

    // Stock tab filters & controls
    document.getElementById("stock-search").addEventListener("input", (e) => {
      state.search = e.target.value;
      renderStockList();
    });

    document.querySelectorAll("#stock-filter-chips .chip[data-filter]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const key = chip.dataset.filter;
        if (!key) return;
        state.filter = key;
        syncStockFilterChips();
        renderStockList();
      });
    });

    document.getElementById("stock-filter-more-btn")?.addEventListener("click", (e) => {
      syncStockFilterChips();
      openSheet("stock-filter-sheet", e.currentTarget);
    });

    document.querySelectorAll("#stock-filter-sheet-grid [data-extra-filter]").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.filter = chip.dataset.extraFilter;
        syncStockFilterChips();
        closeSheet("stock-filter-sheet");
        renderStockList();
      });
    });

    ["wl-pin-fav-btn", "stock-pin-fav-btn"].forEach((id) => {
      document.getElementById(id)?.addEventListener("click", () => {
        state.favFirst = !state.favFirst;
        syncPinFavButtons();
        renderWatchlistSection();
        renderStockList();
      });
    });

    document.getElementById("stock-sort").addEventListener("change", (e) => {
      state.sort = e.target.value;
      renderStockList();
    });

    document.getElementById("prev-stock-btn").addEventListener("click", () => stepSelectedStock(-1));
    document.getElementById("next-stock-btn").addEventListener("click", () => stepSelectedStock(1));

    document.getElementById("fav-toggle-btn").addEventListener("click", () => {
      if (!state.selectedTicker) return;
      if (state.favorites.has(state.selectedTicker)) {
        state.favorites.delete(state.selectedTicker);
      } else {
        state.favorites.add(state.selectedTicker);
      }
      saveFavorites();
      renderStockList();
      renderStockDetail();
    });

    document.querySelectorAll("#range-group .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.rangeDays = Number(btn.dataset.days);
        document.querySelectorAll("#range-group .seg-btn").forEach((b) =>
          b.classList.toggle("active", Number(b.dataset.days) === state.rangeDays)
        );
        renderStockDetail();
      });
    });

    document.querySelectorAll("#subchart-group .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.subChart = btn.dataset.sub;
        document.querySelectorAll("#subchart-group .seg-btn").forEach((b) =>
          b.classList.toggle("active", b.dataset.sub === state.subChart)
        );
        renderStockDetail();
      });
    });

    document.getElementById("chart-legend-btn")?.addEventListener("click", (e) => {
      state.showLegend = !state.showLegend;
      e.currentTarget.classList.toggle("active", state.showLegend);
      e.currentTarget.setAttribute("aria-pressed", String(state.showLegend));
      renderStockDetail();
    });

    document.getElementById("chk-bb").addEventListener("change", (e) => {
      state.showBB = e.target.checked;
      renderStockDetail();
    });

    document.getElementById("chk-ma").addEventListener("change", (e) => {
      state.showMA = e.target.checked;
      renderStockDetail();
    });

    document.getElementById("chk-levels").addEventListener("change", (e) => {
      state.showLevels = e.target.checked;
      renderStockDetail();
    });

    document.getElementById("mc-details").addEventListener("toggle", (e) => {
      if (e.target.open && state.selectedTicker) {
        const sig = findSignal(state.selectedTicker);
        if (sig) runMonteCarlo(sig);
      }
    });

    document.getElementById("mc-run-btn").addEventListener("click", () => {
      const sig = findSignal(state.selectedTicker);
      if (sig) runMonteCarlo(sig);
    });

    // Sim subnav & trade filter
    document.querySelectorAll("#sim-subnav [data-sim-sub]").forEach((btn) => {
      btn.addEventListener("click", () => switchSimSub(btn.dataset.simSub));
    });

    document.querySelectorAll("#sim-eq-range [data-eq-days]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.simEqDays = Number(btn.dataset.eqDays);
        document.querySelectorAll("#sim-eq-range [data-eq-days]").forEach((b) =>
          b.classList.toggle("active", Number(b.dataset.eqDays) === state.simEqDays)
        );
        renderSimCharts();
      });
    });

    document.getElementById("sim-eq-mode-btn")?.addEventListener("click", (e) => {
      state.simEqMode = state.simEqMode === "pct" ? "krw" : "pct";
      const isPct = state.simEqMode === "pct";
      e.currentTarget.classList.toggle("active", isPct);
      e.currentTarget.setAttribute("aria-pressed", String(isPct));
      e.currentTarget.textContent = isPct ? "금액 보기" : "수익률 보기";
      renderSimCharts();
    });

    document.querySelectorAll("#sim-trade-filter .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.simTradeFilter = btn.dataset.tradeFilter;
        state.simTradesLimit = 20;
        document.querySelectorAll("#sim-trade-filter .seg-btn").forEach((b) =>
          b.classList.toggle("active", b.dataset.tradeFilter === state.simTradeFilter)
        );
        renderSimTrades();
      });
    });

    document.getElementById("sim-trades-more-btn")?.addEventListener("click", () => {
      state.simTradesLimit = Math.min(60, state.simTradesLimit + 20);
      renderSimTrades();
    });

    // Hash / history navigation & keyboard shortcuts
    window.addEventListener("popstate", () => {
      if (!applyHashFromLocation()) {
        switchTab("market", { updateHash: false });
      }
    });
    window.addEventListener("hashchange", () => applyHashFromLocation());

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        document.querySelectorAll(".sheet-backdrop:not(.hidden)").forEach((el) => closeSheet(el.id));
        return;
      }
      const tag = (e.target && e.target.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.key === "/") {
        e.preventDefault();
        if (state.activeTab !== "stocks") switchTab("stocks");
        const input = document.getElementById("stock-search");
        if (input) input.focus();
      } else if (e.key === "1") {
        switchTab("market");
      } else if (e.key === "2") {
        switchTab("watch");
      } else if (e.key === "3") {
        switchTab("stocks");
      } else if (e.key === "4") {
        switchTab("sim");
      } else if (state.activeTab === "stocks" && e.key === "ArrowDown") {
        e.preventDefault();
        stepSelectedStock(1);
      } else if (state.activeTab === "stocks" && e.key === "ArrowUp") {
        e.preventDefault();
        stepSelectedStock(-1);
      }
    });
  }

  // ── 초기 데이터 로드 ─────────────────────────────────────────
  async function fetchJson(path, forceBust = false) {
    const bust = forceBust ? Date.now() : Math.floor(Date.now() / 60000);
    const res = await fetch(`${path}?v=${bust}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`${path} (${res.status})`);
    return res.json();
  }

  async function fetchOptionalJson(path, forceBust = false) {
    try {
      return await fetchJson(path, forceBust);
    } catch {
      return null;
    }
  }

  function renderOptionalCards(aiBrief) {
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
        const metaLabel = aiBrief.provider
          ? `${aiBrief.provider.toUpperCase()} · ${fmtKstDateTime(aiBrief.generated_at).replace(/^업데이트\s*/, "")}`
          : fmtKstDateTime(aiBrief.generated_at).replace(/^업데이트\s*/, "");
        metaEl.textContent = metaLabel;
      }
    }
  }

  async function loadAllData(forceBust = false) {
    const updatedEl = document.getElementById("updated-at");
    const errBox = document.getElementById("load-error");
    if (updatedEl) {
      updatedEl.classList.add("loading");
      if (forceBust) updatedEl.textContent = "↻ 불러오는 중…";
    }

    try {
      const [meta, market, signalsDoc, chartsDoc, sim, simHistory, aiBrief, stockAiBriefs, simPickle, exactBt, backtestStrategies, scoreModel, simOrdersLog] = await Promise.all([
        fetchJson("data/meta.json", forceBust),
        fetchJson("data/market.json", forceBust),
        fetchJson("data/signals.json", forceBust),
        fetchJson("data/charts.json", forceBust),
        fetchJson("data/sim.json", forceBust),
        fetchOptionalJson("data/sim_history.json", forceBust),
        fetchOptionalJson("data/ai_brief.json", forceBust),
        fetchOptionalJson("data/stock_ai_briefs.json", forceBust),
        fetchOptionalJson("data/sim_pickle.json", forceBust),
        fetchOptionalJson("backtest/latest.json", forceBust),
        fetchOptionalJson("data/backtest_strategies.json", forceBust),
        fetchOptionalJson("data/score_model.json", forceBust),
        fetchOptionalJson(GH_ORDERS_LOG, forceBust),
      ]);

      state.meta = meta;
      state.market = market;
      state.signalsDoc = signalsDoc;
      state.chartsDoc = chartsDoc;
      state.sim = sim;
      state.simHistory = simHistory;
      state.stockAiBriefs = stockAiBriefs;
      state.simPickle = simPickle;
      state.exactBacktest = exactBt;
      state.backtestStrategies = backtestStrategies;
      state.scoreModel = scoreModel;
      state.simOrdersLog = simOrdersLog;

      if (errBox) errBox.classList.add("hidden");
      updateTopbarFreshness(meta.generated_at);
      syncPinFavButtons();
      syncStockFilterChips();

      if (!state.selectedTicker || !findSignal(state.selectedTicker)) {
        const firstWl = signalsDoc.watchlist?.[0]?.ticker;
        state.selectedTicker = firstWl || signalsDoc.signals?.[0]?.ticker || null;
      }

      renderOptionalCards(aiBrief);
      renderBriefTab();
      renderWatchTab();
      renderStockList();
      renderStockDetail();
      renderSimTab();

      if (!forceBust) applyHashFromLocation();
    } catch (err) {
      if (errBox) {
        errBox.classList.remove("hidden");
        errBox.textContent = `스냅샷 데이터를 불러오지 못했습니다 (${err.message}). scripts/build_snapshot.py 실행 후 다시 시도해 주세요.`;
      }
      if (updatedEl) updatedEl.textContent = "↻ 스냅샷 다시 불러오기";
    } finally {
      if (updatedEl) updatedEl.classList.remove("loading");
    }
  }

  async function init() {
    updateTopbarHeightVar();
    bindEvents();
    await loadAllData(false);
    updateTopbarHeightVar();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
