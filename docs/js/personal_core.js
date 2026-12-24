// Phase 11 — 다중 사용자 개인화의 "순수 로직" 계층.
// DOM·localStorage·fetch 를 전혀 쓰지 않는다(단위 테스트에서 node 로 그대로 import).
// 화면·저장은 personal.js 가 맡고, 여기서는 값 검증·계산·JSON 생성만 한다.

export const PERSONAL_SCHEMA = "stock_platform_personal_v1";

export const MY_SIM_VERSION = 1;

export const MY_SIM_DEFAULT_SEED = 10000000;

export const MY_SIM_MIN_SEED = 100000;

export const PERSONAL_WATCH_CAP = 50;

// 공식 자동 모의투자(sim.json)와 같은 토스증권 KRX 기준
export const FEE_BPS = 1.5;

export const TAX_BPS_KR = 20;

const CODE_RE = /^\d{6}$/;

const TICKER_RE = /^[A-Z][A-Z.\-]{0,9}$/;

const DEFAULT_ITEM = { tp_pct: 2.5, sl_pct: -2, surgePct: 3, dropPct: -2.5 };

function num(v, fallback = NaN) {
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}

function roundWon(v) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.round(n) : 0;
}

function bps(amount, bp) {
  const raw = (Number(amount) * Number(bp)) / 10000;
  return Math.max(1, Math.round(raw));
}

export function normalizeCode(raw) {
  const code = String(raw ?? "").trim();
  if (CODE_RE.test(code)) return code;
  return code.toUpperCase();
}

export function isValidCode(code) {
  const c = normalizeCode(code);
  return CODE_RE.test(c) || TICKER_RE.test(c);
}

/** 관심종목 1건 정규화. 코드/매수선이 잘못되면 null(목록에서 버린다). */
export function normalizePersonalItem(raw) {
  if (!raw || typeof raw !== "object") return null;
  const code = normalizeCode(raw.code);
  if (!isValidCode(code)) return null;
  const name = String(raw.name ?? "").trim().slice(0, 20) || code;

  let buy1 = num(raw.buy1);
  if (!(buy1 > 0)) return null;
  buy1 = Math.round(buy1 * 100) / 100;
  let buy2 = num(raw.buy2);
  if (!(buy2 > 0)) buy2 = Math.round(buy1 * 0.97 * 100) / 100;
  buy2 = Math.round(buy2 * 100) / 100;
  if (buy2 > buy1) buy2 = buy1;

  const tp_pct = num(raw.tp_pct, DEFAULT_ITEM.tp_pct);
  const sl_pct = num(raw.sl_pct, DEFAULT_ITEM.sl_pct);
  const item = {
    code,
    name,
    buy1,
    buy2,
    tp_pct: tp_pct > 0 && tp_pct <= 50 ? tp_pct : DEFAULT_ITEM.tp_pct,
    sl_pct: sl_pct < 0 && sl_pct >= -50 ? sl_pct : DEFAULT_ITEM.sl_pct,
    surgePct: num(raw.surgePct, DEFAULT_ITEM.surgePct),
    dropPct: num(raw.dropPct, DEFAULT_ITEM.dropPct),
  };
  if (raw.holding === true) item.holding = true;
  const tpPrice = num(raw.tpPrice, 0);
  if (tpPrice > 0) item.tpPrice = tpPrice;
  const slPrice = num(raw.slPrice, 0);
  if (slPrice > 0) item.slPrice = slPrice;
  return item;
}

/** 목록 정규화: 잘못된 항목 제거 + 코드 중복 제거(첫 항목 유지) + 상한 적용. */
export function normalizePersonalItems(list, cap = PERSONAL_WATCH_CAP) {
  if (!Array.isArray(list)) return [];
  const out = [];
  const seen = new Set();
  for (const raw of list) {
    const item = normalizePersonalItem(raw);
    if (!item || seen.has(item.code)) continue;
    seen.add(item.code);
    out.push(item);
    if (out.length >= cap) break;
  }
  return out;
}

