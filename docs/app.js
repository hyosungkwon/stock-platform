// Stock Platform ES Module Entry Point
import { FUTURE_2035_DATA_URL, FUTURE_2035_FILTER, GH_ORDERS_LOG, WL_MAX_CAP } from "./js/constants.js";
import { appActions, findSignal, getStoredPat, saveFavorites, setStoredGeminiKey, setStoredPat, state } from "./js/state.js";
import { closeSheet, copyTextFeedback, fetchJson, fetchOptionalJson, getTopOpenSheetId, openSheet } from "./js/utils.js";
import { applyHashFromLocation, backToStockList, handleHashChange, handlePopState, initBackNavGuard, jumpToStockFilter, switchTab, syncFuture2035Chip, syncPinFavButtons, syncStockFilterChips, updateTopbarFreshness, updateTopbarHeightVar } from "./js/nav.js";
import { runMonteCarlo } from "./js/charts.js";
import { openGeminiKeyModal, renderAiDebateSection, renderGeminiKeyModalState } from "./js/ai.js";
import { applySelectedSuggestedLevels, buildTelegramAddSentence, buildTelegramDelSentence, dispatchSnapshotWorkflow, fetchWatchlistFromGithub, openSuggestLevelsModal, openWatchlistModal, readAndValidateWlForm, renderWlEditorState, resetWlForm, saveWatchlistToGithub, setWlFeedback, wlEditor } from "./js/watchlist.js";
import { openSimOrderModal, setSimOrderFeedback, simOrderState, submitSimOrder, syncSimOrderActionUI, updateSimOrderPreview } from "./js/orders.js";
import { renderBriefTab, renderMarketClock, renderOptionalCards, renderSectorHeatmap, renderTopPicks, renderWatchTab, renderWatchlistSection } from "./js/market.js";
import { getFilteredSignals, renderStockDetail, renderStockList, stepSelectedStock, syncMarketSeg } from "./js/stocks.js";
import { renderSimCharts, renderSimTab, renderSimTrades, switchSimSub } from "./js/sim.js";
import { bindSimJournalEvents, renderSimJournal } from "./js/journal.js";
import { renderRiskSection } from "./js/risk.js";
import { MONTECARLO_DATA_URL } from "./js/montecarlo.js";
import { RSI2_BACKTEST_URL, RSI2_SIGNALS_URL } from "./js/rsi2.js";
import { bindCalibrationEvents, renderCalibrationSection, renderDetailReliabilityBadge } from "./js/calibration.js";
import { clearCompareTickers, openCompareModal, renderCompareBar, renderPortfolioDiagnostics, syncDetailCompareBtn, toggleCompareTicker } from "./js/compare.js";
import {
  applyPersonalWatchlist,
  bindMySettingsEvents,
  bindMySimEvents,
  bindMyWatchModalEvents,
  fillMySimStockList,
  openMySettingsModal,
  openMyWatchModal,
  renderMySimTab,
  renderPersonalWatchBar,
  resetToDefaultWatchlist,
} from "./js/personal.js";

// 모듈 간 콜백 레지스트리 연결
Object.assign(appActions, {
  getFilteredSignals,
  renderStockDetail,
  renderStockList,
  renderPortfolioDiagnostics,
  syncDetailCompareBtn,
  renderDetailReliabilityBadge,
  renderWatchTab: () => {
    renderWatchTab();
    renderPersonalWatchBar();
  },
  renderSimTab: () => {
    renderSimTab();
    renderRiskSection();
    renderSimJournal();
    renderMySimTab();
  },
  loadAllData,
});

