import { GEMINI_LIVE_MODEL } from "./constants.js";
import { getStoredGeminiKey, maskGeminiKey, state } from "./state.js";
import { esc, fmtKstDateTime, fmtKstTimeOnly, fmtNum, fmtPct, fmtPrice, humanizeSignalText, openSheet } from "./utils.js";
import { openTicker } from "./nav.js";

const DEBATE_DISCLAIMER = "AI 3관점 의견 · 공개 지표만 사용 · 투자 조언 아님";
const DEBATE_DISCLAIMER_RULE = "지표 기반 규칙 요약(LLM 미사용) · 공개 지표만 사용 · 투자 조언 아님";

/** 3관점 토론이 LLM이 아니라 규칙(rule)으로 생성됐는지 — 카드 제목을 정직하게 바꾼다(P1). */
export function isRuleDebate(doc) {
  const items = Array.isArray(doc?.items) ? doc.items : [];
  if (!items.length) return true;
  const provider = String(doc?.provider || "").toLowerCase();
  if (provider && provider !== "rule" && provider !== "none") return false;
  return items.every((it) => (it.source || "rule") === "rule");
}
const DEBATE_STANCE_LABELS = { buy: "매수 우위", watch: "관망", reduce: "매도 우위" };

function debateStanceBadgeClass(stance) {
  if (stance === "buy") return "badge-up";
  if (stance === "reduce") return "badge-down";
  return "badge-muted";
}

function renderDebateGridHtml(item) {
  return `
    <div class="ai-debate-cols">
      <div class="ai-debate-col ai-debate-bull">
        <div class="ai-debate-col-head">🐂 강세 관점</div>
        <p class="ai-debate-col-body">${esc(humanizeSignalText(item.bull || ""))}</p>
      </div>
      <div class="ai-debate-col ai-debate-bear">
        <div class="ai-debate-col-head">🐻 약세 관점 <span class="hint">(매도 논리)</span></div>
        <p class="ai-debate-col-body">${esc(humanizeSignalText(item.bear || ""))}</p>
      </div>
      <div class="ai-debate-col ai-debate-risk">
        <div class="ai-debate-col-head">🛡 리스크 점검 <span class="hint">(손절선 타당성)</span></div>
        <p class="ai-debate-col-body">${esc(humanizeSignalText(item.risk || ""))}</p>
      </div>
    </div>`;
}

export function renderAiDebateSection() {
  const sec = document.getElementById("ai-debate-section");
  const listEl = document.getElementById("ai-debate-list");
  const stampEl = document.getElementById("ai-debate-stamp");
  const footEl = document.getElementById("ai-debate-footnote");
  if (!sec || !listEl) return;

  const doc = state.aiDebate;
  const items = Array.isArray(doc?.items) ? doc.items.slice(0, 3) : [];
  if (!doc || !items.length) {
    sec.classList.add("hidden");
    listEl.innerHTML = "";
    return;
  }

  const ruleOnly = isRuleDebate(doc);
  const titleEl = document.getElementById("ai-debate-title");
  if (titleEl) {
    titleEl.innerHTML = ruleOnly
      ? '🗣 지표 기반 3관점 요약 <span class="badge badge-muted">LLM 미사용 · 최대 3종목</span>'
      : '🗣 핵심 종목 3관점 AI 토론 <span class="badge badge-muted">AI · 최대 3종목</span>';
  }
  const stamp = doc.generated_at ? fmtKstDateTime(doc.generated_at, false) : "";
  if (stampEl) stampEl.textContent = stamp ? `기준 ${stamp}` : "";
  if (footEl) {
    const disc = ruleOnly ? DEBATE_DISCLAIMER_RULE : (doc.disclaimer || DEBATE_DISCLAIMER);
    footEl.textContent = stamp ? `${disc} · 기준 ${stamp}` : disc;
  }

  listEl.innerHTML = items
    .map((item) => {
      const stance = item.stance || "watch";
      const stanceLbl = item.stance_label || DEBATE_STANCE_LABELS[stance] || "관망";
      const badgeCls = debateStanceBadgeClass(stance);
      const cur = item.currency || (String(item.ticker || "").endsWith(".KS") || String(item.ticker || "").endsWith(".KQ") ? "KRW" : "USD");
      const priceTxt = item.price != null ? fmtPrice(item.price, cur) : "";
      const blindBadge = typeof item.blind_score === "number"
        ? `<span class="badge badge-muted" title="종목명 편향을 배제한 순수 지표 매력도(0~10)">블라인드 ${item.blind_score.toFixed(1)}점</span>`
        : "";
      const reasonTag = item.selected_reason
        ? `<span class="hint ai-debate-reason">${esc(item.selected_reason)}</span>`
        : "";

      return `
        <article class="ai-debate-card" data-open-ticker="${esc(item.ticker || "")}">
          <div class="ai-debate-card-head">
            <div class="ai-debate-title-group">
              <strong class="ai-debate-name">${esc(item.name || item.ticker)}</strong>
              ${priceTxt ? `<span class="ai-debate-price">${esc(priceTxt)}</span>` : ""}
              ${reasonTag}
            </div>
            <div class="ai-debate-badges">
              ${blindBadge}
              <span class="badge ${badgeCls}">${esc(stanceLbl)}</span>
            </div>
          </div>
          ${renderDebateGridHtml(item)}
        </article>`;
    })
    .join("");

  listEl.querySelectorAll("[data-open-ticker]").forEach((el) => {
    el.addEventListener("click", () => {
      const tk = el.dataset.openTicker;
      if (tk) openTicker(tk);
    });
  });

  sec.classList.remove("hidden");
}