/** 기본 시드(저장소 watchlist.json)에서 개인 목록 초안을 만든다(매수선 그대로). */
export function seedPersonalItems(watchlist) {
  if (!Array.isArray(watchlist)) return [];
  return normalizePersonalItems(
    watchlist.map((w) => ({
      code: w.code,
      name: w.name,
      buy1: w.buy1,
      buy2: w.buy2,
      tp_pct: w.tp_pct,
      sl_pct: w.sl_pct,
      holding: w.holding === true,
      tpPrice: w.tpPrice,
      slPrice: w.slPrice,
    }))
  );
}

export function guessTicker(code) {
  const c = normalizeCode(code);
  if (CODE_RE.test(c)) return `${c}.KS`;
  return c;
}

/**
 * 개인 관심종목 + signals.json(전체 유니버스) → 관심 탭이 그대로 렌더할 수 있는 watchlist 배열.
 * 서버 watchlist 항목과 같은 필드(price·final_score·rsi·currency·ticker …)를 채운다.
 */
export function enrichWatchlist(items, signals) {
  const list = normalizePersonalItems(items);
  const byCode = new Map();
  for (const s of Array.isArray(signals) ? signals : []) {
    if (s && s.code != null) byCode.set(String(s.code), s);
  }
  return list.map((item) => {
    const sig = byCode.get(item.code) || null;
    const snap = (sig && sig.daily && sig.daily.snapshot) || {};
    return {
      ...item,
      ticker: (sig && sig.ticker) || guessTicker(item.code),
      market: (sig && sig.market) || (CODE_RE.test(item.code) ? "KR" : "US"),
      currency: (sig && sig.currency) || (CODE_RE.test(item.code) ? "KRW" : "USD"),
      price: sig && Number.isFinite(Number(sig.price)) ? Number(sig.price) : null,
      price_pct_1d: sig && Number.isFinite(Number(sig.price_pct_1d)) ? Number(sig.price_pct_1d) : null,
      status: (sig && sig.status) || "",
      color: (sig && sig.color) || "",
      final_score: sig && Number.isFinite(Number(sig.final_score)) ? Number(sig.final_score) : null,
      rsi: sig && Number.isFinite(Number(sig.rsi)) ? Number(sig.rsi) : null,
      bb_lower: Number.isFinite(Number(snap.bb_lower)) && snap.bb_lower != null ? Number(snap.bb_lower) : (sig && sig.bb_lower) || null,
      bb_upper: Number.isFinite(Number(snap.bb_upper)) && snap.bb_upper != null ? Number(snap.bb_upper) : (sig && sig.bb_upper) || null,
    };
  });
}

/** 유니버스 종목 검색(이름·코드·티커, 대소문자 무시). 빈 검색어는 빈 배열. */
export function searchSignals(signals, query, limit = 12) {
  const q = String(query ?? "").trim().toLowerCase();
  if (!q) return [];
  const out = [];
  for (const s of Array.isArray(signals) ? signals : []) {
    if (!s) continue;
    const hay = `${s.name ?? ""} ${s.code ?? ""} ${s.ticker ?? ""}`.toLowerCase();
    if (!hay.includes(q)) continue;
    out.push(s);
    if (out.length >= limit) break;
  }
  return out;
}

/** 검색어 하나를 종목 1건으로 해석(정확 일치 우선, 없으면 첫 포함 일치). */
export function resolveSignal(signals, query) {
  const q = String(query ?? "").trim().toLowerCase();
  if (!q) return null;
  const list = Array.isArray(signals) ? signals : [];
  const exact = list.find(
    (s) =>
      s &&
      (String(s.code ?? "").toLowerCase() === q ||
        String(s.ticker ?? "").toLowerCase() === q ||
        String(s.name ?? "").toLowerCase() === q)
  );
  if (exact) return exact;
  return list.find((s) => s && `${s.name ?? ""} ${s.code ?? ""} ${s.ticker ?? ""}`.toLowerCase().includes(q)) || null;
}

// ── 내 모의투자 ──────────────────────────────────────────────

export function normalizeSeed(seed) {
  const n = num(seed);
  if (!(n >= MY_SIM_MIN_SEED)) return MY_SIM_DEFAULT_SEED;
  return Math.round(n);
}

