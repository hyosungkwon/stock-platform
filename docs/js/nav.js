import { EXTRA_FILTER_LABELS, FUTURE_2035_CHIP_LABEL, FUTURE_2035_FILTER } from "./constants.js";
import { appActions, findSignal, state } from "./state.js";
import {
  closeSheet,
  evaluateFreshness,
  fmtFreshStamp,
  fmtKstDateTime,
  fmtKstStampFull,
  fmtMarketPhase,
  fmtNextRefreshTimeOnly,
  fmtRelativeTime,
  getTopOpenSheetId,
  lastUsCloseLabel,
  snapshotTradingInfo,
  shouldIgnorePopstate,
} from "./utils.js";
import { fmtMonthDayWeekday } from "./krx_holidays.js";

const VALID_TABS = ["market", "watch", "stocks", "sim"];
const BACK_DEBOUNCE_MS = 250;
const EXIT_WINDOW_MS = 2000;
const EXIT_TOAST_TEXT = "한 번 더 누르면 나갑니다";

let _guardInitialized = false;
let _lastBackActionAt = 0;
let _lastExitPromptAt = 0;
let _lastPopHandledAt = 0;
let _exitToastTimer = null;

export function hideExitToast() {
  if (_exitToastTimer) {
    clearTimeout(_exitToastTimer);
    _exitToastTimer = null;
  }
  const el = document.getElementById("back-exit-toast");
  if (el) el.classList.remove("visible");
}

export function showExitToast(message = EXIT_TOAST_TEXT, durationMs = EXIT_WINDOW_MS) {
  let el = document.getElementById("back-exit-toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "back-exit-toast";
    el.className = "back-exit-toast";
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    document.body.appendChild(el);
  }
  el.textContent = message;
  void el.offsetWidth;
  el.classList.add("visible");
  if (_exitToastTimer) clearTimeout(_exitToastTimer);
  _exitToastTimer = setTimeout(() => {
    el.classList.remove("visible");
    _exitToastTimer = null;
  }, durationMs);
}

function currentCanonicalHash() {
  return state.activeTab === "stocks" && state.stockView === "detail" && state.selectedTicker
    ? `#stocks/${encodeURIComponent(state.selectedTicker)}`
    : `#${state.activeTab}`;
}

