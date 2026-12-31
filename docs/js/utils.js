import { DEFAULT_SIM_SETTINGS } from "./constants.js";
import { state } from "./state.js";
import { addDaysStr, fmtMonthDayWeekday, isKrxHoliday, isTradingDayStr, kstDateOf, lastTradingDayOnOrBefore } from "./krx_holidays.js";

export function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function fmtNum(val, dec = 0) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  return Number(val).toLocaleString("ko-KR", {
    minimumFractionDigits: dec,
    maximumFractionDigits: dec,
  });
}

export function fmtPrice(val, currency = "KRW") {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  if (currency === "KRW") return `${fmtNum(Math.round(val), 0)}원`;
  return `$${fmtNum(val, 2)}`;
}

export function fmtKrw(val) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  return `${fmtNum(Math.round(val), 0)}원`;
}

export function fmtKrwCompact(val) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  const n = Number(val);
  const abs = Math.abs(n);
  if (abs >= 100000000) return `${(n / 100000000).toFixed(1)}억`;
  if (abs >= 10000) {
    const man = n / 10000;
    // 1,000만 근처에서 축 눈금이 모두 같은 값으로 보이지 않도록 소수 1자리 유지
    return `${man.toFixed(Math.abs(man) < 10000 ? 1 : 0)}만`;
  }
  return fmtNum(Math.round(n), 0);
}

export function fmtPct(val, dec = 2) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "—";
  const n = Number(val);
  return `${n > 0 ? "+" : ""}${n.toFixed(dec)}%`;
}

export function pctClass(val) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "text-muted";
  if (Number(val) > 0) return "text-up";
  if (Number(val) < 0) return "text-down";
  return "text-muted";
}

export function scoreBadgeStyle(score) {
  if (score >= 8) return "background:rgba(239,68,68,0.22);color:#fca5a5;border:1px solid rgba(239,68,68,0.45);";
  if (score >= 5) return "background:rgba(251,146,60,0.2);color:#fdba74;border:1px solid rgba(251,146,60,0.4);";
  if (score <= -8) return "background:rgba(59,130,246,0.24);color:#93c5fd;border:1px solid rgba(59,130,246,0.5);";
  if (score <= -5) return "background:rgba(59,130,246,0.16);color:#93c5fd;border:1px solid rgba(59,130,246,0.35);";
  return "background:rgba(148,163,184,0.14);color:#cbd5e1;border:1px solid rgba(148,163,184,0.25);";
}