export function createMySim(seed = MY_SIM_DEFAULT_SEED, nowIso = "") {
  const cap = normalizeSeed(seed);
  return {
    version: MY_SIM_VERSION,
    initial_capital_krw: cap,
    cash_krw: cap,
    realized_krw: 0,
    positions: [],
    trades: [],
    created_at: nowIso || "",
    updated_at: nowIso || "",
    seed_history: [cap],
  };
}

/** localStorage 에서 읽은 값이 깨졌어도 화면이 죽지 않도록 형태를 강제한다. */
export function normalizeMySim(raw) {
  const fallback = createMySim(MY_SIM_DEFAULT_SEED);
  if (!raw || typeof raw !== "object") return fallback;
  const cap = normalizeSeed(raw.initial_capital_krw);
  const positions = Array.isArray(raw.positions)
    ? raw.positions
        .map((p) => {
          const shares = Math.floor(num(p.shares, 0));
          const avg = num(p.avg_price, 0);
          if (!p || shares <= 0 || !(avg > 0)) return null;
          const currency = p.currency === "USD" ? "USD" : "KRW";
          const cost = num(p.cost_krw, shares * avg * (currency === "USD" ? num(p.usdkrw, 0) : 1));
          return {
            ticker: String(p.ticker || p.code || ""),
            code: normalizeCode(p.code || p.ticker),
            name: String(p.name || p.code || p.ticker || ""),
            market: p.market === "US" ? "US" : CODE_RE.test(String(p.code || "")) ? "KR" : "US",
            currency,
            shares,
            avg_price: avg,
            cost_krw: cost > 0 ? Math.round(cost) : Math.round(shares * avg),
            opened_at: p.opened_at || "",
          };
        })
        .filter(Boolean)
    : [];
  const trades = Array.isArray(raw.trades)
    ? raw.trades.filter((t) => t && t.action && t.code).map((t) => ({ ...t }))
    : [];
  return {
    version: MY_SIM_VERSION,
    initial_capital_krw: cap,
    cash_krw: Math.max(0, num(raw.cash_krw, cap)),
    realized_krw: num(raw.realized_krw, 0),
    positions,
    trades,
    created_at: raw.created_at || "",
    updated_at: raw.updated_at || "",
    seed_history: Array.isArray(raw.seed_history) ? raw.seed_history.slice(-20) : [cap],
  };
}

export function fxOf(currency, usdkrw) {
  if (currency !== "USD") return 1;
  const fx = num(usdkrw, 0);
  return fx > 0 ? fx : 1300;
}

/**
 * 가상 주문 실행. account 는 변하지 않고 새 계좌 객체를 돌려준다.
 * order = { action:"BUY"|"SELL", code, ticker, name, market, currency, price, shares, usdkrw, note }
 */
