// 지연 로딩(lazy load) 헬퍼 — 유니버스 확장 이후의 초기 로딩 절감.
// signals.json(목록)에는 가벼운 필드만 있고,
//   data/detail/<code>.json  : 요인 점수·근거 문장·전체 스냅샷 등 상세
//   data/charts/<code>.json  : 1년 일봉 {d, c}
//   data/bt/<code>.json      : 종목별 전략 백테스트
// 는 종목을 열 때만 내려받아 기존 렌더 함수가 그대로 쓰도록 state에 병합한다.
import { state } from "./state.js";
import { fetchOptionalJson } from "./utils.js";

const detailPending = new Map();
const chartPending = new Map();
const btPending = new Map();
let alertsPending = null;

/**
 * Phase 21 (쓰론 1단계): 종목 상세용 이벤트 · 공시 · 수급 JSON 을
 * 상세 화면을 처음 열 때 1회만 내려받는다. 파일이 없어도 조용히 null 로 둔다.
 */
export async function ensureAlertsData() {
  if (state.alertsLoaded) return state;
  if (alertsPending) return alertsPending;
  alertsPending = (async () => {
    const [events, darts, flow] = await Promise.all([
      fetchOptionalJson("data/alerts_events.json"),
      fetchOptionalJson("data/dart_disclosures.json"),
      fetchOptionalJson("data/investor_flow.json"),
    ]);
    state.alertsEvents = events && typeof events === "object" ? events : null;
    state.dartDisclosures = darts && typeof darts === "object" ? darts : null;
    state.investorFlow = flow && typeof flow === "object" ? flow : null;
    state.alertsLoaded = true;
    return state;
  })();
  try {
    return await alertsPending;
  } finally {
    alertsPending = null;
  }
}

function codeOf(obj) {
  return String((obj && obj.code) || "").toUpperCase().trim();
}

export function isDetailLoaded(sig) {
  return Boolean(sig && sig.__detailLoaded);
}

/** 목록 항목(sig)에 상세 필드를 병합한다. 실패해도 목록 필드로 렌더 가능. */
export async function ensureTickerDetail(sig) {
  if (!sig || sig.__detailLoaded) return sig;
  const code = codeOf(sig);
  if (!code) {
    sig.__detailLoaded = true;
    return sig;
  }
  if (detailPending.has(code)) return detailPending.get(code);
  const task = (async () => {
    const d = await fetchOptionalJson(`data/detail/${encodeURIComponent(code)}.json`);
    if (d && typeof d === "object") {
      if (d.factors) sig.factors = d.factors;
      if (d.relative_strength) sig.relative_strength = d.relative_strength;
      if (d.entry_plan) sig.entry_plan = d.entry_plan;
      if (d.risk_reward) sig.risk_reward = d.risk_reward;
      if (d.score_model) sig.score_model = d.score_model;
      if (d.final_score_legacy != null) sig.final_score_legacy = d.final_score_legacy;
      if (d.tf_agreement) sig.tf_agreement = d.tf_agreement;
      if (d.macd != null) sig.macd = d.macd;
      if (d.bb_upper != null) sig.bb_upper = d.bb_upper;
      if (d.bb_lower != null) sig.bb_lower = d.bb_lower;
      if (d.weekly) sig.weekly = d.weekly;
      if (Array.isArray(d.signals) && d.signals.length) sig.signals = d.signals;
      sig.daily = {
        score: sig.daily?.score ?? 0,
        valid: sig.daily?.valid ?? false,
        snapshot: d.daily_snapshot || sig.daily?.snapshot || {},
      };
    }
    sig.__detailLoaded = true;
    detailPending.delete(code);
    return sig;
  })();
  detailPending.set(code, task);
  return task;
}

/** 1년 일봉 시계열을 state.chartsDoc.tickers[ticker] 에 채운다. */
export async function ensureChart(ticker) {
  if (!ticker) return null;
  const doc = state.chartsDoc;
  if (!doc) return null;
  if (!doc.tickers) doc.tickers = {};
  const hit = doc.tickers[ticker];
  if (hit && Array.isArray(hit.c) && hit.c.length) return hit;
  const sig = (state.signalsDoc?.signals || []).find((s) => s.ticker === ticker);
  const code = codeOf(sig) || String(ticker).split(".")[0].toUpperCase();
  if (chartPending.has(code)) return chartPending.get(code);
  const task = (async () => {
    const d = await fetchOptionalJson(`data/charts/${encodeURIComponent(code)}.json`);
    if (d && Array.isArray(d.c) && d.c.length) {
      doc.tickers[ticker] = { d: d.d || doc.dates || [], c: d.c };
    }
    chartPending.delete(code);
    return doc.tickers[ticker] || null;
  })();
  chartPending.set(code, task);
  return task;
}

/** 여러 종목 차트를 동시 8개씩 받아온다(로컬 백테스트용). */
export async function ensureChartsFor(tickers, onProgress) {
  const list = [...new Set(tickers || [])];
  const need = list.filter((t) => {
    const hit = state.chartsDoc?.tickers?.[t];
    return !(hit && Array.isArray(hit.c) && hit.c.length);
  });
  let done = 0;
  if (onProgress) onProgress(0, need.length);
  for (let i = 0; i < need.length; i += 8) {
    const chunk = need.slice(i, i + 8);
    await Promise.all(chunk.map((t) => ensureChart(t)));
    done += chunk.length;
    if (onProgress) onProgress(done, need.length);
  }
  return list.filter((t) => {
    const hit = state.chartsDoc?.tickers?.[t];
    return hit && Array.isArray(hit.c) && hit.c.length;
  });
}

/** 종목별 전략 백테스트(추천선 카드) — 상위 종목은 backtest_strategies.json에 이미 있다. */
export async function ensureBacktest(ticker) {
  if (!ticker) return null;
  const doc = state.backtestStrategies;
  if (!doc) return null;
  if (!doc.tickers) doc.tickers = {};
  if (doc.tickers[ticker]) return doc.tickers[ticker];
  const sig = (state.signalsDoc?.signals || []).find((s) => s.ticker === ticker);
  const code = codeOf(sig) || String(ticker).split(".")[0].toUpperCase();
  if (btPending.has(code)) return btPending.get(code);
  const task = (async () => {
    const d = await fetchOptionalJson(`data/bt/${encodeURIComponent(code)}.json`);
    if (d && typeof d === "object" && d.recommended) {
      doc.tickers[ticker] = d;
    }
    btPending.delete(code);
    return doc.tickers[ticker] || null;
  })();
  btPending.set(code, task);
  return task;
}