export function fmtRelativeTime(iso) {
  if (!iso) return "";
  const ms = Date.now() - new Date(iso).getTime();
  if (!Number.isFinite(ms) || ms < 0) return "";
  const mins = Math.floor(ms / 60000);
  if (mins < 1) return "방금 전";
  if (mins < 60) return `${mins}분 전`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}시간 전`;
  return `${Math.floor(hrs / 24)}일 전`;
}

export function fmtKstTimeOnly(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("ko-KR", {
      timeZone: "Asia/Seoul",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  } catch {
    return "—";
  }
}

// 스냅샷 파이프라인(.github/workflows/snapshot.yml)의 KST 정기 실행 시각.
// 생성 시각 + 30분은 '다음 갱신'이 아니다 — 장 마감·주말·장전에는 그 값이 과거가 된다.
const REFRESH_SLOTS = [
  "07:07", "07:37",
  "09:07", "09:37", "10:07", "10:37", "11:07", "11:37",
  "12:07", "12:37", "13:07", "13:37", "14:07", "14:37",
  "15:07", "15:37",
];
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const DAY_MS = 86400000;

function kstParts(now = new Date()) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Seoul",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(now);
  const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return { wd: map.weekday, minutes: Number(map.hour) * 60 + Number(map.minute) };
}

/** 장 상태: pre(장 시작 전) · live(장중) · closed(장 마감) · weekend(주말 휴장) · holiday(KRX 휴장일) */
export function kstMarketPhase(now = new Date()) {
  const { wd, minutes } = kstParts(now);
  if (wd === "Sat" || wd === "Sun") return "weekend";
  if (isKrxHoliday(kstDateOf(now.toISOString()))) return "holiday";
  if (minutes < 9 * 60) return "pre";
  if (minutes <= 15 * 60 + 30) return "live";
  return "closed";
}

const PHASE_LABELS = { pre: "장 시작 전", live: "장중", closed: "장 마감", weekend: "주말 휴장", holiday: "휴장일" };

/** 미국 정규장(09:30~16:00 ET) 상태 — KST 기준 시차는 자동(서머타임 반영). */
export function usMarketPhase(now = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(now);
    const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
    if (map.weekday === "Sat" || map.weekday === "Sun") return "weekend";
    const mins = Number(map.hour) * 60 + Number(map.minute);
    if (mins < 9 * 60 + 30) return "pre";
    if (mins <= 16 * 60) return "live";
    return "closed";
  } catch {
    return "closed";
  }
}

export function fmtUsMarketPhase() {
  return PHASE_LABELS[usMarketPhase()] || "";
}

/** KST 기준 미국장 정규장 시각 라벨(예: 23:30~06:00) */
export function usSessionKstLabel(now = new Date()) {
  try {
    // ET 09:30 기준의 UTC 시각 → KST 표기 (서머타임 반영)
    const etOffsetMin = Number(
      new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", timeZoneName: "shortOffset" })
        .formatToParts(now)
        .find((p) => p.type === "timeZoneName")?.value.replace("GMT", "").split(":")[0] || -5
    ) * 60;
    const toKst = (etMinutes) => {
      const utc = etMinutes - etOffsetMin;
      const kst = (utc + 9 * 60 + 24 * 60) % (24 * 60);
      return `${String(Math.floor(kst / 60)).padStart(2, "0")}:${String(kst % 60).padStart(2, "0")}`;
    };
    return `${toKst(9 * 60 + 30)}~${toKst(16 * 60)}`;
  } catch {
    return "22:30~05:00";
  }
}

export function fmtMarketPhase() {
  return PHASE_LABELS[kstMarketPhase()] || "";
}

/**
 * 스냅샷의 거래일 정보 — KRX 휴장일 스냅샷이면 최근 거래일(asOfDate) 종가 기준임을 알린다.
 * 반환: { dateStr, isTradingDay, isHoliday, asOfDate } 또는 null
 */
export function snapshotTradingInfo(iso) {
  const dateStr = kstDateOf(iso);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) return null;
  const isTradingDay = isTradingDayStr(dateStr);
  return { dateStr, isTradingDay, isHoliday: !isTradingDay, asOfDate: lastTradingDayOnOrBefore(dateStr) };
}

export const HOLIDAY_SNAPSHOT_LABEL = "휴장일 (최근 거래일 종가 기준)";

/**
 * 스냅샷 신선도 판정 (Phase 12-1 + P1 휴장일 표기):
 * - 장중(09:00~15:30 KST) 40분 초과 → "장중 갱신 지연 N분"
 * - KRX 휴장일(주말·공휴일) 스냅샷 → "휴장일 (최근 거래일 종가 기준)" (마감 스냅샷으로 오해하지 않게)
 * - 마감 후(15:30 이후 평일, 또는 당일 15:30 이후 생성) → "마감 후 갱신"
 */
export function evaluateFreshness(iso, now = new Date()) {
  const phase = kstMarketPhase(now);
  if (!iso) {
    return { phase, ageMin: NaN, isStaleLive: false, isAfterClose: false, isHolidaySnapshot: false, label: "" };
  }
  const ts = new Date(iso).getTime();
  const ageMin = Number.isFinite(ts) ? (now.getTime() - ts) / 60000 : NaN;
  const info = snapshotTradingInfo(iso);
  if (info && info.isHoliday) {
    return {
      phase,
      ageMin,
      isStaleLive: false,
      isAfterClose: false,
      isHolidaySnapshot: true,
      asOfDate: info.asOfDate,
      label: HOLIDAY_SNAPSHOT_LABEL,
    };
  }
  if (phase === "live" && Number.isFinite(ageMin) && ageMin > 40) {
    const mins = Math.max(41, Math.floor(ageMin));
    return { phase, ageMin, isStaleLive: true, isAfterClose: false, isHolidaySnapshot: false, label: `장중 갱신 지연 ${mins}분` };
  }
  let genAfterClose = false;
  if (Number.isFinite(ts)) {
    const gen = kstParts(new Date(ts));
    if (gen.wd !== "Sat" && gen.wd !== "Sun" && gen.minutes >= 15 * 60 + 30) {
      genAfterClose = true;
    }
  }
  if (phase === "closed" || phase === "holiday" || (phase !== "live" && genAfterClose)) {
    return { phase, ageMin, isStaleLive: false, isAfterClose: true, isHolidaySnapshot: false, label: "마감 후 갱신" };
  }
  return { phase, ageMin, isStaleLive: false, isAfterClose: false, isHolidaySnapshot: false, label: "" };
}

/**
 * 지금 이후 가장 가까운 정기 실행 슬롯(평일 KST).
 * 반환: { slot: "09:07", daysAhead: 0~7 }
 */
export function nextRefreshSlot(now = new Date()) {
  const { minutes } = kstParts(now);
  const todayKst = kstDateOf(now.toISOString());
  const slotMins = REFRESH_SLOTS.map((s) => {
    const [h, m] = s.split(":").map(Number);
    return { label: s, minutes: h * 60 + m };
  });
  for (let d = 0; d <= 20; d += 1) {
    const dateStr = addDaysStr(todayKst, d);
    if (!isTradingDayStr(dateStr)) continue; // 주말·KRX 휴장일 건너뜀
    for (const s of slotMins) {
      if (d === 0 && s.minutes <= minutes) continue;
      return { slot: s.label, daysAhead: d };
    }
  }
  return { slot: REFRESH_SLOTS[0], daysAhead: 1 };
}

export function fmtNextRefreshTimeOnly() {
  try {
    return nextRefreshSlot().slot;
  } catch {
    return "—";
  }
}

export function fmtNextRefreshKst() {
  try {
    const { slot, daysAhead } = nextRefreshSlot();
    const target = new Date(Date.now() + daysAhead * DAY_MS);
    const md = target.toLocaleString("ko-KR", {
      timeZone: "Asia/Seoul",
      month: "2-digit",
      day: "2-digit",
    });
    return `${md} ${slot} KST`;
  } catch {
    return "다음 30분 정산";
  }
}

/** 데이터 기준일 라벨(KST MM-DD) */
export function fmtKstDateShort(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("ko-KR", {
      timeZone: "Asia/Seoul",
      month: "2-digit",
      day: "2-digit",
    }).replace(/\s/g, "");
  } catch {
    return "—";
  }
}

/**
 * 헤더 기준시각(P0-2): 날짜를 항상 포함한다.
 * 예전에는 오늘 것이면 "15:38"만 보여 날짜를 알 수 없었다 → "12.10 15:38".
 */
export function fmtFreshStamp(iso) {
  if (!iso) return "—";
  return `${fmtKstDateShort(iso).replace(/\.$/, "")} ${fmtKstTimeOnly(iso)}`;
}

/** 기준시각 전체 표기: "2026-12-10 15:38 KST" (스냅샷 기준 안내줄용, P0-2) */
export function fmtKstStampFull(iso) {
  if (!iso) return "기준 시각 없음";
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Seoul",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(new Date(iso));
    const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
    const hour = String(Number(map.hour) % 24).padStart(2, "0");
    return `${map.year}-${map.month}-${map.day} ${hour}:${map.minute} KST`;
  } catch {
    return "—";
  }
}

/** 승률 표본 최소 기준. 이보다 적으면 % 대신 건수만 같은 크기로 보여 준다(P0-3). */
export const WIN_RATE_MIN_SAMPLE = 5;

/**
 * 승률 표기 도우미(P0-3) — 표본이 작은 %는 오해를 만든다.
 *   표본 < 5건  → "표본 부족 · 2건"  ( %는 title 툴팁에만 )
 *   그 외       → "66.7% · 12건"
 */
export function winRateParts(ratePct, sampleN, min = WIN_RATE_MIN_SAMPLE) {
  const rate = Number(ratePct);
  const n =
    sampleN === null || sampleN === undefined || sampleN === ""
      ? NaN
      : Number(sampleN);
  const hasN = Number.isFinite(n);
  const hasRate = Number.isFinite(rate);
  if (hasN && n < min) {
    return {
      small: true,
      text: `표본 부족 · ${fmtNum(n, 0)}건`,
      title: hasRate
        ? `승률 ${fmtNum(rate, 1)}% (${fmtNum(n, 0)}건) — 표본 ${min}건 미만이라 %는 참고용`
        : `표본 ${fmtNum(n, 0)}건 — ${min}건 미만`,
    };
  }
  if (!hasRate) {
    return { small: false, text: hasN ? `${fmtNum(n, 0)}건` : "—", title: "" };
  }
  return {
    small: false,
    text: hasN ? `${fmtNum(rate, 1)}% · ${fmtNum(n, 0)}건` : `${fmtNum(rate, 1)}%`,
    title: hasN ? `승률 ${fmtNum(rate, 1)}% · 표본 ${fmtNum(n, 0)}건` : "",
  };
}

export function fmtKstDateTime(iso, withRel = false) {
  if (!iso) return "갱신 시각 없음";
  try {
    const d = new Date(iso);
    const base = d.toLocaleString("ko-KR", {
      timeZone: "Asia/Seoul",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    const rel = withRel ? fmtRelativeTime(iso) : "";
    return rel ? `↻ ${base} KST (${rel})` : `업데이트 ${base} KST`;
  } catch {
    return `업데이트 ${iso}`;
  }
}

export function fmtShortDate(yymmdd) {
  if (!yymmdd || yymmdd.length !== 6) return yymmdd || "";
  return `${yymmdd.slice(2, 4)}/${yymmdd.slice(4, 6)}`;
}

export function heatColor(pct, scale = 4.0) {
  if (pct === null || pct === undefined || !Number.isFinite(Number(pct))) {
    return "rgba(51, 65, 85, 0.55)";
  }
  const v = Number(pct);
  const intensity = Math.min(Math.abs(v) / scale, 1.0);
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

export function clampPct(val) {
  if (!Number.isFinite(val)) return 50;
  return Math.max(0, Math.min(100, val));
}

export function isKstMarketHours(now = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Seoul",
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(now);
    const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
    const wd = map.weekday;
    if (wd === "Sat" || wd === "Sun") return false;
    const hm = Number(map.hour) * 60 + Number(map.minute);
    return hm >= 7 * 60 + 30 && hm <= 16 * 60;
  } catch {
    return true;
  }
}

export function calcSMA(arr, win) {
  const out = new Array(arr.length).fill(null);
  let sum = 0;
  for (let i = 0; i < arr.length; i++) {
    sum += arr[i];
    if (i >= win) sum -= arr[i - win];
    if (i >= win - 1) out[i] = sum / win;
  }
  return out;
}

export function calcEMA(arr, span) {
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

export function calcBB(arr, win = 20, mult = 2) {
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

export function calcRSI(arr, period = 14) {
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

export function calcMACD(arr, fast = 12, slow = 26, smooth = 9) {
  const emaFast = calcEMA(arr, fast);
  const emaSlow = calcEMA(arr, slow);
  const macd = arr.map((_, i) => emaFast[i] - emaSlow[i]);
  const signal = calcEMA(macd, smooth);
  const hist = macd.map((v, i) => v - signal[i]);
  return { macd, signal, hist };
}

export function calcDrawdown(arr) {
  const out = [];
  let peak = -Infinity;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v > peak) peak = v;
    out.push(peak > 0 ? ((v / peak - 1) * 100) : 0);
  }
  return out;
}

let _sheetTrigger = null;
const _openSheetStack = [];
let _ignorePopstateCount = 0;
let _ignorePopstateUntil = 0;

export function shouldIgnorePopstate() {
  if (_ignorePopstateCount <= 0) return false;
  if (Date.now() > _ignorePopstateUntil) {
    _ignorePopstateCount = 0;
    return false;
  }
  _ignorePopstateCount -= 1;
  return true;
}

export function getTopOpenSheetId() {
  while (_openSheetStack.length > 0) {
    const id = _openSheetStack[_openSheetStack.length - 1];
    const el = document.getElementById(id);
    if (el && !el.classList.contains("hidden")) return id;
    _openSheetStack.pop();
  }
  const openEls = document.querySelectorAll(".sheet-backdrop:not(.hidden)");
  if (openEls.length > 0) return openEls[openEls.length - 1].id || null;
  return null;
}

export function openSheet(id, triggerEl = null) {
  const el = document.getElementById(id);
  if (!el) return;
  const wasHidden = el.classList.contains("hidden");
  _sheetTrigger = triggerEl || document.activeElement;
  el.classList.remove("hidden");
  if (wasHidden) {
    const idx = _openSheetStack.indexOf(id);
    if (idx >= 0) _openSheetStack.splice(idx, 1);
    _openSheetStack.push(id);
    if (typeof window !== "undefined" && window.history && window.history.state?.__sheetId !== id) {
      window.history.pushState({ __backGuard: true, __sheetId: id }, "", window.location.href);
    }
  }
  const focusable = el.querySelector("input:not([disabled]), select:not([disabled]), button:not([disabled])");
  if (focusable) focusable.focus();
}

export function closeSheet(id, opts = {}) {
  const el = document.getElementById(id);
  if (!el || el.classList.contains("hidden")) return;
  el.classList.add("hidden");
  const idx = _openSheetStack.lastIndexOf(id);
  if (idx >= 0) _openSheetStack.splice(idx, 1);
  if (!opts.fromPopstate && typeof window !== "undefined" && window.history && window.history.state?.__sheetId === id) {
    _ignorePopstateCount += 1;
    _ignorePopstateUntil = Date.now() + 400;
    window.history.back();
  }
  if (_sheetTrigger && typeof _sheetTrigger.focus === "function") {
    _sheetTrigger.focus();
  }
  _sheetTrigger = null;
}

export function destroyChart(key) {
  if (state.charts[key]) {
    state.charts[key].destroy();
    state.charts[key] = null;
  }
}

export function copyTextFeedback(text, btn, okLabel) {
  const done = () => {
    const orig = btn.textContent;
    btn.textContent = okLabel;
    setTimeout(() => { btn.textContent = orig; }, 1600);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(() => {
      window.prompt("아래 내용을 복사하세요:", text);
    });
  } else {
    window.prompt("아래 내용을 복사하세요:", text);
  }
}

export function firstSentence(text) {
  const clean = String(text || "").replace(/\s+/g, " ").trim();
  if (!clean) return "";
  const m = clean.match(/^.+?[.!?。](?:\s|$)/);
  return m ? m[0].trim() : clean;
}

export function b64utf8(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  bytes.forEach((b) => {
    bin += String.fromCharCode(b);
  });
  return btoa(bin);
}

export function decodeB64Utf8(b64) {
  const bin = atob(String(b64 || "").replace(/\n/g, ""));
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

export function nowKstIso() {
  const kst = new Date(Date.now() + 9 * 3600000);
  return kst.toISOString().slice(0, 19) + "+09:00";
}

export async function fetchJson(path, forceBust = false) {
  const bust = forceBust ? Date.now() : Math.floor(Date.now() / 60000);
  const res = await fetch(`${path}?v=${bust}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${path} (${res.status})`);
  return res.json();
}

export async function fetchOptionalJson(path, forceBust = false) {
  try {
    return await fetchJson(path, forceBust);
  } catch {
    return null;
  }
}

export function getSimStrategyExitBounds() {
  const sellRules = state.sim?.strategy?.sell || [];
  const stopRule = sellRules.find((r) => r.code === "EXIT_STOP");
  const takeRule = sellRules.find((r) => r.code === "EXIT_TAKE");
  const slPct = Number.isFinite(Number(stopRule?.value))
    ? Number(stopRule.value)
    : Number(state.simSettings?.stop_loss_pct ?? DEFAULT_SIM_SETTINGS.stop_loss_pct);
  const tpPct = Number.isFinite(Number(takeRule?.value))
    ? Number(takeRule.value)
    : Number(state.simSettings?.take_profit_pct ?? DEFAULT_SIM_SETTINGS.take_profit_pct);
  return { slPct, tpPct };
}

export function buildTpSlGaugeHtml(cur, sl, tp, currency = "KRW") {
  if (!Number.isFinite(cur) || !Number.isFinite(sl) || !Number.isFinite(tp) || tp <= sl) return "";
  const ratio = Math.max(0, Math.min(1, (cur - sl) / (tp - sl)));
  const pct = (ratio * 100).toFixed(1);
  const cls = ratio <= 0.2 ? "is-danger" : ratio >= 0.75 ? "is-safe" : "is-mid";
  const title = `손절 ${fmtPrice(sl, currency)} · 현재 ${fmtPrice(cur, currency)} · 목표 ${fmtPrice(tp, currency)} (위치 ${Math.round(ratio * 100)}/100)`;
  return `
    <div class="pos-tp-sl-gauge" title="${esc(title)}">
      <div class="pos-tp-sl-fill ${cls}" style="width:${pct}%"></div>
      <div class="pos-tp-sl-dot" style="left:${pct}%"></div>
    </div>`;
}

/** 미국 정규장 '마지막 종가' 날짜(MM-DD, ET 기준). 스냅샷 시각이 ET 16:00 이전이면 그 전 거래일. */
export function lastUsCloseLabel(iso) {
  if (!iso) return "";
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(new Date(iso));
    const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
    let d = new Date(`${map.year}-${map.month}-${map.day}T12:00:00Z`);
    const mins = Number(map.hour) * 60 + Number(map.minute);
    if (mins < 16 * 60) d = new Date(d.getTime() - 86400000);
    while (d.getUTCDay() === 0 || d.getUTCDay() === 6) d = new Date(d.getTime() - 86400000);
    return `${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
  } catch {
    return "";
  }
}