export function executeMyTrade(account, order, nowIso = "") {
  const acc = normalizeMySim(account);
  const action = order && order.action === "SELL" ? "SELL" : "BUY";
  const shares = Math.floor(num(order && order.shares, 0));
  if (!(shares > 0)) return { ok: false, error: "수량은 1주 이상의 정수로 입력하세요.", account: acc };

  const price = num(order && order.price);
  if (!(price > 0)) return { ok: false, error: "현재가를 확인할 수 없어 주문할 수 없습니다. 잠시 뒤 다시 시도하세요.", account: acc };

  const code = normalizeCode(order.code || order.ticker);
  if (!isValidCode(code)) return { ok: false, error: "종목을 먼저 선택하세요.", account: acc };
  const currency = order.currency === "USD" ? "USD" : "KRW";
  const fx = fxOf(currency, order.usdkrw);
  const ticker = String(order.ticker || guessTicker(code));
  const name = String(order.name || code);
  const market = order.market === "US" ? "US" : CODE_RE.test(code) ? "KR" : "US";
  const amountKrw = roundWon(price * shares * fx);
  const feeKrw = bps(amountKrw, FEE_BPS);
  const note = String(order.note || "").slice(0, 40);
  const at = nowIso || "";

  if (action === "BUY") {
    const need = amountKrw + feeKrw;
    if (need > acc.cash_krw) {
      return {
        ok: false,
        error: `가용 현금이 부족합니다 (필요 ${need.toLocaleString()}원 · 보유 ${Math.round(acc.cash_krw).toLocaleString()}원).`,
        account: acc,
      };
    }
    const idx = acc.positions.findIndex((p) => p.ticker === ticker);
    if (idx >= 0) {
      const p = acc.positions[idx];
      const newShares = p.shares + shares;
      const newCost = p.cost_krw + amountKrw;
      p.shares = newShares;
      p.cost_krw = newCost;
      p.avg_price = Math.round(((p.avg_price * (newShares - shares) + price * shares) / newShares) * 100) / 100;
    } else {
      acc.positions.push({
        ticker,
        code,
        name,
        market,
        currency,
        shares,
        avg_price: price,
        cost_krw: amountKrw,
        opened_at: at,
      });
    }
    acc.cash_krw = Math.round(acc.cash_krw - need);
    acc.trades.unshift({
      id: `${at || Date.now()}-${code}-B-${shares}`,
      at,
      action: "BUY",
      code,
      ticker,
      name,
      market,
      currency,
      shares,
      price,
      amount_krw: amountKrw,
      fee_krw: feeKrw,
      tax_krw: 0,
      realized_krw: 0,
      note,
    });
  } else {
    const idx = acc.positions.findIndex((p) => p.ticker === ticker);
    if (idx < 0) return { ok: false, error: "보유하지 않은 종목입니다.", account: acc };
    const p = acc.positions[idx];
    if (shares > p.shares) {
      return { ok: false, error: `보유 수량(${p.shares}주)보다 많이 매도할 수 없습니다.`, account: acc };
    }
    const taxKrw = currency === "KRW" ? bps(amountKrw, TAX_BPS_KR) : 0;
    const net = amountKrw - feeKrw - taxKrw;
    const costOut = Math.round((p.cost_krw * shares) / p.shares);
    const realized = net - costOut;
    acc.realized_krw = Math.round(acc.realized_krw + realized);
    acc.cash_krw = Math.round(acc.cash_krw + net);
    p.shares -= shares;
    p.cost_krw = Math.max(0, p.cost_krw - costOut);
    if (p.shares <= 0) acc.positions.splice(idx, 1);
    acc.trades.unshift({
      id: `${at || Date.now()}-${code}-S-${shares}`,
      at,
      action: "SELL",
      code,
      ticker,
      name,
      market,
      currency,
      shares,
      price,
      amount_krw: amountKrw,
      fee_krw: feeKrw,
      tax_krw: taxKrw,
      realized_krw: Math.round(realized),
      note,
    });
  }

  acc.trades = acc.trades.slice(0, 200);
  acc.updated_at = at;
  return { ok: true, error: "", account: acc, trade: acc.trades[0] };
}

export function priceMapFromSignals(signals) {
  const map = {};
  for (const s of Array.isArray(signals) ? signals : []) {
    if (!s) continue;
    const p = num(s.price);
    if (!(p > 0)) continue;
    if (s.ticker) map[String(s.ticker)] = p;
    if (s.code != null) map[String(s.code)] = p;
  }
  return map;
}

