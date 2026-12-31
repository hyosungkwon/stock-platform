// Phase 11 — 방문자별 개인화 UI (로그인·토큰 없이 브라우저 localStorage 만 사용).
// ① 내 관심종목 & 매수선 ② 내 가상 모의투자 ③ 텔레그램 봇 연결 + n8n JSON 내보내기 ④ 백업/복원
import {
  MY_SIM_DEFAULT_SEED,
  PERSONAL_WATCH_CAP,
  buildPersonalBackup,
  buildPersonalN8nWorkflow,
  createMySim,
  enrichWatchlist,
  executeMyTrade,
  explainTelegramError,
  maskBotToken,
  normalizePersonalItems,
  parsePersonalBackup,
  priceMapFromSignals,
  resolveSignal,
  seedPersonalItems,
  searchSignals,
  telegramSendUrl,
  telegramTestText,
  validateBotConfig,
  valueMySim,
} from "./personal_core.js";
import {
  appActions,
  clearPersonalWatchlist,
  loadMySim,
  saveBotConfig,
  saveMySim,
  savePersonalWatchlist,
  saveSimMode,
  state,
} from "./state.js";
import { closeSheet, esc, fmtKrw, fmtKstDateTime, fmtNum, fmtPct, fmtPrice, nowKstIso, openSheet, pctClass } from "./utils.js";

const myOrder = { signal: null };

// 모달에서만 쓰는 편집 초안. null 이면 저장된 개인 목록(또는 기본 시드)을 그대로 보여 준다.
// 이렇게 해야 “관리 모달을 열기만 한 것”이 ‘내 맞춤 목록 사용 중’으로 저장되지 않는다.
let myWatchDraft = null;

function byId(id) {
  return document.getElementById(id);
}

function signals() {
  return (state.signalsDoc && state.signalsDoc.signals) || [];
}

function usdKrw() {
  const fx = Number(state.sim && state.sim.usdkrw);
  return fx > 0 ? fx : 1300;
}

