import { createMySim, normalizeMySim, normalizePersonalItems } from "./personal_core.js";
import { DEFAULT_SIM_SETTINGS, FAV_KEY, GEMINI_KEY_STORAGE, GH_PAT_KEY, MY_BOT_KEY, MY_SIM_KEY, PERSONAL_WL_KEY, SIM_MODE_KEY, SIM_SETTINGS_KEY } from "./constants.js";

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
  future2035Doc: null,
  chartsDoc: null,
  sim: null,
  simHistory: null,
  simJournal: null,
  risk: null,
  montecarlo: null,
  rsi2Signals: null,
  rsi2Backtest: null,
  signalPerf: null,
  compareTickers: [],
  activeTab: "market",
  simSubTab: "summary",
  simEqDays: 65,
  simEqMode: "krw",
  simTradesLimit: 5, // P1: 거래내역 5건 + 더보기
  simSettings: loadSimSettings(),
  backtestStrategies: null,
  buylineBacktest: null,
  scoreModel: null,
  stockAiBriefs: null,
  aiDebate: null,
  alertsEvents: null,
  dartDisclosures: null,
  investorFlow: null,
  alertsLoaded: false,
  simOrdersLog: null,
  sectorMarket: "us",
  sectorTf: "d1",
  picksMarket: "KR", // P1: 지금 살 만한 후보 시장 토글(국내 기본)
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
  // Phase 11 — 방문자 개인화
  personalWatchlist: loadPersonalWatchlist(),
  defaultWatchlist: null,
  mySim: loadMySim(),
  botConfig: loadBotConfig(),
  simMode: loadSimMode(),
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

// ── Phase 11: 개인 관심종목 · 내 모의투자 · 봇 설정 (localStorage 전용) ──

function readJson(key) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function writeJson(key, value) {
  try {
    if (value === null || value === undefined) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

/** null = 아직 맞춤 목록을 만들지 않음(서버 watchlist.json 기본 시드 사용). */
export function loadPersonalWatchlist() {
  const raw = readJson(PERSONAL_WL_KEY);
  if (!raw) return null;
  const items = normalizePersonalItems(Array.isArray(raw) ? raw : raw.items);
  return items;
}

export function savePersonalWatchlist(items) {
  const saved = writeJson(PERSONAL_WL_KEY, { updated_at: new Date().toISOString(), items: normalizePersonalItems(items) });
  state.personalWatchlist = normalizePersonalItems(items);
  return saved;
}

export function clearPersonalWatchlist() {
  try {
    localStorage.removeItem(PERSONAL_WL_KEY);
  } catch {
    /* ignore */
  }
  state.personalWatchlist = null;
}

export function loadMySim() {
  const raw = readJson(MY_SIM_KEY);
  return raw ? normalizeMySim(raw) : createMySim();
}

export function saveMySim(account) {
  const saved = writeJson(MY_SIM_KEY, normalizeMySim(account));
  state.mySim = normalizeMySim(account);
  return saved;
}

export function loadBotConfig() {
  const raw = readJson(MY_BOT_KEY);
  if (!raw || typeof raw !== "object") return { token: "", chatId: "" };
  return { token: String(raw.token || ""), chatId: String(raw.chatId || raw.chat_id || "") };
}

export function saveBotConfig(cfg) {
  const next = { token: String(cfg?.token || "").trim(), chatId: String(cfg?.chatId || "").trim() };
  writeJson(MY_BOT_KEY, next.token || next.chatId ? next : null);
  state.botConfig = next;
  return next;
}

export function loadSimMode() {
  try {
    return localStorage.getItem(SIM_MODE_KEY) === "mine" ? "mine" : "official";
  } catch {
    return "official";
  }
}

export function saveSimMode(mode) {
  try {
    localStorage.setItem(SIM_MODE_KEY, mode === "mine" ? "mine" : "official");
  } catch {
    /* ignore */
  }
  state.simMode = mode === "mine" ? "mine" : "official";
}
