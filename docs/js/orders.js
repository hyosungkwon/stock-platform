import { GH_DISPATCH_API, GH_ORDERS_API, GH_ORDERS_LOG, DEFAULT_SIM_SETTINGS } from "./constants.js";
import { appActions, findSignal, getStoredPat, state } from "./state.js";
import { b64utf8, decodeB64Utf8, esc, fetchOptionalJson, fmtKrw, fmtNum, fmtPrice, nowKstIso, openSheet } from "./utils.js";

export const simOrderState = {
  ticker: "",
  code: "",
  name: "",
  currency: "KRW",
  market: "KR",
  price: 0,
  action: "BUY",
  pollTimer: null,
};

// §9.5 주문 거절 코드 → 한 줄 안내 (원문 메시지는 그대로 함께 보여 준다)
export const ORDER_REJECT_REASONS = {
  INSUFFICIENT_CASH: "가용 현금이 부족합니다.",
  QTY_EXCEEDS_POSITION: "보유 수량보다 많이 매도할 수 없습니다.",
  PRICE_OUT_OF_RANGE: "지정가가 현재가 허용 범위를 벗어났습니다.",
  ORDER_EXCEEDS_MAX: "1회 수동 주문 상한을 넘었습니다.",
  EXPIRED: "지정가 주문이 24시간 안에 체결되지 않아 만료됐습니다.",
};

export function describeReject(code) {
  return ORDER_REJECT_REASONS[String(code || "")] || "정산 엔진이 주문을 거절했습니다.";
}

/** 1회 수동 주문 상한 — sim.json(스냅샷 반영값) → 브라우저 설정 → 기본값 순서로 읽는다(하드코딩 금지). */
export function getMaxOrderKrw() {
  const fromSnapshot = Number(state.sim?.strategy?.max_order_krw);
  if (Number.isFinite(fromSnapshot) && fromSnapshot > 0) return fromSnapshot;
  const fromSettings = Number(state.simSettings?.max_order_krw);
  if (Number.isFinite(fromSettings) && fromSettings > 0) return fromSettings;
  return Number(DEFAULT_SIM_SETTINGS.max_order_krw || 3000000);
}

function syncOrderSubmitEnabled(overCap) {
  const btn = document.getElementById("ord-submit-btn");
  if (!btn) return;
  btn.disabled = !getStoredPat() || Boolean(overCap);
  btn.classList.toggle("is-capped", Boolean(overCap));
}

export function setSimOrderFeedback(msg, kind = "ok") {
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

export function renderSimOrdersLog() {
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
      const reasonTxt = ok ? "" : describeReject(r.reason_code);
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
                <span title="${esc(r.message || "")}">· ${esc(reasonTxt || r.message || "")}</span>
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

export function findSimPosition(ticker) {
  return ((state.sim && state.sim.positions) || []).find((p) => p.ticker === ticker) || null;
}

export function updateSimOrderPreview() {
  const prevEl = document.getElementById("sim-order-preview");
  const capEl = document.getElementById("ord-cap-warn");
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
    if (capEl) capEl.classList.add("hidden");
    syncOrderSubmitEnabled(false);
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
  const maxOrderKrw = getMaxOrderKrw();
  const overCap = simOrderState.action === "BUY" && maxOrderKrw > 0 && amountKrw > maxOrderKrw;

  prevEl.textContent = `예상 금액 ${fmtKrw(amountKrw)} · 예상 수수료 ${fmtKrw(fee)}${taxTxt}`;
  if (capEl) {
    capEl.classList.toggle("hidden", !overCap);
    capEl.textContent = overCap
      ? `⚠️ 1회 주문 상한 ${fmtKrw(maxOrderKrw)} 초과 — 예상 ${fmtKrw(amountKrw)}. 수량을 줄이거나 현금·비중을 확인하세요.`
      : "";
  }
  syncOrderSubmitEnabled(overCap);
}

export function syncSimOrderActionUI() {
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

export function openSimOrderModal(ticker, defaultAction = "BUY", triggerEl = null) {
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
  if (patBtn) patBtn.classList.toggle("hidden", hasPat);
  syncOrderSubmitEnabled(false);
  if (!hasPat) {
    setSimOrderFeedback("GitHub PAT가 설정되지 않았습니다. [PAT 연결하기]로 먼저 연결하세요.", "info");
  } else {
    setSimOrderFeedback("");
  }

  syncSimOrderActionUI();
  openSheet("sim-order-modal", triggerEl);
}

export function trimOrdersLocal(orders, maxOrders = 200) {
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

export function pollOrderResult(orderId) {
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
            setSimOrderFeedback(`⚠ 거절 (${hit.reason_code || "REJECTED"}) — ${describeReject(hit.reason_code)}${hit.message ? ` · 엔진 원문: ${hit.message}` : ""}`, "error");
          }
          await appActions.loadAllData(true);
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

export async function submitSimOrder({ action, code, name, qty, price, note }) {
  const pat = getStoredPat();
  if (!pat) {
    setSimOrderFeedback("먼저 GitHub PAT를 연결하세요.", "error");
    return false;
  }
  const submitBtn = document.getElementById("ord-submit-btn");
  if (submitBtn) submitBtn.disabled = true;
  setSimOrderFeedback("sim_orders.json에 가상 주문 기록 중…", "info");

  // §9.5 상한 사전 차단 — 서버(core/orders.py)도 ORDER_EXCEEDS_MAX 로 거절한다.
  const fxPre = simOrderState.currency === "KRW" ? 1 : Number(state.sim?.usdkrw || state.market?.usdkrw || 1400);
  const unitPre = Number(price) > 0 ? Number(price) : simOrderState.price;
  const amountPre = Math.round(Number(qty) * Number(unitPre) * fxPre);
  const maxOrderKrw = getMaxOrderKrw();
  if (action === "BUY" && maxOrderKrw > 0 && amountPre > maxOrderKrw) {
    setSimOrderFeedback(`⚠️ 1회 주문 상한 ${fmtKrw(maxOrderKrw)} 초과 (예상 ${fmtKrw(amountPre)}) — 수량을 줄여 다시 시도하세요.`, "error");
    updateSimOrderPreview();
    return false;
  }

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
    updateSimOrderPreview();
  }
}