/** 계좌 평가: 현재가 기준 총자산·평가손익·수익률·종목별 손익. */
export function valueMySim(account, priceMap = {}, usdkrw = 0) {
  const acc = normalizeMySim(account);
  const positions = acc.positions.map((p) => {
    const px = num(priceMap[p.ticker], num(priceMap[p.code], p.avg_price));
    const current = px > 0 ? px : p.avg_price;
    const fx = fxOf(p.currency, usdkrw);
    const evalKrw = roundWon(current * p.shares * fx);
    const pnl = evalKrw - p.cost_krw;
    return {
      ...p,
      current_price: current,
      eval_krw: evalKrw,
      pnl_krw: Math.round(pnl),
      return_pct: p.cost_krw > 0 ? (pnl / p.cost_krw) * 100 : 0,
    };
  });
  const stockKrw = positions.reduce((s, p) => s + p.eval_krw, 0);
  const cash = Math.round(acc.cash_krw);
  const total = cash + stockKrw;
  const pnlTotal = total - acc.initial_capital_krw;
  const weightBase = total > 0 ? total : acc.initial_capital_krw;
  for (const p of positions) p.weight_pct = (p.eval_krw / weightBase) * 100;
  return {
    positions,
    cash_krw: cash,
    stock_krw: stockKrw,
    total_krw: total,
    pnl_krw: Math.round(pnlTotal),
    unrealized_krw: Math.round(positions.reduce((s, p) => s + p.pnl_krw, 0)),
    realized_krw: Math.round(acc.realized_krw),
    return_pct: acc.initial_capital_krw > 0 ? (pnlTotal / acc.initial_capital_krw) * 100 : 0,
    cash_weight_pct: weightBase > 0 ? (cash / weightBase) * 100 : 0,
    trade_count: acc.trades.length,
    initial_capital_krw: acc.initial_capital_krw,
  };
}

// ── 텔레그램 봇 설정 ────────────────────────────────────────

export function validateBotConfig(tokenRaw, chatIdRaw) {
  const token = String(tokenRaw ?? "").trim();
  const chatId = String(chatIdRaw ?? "").trim();
  if (!token && !chatId) return { ok: true, token: "", chatId: "", error: "" };
  if (!token) return { ok: false, token, chatId, error: "봇 토큰을 입력하세요." };
  if (!chatId) return { ok: false, token, chatId, error: "Chat ID를 입력하세요." };
  if (!/^\d{5,}:[A-Za-z0-9_-]{20,}$/.test(token)) {
    return { ok: false, token, chatId, error: "봇 토큰 형식이 아닙니다 (예: 123456789:AAH…). @BotFather 에서 다시 확인하세요." };
  }
  if (!/^-?\d{4,}$/.test(chatId)) {
    return { ok: false, token, chatId, error: "Chat ID는 숫자입니다 (예: 123456789 또는 -1001234567890). @userinfobot 에서 확인하세요." };
  }
  return { ok: true, token, chatId, error: "" };
}

export function maskBotToken(token) {
  const t = String(token ?? "");
  if (!t) return "";
  const parts = t.split(":");
  if (parts.length === 2) return `${parts[0]}:••••${parts[1].slice(-4)}`;
  return `••••${t.slice(-4)}`;
}

export function telegramSendUrl(token) {
  return `https://api.telegram.org/bot${String(token ?? "").trim()}/sendMessage`;
}

export function telegramTestText(count) {
  const n = Number.isFinite(Number(count)) ? Number(count) : 0;
  return `✅ Stock Platform 알림 연결 테스트\n내 관심종목 ${n}종목 · 이 메시지가 보이면 봇 연결이 정상입니다.`;
}

export function explainTelegramError(status, description) {
  const desc = String(description || "").trim();
  if (status === 401 || /unauthorized/i.test(desc)) return "봇 토큰이 올바르지 않습니다(401). @BotFather 토큰을 다시 복사하세요.";
  if (status === 400 && /chat not found/i.test(desc)) {
    return "Chat ID를 찾을 수 없습니다. 봇과 대화를 한 번 시작한 뒤 @userinfobot 으로 ID를 확인하세요.";
  }
  if (status === 400 && /not enough rights/i.test(desc)) return "봇이 이 대화방에 메시지를 보낼 권한이 없습니다.";
  if (status === 403 && /blocked/i.test(desc)) return "봇이 차단되었습니다. 텔레그램에서 봇 차단을 해제하세요.";
  if (status === 404) return "봇을 찾을 수 없습니다(404). 토큰을 다시 확인하세요.";
  if (status === 429) return "요청이 너무 많습니다(429). 잠시 뒤 다시 시도하세요.";
  if (!status) return "네트워크 오류로 텔레그램에 닿지 못했습니다. 연결을 확인하세요.";
  return desc ? `텔레그램 오류 (${status}): ${desc}` : `텔레그램 오류 (${status}).`;
}

