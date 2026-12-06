import { DEFAULT_SIM_SETTINGS, FAV_KEY, GEMINI_KEY_STORAGE, GH_PAT_KEY, SIM_SETTINGS_KEY } from "./constants.js";

// 앱 전역 상태 및 콜백 레지스트리 (순환 import 방지용)
export const appActions = {};

export function loadFavorites() {
  try {
    const raw = localStorage.getItem(FAV_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(arr) ? arr : []);
  } catch {
    return new Set();
  }
}

export function saveFavorites() {
  try {
    localStorage.setItem(FAV_KEY, JSON.stringify([...state.favorites]));
  } catch {
    /* ignore storage errors */
  }
}

export function loadSimSettings() {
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

export function saveSimSettings() {
  try {
    localStorage.setItem(SIM_SETTINGS_KEY, JSON.stringify(state.simSettings));
  } catch {
    /* ignore */
  }
}

export const state = {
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
  marketFilter: "ALL",
  listLimit: 40,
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

export function findSignal(ticker) {
  const list = (state.signalsDoc && state.signalsDoc.signals) || [];
  return list.find((s) => s.ticker === ticker) || null;
}

export function getWatchlistMap() {
  const map = new Map();
  ((state.signalsDoc && state.signalsDoc.watchlist) || []).forEach((w) => {
    map.set(String(w.code), w);
  });
  return map;
}

export function getStoredPat() {
  try {
    return (localStorage.getItem(GH_PAT_KEY) || "").trim();
  } catch {
    return "";
  }
}

export function setStoredPat(pat) {
  try {
    if (pat) localStorage.setItem(GH_PAT_KEY, pat.trim());
    else localStorage.removeItem(GH_PAT_KEY);
  } catch {
    /* ignore */
  }
}

export function maskPat(pat) {
  if (!pat) return "";
  const prefix = pat.startsWith("github_pat_") ? "github_pat_" : pat.startsWith("ghp_") ? "ghp_" : pat.slice(0, 4);
  const tail = pat.length > 8 ? pat.slice(-4) : "";
  return `${prefix}••••${tail}`;
}

export function getStoredGeminiKey() {
  try {
    return (localStorage.getItem(GEMINI_KEY_STORAGE) || "").trim();
  } catch {
    return "";
  }
}

export function setStoredGeminiKey(key) {
  try {
    if (key) localStorage.setItem(GEMINI_KEY_STORAGE, key.trim());
    else localStorage.removeItem(GEMINI_KEY_STORAGE);
  } catch {
    /* ignore */
  }
}

export function maskGeminiKey(key) {
  if (!key) return "";
  if (key.length <= 8) return "••••";
  return `${key.slice(0, 4)}••••${key.slice(-4)}`;
}