function bindEvents() {
  document.querySelectorAll("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetTab = btn.dataset.tab;
      if (targetTab === "stocks" && state.activeTab === "stocks" && state.stockView === "detail") {
        backToStockList();
        return;
      }
      switchTab(targetTab, { push: true });
    });
  });

  document.getElementById("stock-back-btn")?.addEventListener("click", () => backToStockList());
  document.getElementById("m-prev-btn")?.addEventListener("click", () => stepSelectedStock(-1, true));
  document.getElementById("m-next-btn")?.addEventListener("click", () => stepSelectedStock(1, true));
  window.addEventListener("resize", updateTopbarHeightVar);

  const refreshEl = document.getElementById("updated-at");
  if (refreshEl) {
    refreshEl.addEventListener("click", () => loadAllData(true));
  }

  // Phase 6.1: 요약 탭 지수 시트 · AI 브리핑 접기 · 신호 점프 · 시트 닫기
  document.getElementById("indices-open-sheet")?.addEventListener("click", (e) => {
    openSheet("indices-sheet", e.currentTarget);
  });

  document.getElementById("ai-brief-more")?.addEventListener("click", (e) => {
    const txt = document.getElementById("ai-brief-text");
    if (!txt) return;
    const clamped = txt.classList.toggle("clamp-2");
    e.currentTarget.textContent = clamped ? "전문 보기 ▾" : "접기 ▴";
  });

  document.getElementById("breadth-jump")?.addEventListener("click", (e) => {
    jumpToStockFilter(e.currentTarget.dataset.jumpFilter || "buy");
  });

  document.getElementById("picks-open-stocks")?.addEventListener("click", () => {
    jumpToStockFilter("all");
  });

  // P1: 지금 살 만한 후보 — 🇰🇷 국내(기본) / 🇺🇸 미국 토글
  document.querySelectorAll("#picks-market-seg [data-picks-market]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.picksMarket = btn.dataset.picksMarket === "US" ? "US" : "KR";
      renderTopPicks();
    });
  });

  // P1: 내 설정 > 고급 — Gemini API 키 설정(상세 화면의 키 강요 문구를 여기로 모았다)
  document.getElementById("my-open-gemini-btn")?.addEventListener("click", (e) => {
    closeSheet("my-settings-modal");
    openGeminiKeyModal(e.currentTarget);
  });

  // Phase 11: 개인화 — 내 설정 · 내 관심종목 · 내 모의투자 · 봇/n8n/백업
  document.getElementById("my-settings-btn")?.addEventListener("click", (e) => {
    openMySettingsModal(e.currentTarget);
  });
  document.getElementById("my-watch-btn")?.addEventListener("click", (e) => {
    openMyWatchModal(e.currentTarget);
  });
  document.getElementById("wl-personal-reset")?.addEventListener("click", () => resetToDefaultWatchlist());
  bindMyWatchModalEvents();
  bindMySimEvents();
  bindMySettingsEvents();

  // Phase 6.4: 관심종목 웹 편집 모달 바인딩
  document.getElementById("wl-manage-btn")?.addEventListener("click", (e) => {
    // P1: 서버 감시 목록 편집은 "내 설정 > 고급"으로 이동 — 내 설정 모달을 먼저 닫고 연다.
    closeSheet("my-settings-modal");
    openWatchlistModal(e.currentTarget);
  });

  document.getElementById("wl-pat-check-btn")?.addEventListener("click", () => {
    const typed = (document.getElementById("wl-pat-input")?.value || "").trim();
    const pat = typed || getStoredPat();
    if (!pat) {
      setWlFeedback("PAT를 먼저 입력하세요.", "error");
      return;
    }
    fetchWatchlistFromGithub(pat, false);
  });

  document.getElementById("wl-pat-clear-btn")?.addEventListener("click", () => {
    setStoredPat("");
    wlEditor.connected = false;
    wlEditor.sha = null;
    const input = document.getElementById("wl-pat-input");
    if (input) input.value = "";
    setWlFeedback("브라우저에 저장된 PAT 연결을 해제했습니다.", "info");
    renderWlEditorState();
  });

  document.getElementById("wl-edit-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const res = readAndValidateWlForm();
    if (res.error) {
      setWlFeedback(res.error, "error");
      return;
    }
    const item = res.item;
    if (wlEditor.editIndex >= 0) {
      wlEditor.draft[wlEditor.editIndex] = item;
      setWlFeedback(`${item.name} 수정이 대기 목록에 반영되었습니다. [GitHub에 커밋·저장]을 누르세요.`, "ok");
    } else {
      if (wlEditor.draft.length >= WL_MAX_CAP) {
        setWlFeedback(`감시 종목은 최대 ${WL_MAX_CAP}개까지 등록할 수 있습니다.`, "error");
        return;
      }
      if (wlEditor.draft.some((x) => x.code.toUpperCase() === item.code.toUpperCase())) {
        setWlFeedback(`종목코드 ${item.code}는 이미 감시 목록에 있습니다.`, "error");
        return;
      }
      wlEditor.draft.push(item);
      setWlFeedback(`${item.name} 추가가 대기 목록에 반영되었습니다. [GitHub에 커밋·저장]을 누르세요.`, "ok");
    }
    resetWlForm();
    renderWlEditorState();
  });

  document.getElementById("wlf-cancel-edit")?.addEventListener("click", () => resetWlForm());
  document.getElementById("wl-save-gh-btn")?.addEventListener("click", () => saveWatchlistToGithub());
  document.getElementById("wl-discard-btn")?.addEventListener("click", () => {
    wlEditor.draft = wlEditor.orig.map((x) => ({ ...x }));
    resetWlForm();
    setWlFeedback("로컬 변경 내용을 되돌렸습니다.", "info");
    renderWlEditorState();
  });

  document.getElementById("wl-conflict-reload")?.addEventListener("click", () => {
    const pat = getStoredPat();
    if (pat) fetchWatchlistFromGithub(pat, false);
  });

  document.getElementById("wl-conflict-retry")?.addEventListener("click", async () => {
    const pat = getStoredPat();
    if (!pat) return;
    const ok = await fetchWatchlistFromGithub(pat, true);
    if (ok) await saveWatchlistToGithub();
  });

  document.getElementById("wl-dispatch-btn")?.addEventListener("click", () => dispatchSnapshotWorkflow());

  document.getElementById("wl-copy-tg-add")?.addEventListener("click", (e) => {
    copyTextFeedback(buildTelegramAddSentence(), e.currentTarget, "✅ 추가 문장 복사됨");
  });

  document.getElementById("wl-copy-tg-del")?.addEventListener("click", (e) => {
    copyTextFeedback(buildTelegramDelSentence(), e.currentTarget, "✅ 삭제 문장 복사됨");
  });

  // Phase 7.3.3: 추천 매수선 일괄 적용 모달 바인딩
  document.getElementById("wl-suggest-all-btn")?.addEventListener("click", (e) => {
    openSuggestLevelsModal(null, e.currentTarget);
  });
  document.getElementById("wl-suggest-apply-btn")?.addEventListener("click", () => {
    applySelectedSuggestedLevels();
  });
  document.getElementById("wl-suggest-pat-btn")?.addEventListener("click", (e) => {
    closeSheet("wl-suggest-modal");
    openWatchlistModal(e.currentTarget);
  });

  // Phase 7.1.7: 웹 모의 주문 모달 바인딩
  document.getElementById("detail-sim-buy-btn")?.addEventListener("click", (e) => {
    if (state.selectedTicker) openSimOrderModal(state.selectedTicker, "BUY", e.currentTarget);
  });

  document.querySelectorAll("#sim-order-action-group [data-ord-action]").forEach((btn) => {
    btn.addEventListener("click", () => {
      simOrderState.action = btn.dataset.ordAction;
      syncSimOrderActionUI();
    });
  });

  document.getElementById("ord-qty")?.addEventListener("input", updateSimOrderPreview);
  document.getElementById("ord-price")?.addEventListener("input", updateSimOrderPreview);

  document.getElementById("ord-sell-all-btn")?.addEventListener("click", () => {
    const qtyEl = document.getElementById("ord-qty");
    if (qtyEl) qtyEl.value = "0";
    updateSimOrderPreview();
  });

  document.getElementById("ord-open-pat-btn")?.addEventListener("click", (e) => {
    closeSheet("sim-order-modal");
    openWatchlistModal(e.currentTarget);
  });

  document.getElementById("sim-order-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const qtyRaw = Number(document.getElementById("ord-qty")?.value);
    const priceRaw = document.getElementById("ord-price")?.value?.trim();
    const note = document.getElementById("ord-note")?.value || "";
    if (!Number.isInteger(qtyRaw) || qtyRaw < 0) {
      setSimOrderFeedback("수량은 0 이상의 정수여야 합니다.", "error");
      return;
    }
    if (simOrderState.action === "BUY" && qtyRaw <= 0) {
      setSimOrderFeedback("매수 수량은 1 이상이어야 합니다.", "error");
      return;
    }
    let priceVal = null;
    if (priceRaw) {
      priceVal = Number(priceRaw);
      if (!Number.isFinite(priceVal) || priceVal <= 0) {
        setSimOrderFeedback("지정가는 0보다 큰 숫자여야 합니다.", "error");
        return;
      }
    }
    await submitSimOrder({
      action: simOrderState.action,
      code: simOrderState.code,
      name: simOrderState.name,
      qty: qtyRaw,
      price: priceVal,
      note,
    });
  });

  // Phase 6.5-b: Gemini API 키 모달 바인딩
  document.getElementById("gemini-key-save-btn")?.addEventListener("click", () => {
    const val = (document.getElementById("gemini-key-input")?.value || "").trim();
    const fb = document.getElementById("gemini-key-feedback");
    if (!val) {
      if (fb) {
        fb.className = "wl-feedback is-error";
        fb.textContent = "Gemini API 키를 입력하세요.";
      }
      return;
    }
    setStoredGeminiKey(val);
    renderGeminiKeyModalState();
    if (fb) {
      fb.className = "wl-feedback";
      fb.textContent = "✅ 키가 이 브라우저에 저장되었습니다.";
    }
    if (state.selectedTicker) renderStockDetail();
  });

  document.getElementById("gemini-key-clear-btn")?.addEventListener("click", () => {
    setStoredGeminiKey("");
    renderGeminiKeyModalState();
    const fb = document.getElementById("gemini-key-feedback");
    if (fb) {
      fb.className = "wl-feedback is-info";
      fb.textContent = "저장된 Gemini API 키를 삭제했습니다.";
    }
    if (state.selectedTicker) renderStockDetail();
  });

  document.querySelectorAll("[data-close-sheet]").forEach((btn) => {
    btn.addEventListener("click", () => closeSheet(btn.dataset.closeSheet));
  });

  document.querySelectorAll(".sheet-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) closeSheet(backdrop.id);
    });
  });

  // Watchlist filter/sort/expand
  document.querySelectorAll("#wl-filter-chips .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      state.wlFilter = chip.dataset.wlFilter;
      document.querySelectorAll("#wl-filter-chips .chip").forEach((c) => {
        const on = c.dataset.wlFilter === state.wlFilter;
        c.classList.toggle("active", on);
        c.setAttribute("aria-pressed", String(on));
      });
      renderWatchlistSection();
    });
  });

  const wlSortEl = document.getElementById("wl-sort");
  if (wlSortEl) {
    wlSortEl.addEventListener("change", (e) => {
      state.wlSort = e.target.value;
      renderWatchlistSection();
    });
  }

  const wlMoreBtn = document.getElementById("wl-toggle-more");
  if (wlMoreBtn) {
    wlMoreBtn.addEventListener("click", () => {
      state.wlExpanded = !state.wlExpanded;
      renderWatchlistSection();
    });
  }

  // Sector market & timeframe
  document.querySelectorAll("[data-sector-mkt]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.sectorMarket = btn.dataset.sectorMkt;
      document.querySelectorAll("[data-sector-mkt]").forEach((b) =>
        b.classList.toggle("active", b.dataset.sectorMkt === state.sectorMarket)
      );
      renderSectorHeatmap();
    });
  });

  document.querySelectorAll("[data-sector-tf]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.sectorTf = btn.dataset.sectorTf;
      document.querySelectorAll("[data-sector-tf]").forEach((b) =>
        b.classList.toggle("active", b.dataset.sectorTf === state.sectorTf)
      );
      renderSectorHeatmap();
    });
  });

  // Stock tab filters & controls
  document.getElementById("stock-search").addEventListener("input", (e) => {
    state.search = e.target.value;
    state.listLimit = 40;
    renderStockList();
  });

  // 시장 구분(전체/국내/미국) — 전체 유니버스에서 가장 자주 쓰는 필터
  document.querySelectorAll("#stock-market-seg [data-market-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.marketFilter = btn.dataset.marketFilter;
      state.listLimit = 40;
      syncMarketSeg();
      renderStockList();
    });
  });

  document.getElementById("stock-list-more-btn")?.addEventListener("click", () => {
    state.listLimit = Number(state.listLimit || 40) + 40;
    renderStockList();
  });

  document.querySelectorAll("#stock-filter-chips .chip[data-filter]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const key = chip.dataset.filter;
      if (!key) return;
      state.filter = key;
      // 「미래 산업 2035」는 국내+미국 테마라 시장 구분을 전체로 되돌려 24종목 전체를 보여 준다.
      if (key === FUTURE_2035_FILTER && state.marketFilter !== "ALL") {
        state.marketFilter = "ALL";
        syncMarketSeg();
      }
      state.listLimit = 40;
      syncFuture2035Chip();
      renderStockList();
    });
  });

  document.getElementById("stock-filter-more-btn")?.addEventListener("click", (e) => {
    syncStockFilterChips();
    openSheet("stock-filter-sheet", e.currentTarget);
  });

  document.querySelectorAll("#stock-filter-sheet-grid [data-extra-filter]").forEach((chip) => {
    chip.addEventListener("click", () => {
      state.filter = chip.dataset.extraFilter;
      syncStockFilterChips();
      closeSheet("stock-filter-sheet");
      renderStockList();
    });
  });

  ["wl-pin-fav-btn", "stock-pin-fav-btn"].forEach((id) => {
    document.getElementById(id)?.addEventListener("click", () => {
      state.favFirst = !state.favFirst;
      syncPinFavButtons();
      renderWatchlistSection();
      renderStockList();
    });
  });

  document.getElementById("stock-sort").addEventListener("change", (e) => {
    state.sort = e.target.value;
    state.listLimit = 40;
    renderStockList();
  });

  document.getElementById("prev-stock-btn").addEventListener("click", () => stepSelectedStock(-1));
  document.getElementById("next-stock-btn").addEventListener("click", () => stepSelectedStock(1));

  document.getElementById("fav-toggle-btn").addEventListener("click", () => {
    if (!state.selectedTicker) return;
    if (state.favorites.has(state.selectedTicker)) {
      state.favorites.delete(state.selectedTicker);
    } else {
      state.favorites.add(state.selectedTicker);
    }
    saveFavorites();
    renderStockList();
    renderStockDetail();
  });

  document.querySelectorAll("#range-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.rangeDays = Number(btn.dataset.days);
      document.querySelectorAll("#range-group .seg-btn").forEach((b) =>
        b.classList.toggle("active", Number(b.dataset.days) === state.rangeDays)
      );
      renderStockDetail();
    });
  });

  document.querySelectorAll("#subchart-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.subChart = btn.dataset.sub;
      document.querySelectorAll("#subchart-group .seg-btn").forEach((b) =>
        b.classList.toggle("active", b.dataset.sub === state.subChart)
      );
      renderStockDetail();
    });
  });

  document.getElementById("chart-legend-btn")?.addEventListener("click", (e) => {
    state.showLegend = !state.showLegend;
    e.currentTarget.classList.toggle("active", state.showLegend);
    e.currentTarget.setAttribute("aria-pressed", String(state.showLegend));
    renderStockDetail();
  });

  document.getElementById("chk-bb").addEventListener("change", (e) => {
    state.showBB = e.target.checked;
    renderStockDetail();
  });

  document.getElementById("chk-ma").addEventListener("change", (e) => {
    state.showMA = e.target.checked;
    renderStockDetail();
  });

  document.getElementById("chk-levels").addEventListener("change", (e) => {
    state.showLevels = e.target.checked;
    renderStockDetail();
  });

  document.getElementById("mc-details").addEventListener("toggle", (e) => {
    if (e.target.open && state.selectedTicker) {
      const sig = findSignal(state.selectedTicker);
      if (sig) runMonteCarlo(sig);
    }
  });

  document.getElementById("mc-run-btn").addEventListener("click", () => {
    const sig = findSignal(state.selectedTicker);
    if (sig) runMonteCarlo(sig);
  });

  // Sim subnav & trade filter
  document.querySelectorAll("#sim-subnav [data-sim-sub]").forEach((btn) => {
    btn.addEventListener("click", () => switchSimSub(btn.dataset.simSub));
  });

  document.querySelectorAll("#sim-eq-range [data-eq-days]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.simEqDays = Number(btn.dataset.eqDays);
      document.querySelectorAll("#sim-eq-range [data-eq-days]").forEach((b) =>
        b.classList.toggle("active", Number(b.dataset.eqDays) === state.simEqDays)
      );
      renderSimCharts();
    });
  });

  document.getElementById("sim-eq-mode-btn")?.addEventListener("click", (e) => {
    state.simEqMode = state.simEqMode === "pct" ? "krw" : "pct";
    const isPct = state.simEqMode === "pct";
    e.currentTarget.classList.toggle("active", isPct);
    e.currentTarget.setAttribute("aria-pressed", String(isPct));
    e.currentTarget.textContent = isPct ? "금액 보기" : "수익률 보기";
    renderSimCharts();
  });

  document.querySelectorAll("#sim-trade-filter .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.simTradeFilter = btn.dataset.tradeFilter;
      state.simTradesLimit = 5;
      document.querySelectorAll("#sim-trade-filter .seg-btn").forEach((b) =>
        b.classList.toggle("active", b.dataset.tradeFilter === state.simTradeFilter)
      );
      renderSimTrades();
    });
  });

  document.getElementById("sim-trades-more-btn")?.addEventListener("click", () => {
    state.simTradesLimit = Math.min(60, state.simTradesLimit + 10);
    renderSimTrades();
  });

  // Hash / history navigation & keyboard shortcuts
  window.addEventListener("popstate", (e) => handlePopState(e));
  window.addEventListener("hashchange", () => handleHashChange());

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const topId = getTopOpenSheetId();
      if (topId) closeSheet(topId);
      return;
    }
    const tag = (e.target && e.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;

    if (e.key === "/") {
      e.preventDefault();
      if (state.activeTab !== "stocks") switchTab("stocks");
      const input = document.getElementById("stock-search");
      if (input) input.focus();
    } else if (e.key === "1") {
      switchTab("market");
    } else if (e.key === "2") {
      switchTab("watch");
    } else if (e.key === "3") {
      switchTab("stocks");
    } else if (e.key === "4") {
      switchTab("sim");
    } else if (state.activeTab === "stocks" && e.key === "ArrowDown") {
      e.preventDefault();
      stepSelectedStock(1);
    } else if (state.activeTab === "stocks" && e.key === "ArrowUp") {
      e.preventDefault();
      stepSelectedStock(-1);
    }
  });

  // Phase 15-1: 매수선 민감도 모달
  document.getElementById("buyline-sens-open-btn")?.addEventListener("click", (e) => {
    openSheet("buyline-sens-modal", e.currentTarget);
  });

  // Phase 15-2: 모의투자 매매일지 필터·정렬·CSV
  bindSimJournalEvents();

  // Phase 16-B: 신호 점수 캘리브레이션 기간 토글
  bindCalibrationEvents();

  // Phase 13-3: 종목 비교 바 · 모달 이벤트
  document.getElementById("detail-compare-btn")?.addEventListener("click", () => {
    if (state.selectedTicker) toggleCompareTicker(state.selectedTicker);
  });
  document.getElementById("compare-open-btn")?.addEventListener("click", (e) => {
    openCompareModal(e.currentTarget);
  });
  document.getElementById("compare-clear-btn")?.addEventListener("click", () => {
    clearCompareTickers();
  });
  document.getElementById("compare-close-btn")?.addEventListener("click", () => closeSheet("compare-modal"));
  document.getElementById("compare-modal")?.addEventListener("click", (e) => {
    if (e.target.id === "compare-modal") closeSheet("compare-modal");
  });
  renderCompareBar();
}