function setFeedback(id, msg, kind = "ok") {
  const el = byId(id);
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

function defaultBuyLevels(sig) {
  const price = Number(sig && sig.price);
  const base = price > 0 ? price : 0;
  const usd = sig && sig.currency === "USD";
  const round = (v) => (usd ? Math.round(v * 100) / 100 : Math.round(v));
  const s1 = Number(sig && sig.suggested_buy1);
  const s2 = Number(sig && sig.suggested_buy2);
  const buy1 = s1 > 0 ? round(s1) : round(base * 0.97);
  let buy2 = s2 > 0 ? round(s2) : round(base * 0.94);
  if (buy2 > buy1) buy2 = buy1;
  return { buy1: buy1 > 0 ? buy1 : 1, buy2: buy2 > 0 ? buy2 : 1 };
}

// ── ① 개인 관심종목 ─────────────────────────────────────────

/** 데이터 로드 직후 호출: 개인 목록이 있으면 관심 탭 데이터를 그것으로 교체. */
export function applyPersonalWatchlist() {
  if (!state.signalsDoc) return;
  if (!state.defaultWatchlist) {
    state.defaultWatchlist = (state.signalsDoc.watchlist || []).map((w) => ({ ...w }));
  }
  const personal = state.personalWatchlist;
  state.signalsDoc.watchlist =
    personal !== null ? enrichWatchlist(personal, signals()) : state.defaultWatchlist.map((w) => ({ ...w }));
}

export function renderPersonalWatchBar() {
  const badge = byId("wl-personal-badge");
  const note = byId("wl-personal-note");
  const resetBtn = byId("wl-personal-reset");
  if (!badge || !note) return;
  const custom = state.personalWatchlist !== null;
  const count = (state.personalWatchlist || state.defaultWatchlist || []).length;
  badge.textContent = custom ? "내 맞춤 목록 사용 중" : "기본 목록 사용 중";
  badge.className = `badge ${custom ? "badge-emerald" : "badge-muted"}`;
  note.textContent = `${count}종목 · ${custom ? "이 브라우저에만 저장" : "서버 watchlist.json 시드"}`;
  if (resetBtn) resetBtn.classList.toggle("hidden", !custom);
}

function watchItemsForModal() {
  if (state.personalWatchlist !== null) return state.personalWatchlist;
  if (myWatchDraft === null) myWatchDraft = seedPersonalItems(state.defaultWatchlist || []);
  return myWatchDraft;
}

/** 모달 편집을 처음으로 실제 저장(이 순간부터 ‘내 맞춤 목록’이 된다). */
function commitDraft(items, message) {
  myWatchDraft = normalizePersonalItems(items);
  state.personalWatchlist = myWatchDraft;
  afterPersonalWatchChange(message);
}

function afterPersonalWatchChange(message) {
  savePersonalWatchlist(state.personalWatchlist || []);
  applyPersonalWatchlist();
  renderPersonalWatchBar();
  renderMyWatchModal();
  renderMySettingsSummary();
  if (appActions.renderWatchTab) appActions.renderWatchTab();
  if (appActions.renderStockList) appActions.renderStockList();
  if (state.selectedTicker && appActions.renderStockDetail) appActions.renderStockDetail();
  if (message) setFeedback("my-watch-feedback", message, "ok");
}

export function openMyWatchModal(triggerEl = null) {
  myWatchDraft = null;
  renderPersonalWatchBar();
  const searchEl = byId("my-watch-search");
  if (searchEl) searchEl.value = "";
  renderMyWatchResults("");
  renderMyWatchModal();
  setFeedback("my-watch-feedback", "");
  openSheet("my-watch-modal", triggerEl);
}

export function renderMyWatchModal() {
  const listEl = byId("my-watch-items");
  const countEl = byId("my-watch-count");
  const uniEl = byId("my-watch-universe-count");
  const items = watchItemsForModal();
  if (uniEl) {
    const n = signals().length;
    if (n > 0) uniEl.textContent = `${n}종목`;
  }
  if (countEl) {
    countEl.textContent = `${items.length} / ${PERSONAL_WATCH_CAP}`;
    countEl.className = `badge ${items.length >= PERSONAL_WATCH_CAP ? "badge-up" : items.length > 40 ? "badge-amber" : "badge-muted"}`;
  }
  if (!listEl) return;
  if (!items.length) {
    listEl.innerHTML = `<div class="hint">내 관심종목이 비어 있습니다. 위에서 종목을 검색해 추가하거나 [기본 감시 목록 불러오기]를 누르세요.</div>`;
    return;
  }
  listEl.innerHTML = items
    .map((it) => {
      const sig = signals().find((s) => String(s.code) === it.code) || null;
      const priceTxt = sig && sig.price ? fmtPrice(sig.price, sig.currency || "KRW") : "—";
      return `
        <div class="my-watch-row" data-code="${esc(it.code)}">
          <div class="my-watch-id">
            <strong>${esc(it.name)}</strong>
            <span class="wl-code">${esc(it.code)}</span>
            <span class="hint">현재 ${priceTxt}</span>
          </div>
          <label class="my-watch-num"><span>1차</span><input type="number" step="any" min="0.01" data-my-buy1="${esc(it.code)}" value="${it.buy1}" /></label>
          <label class="my-watch-num"><span>2차</span><input type="number" step="any" min="0.01" data-my-buy2="${esc(it.code)}" value="${it.buy2}" /></label>
          <label class="toggle-chk my-watch-hold"><input type="checkbox" data-my-hold="${esc(it.code)}" ${it.holding ? "checked" : ""} /> 보유</label>
          <button type="button" class="btn-secondary btn-compact" data-my-del="${esc(it.code)}" aria-label="${esc(it.name)} 삭제">삭제</button>
        </div>`;
    })
    .join("");
}

export function renderMyWatchResults(query) {
  const el = byId("my-watch-results");
  if (!el) return;
  const q = String(query || "").trim();
  const universeLabel = signals().length ? `${signals().length}종목` : "전체 종목";
  if (!q) {
    el.innerHTML = `<div class="hint">종목명·코드·티커로 검색하세요 (${universeLabel} 유니버스).</div>`;
    return;
  }
  const found = searchSignals(signals(), q, 8);
  if (!found.length) {
    el.innerHTML = `<div class="hint">검색 결과가 없습니다.</div>`;
    return;
  }
  const owned = new Set(watchItemsForModal().map((x) => x.code));
  el.innerHTML = found
    .map((s) => {
      const have = owned.has(String(s.code));
      return `
        <div class="my-watch-result">
          <div class="my-watch-id">
            <strong>${esc(s.name)}</strong>
            <span class="wl-code">${esc(s.code)}</span>
            <span class="hint">${fmtPrice(s.price, s.currency || "KRW")} · ${s.market === "US" ? "🇺🇸" : "🇰🇷"}</span>
          </div>
          <button type="button" class="btn-secondary btn-compact" data-my-add="${esc(s.code)}" ${have ? "disabled" : ""}>${have ? "추가됨" : "＋ 추가"}</button>
        </div>`;
    })
    .join("");
}

export function addPersonalStock(code) {
  const items = watchItemsForModal();
  if (items.length >= PERSONAL_WATCH_CAP) {
    setFeedback("my-watch-feedback", `내 관심종목은 최대 ${PERSONAL_WATCH_CAP}개까지 저장할 수 있습니다.`, "error");
    return;
  }
  if (items.some((x) => x.code === String(code))) return;
  const sig = signals().find((s) => String(s.code) === String(code));
  if (!sig) {
    const universeLabel = signals().length ? `${signals().length}종목` : "전체 종목";
    setFeedback("my-watch-feedback", `${universeLabel} 유니버스에서 종목을 찾지 못했습니다.`, "error");
    return;
  }
  const levels = defaultBuyLevels(sig);
  commitDraft(
    [
      ...items,
      {
        code: sig.code,
        name: sig.name,
        buy1: levels.buy1,
        buy2: levels.buy2,
        tp_pct: 2.5,
        sl_pct: -2,
      },
    ],
    `✅ ${sig.name} 추가 — 매수선을 눌러 바로 고칠 수 있습니다.`
  );
  renderMyWatchResults(byId("my-watch-search")?.value || "");
}

export function updatePersonalStock(code, patch, message = "") {
  const items = watchItemsForModal();
  const idx = items.findIndex((x) => x.code === String(code));
  if (idx < 0) return;
  const merged = { ...items[idx], ...patch };
  commitDraft([...items.slice(0, idx), merged, ...items.slice(idx + 1)], message);
}

export function removePersonalStock(code) {
  commitDraft(
    watchItemsForModal().filter((x) => x.code !== String(code)),
    "종목을 삭제했습니다."
  );
  renderMyWatchResults(byId("my-watch-search")?.value || "");
}

export function loadDefaultSeedIntoPersonal() {
  const seed = seedPersonalItems(state.defaultWatchlist || []);
  if (!seed.length) {
    setFeedback("my-watch-feedback", "기본 목록을 아직 불러오지 못했습니다. 새로고침 후 다시 시도하세요.", "error");
    return;
  }
  commitDraft(seed, `기본 watchlist.json ${seed.length}종목을 내 목록으로 불러왔습니다.`);
}

export function clearPersonalList() {
  commitDraft([], "내 관심종목을 모두 비웠습니다.");
}

/** 기본 목록으로 초기화 = 개인 목록 삭제 → 서버 watchlist.json 시드로 복귀. */
export function resetToDefaultWatchlist(skipConfirm = false) {
  if (!skipConfirm && typeof window !== "undefined" && typeof window.confirm === "function") {
    if (!window.confirm("내 관심종목·매수선을 지우고 기본 목록(서버 watchlist.json)으로 돌아갈까요?")) return;
  }
  clearPersonalWatchlist();
  myWatchDraft = null;
  applyPersonalWatchlist();
  renderPersonalWatchBar();
  renderMyWatchModal();
  renderMySettingsSummary();
  if (appActions.renderWatchTab) appActions.renderWatchTab();
  if (appActions.renderStockList) appActions.renderStockList();
  if (state.selectedTicker && appActions.renderStockDetail) appActions.renderStockDetail();
}

// ── ② 내 모의투자 ───────────────────────────────────────────

export function renderMySimTab() {
  const officialWrap = byId("sim-official-wrap");
  const mineWrap = byId("sim-mine-wrap");
  const mode = state.simMode === "mine" ? "mine" : "official";
  if (officialWrap) officialWrap.classList.toggle("hidden", mode === "mine");
  if (mineWrap) mineWrap.classList.toggle("hidden", mode !== "mine");
  document.querySelectorAll("#sim-mode-switch [data-sim-mode]").forEach((btn) => {
    const on = btn.dataset.simMode === mode;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-selected", String(on));
  });
  const note = byId("sim-mode-note");
  if (note) {
    note.textContent =
      mode === "mine"
        ? "내 계좌 · 이 브라우저에만 저장 (가상)"
        : "공식 자동 모의투자 · GitHub Actions가 30분마다 정산하는 벤치마크";
  }
  if (mode !== "mine") return;

  const account = state.mySim || loadMySim();
  const valuation = valueMySim(account, priceMapFromSignals(signals()), usdKrw());
  const kpis = byId("my-sim-kpis");
  if (kpis) {
    kpis.innerHTML = [
      ["내 가상 총자산", fmtKrw(valuation.total_krw), `시드 ${fmtKrw(valuation.initial_capital_krw)}`, ""],
      ["가용 현금", fmtKrw(valuation.cash_krw), `비중 ${fmtNum(valuation.cash_weight_pct, 1)}%`, ""],
      ["주식 평가액", fmtKrw(valuation.stock_krw), `보유 ${valuation.positions.length}종목`, ""],
      ["누적 수익률", fmtPct(Math.abs(valuation.return_pct) < 0.005 ? 0 : valuation.return_pct), `${valuation.pnl_krw >= 0 ? "+" : ""}${fmtKrw(valuation.pnl_krw)}`, pctClass(valuation.return_pct)],
    ]
      .map(
        ([label, val, sub, cls]) => `
        <div class="kpi-card">
          <span>${label}</span>
          <strong class="${cls}">${val}</strong>
          <div class="kpi-sub text-muted">${sub}</div>
        </div>`
      )
      .join("");
  }

  const compare = byId("my-sim-compare");
  if (compare) {
    const off = state.sim;
    if (off && Number.isFinite(Number(off.return_pct))) {
      const diff = valuation.return_pct - Number(off.return_pct);
      compare.innerHTML = `
        <span class="badge badge-muted">🏆 공식 자동 ${fmtPct(off.return_pct)} · ${fmtKrw(off.sim_total_krw)}</span>
        <span class="badge ${diff >= 0 ? "badge-up" : "badge-down"}">내 계좌 ${diff >= 0 ? "+" : ""}${diff.toFixed(2)}%p</span>
        <span class="hint">평가손익 ${valuation.unrealized_krw >= 0 ? "+" : ""}${fmtKrw(valuation.unrealized_krw)} · 실현손익 ${valuation.realized_krw >= 0 ? "+" : ""}${fmtKrw(valuation.realized_krw)} · 거래 ${valuation.trade_count}건</span>`;
    } else {
      compare.innerHTML = `<span class="hint">평가손익 ${valuation.unrealized_krw >= 0 ? "+" : ""}${fmtKrw(valuation.unrealized_krw)} · 실현손익 ${fmtKrw(valuation.realized_krw)}</span>`;
    }
  }

  const updated = byId("my-sim-updated");
  if (updated) {
    updated.textContent = account.updated_at ? `마지막 거래 ${fmtKstDateTime(account.updated_at).replace(/^업데이트\s*/, "")}` : "아직 거래 없음";
  }
  const seedInput = byId("my-sim-seed-input");
  if (seedInput && document.activeElement !== seedInput) seedInput.value = String(valuation.initial_capital_krw);

  renderMySimPositions(valuation, account);
  appActions.renderPortfolioDiagnostics?.("my-sim-diag-card", valuation.positions || []);
  renderMySimTrades(account);
  updateMyOrderInfo();
}

function renderMySimPositions(valuation, account) {
  const el = byId("my-sim-positions");
  if (!el) return;
  if (!valuation.positions.length) {
    el.innerHTML = `<div class="hint">보유 종목이 없습니다. 위에서 종목·수량을 넣고 [현재가 매수]를 누르면 가상 체결됩니다.</div>`;
    return;
  }
  el.innerHTML = valuation.positions
    .map(
      (p) => `
      <div class="my-pos-row">
        <div class="my-pos-id">
          <strong>${esc(p.name)}</strong>
          <span class="wl-code">${esc(p.code)}</span>
          <span class="hint">${p.shares}주 · 평단 ${fmtPrice(p.avg_price, p.currency)}</span>
        </div>
        <div class="my-pos-num">
          <strong class="${pctClass(p.return_pct)}">${fmtPct(p.return_pct)}</strong>
          <span class="hint">평가 ${fmtKrw(p.eval_krw)} · 손익 ${p.pnl_krw >= 0 ? "+" : ""}${fmtKrw(p.pnl_krw)}</span>
        </div>
        <button type="button" class="btn-secondary btn-compact" data-my-sell="${esc(p.ticker)}">전량 매도</button>
      </div>`
    )
    .join("");
  el.querySelectorAll("[data-my-sell]").forEach((btn) => {
    btn.addEventListener("click", () => sellMyPosition(btn.dataset.mySell));
  });
}

function renderMySimTrades(account) {
  const el = byId("my-sim-trades");
  if (!el) return;
  const trades = (account.trades || []).slice(0, 30);
  if (!trades.length) {
    el.innerHTML = `<div class="hint">아직 거래 없음 — 위에서 종목·수량을 넣고 [현재가 매수]로 시작하세요.</div>`;
    return;
  }
  el.innerHTML = trades
    .map((t) => {
      const isBuy = t.action === "BUY";
      const when = t.at ? String(t.at).slice(5, 16).replace("T", " ") : "";
      const pnl = !isBuy && Number.isFinite(Number(t.realized_krw))
        ? ` · 실현 <strong class="${pctClass(t.realized_krw)}">${t.realized_krw >= 0 ? "+" : ""}${fmtKrw(t.realized_krw)}</strong>`
        : "";
      return `
        <div class="my-trade-row">
          <span class="badge ${isBuy ? "badge-up" : "badge-down"}">${isBuy ? "매수" : "매도"}</span>
          <span class="my-trade-name">${esc(t.name)} <span class="wl-code">${esc(t.code)}</span></span>
          <span class="hint">${t.shares}주 @ ${fmtPrice(t.price, t.currency)} · ${fmtKrw(t.amount_krw)}${pnl}</span>
          <span class="hint my-trade-when">${esc(when)}</span>
        </div>`;
    })
    .join("");
}

export function setSimMode(mode) {
  saveSimMode(mode);
  renderMySimTab();
}

function updateMyOrderInfo() {
  const el = byId("my-sim-order-info");
  const input = byId("my-sim-stock-input");
  if (!el) return;
  const q = String(input?.value || "").trim();
  if (!q) {
    el.textContent = "";
    myOrder.signal = null;
    return;
  }
  const sig = resolveSignal(signals(), q);
  myOrder.signal = sig;
  if (!sig) {
    el.textContent = "일치하는 종목이 없습니다.";
    return;
  }
  const held = (state.mySim?.positions || []).find((p) => p.ticker === sig.ticker);
  el.textContent = `${sig.name} (${sig.code}) · 현재가 ${fmtPrice(sig.price, sig.currency || "KRW")}${held ? ` · 보유 ${held.shares}주` : ""}`;
}

export function fillMySimStockList() {
  const dl = byId("my-sim-stock-list");
  if (!dl) return;
  const rows = (state.signalsDoc?.signals || []).map((s) => `<option value="${esc(s.name)}">${esc(s.code)} · ${esc(s.name)}</option>`);
  dl.innerHTML = rows.join("");
}

export function submitMyOrder(action) {
  const input = byId("my-sim-stock-input");
  const qtyEl = byId("my-sim-qty");
  const sig = resolveSignal(signals(), input?.value || "") || myOrder.signal;
  if (!sig) {
    setFeedback("my-sim-feedback", "종목을 먼저 선택하세요 (이름·코드 입력).", "error");
    return;
  }
  const shares = Number(qtyEl?.value);
  const account = state.mySim || loadMySim();
  const result = executeMyTrade(
    account,
    {
      action,
      code: sig.code,
      ticker: sig.ticker,
      name: sig.name,
      market: sig.market,
      currency: sig.currency,
      price: Number(sig.price),
      shares,
      usdkrw: usdKrw(),
    },
    nowKstIso()
  );
  if (!result.ok) {
    setFeedback("my-sim-feedback", result.error, "error");
    return;
  }
  saveMySim(result.account);
  if (qtyEl) qtyEl.value = "";
  renderMySimTab();
  setFeedback(
    "my-sim-feedback",
    `${action === "BUY" ? "매수" : "매도"} 체결 · ${sig.name} ${result.trade.shares}주 @ ${fmtPrice(result.trade.price, result.trade.currency)} (수수료 ${fmtKrw(result.trade.fee_krw)}${result.trade.tax_krw ? ` · 거래세 ${fmtKrw(result.trade.tax_krw)}` : ""})`,
    "ok"
  );
}

function sellMyPosition(ticker) {
  const account = state.mySim || loadMySim();
  const pos = (account.positions || []).find((p) => p.ticker === ticker);
  if (!pos) return;
  const sig = signals().find((s) => s.ticker === ticker) || null;
  if (!sig || !(Number(sig.price) > 0)) {
    setFeedback("my-sim-feedback", "현재가를 확인할 수 없어 매도하지 못했습니다.", "error");
    return;
  }
  const result = executeMyTrade(
    account,
    {
      action: "SELL",
      code: pos.code,
      ticker: pos.ticker,
      name: pos.name,
      market: pos.market,
      currency: pos.currency,
      price: Number(sig.price),
      shares: pos.shares,
      usdkrw: usdKrw(),
    },
    nowKstIso()
  );
  if (!result.ok) {
    setFeedback("my-sim-feedback", result.error, "error");
    return;
  }
  saveMySim(result.account);
  renderMySimTab();
  setFeedback("my-sim-feedback", `${pos.name} ${pos.shares}주 전량 매도 · 실현손익 ${result.trade.realized_krw >= 0 ? "+" : ""}${fmtKrw(result.trade.realized_krw)}`, "ok");
}

export function applyMySimSeed() {
  const input = byId("my-sim-seed-input");
  const raw = Number(input?.value);
  if (!Number.isFinite(raw) || raw < 100000) {
    setFeedback("my-sim-feedback", "시드는 10만 원 이상으로 입력하세요.", "error");
    return;
  }
  const hasHistory = (state.mySim?.trades || []).length > 0;
  if (hasHistory && typeof window !== "undefined" && typeof window.confirm === "function") {
    if (!window.confirm("시드를 새로 적용하면 기존 가상 보유·거래 이력이 사라집니다. 계속할까요?")) return;
  }
  saveMySim(createMySim(raw, nowKstIso()));
  renderMySimTab();
  setFeedback("my-sim-feedback", `가상 시드 ${fmtKrw(raw)} 로 새로 시작했습니다.`, "ok");
}

export function resetMySim() {
  saveMySim(createMySim(MY_SIM_DEFAULT_SEED, nowKstIso()));
  renderMySimTab();
}

// ── ③ 텔레그램 봇 + n8n 내보내기 ────────────────────────────

function currentWatchItemsForExport() {
  if (state.personalWatchlist && state.personalWatchlist.length) return state.personalWatchlist;
  return seedPersonalItems(state.defaultWatchlist || []);
}

function renderMySettingsSummary() {
  const note = byId("my-set-watch-note");
  if (!note) return;
  const items = currentWatchItemsForExport();
  const custom = state.personalWatchlist !== null;
  note.textContent = `${items.length}종목 (${custom ? "내 맞춤 목록" : "기본 시드"}) · n8n JSON에 1차/2차 매수선이 그대로 들어갑니다.`;
  renderBotStatus();
}

function renderBotStatus() {
  const el = byId("my-bot-status");
  const cfg = state.botConfig || { token: "", chatId: "" };
  const cfgOk = validateBotConfig(cfg.token, cfg.chatId);
  if (el) {
    if (cfg.token && cfg.chatId && cfgOk.ok) {
      el.innerHTML = `🟢 연결됨 · 토큰 ${esc(maskBotToken(cfg.token))} · Chat ID ${esc(cfg.chatId)}`;
    } else if (cfg.token || cfg.chatId) {
      el.innerHTML = `🟡 입력값을 확인하세요 · ${esc(cfgOk.error || "토큰과 Chat ID를 모두 입력하세요.")}`;
    } else {
      el.textContent = "⚪ 봇 미연결 — 아래에 @BotFather 토큰과 Chat ID를 넣으면 테스트 알림과 n8n 내보내기에 쓰입니다.";
    }
  }
  const tokenInput = byId("my-bot-token");
  const chatInput = byId("my-bot-chat");
  if (tokenInput) {
    tokenInput.placeholder = cfg.token ? `저장됨 (${maskBotToken(cfg.token)}) — 교체 시 입력` : "123456789:AAH… (@BotFather)";
    if (document.activeElement !== tokenInput) tokenInput.value = "";
  }
  if (chatInput && document.activeElement !== chatInput) chatInput.value = cfg.chatId || "";
  const clearBtn = byId("my-bot-clear");
  if (clearBtn) clearBtn.classList.toggle("hidden", !(cfg.token || cfg.chatId));
}

export function openMySettingsModal(triggerEl = null) {
  myWatchDraft = null;
  renderMySettingsSummary();
  setFeedback("my-bot-feedback", "");
  setFeedback("my-n8n-feedback", "");
  setFeedback("my-backup-feedback", "");
  openSheet("my-settings-modal", triggerEl);
}

export function saveBotSettings() {
  const token = String(byId("my-bot-token")?.value || "").trim();
  const chatId = String(byId("my-bot-chat")?.value || "").trim();
  const current = state.botConfig || { token: "", chatId: "" };
  const nextToken = token || current.token;
  const nextChat = chatId || current.chatId;
  const check = validateBotConfig(nextToken, nextChat);
  if (!check.ok) {
    setFeedback("my-bot-feedback", check.error, "error");
    return;
  }
  saveBotConfig({ token: nextToken, chatId: nextChat });
  renderBotStatus();
  setFeedback("my-bot-feedback", nextToken ? "✅ 봇 설정을 이 브라우저에 저장했습니다." : "저장된 봇 설정이 없습니다.", "ok");
}

export function clearBotSettings() {
  saveBotConfig({ token: "", chatId: "" });
  renderBotStatus();
  setFeedback("my-bot-feedback", "저장된 봇 토큰·Chat ID를 삭제했습니다.", "info");
}

export async function testTelegramSend() {
  const typedToken = String(byId("my-bot-token")?.value || "").trim();
  const typedChat = String(byId("my-bot-chat")?.value || "").trim();
  const cfg = state.botConfig || { token: "", chatId: "" };
  const token = typedToken || cfg.token;
  const chatId = typedChat || cfg.chatId;
  const check = validateBotConfig(token, chatId);
  if (!check.ok) {
    setFeedback("my-bot-feedback", check.error, "error");
    return;
  }
  const btn = byId("my-bot-test");
  if (btn) btn.disabled = true;
  setFeedback("my-bot-feedback", "텔레그램으로 테스트 알림을 보내는 중…", "info");
  try {
    const res = await fetch(telegramSendUrl(token), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chat_id: chatId,
        text: telegramTestText(currentWatchItemsForExport().length),
        disable_web_page_preview: true,
      }),
    });
    let payload = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
    if (res.ok && payload && payload.ok) {
      if (typedToken || typedChat) saveBotConfig({ token, chatId });
      renderBotStatus();
      setFeedback("my-bot-feedback", "✅ 테스트 알림을 보냈습니다. 텔레그램에서 확인하세요.", "ok");
    } else {
      const desc = payload && payload.description ? payload.description : "";
      setFeedback("my-bot-feedback", explainTelegramError(res.status, desc), "error");
    }
  } catch {
    setFeedback(
      "my-bot-feedback",
      "텔레그램에 닿지 못했습니다(네트워크·광고 차단 확장 확인). 토큰이 맞다면 잠시 뒤 다시 시도하세요.",
      "error"
    );
  } finally {
    if (btn) btn.disabled = false;
  }
}