function parseHashLocation() {
  const raw = (window.location.hash || "").replace(/^#/, "");
  if (!raw) return null;
  const [tab, param] = raw.split("/");
  if (!VALID_TABS.includes(tab)) return null;
  return {
    tab,
    ticker: tab === "stocks" && param ? decodeURIComponent(param) : null,
  };
}

export function initBackNavGuard() {
  if (_guardInitialized) return;
  _guardInitialized = true;
  if (typeof window === "undefined" || !window.history) return;
  const st = window.history.state;
  if (st && st.__backGuard) {
    if (st.__sheetId) {
      history.replaceState({ __backGuard: true, tab: state.activeTab }, "", window.location.href);
    }
    return;
  }
  if (!st || !st.__backBase) {
    history.replaceState({ __backBase: true }, "", window.location.href);
  }
  history.pushState({ __backGuard: true, tab: state.activeTab }, "", window.location.href);
}

export function handlePopState(event) {
  if (shouldIgnorePopstate()) return;

  const now = Date.now();
  _lastPopHandledAt = now;

  const topSheet = getTopOpenSheetId();
  const isBaseEntry = Boolean(event?.state?.__backBase);
  const hashTarget = parseHashLocation();
  const isMainInitial =
    !topSheet &&
    state.activeTab === "market" &&
    (!hashTarget || hashTarget.tab === "market");

  if (isMainInitial && isBaseEntry && _lastExitPromptAt > 0 && now - _lastExitPromptAt < EXIT_WINDOW_MS) {
    _lastExitPromptAt = 0;
    hideExitToast();
    history.back();
    return;
  }

  if (now - _lastBackActionAt < BACK_DEBOUNCE_MS) {
    if (topSheet) {
      history.pushState({ __backGuard: true, __sheetId: topSheet }, "", window.location.href);
    } else if (isBaseEntry) {
      history.pushState({ __backGuard: true, tab: state.activeTab }, "", window.location.href);
    } else {
      const curHash = currentCanonicalHash();
      if ((window.location.hash || "#market") !== curHash) {
        history.pushState({ __backGuard: true, tab: state.activeTab }, "", curHash);
      }
    }
    return;
  }

  // (1) 열려 있는 모달·바텀시트가 있으면 맨 위 1개만 닫는다
  if (topSheet) {
    _lastBackActionAt = now;
    _lastExitPromptAt = 0;
    hideExitToast();
    closeSheet(topSheet, { fromPopstate: true });
    if (isBaseEntry) {
      history.pushState({ __backGuard: true, tab: state.activeTab }, "", window.location.href);
    }
    return;
  }

  // (2) 서브 화면·다른 탭·상세 화면에서 이전 화면 또는 기본 탭(market)으로 복귀
  const targetTab = hashTarget ? hashTarget.tab : "market";
  const targetDetail = Boolean(hashTarget && hashTarget.tab === "stocks" && hashTarget.ticker);
  const currentIsDetail = state.activeTab === "stocks" && state.stockView === "detail";
  const viewChanged =
    targetTab !== state.activeTab ||
    (state.activeTab === "stocks" &&
      (targetDetail !== currentIsDetail || (targetDetail && hashTarget.ticker !== state.selectedTicker)));

  if (viewChanged && !isBaseEntry) {
    _lastBackActionAt = now;
    _lastExitPromptAt = 0;
    hideExitToast();
    if (!applyHashFromLocation()) {
      switchTab("market", { updateHash: false });
    }
    return;
  }

  if (state.activeTab === "stocks" && state.stockView === "detail") {
    _lastBackActionAt = now;
    _lastExitPromptAt = 0;
    hideExitToast();
    backToStockList({ updateHash: false });
    if (isBaseEntry) {
      history.replaceState({ __backBase: true }, "", "#stocks");
    }
    history.pushState({ __backGuard: true, tab: "stocks" }, "", "#stocks");
    return;
  }

  if (state.activeTab !== "market") {
    _lastBackActionAt = now;
    _lastExitPromptAt = 0;
    hideExitToast();
    switchTab("market", { updateHash: false });
    if (isBaseEntry) {
      history.replaceState({ __backBase: true }, "", "#market");
    }
    history.pushState({ __backGuard: true, tab: "market" }, "", "#market");
    return;
  }

  // (3) 메인 화면 초기 상태: 이탈 방지 토스트 1회 표시 후 가드 재장착
  _lastExitPromptAt = now;
  showExitToast(EXIT_TOAST_TEXT, EXIT_WINDOW_MS);
  if (isBaseEntry || !event?.state?.__backGuard) {
    history.pushState({ __backGuard: true, tab: "market" }, "", window.location.href);
  }
}

export function handleHashChange() {
  if (Date.now() - _lastPopHandledAt < 50) return;
  applyHashFromLocation();
}

export function updateTopbarHeightVar() {
  const topbar = document.querySelector(".topbar");
  if (topbar) {
    document.documentElement.style.setProperty("--topbar-h", `${topbar.offsetHeight}px`);
  }
}

export function setStockView(view) {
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

export function syncHash(push = false) {
  const target = currentCanonicalHash();
  const current = window.location.hash || "#market";
  if (current !== target) {
    if (push) {
      history.pushState({ __backGuard: true, tab: state.activeTab }, "", target);
    } else {
      const nextState =
        history.state && typeof history.state === "object"
          ? { ...history.state, tab: state.activeTab }
          : { __backGuard: true, tab: state.activeTab };
      history.replaceState(nextState, "", target);
    }
  }
}

export function backToStockList(opts = {}) {
  setStockView("list");
  appActions.renderStockList();
  if (opts.updateHash !== false) syncHash(false);
  requestAnimationFrame(() => {
    window.scrollTo({ top: state.listScrollTop || 0, behavior: "auto" });
  });
}

export function applyHashFromLocation() {
  const parsed = parseHashLocation();
  if (!parsed) return false;
  const { tab, ticker } = parsed;
  if (tab === "stocks") {
    if (ticker && findSignal(ticker)) {
      openTicker(ticker, { push: false });
      return true;
    }
    switchTab("stocks", { updateHash: false, scroll: false });
    backToStockList({ updateHash: false });
    return true;
  }
  switchTab(tab, { updateHash: false });
  return true;
}

export function switchTab(tab, opts = {}) {
  state.activeTab = tab;
  if (opts.push) {
    _lastExitPromptAt = 0;
    hideExitToast();
  }
  document.querySelectorAll(".tab-panel").forEach((el) => {
    el.classList.toggle("active", el.id === `tab-${tab}`);
  });
  document.querySelectorAll("[data-tab]").forEach((btn) => {
    const isAct = btn.dataset.tab === tab;
    btn.classList.toggle("active", isAct);
    btn.setAttribute("aria-selected", String(isAct));
  });
  if (tab === "watch") {
    appActions.renderWatchTab();
  } else if (tab === "stocks") {
    if (!state.selectedTicker) setStockView("list");
    else if (state.selectedTicker) appActions.renderStockDetail();
  } else if (tab === "sim") {
    appActions.renderSimTab();
  }
  if (opts.updateHash !== false) syncHash(!!opts.push);
  if (opts.scroll !== false) window.scrollTo({ top: 0, behavior: "instant" });
}

export function openTicker(ticker, opts = {}) {
  state.selectedTicker = ticker;
  if (opts.push !== false) {
    _lastExitPromptAt = 0;
    hideExitToast();
  }
  setStockView("detail");
  switchTab("stocks", { updateHash: false, scroll: false });
  appActions.renderStockList();
  appActions.renderStockDetail();
  window.scrollTo({ top: 0, behavior: "auto" });
  if (opts.push !== false) syncHash(true);
  else syncHash(false);
}

export function syncStockFilterChips() {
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

/** 「미래 산업 2035」 필터가 켜졌을 때 보여 줄 한 줄 안내(페이로드 note 우선). */
export function future2035NoteText() {
  const doc = state.future2035Doc;
  if (!doc) return "";
  if (typeof doc.note === "string" && doc.note.trim()) return doc.note.trim();
  const tickers = Array.isArray(doc.tickers) ? doc.tickers : [];
  const pending = Array.isArray(doc.pending) ? doc.pending : [];
  const active = Number(doc.counts?.active ?? tickers.length);
  const total = Number(doc.counts?.total ?? active + pending.length);
  if (pending.length) {
    const p = pending[0];
    if (pending.length === 1) {
      return `일본 ${p.symbol || p.code}(${p.name_ko || ""})는 엔화 표시 지원 전 1종 제외 ·\u00a0${active}/${total}\u00a0표시`;
    }
    return `엔화 표시 지원 전 ${pending.length}종 제외 ·\u00a0${active}/${total}\u00a0표시`;
  }
  return `미래 산업 2035 후보 ${active}종목`;
}

/** docs/data/future_2035.json 유무에 따라 칩을 보이거나 숨기고, 상태를 동기화한다. */
export function syncFuture2035Chip() {
  const doc = state.future2035Doc;
  const ok = Boolean(doc && Array.isArray(doc.tickers) && doc.tickers.length);
  const chip = document.getElementById("stock-future-chip");
  if (chip) {
    chip.classList.toggle("hidden", !ok);
    if (ok) {
      chip.textContent = FUTURE_2035_CHIP_LABEL;
      chip.dataset.filter = FUTURE_2035_FILTER;
    }
  }
  if (!ok && state.filter === FUTURE_2035_FILTER) state.filter = "all";
  const note = document.getElementById("stock-future-note");
  if (note) {
    const on = ok && state.filter === FUTURE_2035_FILTER;
    note.classList.toggle("hidden", !on);
    note.textContent = on ? future2035NoteText() : "";
  }
  syncStockFilterChips();
}

export function pinPriority(ticker, holding) {
  if (!state.favFirst) return 0;
  if (state.favorites.has(ticker)) return 0;
  if (holding === true) return 1;
  return 2;
}

export function syncPinFavButtons() {
  ["wl-pin-fav-btn", "stock-pin-fav-btn"].forEach((id) => {
    const btn = document.getElementById(id);
    if (!btn) return;
    btn.classList.toggle("active", state.favFirst);
    btn.setAttribute("aria-pressed", String(state.favFirst));
  });
}

// 데이터 출처·지연 안내(P0-2): 가격은 Yahoo Finance(yfinance) 수집값이라 지연·오류가 있을 수 있고,
// 국내는 KRX 정규장 종가, 미국은 전일(ET) 종가 기준이다. 기준 날짜·시각과 함께 항상 보여 준다.
const DATA_SOURCE_NOTE = "가격 출처 Yahoo Finance(지연·오류 가능) · 국내 KRX 종가 · 투자 권유 아님";

function updateDataNote(iso, phase, isAfterClose) {
  const el = document.getElementById("data-source-note");
  if (!el) return;
  if (!iso) {
    el.textContent = `기준 시각 확인 중 · ${DATA_SOURCE_NOTE}`;
    return;
  }
  const info = snapshotTradingInfo(iso);
  const usClose = lastUsCloseLabel(iso);
  const usPart = usClose ? ` · 미국 ${usClose} 종가(ET)` : "";
  if (info && info.isHoliday) {
    // KRX 휴장일에는 가격이 최근 거래일 종가 그대로다 — "마감 스냅샷"으로 적으면 오해를 만든다(P1).
    el.textContent = `기준 ${fmtMonthDayWeekday(info.asOfDate)} 종가 · 휴장일 스냅샷(${fmtKstStampFull(iso)})${usPart} · ${DATA_SOURCE_NOTE}`;
    return;
  }
  const snapshotLabel = phase === "live" ? "장중 스냅샷" : isAfterClose ? "마감 스냅샷" : "정산 스냅샷";
  el.textContent = `기준 ${fmtKstStampFull(iso)} ${snapshotLabel}${usPart} · ${DATA_SOURCE_NOTE}`;
}

export function updateTopbarFreshness(iso) {
  const el = document.getElementById("updated-at");
  if (!el) return;
  if (!iso) {
    el.classList.remove("stale");
    el.textContent = "↻ 스냅샷 다시 불러오기";
    updateDataNote(null);
    return;
  }
  const fresh = evaluateFreshness(iso);
  const { phase, ageMin, isStaleLive, isAfterClose, isHolidaySnapshot, asOfDate } = fresh;
  const rel = fmtRelativeTime(iso);
  const baseDt = fmtKstDateTime(iso).replace(/^업데이트\s*/, "").replace(/\s*KST$/, "");
  el.title = `기준 ${baseDt} KST${rel ? ` · ${rel}` : ""} · 탭하여 최신 스냅샷 다시 불러오기`;
  updateDataNote(iso, phase, isAfterClose);

  if (isHolidaySnapshot) {
    // 휴장일 스냅샷: 헤더에도 "휴장일 (최근 거래일 종가 기준)"을 그대로 적는다.
    el.classList.remove("stale");
    el.textContent = `🕒 휴장일 · ${fmtMonthDayWeekday(asOfDate)} 종가 기준`;
    return;
  }

  if (phase === "live") {
    el.classList.toggle("stale", isStaleLive);
    el.textContent = isStaleLive
      ? `🕒 ${fmtFreshStamp(iso)} · ${fresh.label}`
      : `🕒 ${fmtFreshStamp(iso)} · 다음 ${fmtNextRefreshTimeOnly()}`;
    return;
  }

  // 장외(장 시작 전·장 마감·주말): 마감 후 갱신 또는 마지막 정산 시각과 상태를 함께 보여 준다.
  el.classList.remove("stale");
  if (isAfterClose) {
    el.textContent = `🕒 ${fmtFreshStamp(iso)} · ${fresh.label}`;
    return;
  }
  const ageTxt = rel && Number.isFinite(ageMin) && ageMin >= 180 ? ` · ${rel}` : "";
  el.textContent = `🕒 ${fmtFreshStamp(iso)} · ${fmtMarketPhase()}${ageTxt}`;
}

export function jumpToStockFilter(filterKey) {
  state.filter = filterKey;
  state.search = "";
  const searchEl = document.getElementById("stock-search");
  if (searchEl) searchEl.value = "";
  syncStockFilterChips();
  const items = appActions.getFilteredSignals();
  if (items.length && !items.some((s) => s.ticker === state.selectedTicker)) {
    state.selectedTicker = items[0].ticker;
  }
  setStockView("list");
  switchTab("stocks", { push: true });
  appActions.renderStockList();
  appActions.renderStockDetail();
}
