import { GH_DISPATCH_API, GH_WL_API, WL_MAX_CAP, WL_WARN_CAP } from "./constants.js";
import { appActions, getStoredPat, maskPat, setStoredPat, state } from "./state.js";
import { b64utf8, decodeB64Utf8, esc, fetchJson, fmtKstDateTime, fmtKstTimeOnly, fmtNum, fmtPrice, nowKstIso, openSheet } from "./utils.js";

export const wlEditor = {
  connected: false,
  sha: null,
  updatedAt: "",
  orig: [],
  draft: [],
  editIndex: -1,
  pollTimer: null,
};

export function sanitizeWatchItem(raw) {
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

export function setWlFeedback(msg, kind = "ok") {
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

export function computeWatchDiff(origList, draftList) {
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

export function renderWlEditorState() {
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

export function resetWlForm() {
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

export function populateWlForm(idx) {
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

export function readAndValidateWlForm() {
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

export async function fetchWatchlistFromGithub(pat, preserveDraft = false) {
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

export function startSnapshotSyncPolling(prevGeneratedAt) {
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
        await appActions.loadAllData(true);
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

export async function saveWatchlistToGithub() {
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

export async function dispatchSnapshotWorkflow() {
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

export function openWatchlistModal(triggerEl) {
  // Phase 11: 이 모달은 “서버 watchlist.json 공유 목록”용 고급 기능 → 기본 시드(서버 목록)를 사용한다.
  const fallbackList = (state.defaultWatchlist || (state.signalsDoc && state.signalsDoc.watchlist) || []).map(sanitizeWatchItem);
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

export function buildTelegramAddSentence() {
  const code = (document.getElementById("wlf-code")?.value || "035720").trim();
  const name = (document.getElementById("wlf-name")?.value || "카카오").trim();
  const buy1 = document.getElementById("wlf-buy1")?.value || "30400";
  const buy2 = document.getElementById("wlf-buy2")?.value || "29800";
  const tp = document.getElementById("wlf-tp-pct")?.value || "2.5";
  const sl = document.getElementById("wlf-sl-pct")?.value || "-2";
  const hold = document.getElementById("wlf-holding")?.checked ? "보유 중" : "보유 아님";
  return `관심종목 추가해줘 — ${code} ${name} / 1차 ${fmtNum(buy1)} / 2차 ${fmtNum(buy2)} / 익절 +${tp}% / 손절 ${sl}% / ${hold}`;
}

export function buildTelegramDelSentence() {
  const code = (document.getElementById("wlf-code")?.value || wlEditor.draft[0]?.code || "042660").trim();
  const name = (document.getElementById("wlf-name")?.value || wlEditor.draft[0]?.name || "한화오션").trim();
  return `관심종목 삭제해줘 — ${code} ${name}`;
}

let _suggestCandidates = [];

export function setSuggestFeedback(msg, kind = "ok") {
  const el = document.getElementById("wl-suggest-feedback");
  if (!el) return;
  if (!msg) { el.classList.add("hidden"); el.textContent = ""; return; }
  el.classList.remove("hidden", "is-error", "is-info");
  if (kind === "error") el.classList.add("is-error");
  else if (kind === "info") el.classList.add("is-info");
  el.textContent = msg;
}

export function openSuggestLevelsModal(tickersFilter = null, triggerEl = null) {
  const btTickers = state.backtestStrategies?.tickers || {};
  const wlList = state.defaultWatchlist || (state.signalsDoc && state.signalsDoc.watchlist) || [];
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

export async function applySelectedSuggestedLevels() {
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