function botConfigForExport() {
  const saved = state.botConfig || { token: "", chatId: "" };
  const typedToken = String(byId("my-bot-token")?.value || "").trim();
  const typedChat = String(byId("my-bot-chat")?.value || "").trim();
  const token = typedToken || saved.token;
  const chatId = typedChat || saved.chatId;
  const check = validateBotConfig(token, chatId);
  return check.ok && token && chatId ? { token, chatId } : saved;
}

function n8nWorkflow() {
  const cfg = botConfigForExport();
  return buildPersonalN8nWorkflow({
    items: currentWatchItemsForExport(),
    token: cfg.token,
    chatId: cfg.chatId,
    generatedAt: nowKstIso(),
  });
}

function downloadJson(filename, obj) {
  const blob = new Blob([JSON.stringify(obj, null, 2) + "\n"], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function downloadN8nWorkflow() {
  const wf = n8nWorkflow();
  const stamp = nowKstIso().slice(0, 10).replace(/-/g, "");
  downloadJson(`stock-platform-my-buyline-${stamp}.json`, wf);
  const configured = wf.meta.telegramConfigured;
  setFeedback(
    "my-n8n-feedback",
    configured
      ? "✅ 내 관심종목·매수선과 봇 토큰이 들어간 n8n JSON을 내려받았습니다. n8n에서 Import from file 하세요. (토큰이 들어 있으니 공유 금지)"
      : "✅ 내 관심종목·매수선으로 n8n JSON을 내려받았습니다. 토큰 미입력이라 YOUR_TELEGRAM_BOT_TOKEN / YOUR_CHAT_ID 자리표시자로 생성됐습니다.",
    "ok"
  );
}

export async function copyN8nWorkflow(btn) {
  const text = JSON.stringify(n8nWorkflow(), null, 2);
  try {
    await navigator.clipboard.writeText(text);
    if (btn) {
      const orig = btn.textContent;
      btn.textContent = "✅ 복사됨";
      setTimeout(() => {
        btn.textContent = orig;
      }, 1600);
    }
    setFeedback("my-n8n-feedback", "✅ 클립보드에 복사했습니다. n8n > Import from clipboard 에 붙여넣으세요.", "ok");
  } catch {
    if (typeof window !== "undefined" && typeof window.prompt === "function") {
      window.prompt("아래 n8n JSON을 복사하세요:", text);
    }
    setFeedback("my-n8n-feedback", "클립보드가 차단되어 직접 복사 창을 띄웠습니다. [JSON 다운로드]를 쓰는 편이 편합니다.", "info");
  }
}

// ── ④ 백업 · 복원 · 초기화 ──────────────────────────────────

export function exportPersonalBackup() {
  const doc = buildPersonalBackup({
    watchItems: state.personalWatchlist || [],
    mySim: state.mySim,
    bot: state.botConfig,
    exportedAt: nowKstIso(),
  });
  const stamp = nowKstIso().slice(0, 10).replace(/-/g, "");
  downloadJson(`stock-platform-personal-backup-${stamp}.json`, doc);
  setFeedback("my-backup-feedback", "✅ 관심종목·내 모의투자·봇 설정을 JSON으로 내보냈습니다.", "ok");
}

export function importPersonalBackupFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    const parsed = parsePersonalBackup(String(reader.result || ""));
    if (!parsed.ok) {
      setFeedback("my-backup-feedback", parsed.error, "error");
      return;
    }
    const data = parsed.data;
    if (data.watchlist && data.watchlist.length) {
      state.personalWatchlist = data.watchlist;
      savePersonalWatchlist(data.watchlist);
      applyPersonalWatchlist();
    }
    if (data.my_sim) saveMySim(data.my_sim);
    if (data.bot) saveBotConfig(data.bot);
    renderPersonalWatchBar();
    renderMySettingsSummary();
    renderMyWatchModal();
    renderMySimTab();
    if (appActions.renderWatchTab) appActions.renderWatchTab();
    if (appActions.renderStockList) appActions.renderStockList();
    setFeedback(
      "my-backup-feedback",
      `✅ 복원 완료 — 관심종목 ${data.watchlist?.length || 0}종목 · 내 모의투자 ${data.my_sim ? "포함" : "없음"} · 봇 설정 ${data.bot ? "포함" : "없음"}`,
      "ok"
    );
  };
  reader.readAsText(file);
}

