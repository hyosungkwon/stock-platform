import { EXTRA_FILTER_LABELS } from "./constants.js";
import { appActions, findSignal, state } from "./state.js";
import { evaluateFreshness, fmtFreshStamp, fmtKstDateTime, fmtKstStampFull, fmtMarketPhase, fmtNextRefreshTimeOnly, fmtRelativeTime, lastUsCloseLabel } from "./utils.js";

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
  const target =
    state.activeTab === "stocks" && state.stockView === "detail" && state.selectedTicker
      ? `#stocks/${encodeURIComponent(state.selectedTicker)}`
      : `#${state.activeTab}`;
  if (window.location.hash !== target) {
    if (push) history.pushState(null, "", target);
    else history.replaceState(null, "", target);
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

export function switchTab(tab, opts = {}) {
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
  const snapshotLabel = phase === "live" ? "장중 스냅샷" : isAfterClose ? "마감 스냅샷" : "정산 스냅샷";
  const usClose = lastUsCloseLabel(iso);
  const usPart = usClose ? ` · 미국 ${usClose} 종가(ET)` : "";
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
  const { phase, ageMin, isStaleLive, isAfterClose } = fresh;
  const rel = fmtRelativeTime(iso);
  const baseDt = fmtKstDateTime(iso).replace(/^업데이트\s*/, "").replace(/\s*KST$/, "");
  el.title = `기준 ${baseDt} KST${rel ? ` · ${rel}` : ""} · 탭하여 최신 스냅샷 다시 불러오기`;
  updateDataNote(iso, phase, isAfterClose);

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
