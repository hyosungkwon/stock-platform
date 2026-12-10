import { state } from "./state.js";
import { REASON_META } from "./constants.js";
import { esc, fmtKrw, fmtNum, fmtPct, fmtPrice, pctClass, winRateParts } from "./utils.js";

const PAGE_SIZE = 50;

const journalUI = {
  month: null, // null = 최초 렌더 시 최신월 자동 선택, "ALL" = 전체
  filter: "ALL", // "ALL" | "WIN" | "LOSS"
  sort: "recent", // "recent" | "return"
  limit: PAGE_SIZE,
};

function csvEscape(val) {
  const s = String(val ?? "");
  if (/[",\r\n]/.test(s)) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

export function buildJournalCsv(roundTrips) {
  const header = "종목,코드,진입일,진입가,청산일,청산가,수량,수익률,세후손익,사유";
  const rows = (roundTrips || []).map((r) => {
    const code = String(r.ticker || "").split(".")[0];
    return [
      r.name || r.ticker || "",
      code,
      r.entry_date || "",
      r.entry_price ?? "",
      r.exit_date || "",
      r.exit_price ?? "",
      r.shares ?? "",
      r.return_pct != null ? `${r.return_pct}%` : "",
      r.net_pnl_krw ?? "",
      r.reason || r.reason_code || "",
    ]
      .map(csvEscape)
      .join(",");
  });
  return "\uFEFF" + [header, ...rows].join("\r\n");
}

function downloadCsv(csvText, filename) {
  const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function getFilteredTrips(doc) {
  const all = Array.isArray(doc?.round_trips) ? doc.round_trips : [];
  let list = all;
  if (journalUI.month && journalUI.month !== "ALL") {
    list = list.filter((r) => String(r.exit_date || "").startsWith(journalUI.month));
  }
  if (journalUI.filter === "WIN") {
    list = list.filter((r) => Number(r.net_pnl_krw || 0) > 0);
  } else if (journalUI.filter === "LOSS") {
    list = list.filter((r) => Number(r.net_pnl_krw || 0) <= 0);
  }
  const sorted = [...list];
  if (journalUI.sort === "return") {
    sorted.sort((a, b) => Number(b.return_pct ?? -9999) - Number(a.return_pct ?? -9999));
  } else {
    sorted.sort((a, b) => String(b.exit_date || "").localeCompare(String(a.exit_date || "")));
  }
  return sorted;
}

function fmtSignedKrw(val) {
  if (val == null || !Number.isFinite(Number(val))) return "—";
  const n = Math.round(Number(val));
  return `${n > 0 ? "+" : ""}${fmtKrw(n)}`;
}

function fmtDeltaPp(cur, prev) {
  if (cur == null || prev == null || !Number.isFinite(Number(cur)) || !Number.isFinite(Number(prev))) {
    return "전월 대비 —";
  }
  const d = Number(cur) - Number(prev);
  return `전월 대비 ${d > 0 ? "+" : ""}${d.toFixed(1)}%p`;
}

function fmtDeltaInt(cur, prev, unit) {
  if (cur == null || prev == null || !Number.isFinite(Number(cur)) || !Number.isFinite(Number(prev))) {
    return "전월 대비 —";
  }
  const d = Math.round(Number(cur) - Number(prev));
  return `전월 대비 ${d > 0 ? "+" : ""}${fmtNum(d)}${unit}`;
}

function fmtDeltaFloat(cur, prev, unit) {
  if (cur == null || prev == null || !Number.isFinite(Number(cur)) || !Number.isFinite(Number(prev))) {
    return "전월 대비 —";
  }
  const d = Number(cur) - Number(prev);
  return `전월 대비 ${d > 0 ? "+" : ""}${d.toFixed(1)}${unit}`;
}

export function renderSimJournal() {
  const sec = document.getElementById("sim-journal-section");
  const kpiEl = document.getElementById("sim-journal-kpis");
  const monthsEl = document.getElementById("sim-journal-months");
  const listEl = document.getElementById("sim-journal-list");
  const moreWrap = document.getElementById("sim-journal-more-wrap");
  const moreBtn = document.getElementById("sim-journal-more-btn");
  const subEl = document.getElementById("sim-journal-sub");
  const doc = state.simJournal;

  if (!sec || !kpiEl || !listEl) return;
  if (!doc || typeof doc !== "object") {
    sec.classList.add("hidden");
    return;
  }

  sec.classList.remove("hidden");
  const months = Array.isArray(doc.months) ? doc.months : [];
  const recent6 = months.slice(0, 6);

  if (journalUI.month === null) {
    journalUI.month = recent6[0]?.month || "ALL";
  } else if (journalUI.month !== "ALL" && !recent6.some((m) => m.month === journalUI.month)) {
    journalUI.month = recent6[0]?.month || "ALL";
  }

  const isAll = journalUI.month === "ALL";
  const curIdx = isAll ? -1 : months.findIndex((m) => m.month === journalUI.month);
  const curBlock = isAll ? (doc.summary || {}) : (months[curIdx] || {});
  const prevBlock = !isAll && curIdx >= 0 && curIdx + 1 < months.length ? months[curIdx + 1] : null;

  if (subEl) {
    const openCnt = Number(doc.summary?.open_positions ?? 0);
    const totalClosed = Number(doc.summary?.closed_trades_total ?? doc.summary?.closed_trades ?? 0);
    subEl.textContent = `청산 ${totalClosed}건 · 보유 중 ${openCnt}종목`;
  }

  // 월 칩 (최근 6개월 + 전체)
  if (monthsEl) {
    const chips = [
      ...recent6.map((m) => ({
        key: m.month,
        label: m.month,
      })),
      { key: "ALL", label: "전체" },
    ];
    monthsEl.innerHTML = chips
      .map((c) => {
        const on = journalUI.month === c.key;
        return `<button type="button" class="chip journal-chip${on ? " active" : ""}" data-j-month="${esc(c.key)}" aria-pressed="${on}">${esc(c.label)}</button>`;
      })
      .join("");
    monthsEl.querySelectorAll("[data-j-month]").forEach((btn) => {
      btn.addEventListener("click", () => {
        journalUI.month = btn.dataset.jMonth;
        journalUI.limit = PAGE_SIZE;
        renderSimJournal();
      });
    });
  }

  // 상단 4 KPI 칩
  // 전체 탭의 누적 실현손익·청산 건수는 전체 원장 누적값을 쓴다(창 밖 거래 포함).
  // 승률·평균 보유일·라운드트립 목록은 스냅샷에 남는 최근 60건 창 기준이다.
  const windowTruncated = isAll && curBlock.window_truncated === true;
  const windowMax = Number(doc.summary?.window_trades_max || 60);
  const pnlKrw = Number(isAll ? curBlock.realized_pnl_krw_total ?? curBlock.realized_pnl_krw ?? 0 : curBlock.realized_pnl_krw ?? 0);
  const closedCnt = Number(isAll ? curBlock.closed_trades_total ?? curBlock.closed_trades ?? 0 : curBlock.closed_trades ?? 0);
  const winRate = curBlock.win_rate_pct;
  const avgHold = curBlock.avg_hold_days;

  const pnlLabel = isAll ? "누적 실현손익" : "이번 달 손익";
  const winLabel = isAll ? (windowTruncated ? `전체 승률 (최근 ${windowMax}건)` : "전체 승률") : "이번 달 승률";
  // 청산 5건 미만이면 % 대신 건수만 보여 준다(P0-3).
  // 승률의 표본은 승률을 계산한 창(최근 60건)의 청산 건수여야 한다.
  const winSampleN = isAll && windowTruncated ? Number(curBlock.closed_trades ?? 0) : closedCnt;
  const winTxt =
    closedCnt === 0 || winRate == null ? "청산 없음" : winRateParts(winRate, winSampleN).text;
  const holdTxt = closedCnt === 0 || avgHold == null ? "—" : `${fmtNum(avgHold, 1)}일`;

  const pnlDelta = prevBlock
    ? fmtDeltaPp(curBlock.month_return_pct, prevBlock.month_return_pct)
    : (!isAll && curBlock.month_return_pct != null ? `월 수익률 ${fmtPct(curBlock.month_return_pct, 2)}` : "전월 대비 —");
  const winDelta = prevBlock ? fmtDeltaPp(curBlock.win_rate_pct, prevBlock.win_rate_pct) : "전월 대비 —";
  const cntDelta = prevBlock ? fmtDeltaInt(closedCnt, prevBlock.closed_trades, "건") : "전월 대비 —";
  const holdDelta = prevBlock ? fmtDeltaFloat(avgHold, prevBlock.avg_hold_days, "일") : "전월 대비 —";

  const kpis = [
    [pnlLabel, closedCnt > 0 || pnlKrw !== 0 ? fmtSignedKrw(pnlKrw) : "0원", pnlDelta, pctClass(pnlKrw)],
    [winLabel, winTxt, windowTruncated ? `최근 ${windowMax}건 창 기준` : winDelta, closedCnt > 0 && winRate >= 50 ? "text-up" : ""],
    ["청산 거래", `${closedCnt}건`, cntDelta, ""],
    ["평균 보유일", holdTxt, windowTruncated ? `최근 ${windowMax}건 창 기준` : holdDelta, ""],
  ];

  kpiEl.innerHTML = kpis
    .map(
      ([label, val, delta, cls]) => `
      <div class="journal-kpi">
        <span class="journal-kpi-lbl">${label}</span>
        <strong class="journal-kpi-val ${cls}">${val}</strong>
        <span class="journal-kpi-sub">${esc(delta)}</span>
      </div>`
    )
    .join("");

  // 필터·정렬 버튼 active 동기화
  document.querySelectorAll("#sim-journal-filter [data-j-filter]").forEach((btn) => {
    const on = btn.dataset.jFilter === journalUI.filter;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-pressed", String(on));
  });
  document.querySelectorAll("#sim-journal-sort [data-j-sort]").forEach((btn) => {
    const on = btn.dataset.jSort === journalUI.sort;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-pressed", String(on));
  });

  // 라운드트립 목록 (2줄 카드, 50건 + 더 보기)
  const filtered = getFilteredTrips(doc);
  if (!filtered.length) {
    listEl.innerHTML = `<div class="journal-empty">아직 청산한 거래가 없습니다 — 자동 매도(익절·손절·신호 청산)가 발생하면 여기에 일지가 쌓입니다.</div>`;
    if (moreWrap) moreWrap.classList.add("hidden");
    return;
  }

  const shown = filtered.slice(0, journalUI.limit);
  listEl.innerHTML = shown
    .map((r) => {
      const entD = String(r.entry_date || "").slice(5) || "—";
      const extD = String(r.exit_date || "").slice(5) || "—";
      const cur = r.currency || "KRW";
      const entPx = fmtPrice(r.entry_price, cur).replace(/원$/, "");
      const extPx = fmtPrice(r.exit_price, cur).replace(/원$/, "");
      // 내부 코드(EXIT_TAKE·EXIT_STOP …)를 그대로 노출하지 않고 한글 이름으로 푼다(P0-4).
      const codeTag = r.reason_code
        ? ` · ${esc(REASON_META[r.reason_code]?.label || r.reason_code_label || r.reason_code)}`
        : "";
      const reasonLine = r.reason
        ? `<div class="journal-row-reason" title="${esc(r.reason)}">${esc(r.reason)}</div>`
        : "";
      return `
        <div class="journal-row">
          <div class="journal-row-top">
            <strong class="journal-row-name">${esc(r.name || r.ticker)}</strong>
            <span class="journal-row-nums">
              <strong class="${pctClass(r.return_pct)}">${fmtPct(r.return_pct, 1)}</strong>
              <span class="${pctClass(r.net_pnl_krw)}">${fmtSignedKrw(r.net_pnl_krw)}</span>
            </span>
          </div>
          <div class="journal-row-sub">${esc(entD)} 매수 ${esc(entPx)} → ${esc(extD)} 매도 ${esc(extPx)} · ${Number(r.hold_days ?? 0)}일${codeTag}</div>
          ${reasonLine}
        </div>`;
    })
    .join("");

  if (moreWrap && moreBtn) {
    if (filtered.length > shown.length) {
      moreWrap.classList.remove("hidden");
      moreBtn.textContent = `더 보기 (${shown.length}/${filtered.length}건)`;
    } else {
      moreWrap.classList.add("hidden");
    }
  }
}

export function bindSimJournalEvents() {
  document.querySelectorAll("#sim-journal-filter [data-j-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      journalUI.filter = btn.dataset.jFilter || "ALL";
      journalUI.limit = PAGE_SIZE;
      renderSimJournal();
    });
  });

  document.querySelectorAll("#sim-journal-sort [data-j-sort]").forEach((btn) => {
    btn.addEventListener("click", () => {
      journalUI.sort = btn.dataset.jSort || "recent";
      renderSimJournal();
    });
  });

  document.getElementById("sim-journal-more-btn")?.addEventListener("click", () => {
    journalUI.limit += PAGE_SIZE;
    renderSimJournal();
  });

  document.getElementById("sim-journal-csv-btn")?.addEventListener("click", () => {
    const doc = state.simJournal;
    if (!doc) return;
    const filtered = getFilteredTrips(doc);
    const csv = buildJournalCsv(filtered);
    const suffix = journalUI.month && journalUI.month !== "ALL" ? journalUI.month : "all";
    downloadCsv(csv, `sim_journal_${suffix}.csv`);
  });
}