export function resetAllPersonal() {
  if (typeof window !== "undefined" && typeof window.confirm === "function") {
    if (!window.confirm("이 브라우저의 내 관심종목·내 모의투자·봇 설정을 모두 지울까요? 되돌릴 수 없습니다(백업을 먼저 내보내세요).")) return;
  }
  clearPersonalWatchlist();
  saveBotConfig({ token: "", chatId: "" });
  resetMySim();
  applyPersonalWatchlist();
  renderPersonalWatchBar();
  renderMySettingsSummary();
  renderMyWatchModal();
  renderMySimTab();
  if (appActions.renderWatchTab) appActions.renderWatchTab();
  if (appActions.renderStockList) appActions.renderStockList();
  closeSheet("my-settings-modal");
  closeSheet("my-watch-modal");
}

export function bindMyWatchModalEvents() {
  const search = byId("my-watch-search");
  if (search) {
    search.addEventListener("input", (e) => renderMyWatchResults(e.target.value));
  }
  const results = byId("my-watch-results");
  if (results) {
    results.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-my-add]");
      if (btn) addPersonalStock(btn.dataset.myAdd);
    });
  }
  const items = byId("my-watch-items");
  if (items) {
    items.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-my-del]");
      if (btn) removePersonalStock(btn.dataset.myDel);
    });
    items.addEventListener("change", (e) => {
      const t = e.target;
      if (t.matches("[data-my-buy1]")) {
        const v = Number(t.value);
        if (!(v > 0)) {
          setFeedback("my-watch-feedback", "1차 매수선은 0보다 커야 합니다.", "error");
          renderMyWatchModal();
          return;
        }
        updatePersonalStock(t.dataset.myBuy1, { buy1: v, buy2: Math.min(Number(t.closest(".my-watch-row")?.querySelector("[data-my-buy2]")?.value) || v * 0.97, v) }, "매수선을 저장했습니다.");
      } else if (t.matches("[data-my-buy2]")) {
        const v = Number(t.value);
        if (!(v > 0)) {
          setFeedback("my-watch-feedback", "2차 매수선은 0보다 커야 합니다.", "error");
          renderMyWatchModal();
          return;
        }
        const b1 = Number(t.closest(".my-watch-row")?.querySelector("[data-my-buy1]")?.value);
        updatePersonalStock(t.dataset.myBuy2, { buy2: b1 > 0 ? Math.min(v, b1) : v }, "매수선을 저장했습니다.");
      } else if (t.matches("[data-my-hold]")) {
        updatePersonalStock(t.dataset.myHold, { holding: t.checked === true }, "보유 표시를 저장했습니다.");
      }
    });
  }
  byId("my-watch-seed-btn")?.addEventListener("click", () => loadDefaultSeedIntoPersonal());
  byId("my-watch-clear-btn")?.addEventListener("click", () => clearPersonalList());
  byId("my-watch-settings-btn")?.addEventListener("click", (e) => {
    closeSheet("my-watch-modal");
    openMySettingsModal(e.currentTarget);
  });
}