// ── n8n 워크플로 JSON ──────────────────────────────────────

const N8N_SCHEDULE_POS = [-320, 300];
const N8N_MANUAL_POS = [-320, 480];
const N8N_ITEMS_POS = [-80, 380];
const N8N_IF_KR_POS = [160, 380];
const N8N_HTTP_POS = [400, 380];
const N8N_EVAL_POS = [640, 380];
const N8N_IF_ALERT_POS = [880, 380];
const N8N_TG_POS = [1120, 380];

function n8nIfNode(name, position, expression, id) {
  return {
    parameters: {
      conditions: {
        options: { caseSensitive: true, leftValue: "", typeValidation: "strict", version: 2 },
        conditions: [
          {
            id: `${id}-c1`,
            leftValue: expression,
            rightValue: "",
            operator: { type: "boolean", operation: "true", singleValue: true },
          },
        ],
        combinator: "and",
      },
      options: {},
    },
    id,
    name,
    type: "n8n-nodes-base.if",
    typeVersion: 2.2,
    position,
  };
}

function personalWatchCodeNode(items) {
  const rows = items.map((w) => ({
    code: w.code,
    name: w.name,
    buy1: w.buy1,
    buy2: w.buy2,
    holding: w.holding === true,
  }));
  const lines = [
    "// 내 관심종목 · 매수선 (Stock Platform > 내 설정 > n8n 내보내기에서 생성)",
    `const WATCHLIST = ${JSON.stringify(rows)};`,
    "const items = Array.isArray(WATCHLIST) ? WATCHLIST : [];",
    "const kr = items.filter((w) => /^[0-9]{6}$/.test(String(w.code)));",
    "if (!items.length) {",
    "  throw new Error('내 관심종목이 비어 있습니다. Stock Platform > 내 관심종목에서 종목을 추가한 뒤 다시 내보내세요.');",
    "}",
    "return [{ json: { items, codesCsv: kr.map((w) => String(w.code)).join(','), hasKr: kr.length > 0, krCount: kr.length, usCount: items.length - kr.length } }];",
  ];
  return {
    parameters: { jsCode: lines.join("\n") },
    id: "node-personal-watchlist",
    name: "Code: 내 관심종목",
    type: "n8n-nodes-base.code",
    typeVersion: 2,
    position: N8N_ITEMS_POS,
  };
}

function evaluateCodeNode() {
  const lines = [
    "// 매수선(1차·2차) 도달 판정 · 같은 날 중복 알림 방지",
    "const wl = $('Code: 내 관심종목').first().json;",
    "const items = wl.items || [];",
    "const raw = $input.first().json;",
    "const payload = typeof raw === 'string' ? JSON.parse(raw) : raw;",
    "const areas = (payload && payload.result && payload.result.areas) || [];",
    "const priceMap = {};",
    "for (const area of areas) {",
    "  for (const d of (area.datas || [])) {",
    "    if (d && d.cd) priceMap[String(d.cd)] = d;",
    "  }",
    "}",
    "const staticData = $getWorkflowStaticData('global');",
    "const todayKst = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10);",
    "if (staticData.day !== todayKst) { staticData.day = todayKst; staticData.sent = {}; }",
    "const sent = staticData.sent || (staticData.sent = {});",
    "const alerts = [];",
    "for (const w of items) {",
    "  const code = String(w.code);",
    "  if (!/^[0-9]{6}$/.test(code)) continue;",
    "  const rt = priceMap[code];",
    "  if (!rt) continue;",
    "  const price = Number(rt.nv || 0);",
    "  if (!price) continue;",
    "  const ratio = Number(rt.cr || 0) * (rt.rf === '4' || rt.rf === '5' ? -1 : 1);",
    "  const levels = [",
    "    { key: '1', label: '1차 매수선', level: Number(w.buy1) },",
    "    { key: '2', label: '2차 매수선', level: Number(w.buy2) },",
    "  ];",
    "  for (const lv of levels) {",
    "    if (!(lv.level > 0) || price > lv.level) continue;",
    "    const key = code + ':' + lv.key;",
    "    if (sent[key]) continue;",
    "    sent[key] = true;",
    "    alerts.push('🎯 [' + lv.label + ' 도달] ' + w.name + ' (' + code + ')\\n현재가 ' + price.toLocaleString() + '원 ≤ ' + lv.label + ' ' + lv.level.toLocaleString() + '원 (' + (ratio >= 0 ? '+' : '') + ratio.toFixed(2) + '%)');",
    "  }",
    "}",
    "if (!alerts.length) return [{ json: { hasAlert: false, count: 0 } }];",
    "return [{ json: { hasAlert: true, count: alerts.length, text: alerts.join('\\n\\n') } }];",
  ];
  return {
    parameters: { jsCode: lines.join("\n") },
    id: "node-evaluate-buyline",
    name: "Code: 매수선 판정",
    type: "n8n-nodes-base.code",
    typeVersion: 2,
    position: N8N_EVAL_POS,
  };
}