// ── P1: 영문 내부 코드 → 한국어 라벨 ─────────────────────────────
// core/factors.py(flags) · 신호 문장 · AI 코멘트에 섞여 나오는 내부 코드를
// 화면에 보여 줄 때 한국어 라벨로 바꾼다(데이터는 그대로 두고 표시만 바꾼다).
export const FLAG_LABELS = {
  falling_knife: "하락 추세 급락",
  pullback_in_uptrend: "상승 추세 눌림목",
  overheated: "단기 과열",
  fake_rebound: "거짓 반등(거래량 미동반)",
  volume_confirmed: "거래량 동반",
  near_52w_high: "52주 고점 근접",
  volume_divergence: "하락 거래량 급증",
  mf_v1: "다중 팩터 v1",
  blind_score: "블라인드 점수",
};

export const MODEL_LABEL = "다중 팩터 v1";

export function flagLabel(code) {
  return FLAG_LABELS[code] || code;
}

/** 문장 안에 섞인 영문 내부 코드(따옴표 포함)를 한국어 라벨로 치환 */
export function humanizeSignalText(text) {
  let out = String(text ?? "");
  for (const [code, ko] of Object.entries(FLAG_LABELS)) {
    out = out.split(`\'${code}\'`).join(ko).split(`"${code}"`).join(ko).split(`\`${code}\``).join(ko).split(code).join(ko);
  }
  return out;
}