async function loadAllData(forceBust = false) {
  const updatedEl = document.getElementById("updated-at");
  const errBox = document.getElementById("load-error");
  if (updatedEl) {
    updatedEl.classList.add("loading");
    if (forceBust) updatedEl.textContent = "↻ 불러오는 중…";
  }

  try {
    const meta = await fetchJson("data/meta.json", forceBust);
    const metaFiles = Array.isArray(meta?.files) ? new Set(meta.files) : null;
    const hasOrdersLog = !metaFiles || metaFiles.has("sim_orders_log.json");
    const hasSignalPerf = !metaFiles || metaFiles.has("signal_performance.json");
    const hasBuylineBt = !metaFiles || metaFiles.has("buyline_backtest.json");
    const hasSimJournal = !metaFiles || metaFiles.has("sim_journal.json");
    const hasRisk = !metaFiles || metaFiles.has("risk.json");
    const hasMonte = !metaFiles || metaFiles.has("montecarlo.json");
    const hasDebate = !metaFiles || metaFiles.has("ai_debate.json");
    const hasRsi2 = !metaFiles || metaFiles.has("rsi2_signals.json");
    const hasRsi2Bt = !metaFiles || metaFiles.has("rsi2_backtest.json");

    // P1: 죽은 피클 실시간 모의투자 분기와 낡은 정확 백테스트 JSON(12-04 · 15종목)을 제거.
    //     대신 요약 탭 "오늘 이슈"(감시 종목 공시·수급·왜 움직였나)용 3개 파일을 함께 읽는다.
    const [market, signalsDoc, chartsDoc, sim, simHistory, aiBrief, stockAiBriefs, backtestStrategies, scoreModel, simOrdersLog, signalPerf, buylineBt, simJournal, riskDoc, mcDoc, aiDebateDoc, rsi2Doc, rsi2BtDoc, future2035Doc, alertsEventsDoc, dartDoc, investorFlowDoc] = await Promise.all([
      fetchJson("data/market.json", forceBust),
      fetchJson("data/signals.json", forceBust),
      fetchJson("data/charts.json", forceBust),
      fetchJson("data/sim.json", forceBust),
      fetchOptionalJson("data/sim_history.json", forceBust),
      fetchOptionalJson("data/ai_brief.json", forceBust),
      fetchOptionalJson("data/stock_ai_briefs.json", forceBust),
      fetchOptionalJson("data/backtest_strategies.json", forceBust),
      fetchOptionalJson("data/score_model.json", forceBust),
      hasOrdersLog ? fetchOptionalJson(GH_ORDERS_LOG, forceBust) : Promise.resolve(null),
      hasSignalPerf ? fetchOptionalJson("data/signal_performance.json", forceBust) : Promise.resolve(null),
      hasBuylineBt ? fetchOptionalJson("data/buyline_backtest.json", forceBust) : Promise.resolve(null),
      hasSimJournal ? fetchOptionalJson("data/sim_journal.json", forceBust) : Promise.resolve(null),
      hasRisk ? fetchOptionalJson("data/risk.json", forceBust) : Promise.resolve(null),
      hasMonte ? fetchOptionalJson(MONTECARLO_DATA_URL, forceBust) : Promise.resolve(null),
      hasDebate ? fetchOptionalJson("data/ai_debate.json", forceBust) : Promise.resolve(null),
      hasRsi2 ? fetchOptionalJson(RSI2_SIGNALS_URL, forceBust) : Promise.resolve(null),
      hasRsi2Bt ? fetchOptionalJson(RSI2_BACKTEST_URL, forceBust) : Promise.resolve(null),
      fetchOptionalJson(FUTURE_2035_DATA_URL, forceBust),
      fetchOptionalJson("data/alerts_events.json", forceBust),
      fetchOptionalJson("data/dart_disclosures.json", forceBust),
      fetchOptionalJson("data/investor_flow.json", forceBust),
    ]);

    state.meta = meta;
    state.market = market;
    state.signalsDoc = signalsDoc;
    state.chartsDoc = chartsDoc;
    state.sim = sim;
    state.simHistory = simHistory;
    state.stockAiBriefs = stockAiBriefs;
    state.backtestStrategies = backtestStrategies;
    state.scoreModel = scoreModel;
    state.simOrdersLog = simOrdersLog;
    state.signalPerf = signalPerf;
    state.buylineBacktest = buylineBt;
    state.simJournal = simJournal;
    state.risk = riskDoc;
    state.montecarlo = mcDoc;
    state.aiDebate = aiDebateDoc;
    state.rsi2Signals = rsi2Doc;
    state.rsi2Backtest = rsi2BtDoc;
    state.future2035Doc = future2035Doc || null;
    state.alertsEvents = alertsEventsDoc && typeof alertsEventsDoc === "object" ? alertsEventsDoc : null;
    state.dartDisclosures = dartDoc && typeof dartDoc === "object" ? dartDoc : null;
    state.investorFlow = investorFlowDoc && typeof investorFlowDoc === "object" ? investorFlowDoc : null;
    state.alertsLoaded = true;

    if (errBox) errBox.classList.add("hidden");
    updateTopbarFreshness(meta.generated_at);
    syncPinFavButtons();
    syncFuture2035Chip();
    syncStockFilterChips();

    // Phase 11: 서버 목록을 기본 시드로 보관하고, 내 맞춤 목록이 있으면 그것으로 교체
    state.defaultWatchlist = null;
    applyPersonalWatchlist();
    fillMySimStockList();

    if (!state.selectedTicker || !findSignal(state.selectedTicker)) {
      const firstWl = signalsDoc.watchlist?.[0]?.ticker;
      state.selectedTicker = firstWl || signalsDoc.signals?.[0]?.ticker || null;
    }

    renderOptionalCards(aiBrief);
    renderBriefTab();
    // P1: RSI-2 10년 백테스트(기준 12-14 · 낡음)는 요약에서 숨긴다 — 월 1회 갱신 전까지 보류.
    renderAiDebateSection();
    renderCalibrationSection();
    renderMarketClock();
    renderWatchTab();
    renderStockList();
    renderStockDetail();
    renderSimTab();
    renderRiskSection();
    renderSimJournal();
    renderPersonalWatchBar();
    renderMySimTab();

    if (!forceBust) applyHashFromLocation();
  } catch (err) {
    if (errBox) {
      errBox.classList.remove("hidden");
      errBox.textContent = `스냅샷 데이터를 불러오지 못했습니다 (${err.message}). scripts/build_snapshot.py 실행 후 다시 시도해 주세요.`;
    }
    if (updatedEl) updatedEl.textContent = "↻ 스냅샷 다시 불러오기";
  } finally {
    if (updatedEl) updatedEl.classList.remove("loading");
  }
}