/**
 * 내 관심종목·매수선 + (있다면) 봇 토큰/Chat ID 가 주입된 n8n 워크플로 JSON.
 * 그대로 n8n > Import from file 하면 국내 종목 매수선 도달을 텔레그램으로 받는다.
 */
export function buildPersonalN8nWorkflow({ items = [], token = "", chatId = "", generatedAt = "" } = {}) {
  const list = normalizePersonalItems(items);
  const cleanToken = String(token ?? "").trim();
  const cleanChat = String(chatId ?? "").trim();
  const tokenInUrl = cleanToken || "YOUR_TELEGRAM_BOT_TOKEN";
  const chatTarget = cleanChat || "YOUR_CHAT_ID";
  const krCount = list.filter((w) => CODE_RE.test(String(w.code))).length;
  const usCount = list.length - krCount;

  const nodes = [
    {
      parameters: {
        rule: { interval: [{ field: "cronExpression", expression: "*/10 9-15 * * 1-5" }] },
      },
      id: "node-schedule",
      name: "Schedule (10분 · 국내 장중)",
      type: "n8n-nodes-base.scheduleTrigger",
      typeVersion: 1.2,
      position: N8N_SCHEDULE_POS,
    },
    {
      parameters: {},
      id: "node-manual",
      name: "Manual Test Trigger",
      type: "n8n-nodes-base.manualTrigger",
      typeVersion: 1,
      position: N8N_MANUAL_POS,
    },
    personalWatchCodeNode(list),
    n8nIfNode("IF: 국내 종목 있음", N8N_IF_KR_POS, "={{ $json.hasKr }}", "node-if-kr"),
    {
      parameters: {
        url: "=https://polling.finance.naver.com/api/realtime?query=SERVICE_ITEM:{{ $json.codesCsv }}",
        options: {
          headers: { parameters: [{ name: "User-Agent", value: "Mozilla/5.0" }] },
          timeout: 10000,
          response: { response: { responseFormat: "json" } },
        },
      },
      id: "node-naver-realtime",
      name: "HTTP: 네이버 현재가",
      type: "n8n-nodes-base.httpRequest",
      typeVersion: 4.2,
      position: N8N_HTTP_POS,
    },
    evaluateCodeNode(),
    n8nIfNode("IF: 알림 있음", N8N_IF_ALERT_POS, "={{ $json.hasAlert }}", "node-if-alert"),
    {
      parameters: {
        method: "POST",
        url: `https://api.telegram.org/bot${tokenInUrl}/sendMessage`,
        authentication: "none",
        sendBody: true,
        specifyBody: "json",
        jsonBody: `={{ JSON.stringify({ chat_id: '${chatTarget}', text: $json.text, disable_web_page_preview: true }) }}`,
        options: { timeout: 10000 },
      },
      id: "node-telegram-send",
      name: "HTTP: 텔레그램 전송",
      type: "n8n-nodes-base.httpRequest",
      typeVersion: 4.2,
      position: N8N_TG_POS,
      onError: "continueRegularOutput",
    },
  ];

  const connections = {
    "Schedule (10분 · 국내 장중)": { main: [[{ node: "Code: 내 관심종목", type: "main", index: 0 }]] },
    "Manual Test Trigger": { main: [[{ node: "Code: 내 관심종목", type: "main", index: 0 }]] },
    "Code: 내 관심종목": { main: [[{ node: "IF: 국내 종목 있음", type: "main", index: 0 }]] },
    "IF: 국내 종목 있음": { main: [[{ node: "HTTP: 네이버 현재가", type: "main", index: 0 }], []] },
    "HTTP: 네이버 현재가": { main: [[{ node: "Code: 매수선 판정", type: "main", index: 0 }]] },
    "Code: 매수선 판정": { main: [[{ node: "IF: 알림 있음", type: "main", index: 0 }]] },
    "IF: 알림 있음": { main: [[{ node: "HTTP: 텔레그램 전송", type: "main", index: 0 }], []] },
  };

  return {
    name: `내 관심종목 매수선 알림 (${list.length}종목)`,
    nodes,
    connections,
    active: false,
    settings: { executionOrder: "v1" },
    versionId: `personal-${list.length}-${Date.now().toString(36)}`,
    meta: {
      generatedBy: "Stock Platform Phase 11 — 내 설정 > n8n 내보내기",
      generatedAt: generatedAt || "",
      personalized: true,
      telegramConfigured: Boolean(cleanToken && cleanChat),
      watchlistCount: list.length,
      krCount,
      usCount,
      note:
        "국내(6자리 코드) 종목만 네이버 현재가로 판정합니다. 미국 종목은 장 시간대가 달라 이 워크플로에서 제외됩니다. " +
        (cleanToken
          ? "봇 토큰이 이 JSON 안에 들어 있으니 공유하지 마세요."
          : "토큰을 넣지 않아 YOUR_TELEGRAM_BOT_TOKEN / YOUR_CHAT_ID 자리표시자로 생성했습니다."),
    },
    tags: [],
    pinData: {},
  };
}