export function bindMySimEvents() {
  document.querySelectorAll("#sim-mode-switch [data-sim-mode]").forEach((btn) => {
    btn.addEventListener("click", () => setSimMode(btn.dataset.simMode));
  });
  byId("my-sim-stock-input")?.addEventListener("input", updateMyOrderInfo);
  byId("my-sim-stock-input")?.addEventListener("change", updateMyOrderInfo);
  byId("my-sim-buy-btn")?.addEventListener("click", () => submitMyOrder("BUY"));
  byId("my-sim-sell-btn")?.addEventListener("click", () => submitMyOrder("SELL"));
  byId("my-sim-seed-apply")?.addEventListener("click", () => applyMySimSeed());
}

export function bindMySettingsEvents() {
  byId("my-bot-save")?.addEventListener("click", () => saveBotSettings());
  byId("my-bot-test")?.addEventListener("click", () => testTelegramSend());
  byId("my-bot-clear")?.addEventListener("click", () => clearBotSettings());
  byId("my-n8n-download")?.addEventListener("click", () => downloadN8nWorkflow());
  byId("my-n8n-copy")?.addEventListener("click", (e) => copyN8nWorkflow(e.currentTarget));
  byId("my-set-watch-manage")?.addEventListener("click", (e) => {
    closeSheet("my-settings-modal");
    openMyWatchModal(e.currentTarget);
  });
  byId("my-backup-export")?.addEventListener("click", () => exportPersonalBackup());
  byId("my-backup-import-btn")?.addEventListener("click", () => byId("my-backup-file")?.click());
  byId("my-backup-file")?.addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    importPersonalBackupFile(file);
    e.target.value = "";
  });
  byId("my-backup-reset")?.addEventListener("click", () => resetAllPersonal());
}