export function renderDetailDebateCard(sig) {
  const existing = document.getElementById("detail-debate-card");
  const aiCard = document.getElementById("detail-ai-card");
  if (!aiCard) return;

  const doc = state.aiDebate;
  const items = Array.isArray(doc?.items) ? doc.items : [];
  const match = sig ? items.find((it) => it && it.ticker === sig.ticker) : null;

  if (!match) {
    if (existing) existing.remove();
    return;
  }

  const card = existing || document.createElement("details");
  card.id = "detail-debate-card";
  card.className = "card mc-card detail-debate-card";

  const stance = match.stance || "watch";
  const stanceLbl = match.stance_label || DEBATE_STANCE_LABELS[stance] || "관망";
  const badgeCls = debateStanceBadgeClass(stance);
  const stamp = doc?.generated_at ? fmtKstDateTime(doc.generated_at, false) : "";
  const ruleOnly = isRuleDebate(doc);
  const disc = ruleOnly ? DEBATE_DISCLAIMER_RULE : (doc?.disclaimer || DEBATE_DISCLAIMER);
  const blindTxt = typeof match.blind_score === "number" ? ` · 블라인드 ${match.blind_score.toFixed(1)}점` : "";

  card.innerHTML = `
    <summary class="mc-summary">
      <span>${ruleOnly ? "🗣 지표 기반 3관점 요약" : "🗣 AI 3관점 토론"}${esc(blindTxt)}</span>
      <span class="mc-summary-right">
        <span class="badge ${badgeCls}">${esc(stanceLbl)}</span>
        <span class="hint">열기</span>
      </span>
    </summary>
    <div class="mc-body">
      ${renderDebateGridHtml(match)}
      <p class="hint ai-debate-footnote">${esc(stamp ? `${disc} · 기준 ${stamp}` : disc)}</p>
    </div>`;

  if (!existing) {
    aiCard.insertAdjacentElement("afterend", card);
  }
}

export function liveAiCacheKey(ticker) {
  const gen = state.signalsDoc?.generated_at || state.meta?.generated_at || "na";
  return `live_ai_${ticker}_${gen}`;
}

export function loadLiveAiCache(ticker) {
  try {
    const raw = sessionStorage.getItem(liveAiCacheKey(ticker));
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function saveLiveAiCache(ticker, payload) {
  try {
    sessionStorage.setItem(liveAiCacheKey(ticker), JSON.stringify(payload));
  } catch {
    /* ignore */
  }
}

export function buildLiveAiPrompt(sig, wlMatch) {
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

export function parseLiveAiBlocks(rawText) {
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

export function renderLiveAiOutput(liveBox, sig, wlMatch, stateObj) {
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

export async function runLiveGeminiAnalysis(sig, wlMatch, forceRefresh = false) {
  const key = getStoredGeminiKey();
  const liveBox = document.getElementById("detail-ai-live");
  if (!key) {
    openGeminiKeyModal(document.getElementById("ai-key-open-btn") || document.getElementById("my-open-gemini-btn"));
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

export function renderDetailAiCard(sig, wlMatch) {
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

  const isWatched = Boolean(wlMatch) || Boolean(brief);
  if (brief && brief.summary) {
    const [cls, label] = stanceMap[brief.stance] || stanceMap.watch;
    if (stanceEl) {
      stanceEl.className = `badge ${cls}`;
      stanceEl.textContent = label;
    }
    if (timeEl) timeEl.textContent = brief.generated_at ? fmtKstTimeOnly(brief.generated_at) : "";
    if (briefEl) briefEl.textContent = humanizeSignalText(brief.summary);
  } else {
    if (stanceEl) {
      stanceEl.className = "badge badge-muted";
      stanceEl.textContent = isWatched ? "대기" : "코멘트 없음";
    }
    if (timeEl) timeEl.textContent = "";
    // P1: 감시 외 종목(207종목)에 "Gemini API 키를 넣으세요" 강요 문구를 숨기고 깔끔한 안내로 바꾼다.
    if (briefEl) {
      briefEl.textContent = isWatched
        ? "이 종목은 아직 서버 AI 코멘트가 만들어지지 않았습니다. 다음 브리핑 갱신에서 다시 확인해 주세요."
        : "서버 AI 코멘트는 관심(감시) 종목 위주로 제공됩니다. 이 종목은 위 다중 팩터 점수·기술 지표·수급·공시를 참고하세요.";
    }
  }

  const cached = loadLiveAiCache(sig.ticker);
  renderLiveAiOutput(liveBox, sig, wlMatch, cached);

  // P1: 키 입력/실시간 분석은 "내 설정 > 고급"으로 옮겼다. 키가 이미 있을 때만 상세에서 바로 실행 버튼을 보여 준다.
  if (actionsEl) {
    const hasKey = Boolean(getStoredGeminiKey());
    if (!hasKey) {
      actionsEl.innerHTML = `<span class="hint ai-key-hint">실시간 AI 정밀 분석은 <b>내 설정 &gt; 고급</b>에서 Gemini 키를 넣으면 켜집니다.</span>`;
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

  // Phase 17-B: 선정 종목이면 #detail-ai-card 아래 접이식 3관점 토론 카드 삽입
  renderDetailDebateCard(sig);
}

export function renderGeminiKeyModalState() {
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

export function openGeminiKeyModal(triggerEl) {
  const fb = document.getElementById("gemini-key-feedback");
  if (fb) fb.classList.add("hidden");
  renderGeminiKeyModalState();
  openSheet("gemini-key-modal", triggerEl);
}