// ── 백업 ─────────────────────────────────────────────────

export function buildPersonalBackup({ watchItems = [], mySim = null, bot = null, exportedAt = "" } = {}) {
  const cfg = validateBotConfig(bot?.token, bot?.chatId);
  return {
    app: "stock-platform",
    kind: "personal-backup",
    schema: PERSONAL_SCHEMA,
    version: 1,
    exported_at: exportedAt || "",
    watchlist: normalizePersonalItems(watchItems),
    my_sim: mySim ? normalizeMySim(mySim) : null,
    bot: cfg.ok && cfg.token ? { token: cfg.token, chat_id: cfg.chatId } : null,
  };
}

export function parsePersonalBackup(text) {
  let doc;
  try {
    doc = typeof text === "string" ? JSON.parse(text) : text;
  } catch {
    return { ok: false, error: "JSON 파일을 읽을 수 없습니다. 내보낸 백업 파일인지 확인하세요.", data: null };
  }
  if (!doc || typeof doc !== "object") {
    return { ok: false, error: "백업 파일 형식이 아닙니다.", data: null };
  }
  if (doc.app !== "stock-platform" || doc.kind !== "personal-backup") {
    return { ok: false, error: "Stock Platform 개인 백업 파일이 아닙니다(app/kind 불일치).", data: null };
  }
  const watchlist = normalizePersonalItems(doc.watchlist || []);
  const mySim = doc.my_sim ? normalizeMySim(doc.my_sim) : null;
  const botRaw = doc.bot && typeof doc.bot === "object" ? doc.bot : null;
  const botCfg = botRaw ? validateBotConfig(botRaw.token, botRaw.chat_id) : { ok: false };
  if (!watchlist.length && !mySim && !(botCfg.ok && botCfg.token)) {
    return { ok: false, error: "백업 파일에 복원할 내용(관심종목·모의투자·봇 설정)이 없습니다.", data: null };
  }
  return {
    ok: true,
    error: "",
    data: {
      watchlist,
      my_sim: mySim,
      bot: botCfg.ok && botCfg.token ? { token: botCfg.token, chatId: botCfg.chatId } : null,
    },
  };
}