async function init() {
  updateTopbarHeightVar();
  bindEvents();
  initBackNavGuard();
  await loadAllData(false);
  updateTopbarHeightVar();
  // 국내·미국 장 상태는 시간이 흐르면 바뀌므로 1분마다 갱신
  setInterval(() => {
    try {
      renderMarketClock();
      updateTopbarFreshness(state.meta?.generated_at);
    } catch {
      /* ignore */
    }
  }, 60000);

  // Phase 13-5: PWA Service Worker 등록 (오프라인 스냅샷 캐시 + 앱 셸 즉시 로딩)
  // updateViaCache:'none' — sw.js 자체를 HTTP 캐시에 가두지 않고 매번 새로 확인한다.
  // (GitHub Pages 의 max-age=600 때문에 배포 후 최대 10분 옛 JS 가 보이던 문제 대응)
  if ("serviceWorker" in navigator && window.location.protocol !== "file:") {
    const hadController = !!navigator.serviceWorker.controller;
    navigator.serviceWorker
      .register("./sw.js", { updateViaCache: "none" })
      .then(() => {
        // 새 배포로 워커가 교체되면 한 번만 새로고침해 새 app.js·style.css 를 받는다.
        // (첫 방문 설치는 새로고침하지 않는다 — 비교할 이전 화면이 없다.)
        if (!hadController) return;
        let reloading = false;
        navigator.serviceWorker.addEventListener("controllerchange", () => {
          if (reloading) return;
          reloading = true;
          window.location.reload();
        });
      })
      .catch(() => {});
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
