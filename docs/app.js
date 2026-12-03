(() => {
  "use strict";

  const FAV_KEY = "stock_platform_favorites_v1";

  const state = {
    meta: null,
    market: null,
    signalsDoc: null,
    chartsDoc: null,
    sim: null,
    activeTab: "market",
    sectorMarket: "us",
    filter: "all",
    sort: "score",
    search: "",
    selectedTicker: null,
    rangeDays: 252,
    subChart: "rsi",
    showBB: true,
    showMA: true,
    favorites: loadFavorites(),
    charts: {
      price: null,
      sub: null,
      mc: null,
      simAlloc: null,
      simEquity: null,
    },
  };

  // ── 유틸리티 ──────────────────────────────────────────────────
  function loadFavorites() {
    try {
      const raw = localStorage.getItem(FAV_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return new Set(Array.isArray(arr) ? arr : []);
    } catch {
      return new Set();
    }
  }

  function saveFavorites() {
    try {
      localStorage.setItem(FAV_KEY, JSON.stringify([...state.favorites]));
    } catch {
      /* ignore storage errors */
    }
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtNum(val, dec = 0) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    return Number(val).toLocaleString("ko-KR", {
      minimumFractionDigits: dec,
      maximumFractionDigits: dec,
    });
  }

  function fmtPrice(val, currency = "KRW") {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    if (currency === "KRW") return `${fmtNum(Math.round(val), 0)}원`;
    return `$${fmtNum(val, 2)}`;
  }

  function fmtKrw(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    return `${fmtNum(Math.round(val), 0)}원`;
  }

  function fmtPct(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
    const n = Number(val);
    return `${n > 0 ? "+" : ""}${n.toFixed(2)}%`;
  }

  function pctClass(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return "text-muted";
    if (Number(val) > 0) return "text-up";
    if (Number(val) < 0) return "text-down";
    return "text-muted";
  }

  function scoreBadgeStyle(score) {
    if (score >= 8) return "background:rgba(239,68,68,0.22);color:#fca5a5;border:1px solid rgba(239,68,68,0.45);";
    if (score >= 5) return "background:rgba(251,146,60,0.2);color:#fdba74;border:1px solid rgba(251,146,60,0.4);";
    if (score <= -8) return "background:rgba(59,130,246,0.24);color:#93c5fd;border:1px solid rgba(59,130,246,0.5);";
    if (score <= -5) return "background:rgba(59,130,246,0.16);color:#93c5fd;border:1px solid rgba(59,130,246,0.35);";
    return "background:rgba(148,163,184,0.14);color:#cbd5e1;border:1px solid rgba(148,163,184,0.25);";
  }

  function fmtKstDateTime(iso) {
    if (!iso) return "갱신 시각 없음";
    try {
      const d = new Date(iso);
      return `업데이트 ${d.toLocaleString("ko-KR", {
        timeZone: "Asia/Seoul",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })} KST`;
    } catch {
      return `업데이트 ${iso}`;
    }
  }

  function fmtShortDate(yymmdd) {
    if (!yymmdd || yymmdd.length !== 6) return yymmdd || "";
    return `${yymmdd.slice(2, 4)}/${yymmdd.slice(4, 6)}`;
  }

  function heatColor(pct) {
    if (pct === null || pct === undefined || !Number.isFinite(Number(pct))) {
      return "rgba(51, 65, 85, 0.55)";
    }
    const v = Number(pct);
    const intensity = Math.min(Math.abs(v) / 4.0, 1.0);
    if (v > 0.05) {
      const alpha = 0.18 + intensity * 0.48;
      return `rgba(239, 68, 68, ${alpha.toFixed(2)})`;
    }
    if (v < -0.05) {
      const alpha = 0.18 + intensity * 0.48;
      return `rgba(59, 130, 246, ${alpha.toFixed(2)})`;
    }
    return "rgba(51, 65, 85, 0.55)";
  }

  // ── 차트 지표 계산 (utils/indicators.py 동일 공식) ─────────────
  function calcSMA(arr, win) {
    const out = new Array(arr.length).fill(null);
    let sum = 0;
    for (let i = 0; i < arr.length; i++) {
      sum += arr[i];
      if (i >= win) sum -= arr[i - win];
      if (i >= win - 1) out[i] = sum / win;
    }
    return out;
  }

  function calcEMA(arr, span) {
    const out = new Array(arr.length).fill(null);
    if (!arr.length) return out;
    const k = 2 / (span + 1);
    let ema = arr[0];
    out[0] = ema;
    for (let i = 1; i < arr.length; i++) {
      ema = arr[i] * k + ema * (1 - k);
      out[i] = ema;
    }
    return out;
  }

  function calcBB(arr, win = 20, mult = 2) {
    const upper = new Array(arr.length).fill(null);
    const mid = new Array(arr.length).fill(null);
    const lower = new Array(arr.length).fill(null);
    for (let i = win - 1; i < arr.length; i++) {
      let sum = 0;
      for (let j = i - win + 1; j <= i; j++) sum += arr[j];
      const mean = sum / win;
      let sq = 0;
      for (let j = i - win + 1; j <= i; j++) sq += (arr[j] - mean) ** 2;
      const std = Math.sqrt(sq / (win - 1));
      mid[i] = mean;
      upper[i] = mean + std * mult;
      lower[i] = mean - std * mult;
    }
    return { upper, mid, lower };
  }

  function calcRSI(arr, period = 14) {
    const out = new Array(arr.length).fill(null);
    const gains = [0];
    const losses = [0];
    for (let i = 1; i < arr.length; i++) {
      const d = arr[i] - arr[i - 1];
      gains.push(d > 0 ? d : 0);
      losses.push(d < 0 ? -d : 0);
    }
    for (let i = period; i < arr.length; i++) {
      let g = 0, l = 0;
      for (let j = i - period + 1; j <= i; j++) {
        g += gains[j];
        l += losses[j];
      }
      g /= period;
      l /= period;
      if (l === 0) out[i] = g === 0 ? 50 : 100;
      else out[i] = 100 - 100 / (1 + g / l);
    }
    return out;
  }

  function calcMACD(arr, fast = 12, slow = 26, smooth = 9) {
    const emaFast = calcEMA(arr, fast);
    const emaSlow = calcEMA(arr, slow);
    const macd = arr.map((_, i) => emaFast[i] - emaSlow[i]);
    const signal = calcEMA(macd, smooth);
    const hist = macd.map((v, i) => v - signal[i]);
    return { macd, signal, hist };
  }

  // ── 탭 전환 ──────────────────────────────────────────────────
  function switchTab(tab) {
    state.activeTab = tab;
    document.querySelectorAll(".tab-panel").forEach((el) => {
      el.classList.toggle("active", el.id === `tab-${tab}`);
    });
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tab);
    });
    if (tab === "stocks" && state.selectedTicker) {
      renderStockDetail();
    } else if (tab === "sim") {
      renderSimTab();
    }
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function openTicker(ticker) {
    state.selectedTicker = ticker;
    switchTab("stocks");
    renderStockList();
    renderStockDetail();
  }

  // ── TAB 1: 시장 렌더링 ───────────────────────────────────────
  function renderMarketTab() {
    const market = state.market;
    const sigDoc = state.signalsDoc;
    if (!market) return;

    const fxEl = document.getElementById("usdkrw-pill");
    if (fxEl) fxEl.textContent = `USD/KRW ${fmtNum(market.usdkrw, 1)}원`;

    // 1) 주요 지수
    const idxGrid = document.getElementById("indices-grid");
    idxGrid.innerHTML = (market.indices || [])
      .map((idx) => {
        const dec = idx.key === "USDKRW" || idx.key === "US10Y" || idx.key === "VIX" ? 2 : 1;
        const unitSuffix = idx.unit === "KRW" ? "원" : idx.unit === "%" ? "%" : "";
        return `
          <div class="index-card">
            <div class="index-name">
              <span>${esc(idx.name)}</span>
              <span>1W ${fmtPct(idx.change_pct_1w)}</span>
            </div>
            <div class="index-val">${fmtNum(idx.price, dec)}${unitSuffix}</div>
            <div class="index-chg ${pctClass(idx.change_pct_1d)}">${fmtPct(idx.change_pct_1d)}</div>
          </div>`;
      })
      .join("");

    // 2) 시장 흐름 필터
    const regimes = (sigDoc && sigDoc.market) || market.regimes || {};
    const regimeNames = ["KOSPI", "KOSDAQ", "SPY"];
    const trendBadge = (trend) => {
      if (trend === "bullish") return `<span class="badge badge-up">강세</span>`;
      if (trend === "bearish") return `<span class="badge badge-down">약세</span>`;
      if (trend === "overbought") return `<span class="badge badge-amber">과매수 주의</span>`;
      return `<span class="badge badge-muted">중립</span>`;
    };

    document.getElementById("regimes-grid").innerHTML = regimeNames
      .map((name) => {
        const r = regimes[name] || {};
        const maLabel =
          r.index_ma_above === true
            ? "200일선 상회"
            : r.index_ma_above === false
            ? "200일선 하회"
            : "";
        return `
          <div class="regime-card">
            <div class="regime-top">
              <strong>${esc(name)}</strong>
              <div>${trendBadge(r.trend)}</div>
            </div>
            <div class="regime-desc">${esc(r.description || "데이터 없음")}</div>
            <div class="hint">RSI ${fmtNum(r.index_rsi, 1)} ${maLabel ? "· " + maLabel : ""}</div>
          </div>`;
      })
      .join("");

    // 3) 감시 종목 (watchlist.json)
    const wl = (sigDoc && sigDoc.watchlist) || [];
    const wlGrid = document.getElementById("watchlist-grid");
    if (!wl.length) {
      wlGrid.innerHTML = `<div class="card hint">등록된 감시 종목이 없습니다.</div>`;
    } else {
      wlGrid.innerHTML = wl
        .map((w) => {
          const dist1 = w.price && w.buy1 ? ((w.price / w.buy1 - 1) * 100) : null;
          const dist2 = w.price && w.buy2 ? ((w.price / w.buy2 - 1) * 100) : null;
          const score = w.final_score ?? 0;
          const holdingBadge = w.holding === true ? ` <span class="badge badge-emerald">보유</span>` : "";
          const tpLabel = w.tpPrice ? `${fmtNum(w.tpPrice)}원` : w.tp_pct != null ? `+${w.tp_pct}%` : "—";
          const slLabel = w.slPrice ? `${fmtNum(w.slPrice)}원` : w.sl_pct != null ? `${w.sl_pct}%` : "—";
          return `
            <div class="wl-card" data-open-ticker="${esc(w.ticker || `${w.code}.KS`)}">
              <div class="wl-head">
                <div>
                  <div class="wl-name">${esc(w.name)} <span class="wl-code">${esc(w.code)}</span>${holdingBadge}</div>
                  <div class="row-sub">
                    <span>${fmtPrice(w.price, "KRW")}</span>
                    <span class="${pctClass(w.price_pct_1d)}">${fmtPct(w.price_pct_1d)}</span>
                  </div>
                </div>
                <div style="text-align:right">
                  <span class="score-pill" style="${scoreBadgeStyle(score)}">${score > 0 ? "+" : ""}${score}점</span>
                  <div class="hint" style="margin-top:3px">RSI ${fmtNum(w.rsi, 1)}</div>
                </div>
              </div>
              <div class="wl-levels">
                <div>
                  <span>1차 매수선</span>
                  <strong>${fmtNum(w.buy1)}원</strong>
                  <span class="${pctClass(dist1)}">${dist1 !== null ? fmtPct(dist1) : "—"}</span>
                </div>
                <div>
                  <span>2차 매수선</span>
                  <strong>${fmtNum(w.buy2)}원</strong>
                  <span class="${pctClass(dist2)}">${dist2 !== null ? fmtPct(dist2) : "—"}</span>
                </div>
                <div>
                  <span>볼린저 하단</span>
                  <strong>${fmtNum(w.bb_lower)}원</strong>
                  <span>익절 ${tpLabel} / 손절 ${slLabel}</span>
                </div>
              </div>
            </div>`;
        })
        .join("");

      wlGrid.querySelectorAll("[data-open-ticker]").forEach((el) => {
        el.addEventListener("click", () => openTicker(el.dataset.openTicker));
      });
    }

    // 4) 섹터 히트맵
    renderSectorHeatmap();

    // 5) 신호 상위 TOP 10
    const topEl = document.getElementById("top-candidates");
    const tops = market.top_candidates || [];
    topEl.innerHTML = tops
      .map(
        (c, idx) => `
        <div class="stock-row" data-open-ticker="${esc(c.ticker)}">
          <div class="row-left">
            <div class="row-title">
              <span class="text-muted">${idx + 1}.</span>
              <span>${esc(c.name)}</span>
              <span class="badge badge-muted">${esc(c.code)}</span>
            </div>
            <div class="row-sub">
              <span>${esc(c.status)}</span>
              <span>· RSI ${fmtNum(c.rsi, 1)}</span>
            </div>
          </div>
          <div class="row-right">
            <div class="row-price">${fmtPrice(c.price, c.currency)}</div>
            <div class="row-meta">
              <span class="${pctClass(c.price_pct_1d)}">${fmtPct(c.price_pct_1d)}</span>
              <span class="score-pill" style="${scoreBadgeStyle(c.final_score)}">${c.final_score > 0 ? "+" : ""}${c.final_score}</span>
            </div>
          </div>
        </div>`
      )
      .join("");

    topEl.querySelectorAll("[data-open-ticker]").forEach((el) => {
      el.addEventListener("click", () => openTicker(el.dataset.openTicker));
    });
  }

  function renderSectorHeatmap() {
    const sectors = (state.market && state.market.sectors) || { us: [], kr: [] };
    const grid = document.getElementById("sector-heatmap");
    const items = state.sectorMarket === "us" ? sectors.us || [] : sectors.kr || [];

    if (!items.length) {
      grid.innerHTML = `<div class="card hint">섹터 데이터가 없습니다.</div>`;
      return;
    }

    grid.innerHTML = items
      .map((s) => {
        const sub = state.sectorMarket === "us" ? s.symbol : s.sector;
        const clickAttr = s.ticker ? `data-open-ticker="${esc(s.ticker)}"` : "";
        return `
          <div class="heat-tile" style="background:${heatColor(s.d1)}" ${clickAttr}>
            <div class="heat-top">
              <span class="heat-name">${esc(s.name)}</span>
              <span class="heat-sub">${esc(sub)}</span>
            </div>
            <div class="heat-pct">${fmtPct(s.d1)}</div>
            <div class="heat-w1">1W ${fmtPct(s.w1)}</div>
          </div>`;
      })
      .join("");

    grid.querySelectorAll("[data-open-ticker]").forEach((el) => {
      el.addEventListener("click", () => {
        const t = el.dataset.openTicker;
        if (findSignal(t)) openTicker(t);
      });
    });
  }

  // ── TAB 2: 종목 리스트 & 상세 ────────────────────────────────
  function getWatchlistCodes() {
    return new Set(((state.signalsDoc && state.signalsDoc.watchlist) || []).map((w) => String(w.code)));
  }

  function findSignal(ticker) {
    const list = (state.signalsDoc && state.signalsDoc.signals) || [];
    return list.find((s) => s.ticker === ticker) || null;
  }

  function getFilteredSignals() {
    const list = (state.signalsDoc && state.signalsDoc.signals) || [];
    const wlCodes = getWatchlistCodes();
    const q = state.search.trim().toLowerCase();

    let out = list.filter((s) => {
      if (state.filter === "watchlist" && !wlCodes.has(String(s.code))) return false;
      if (state.filter === "fav" && !state.favorites.has(s.ticker)) return false;
      if (state.filter === "KR" && s.market !== "KR") return false;
      if (state.filter === "US" && s.market !== "US") return false;
      if (q) {
        const hay = `${s.name} ${s.ticker} ${s.code}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    out = [...out];
    if (state.sort === "score") {
      out.sort((a, b) => (b.final_score ?? 0) - (a.final_score ?? 0) || (a.rsi ?? 50) - (b.rsi ?? 50));
    } else if (state.sort === "rsi_asc") {
      out.sort((a, b) => (a.rsi ?? 99) - (b.rsi ?? 99));
    } else if (state.sort === "pct_desc") {
      out.sort((a, b) => (b.price_pct_1d ?? -999) - (a.price_pct_1d ?? -999));
    }
    return out;
  }

  function renderStockList() {
    const listEl = document.getElementById("stock-list");
    const items = getFilteredSignals();
    const wlCodes = getWatchlistCodes();

    if (!items.length) {
      listEl.innerHTML = `<div class="card hint">조건에 맞는 종목이 없습니다.</div>`;
      return;
    }

    if (!state.selectedTicker || !findSignal(state.selectedTicker)) {
      state.selectedTicker = items[0].ticker;
    }

    listEl.innerHTML = items
      .map((s) => {
        const isSel = s.ticker === state.selectedTicker;
        const star = state.favorites.has(s.ticker) ? "⭐ " : "";
        const wlTag = wlCodes.has(String(s.code)) ? "🎯 " : "";
        return `
          <div class="stock-row ${isSel ? "selected" : ""}" data-ticker="${esc(s.ticker)}">
            <div class="row-left">
              <div class="row-title">${star}${wlTag}${esc(s.name)}</div>
              <div class="row-sub">
                <span>${esc(s.ticker)}</span>
                <span>· RSI ${fmtNum(s.rsi, 1)}</span>
              </div>
            </div>
            <div class="row-right">
              <div class="row-price">${fmtPrice(s.price, s.currency)}</div>
              <div class="row-meta">
                <span class="${pctClass(s.price_pct_1d)}">${fmtPct(s.price_pct_1d)}</span>
                <span class="score-pill" style="${scoreBadgeStyle(s.final_score)}">${s.final_score > 0 ? "+" : ""}${s.final_score}</span>
              </div>
            </div>
          </div>`;
      })
      .join("");

    listEl.querySelectorAll("[data-ticker]").forEach((el) => {
      el.addEventListener("click", () => {
        state.selectedTicker = el.dataset.ticker;
        renderStockList();
        renderStockDetail();
        if (window.innerWidth < 768) {
          document.getElementById("stock-detail").scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
    });
  }

  function renderStockDetail() {
    const sig = findSignal(state.selectedTicker);
    if (!sig) return;

    document.getElementById("detail-name").textContent = sig.name;
    document.getElementById("detail-ticker").textContent = sig.ticker;
    document.getElementById("detail-market").textContent = sig.market === "KR" ? "🇰🇷 국내" : "🇺🇸 미국";
    document.getElementById("detail-price").textContent = fmtPrice(sig.price, sig.currency);

    const pctEl = document.getElementById("detail-pct");
    pctEl.textContent = fmtPct(sig.price_pct_1d);
    pctEl.className = `detail-pct ${pctClass(sig.price_pct_1d)}`;

    const favBtn = document.getElementById("fav-toggle-btn");
    const isFav = state.favorites.has(sig.ticker);
    favBtn.textContent = isFav ? "★" : "☆";
    favBtn.classList.toggle("active", isFav);

    // Watchlist bar
    const wlMatch = ((state.signalsDoc && state.signalsDoc.watchlist) || []).find(
      (w) => String(w.code) === String(sig.code)
    );
    const wlBar = document.getElementById("detail-watchlist-bar");
    if (wlMatch) {
      const holdBadge = wlMatch.holding === true ? `<span class="badge badge-emerald">보유</span>` : "";
      const tpText = wlMatch.tpPrice ? `${fmtNum(wlMatch.tpPrice)}원` : wlMatch.tp_pct != null ? `+${wlMatch.tp_pct}%` : "—";
      const slText = wlMatch.slPrice ? `${fmtNum(wlMatch.slPrice)}원` : wlMatch.sl_pct != null ? `${wlMatch.sl_pct}%` : "—";
      wlBar.classList.remove("hidden");
      wlBar.innerHTML = `
        <span>🎯 <strong>감시 기준선</strong> ${holdBadge}</span>
        <span>1차 매수: <strong>${fmtNum(wlMatch.buy1)}원</strong></span>
        <span>2차 매수: <strong>${fmtNum(wlMatch.buy2)}원</strong></span>
        <span>익절/손절: <strong>${tpText} / ${slText}</strong></span>`;
    } else {
      wlBar.classList.add("hidden");
    }

    // Score card
    const scoreEl = document.getElementById("detail-score");
    scoreEl.textContent = `${sig.final_score > 0 ? "+" : ""}${sig.final_score}`;
    scoreEl.className = `score-num ${sig.final_score > 0 ? "text-up" : sig.final_score < 0 ? "text-down" : ""}`;

    const statusEl = document.getElementById("detail-status");
    statusEl.textContent = sig.status;
    statusEl.setAttribute("style", scoreBadgeStyle(sig.final_score));

    document.getElementById("detail-daily-score").textContent = `${sig.daily?.score ?? 0}점`;
    document.getElementById("detail-weekly-score").textContent = sig.weekly?.valid
      ? `${sig.weekly.score}점`
      : "데이터 부족";
    document.getElementById("detail-tf").textContent = sig.tf_agreement || "—";

    // Condition tags
    const snap = sig.daily?.snapshot || {};
    const tags = [];
    if (snap.bullish_align) tags.push(`<span class="badge badge-up">이평 정배열</span>`);
    if (snap.vol_surge) tags.push(`<span class="badge badge-amber">거래량 급등 ${fmtNum(snap.vol_ratio, 1)}x</span>`);
    if (snap.breakout_52w) tags.push(`<span class="badge badge-emerald">52주 신고가 돌파</span>`);
    if (snap.high_volatility) tags.push(`<span class="badge badge-down">고변동성 (ATR ${fmtNum((snap.atr_ratio || 0) * 100, 1)}%)</span>`);
    if (sig.rsi < 30) tags.push(`<span class="badge badge-up">RSI 과매도</span>`);
    if (sig.rsi > 70) tags.push(`<span class="badge badge-down">RSI 과매수</span>`);
    document.getElementById("detail-tags").innerHTML = tags.join("");

    // Metrics grid
    const metrics = [
      ["RSI (14)", fmtNum(snap.rsi, 1)],
      ["Stoch K / D", `${fmtNum(snap.stoch_k, 1)} / ${fmtNum(snap.stoch_d, 1)}`],
      ["MACD / Sig", `${fmtNum(snap.macd, 2)} / ${fmtNum(snap.macd_signal, 2)}`],
      ["볼린저 상단", fmtPrice(snap.bb_upper, sig.currency)],
      ["볼린저 중심(20)", fmtPrice(snap.bb_sma, sig.currency)],
      ["볼린저 하단", fmtPrice(snap.bb_lower, sig.currency)],
      ["거래량 배수(20D)", `${fmtNum(snap.vol_ratio, 2)}x`],
      ["ATR 변동성", `${fmtNum((snap.atr_ratio || 0) * 100, 2)}%`],
    ];
    document.getElementById("detail-metrics").innerHTML = metrics
      .map(([k, v]) => `<div class="metric-item"><span>${k}</span><strong>${v}</strong></div>`)
      .join("");

    // Signal reasons
    document.getElementById("detail-reasons").innerHTML = (sig.signals || [])
      .map((line) => `<li>${esc(line)}</li>`)
      .join("");

    // Charts
    renderStockCharts(sig, wlMatch);

    // If Monte Carlo details is open, refresh it for new ticker
    if (document.getElementById("mc-details").open) {
      runMonteCarlo(sig);
    }
  }

  function destroyChart(key) {
    if (state.charts[key]) {
      state.charts[key].destroy();
      state.charts[key] = null;
    }
  }

  function renderStockCharts(sig, wlMatch) {
    if (typeof Chart === "undefined") return;
    const rawSeries = state.chartsDoc?.tickers?.[sig.ticker];
    if (!rawSeries || !rawSeries.c || !rawSeries.c.length) {
      destroyChart("price");
      destroyChart("sub");
      return;
    }

    const fullDates = rawSeries.d;
    const fullCloses = rawSeries.c;

    // 지표는 전체 1년 시계열로 먼저 계산 후 선택 기간(3M/6M/1Y)만 슬라이스
    const bb = calcBB(fullCloses, 20, 2);
    const ma5 = calcSMA(fullCloses, 5);
    const ma20 = calcSMA(fullCloses, 20);
    const ma60 = calcSMA(fullCloses, 60);
    const rsi = calcRSI(fullCloses, 14);
    const macdObj = calcMACD(fullCloses, 12, 26, 9);

    const start = Math.max(0, fullCloses.length - state.rangeDays);
    const labels = fullDates.slice(start).map(fmtShortDate);
    const closes = fullCloses.slice(start);

    const datasets = [
      {
        label: "종가",
        data: closes,
        borderColor: "#38bdf8",
        backgroundColor: "rgba(56, 189, 248, 0.08)",
        borderWidth: 2,
        pointRadius: 0,
        fill: true,
        tension: 0.12,
      },
    ];

    if (state.showBB) {
      datasets.push(
        {
          label: "BB 상단",
          data: bb.upper.slice(start),
          borderColor: "rgba(248, 113, 113, 0.55)",
          borderWidth: 1,
          borderDash: [4, 4],
          pointRadius: 0,
          fill: false,
        },
        {
          label: "BB 하단",
          data: bb.lower.slice(start),
          borderColor: "rgba(96, 165, 250, 0.65)",
          borderWidth: 1,
          borderDash: [4, 4],
          pointRadius: 0,
          fill: false,
        }
      );
    }

    if (state.showMA) {
      datasets.push(
        {
          label: "MA5",
          data: ma5.slice(start),
          borderColor: "#fbbf24",
          borderWidth: 1.2,
          pointRadius: 0,
          fill: false,
        },
        {
          label: "MA20",
          data: ma20.slice(start),
          borderColor: "#a78bfa",
          borderWidth: 1.2,
          pointRadius: 0,
          fill: false,
        },
        {
          label: "MA60",
          data: ma60.slice(start),
          borderColor: "#34d399",
          borderWidth: 1.2,
          pointRadius: 0,
          fill: false,
        }
      );
    }

    if (wlMatch && wlMatch.buy1) {
      datasets.push({
        label: "1차 매수선",
        data: new Array(closes.length).fill(wlMatch.buy1),
        borderColor: "rgba(52, 211, 153, 0.7)",
        borderWidth: 1.2,
        borderDash: [6, 3],
        pointRadius: 0,
        fill: false,
      });
    }

    destroyChart("price");
    state.charts.price = new Chart(document.getElementById("price-chart"), {
      type: "line",
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 11 } } },
          tooltip: {
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: ${fmtPrice(ctx.parsed.y, sig.currency)}`,
            },
          },
        },
        scales: {
          x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
          y: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
        },
      },
    });

    // Sub-chart (RSI or MACD)
    destroyChart("sub");
    const subCaption = document.getElementById("subchart-caption");
    if (state.subChart === "rsi") {
      subCaption.textContent = "과매도 30 / 과매수 70";
      const rsiSlice = rsi.slice(start);
      state.charts.sub = new Chart(document.getElementById("sub-chart"), {
        type: "line",
        data: {
          labels,
          datasets: [
            { label: "RSI(14)", data: rsiSlice, borderColor: "#f59e0b", borderWidth: 1.8, pointRadius: 0 },
            { label: "70", data: new Array(labels.length).fill(70), borderColor: "rgba(248,113,113,0.45)", borderDash: [4, 4], borderWidth: 1, pointRadius: 0 },
            { label: "30", data: new Array(labels.length).fill(30), borderColor: "rgba(96,165,250,0.45)", borderDash: [4, 4], borderWidth: 1, pointRadius: 0 },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          interaction: { mode: "index", intersect: false },
          plugins: { legend: { display: false } },
          scales: {
            x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
            y: { min: 0, max: 100, ticks: { color: "#94a3b8", stepSize: 20, font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
          },
        },
      });
    } else {
      subCaption.textContent = "MACD / Signal / Histogram";
      const mSlice = macdObj.macd.slice(start);
      const sSlice = macdObj.signal.slice(start);
      const hSlice = macdObj.hist.slice(start);
      state.charts.sub = new Chart(document.getElementById("sub-chart"), {
        data: {
          labels,
          datasets: [
            {
              type: "bar",
              label: "Hist",
              data: hSlice,
              backgroundColor: hSlice.map((v) => (v >= 0 ? "rgba(239,68,68,0.45)" : "rgba(59,130,246,0.45)")),
            },
            { type: "line", label: "MACD", data: mSlice, borderColor: "#38bdf8", borderWidth: 1.6, pointRadius: 0 },
            { type: "line", label: "Signal", data: sSlice, borderColor: "#f59e0b", borderWidth: 1.3, pointRadius: 0 },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          interaction: { mode: "index", intersect: false },
          plugins: { legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } } },
          scales: {
            x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
            y: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
          },
        },
      });
    }
  }

  function runMonteCarlo(sig) {
    if (typeof Chart === "undefined") return;
    const raw = state.chartsDoc?.tickers?.[sig.ticker];
    if (!raw || !raw.c || raw.c.length < 30) return;

    const closes = raw.c;
    const logRets = [];
    for (let i = 1; i < closes.length; i++) {
      if (closes[i - 1] > 0 && closes[i] > 0) {
        logRets.push(Math.log(closes[i] / closes[i - 1]));
      }
    }
    if (logRets.length < 20) return;

    const s0 = closes[closes.length - 1];
    const days = 30;
    const nSims = 200;
    const p10 = [s0], p50 = [s0], p90 = [s0];
    const current = new Array(nSims).fill(s0);

    for (let d = 1; d <= days; d++) {
      for (let k = 0; k < nSims; k++) {
        const r = logRets[Math.floor(Math.random() * logRets.length)];
        current[k] = current[k] * Math.exp(r);
      }
      const sorted = [...current].sort((a, b) => a - b);
      p10.push(sorted[Math.floor(nSims * 0.1)]);
      p50.push(sorted[Math.floor(nSims * 0.5)]);
      p90.push(sorted[Math.floor(nSims * 0.9)]);
    }

    const end10 = p10[days], end50 = p50[days], end90 = p90[days];
    document.getElementById("mc-stats").innerHTML = `
      <div class="metric-item"><span>보수적 (P10)</span><strong class="text-down">${fmtPrice(end10, sig.currency)}</strong></div>
      <div class="metric-item"><span>중앙값 (P50)</span><strong>${fmtPrice(end50, sig.currency)}</strong></div>
      <div class="metric-item"><span>낙관적 (P90)</span><strong class="text-up">${fmtPrice(end90, sig.currency)}</strong></div>`;

    destroyChart("mc");
    const labels = Array.from({ length: days + 1 }, (_, i) => `+${i}일`);
    state.charts.mc = new Chart(document.getElementById("mc-chart"), {
      type: "line",
      data: {
        labels,
        datasets: [
          { label: "P90", data: p90, borderColor: "rgba(248,113,113,0.7)", borderWidth: 1.4, pointRadius: 0 },
          { label: "P50 (중앙)", data: p50, borderColor: "#38bdf8", borderWidth: 2, pointRadius: 0 },
          { label: "P10", data: p10, borderColor: "rgba(96,165,250,0.7)", borderWidth: 1.4, pointRadius: 0 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#94a3b8", boxWidth: 10, font: { size: 10 } } } },
        scales: {
          x: { ticks: { color: "#64748b", maxTicksLimit: 7, font: { size: 10 } }, grid: { display: false } },
          y: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
        },
      },
    });
  }

  // ── TAB 3: 모의투자 렌더링 ───────────────────────────────────
  function renderSimTab() {
    const sim = state.sim;
    if (!sim) return;

    const kpis = [
      ["가상 총자산", fmtKrw(sim.sim_total_krw), `초기 ${fmtKrw(sim.initial_capital_krw)}`, ""],
      ["가용 현금", fmtKrw(sim.sim_cash_krw), `비중 ${fmtNum(sim.cash_weight_pct, 1)}%`, ""],
      ["주식 평가액", fmtKrw(sim.sim_stock_krw), `보유 ${(sim.positions || []).length}종목`, ""],
      ["누적 수익률", fmtPct(sim.return_pct), `${sim.sim_pnl_krw >= 0 ? "+" : ""}${fmtKrw(sim.sim_pnl_krw)}`, pctClass(sim.return_pct)],
    ];
    document.getElementById("sim-kpis").innerHTML = kpis
      .map(
        ([label, val, sub, cls]) => `
        <div class="kpi-card">
          <span>${label}</span>
          <strong class="${cls}">${val}</strong>
          <div class="kpi-sub text-muted">${sub}</div>
        </div>`
      )
      .join("");

    document.getElementById("sim-usdkrw-note").textContent = `적용 환율 ${fmtNum(sim.usdkrw, 1)}원`;

    // 보유 종목 리스트
    const posEl = document.getElementById("sim-positions");
    const positions = sim.positions || [];
    if (!positions.length) {
      posEl.innerHTML = `<div class="card hint">현재 모의 보유 종목이 없습니다.</div>`;
    } else {
      posEl.innerHTML = positions
        .map(
          (p) => `
          <div class="stock-row" data-open-ticker="${esc(p.ticker)}">
            <div class="row-left">
              <div class="row-title">${esc(p.name)} <span class="badge badge-muted">${esc(p.code)}</span></div>
              <div class="row-sub">
                <span>${fmtNum(p.shares)}주</span>
                <span>· 평단 ${fmtPrice(p.avg_price, p.currency)}</span>
                <span>· 현재 ${fmtPrice(p.current_price, p.currency)}</span>
              </div>
            </div>
            <div class="row-right">
              <div class="row-price">${fmtKrw(p.eval_krw)}</div>
              <div class="row-meta">
                <span class="${pctClass(p.return_pct)}">${fmtPct(p.return_pct)}</span>
                <span class="text-muted">${fmtNum(p.weight_pct, 1)}%</span>
              </div>
            </div>
          </div>`
        )
        .join("");
      posEl.querySelectorAll("[data-open-ticker]").forEach((el) => {
        el.addEventListener("click", () => {
          if (findSignal(el.dataset.openTicker)) openTicker(el.dataset.openTicker);
        });
      });
    }

    // 거래 내역
    const trEl = document.getElementById("sim-trades");
    const trades = sim.trades || [];
    if (!trades.length) {
      trEl.innerHTML = `<div class="card hint">기록된 모의 거래 내역이 없습니다.</div>`;
    } else {
      trEl.innerHTML = trades
        .slice(0, 15)
        .map((t) => {
          const isBuy = t.action === "BUY";
          return `
            <div class="trade-row">
              <div>
                <div class="row-title">
                  <span class="badge ${isBuy ? "badge-up" : "badge-down"}">${isBuy ? "매수" : "매도"}</span>
                  <span>${esc(t.name)}</span>
                </div>
                <div class="row-sub">
                  <span>${esc(t.date)}</span>
                  <span>· ${esc(t.reason || "")}</span>
                </div>
              </div>
              <div class="row-right">
                <div class="row-price">${fmtKrw(t.amount_krw)}</div>
                <div class="row-sub" style="justify-content:flex-end">${fmtNum(t.shares)}주 @ ${fmtPrice(t.price, t.currency)}</div>
              </div>
            </div>`;
        })
        .join("");
    }

    // Charts
    if (typeof Chart === "undefined") return;

    destroyChart("simAlloc");
    const allocLabels = ["현금", ...positions.map((p) => p.name)];
    const allocVals = [sim.sim_cash_krw, ...positions.map((p) => p.eval_krw)];
    const palette = ["#475569", "#38bdf8", "#f87171", "#34d399", "#fbbf24", "#a78bfa", "#fb7185"];
    state.charts.simAlloc = new Chart(document.getElementById("sim-alloc-chart"), {
      type: "doughnut",
      data: {
        labels: allocLabels,
        datasets: [{ data: allocVals, backgroundColor: palette.slice(0, allocLabels.length), borderWidth: 0 }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "62%",
        plugins: {
          legend: { position: "bottom", labels: { color: "#cbd5e1", boxWidth: 10, font: { size: 11 } } },
        },
      },
    });

    destroyChart("simEquity");
    const curve = sim.equity_curve || [];
    state.charts.simEquity = new Chart(document.getElementById("sim-equity-chart"), {
      type: "line",
      data: {
        labels: curve.map((c) => c.date.slice(5)),
        datasets: [
          {
            label: "가상 총자산 (원)",
            data: curve.map((c) => c.sim_total_krw),
            borderColor: "#34d399",
            backgroundColor: "rgba(52, 211, 153, 0.12)",
            borderWidth: 2,
            fill: true,
            pointRadius: curve.length <= 5 ? 4 : 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: "#64748b", font: { size: 10 } }, grid: { display: false } },
          y: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { color: "rgba(35,48,71,0.4)" } },
        },
      },
    });
  }

  // ── 이벤트 바인딩 ────────────────────────────────────────────
  function bindEvents() {
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    document.querySelectorAll("[data-sector-mkt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.sectorMarket = btn.dataset.sectorMkt;
        document.querySelectorAll("[data-sector-mkt]").forEach((b) =>
          b.classList.toggle("active", b.dataset.sectorMkt === state.sectorMarket)
        );
        renderSectorHeatmap();
      });
    });

    document.getElementById("stock-search").addEventListener("input", (e) => {
      state.search = e.target.value;
      renderStockList();
    });

    document.querySelectorAll("#stock-filter-chips .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.filter = chip.dataset.filter;
        document.querySelectorAll("#stock-filter-chips .chip").forEach((c) =>
          c.classList.toggle("active", c.dataset.filter === state.filter)
        );
        renderStockList();
      });
    });

    document.getElementById("stock-sort").addEventListener("change", (e) => {
      state.sort = e.target.value;
      renderStockList();
    });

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

    document.getElementById("chk-bb").addEventListener("change", (e) => {
      state.showBB = e.target.checked;
      renderStockDetail();
    });

    document.getElementById("chk-ma").addEventListener("change", (e) => {
      state.showMA = e.target.checked;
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
  }

  // ── 초기 데이터 로드 ─────────────────────────────────────────
  async function fetchJson(path) {
    const bust = Math.floor(Date.now() / 60000);
    const res = await fetch(`${path}?v=${bust}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`${path} (${res.status})`);
    return res.json();
  }

  async function fetchOptionalJson(path) {
    try {
      return await fetchJson(path);
    } catch {
      return null;
    }
  }

  function renderOptionalCards(networthPub, aiBrief) {
    if (aiBrief && aiBrief.summary) {
      const sec = document.getElementById("ai-brief-section");
      sec.classList.remove("hidden");
      document.getElementById("ai-brief-text").textContent = aiBrief.summary;
      const metaLabel = aiBrief.provider ? `${aiBrief.provider.toUpperCase()} · ${fmtKstDateTime(aiBrief.generated_at)}` : fmtKstDateTime(aiBrief.generated_at);
      document.getElementById("ai-brief-meta").textContent = metaLabel;
    }

    if (networthPub && typeof networthPub.readiness_pct === "number" && networthPub.show_amounts === false) {
      const sec = document.getElementById("home-readiness-section");
      sec.classList.remove("hidden");
      const pct = Math.max(0, Math.min(100, Number(networthPub.readiness_pct)));
      document.getElementById("readiness-title").textContent = `🏠 ${networthPub.complex || "내집마련"} 준비도`;
      document.getElementById("readiness-band").textContent = networthPub.gap_band ? `잔여 구간: ${networthPub.gap_band}` : "금액 비공개";
      document.getElementById("readiness-pct").textContent = `${pct.toFixed(1)}%`;
      document.getElementById("readiness-target").textContent = `목표일 ${networthPub.target_date || "—"}${networthPub.bargain_detected ? " · 🔥 급매 감지" : ""}`;
      document.getElementById("readiness-bar").style.width = `${pct}%`;
    }
  }

  async function init() {
    bindEvents();
    try {
      const [meta, market, signalsDoc, chartsDoc, sim, networthPub, aiBrief] = await Promise.all([
        fetchJson("data/meta.json"),
        fetchJson("data/market.json"),
        fetchJson("data/signals.json"),
        fetchJson("data/charts.json"),
        fetchJson("data/sim.json"),
        fetchOptionalJson("data/networth_public.json"),
        fetchOptionalJson("data/ai_brief.json"),
      ]);

      state.meta = meta;
      state.market = market;
      state.signalsDoc = signalsDoc;
      state.chartsDoc = chartsDoc;
      state.sim = sim;

      document.getElementById("updated-at").textContent = fmtKstDateTime(meta.generated_at);

      // 기본 선택 종목: 감시 종목 첫 번째 또는 신호 첫 번째
      const firstWl = signalsDoc.watchlist?.[0]?.ticker;
      state.selectedTicker = firstWl || signalsDoc.signals?.[0]?.ticker || null;

      renderOptionalCards(networthPub, aiBrief);
      renderMarketTab();
      renderStockList();
      renderStockDetail();
      renderSimTab();
    } catch (err) {
      const box = document.getElementById("load-error");
      box.classList.remove("hidden");
      box.textContent = `스냅샷 데이터를 불러오지 못했습니다 (${err.message}). scripts/build_snapshot.py 실행 후 다시 시도해 주세요.`;
      document.getElementById("updated-at").textContent = "스냅샷 없음";
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
