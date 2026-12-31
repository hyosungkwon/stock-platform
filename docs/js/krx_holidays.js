// KRX 휴장일 목록 — config/krx_holidays.json 의 미러(브라우저용).
// config/krx_holidays.json 을 바꾸면 이 파일도 함께 갱신해야 합니다
// (tests/test_p1_ui_cleanup.py 가 두 목록이 같은지 검사).
export const KRX_HOLIDAYS = [
  "2026-01-01",
  "2026-02-16",
  "2026-02-17",
  "2026-02-18",
  "2026-03-02",
  "2026-05-01",
  "2026-05-05",
  "2026-05-25",
  "2026-06-03",
  "2026-07-17",
  "2026-08-17",
  "2026-09-24",
  "2026-09-25",
  "2026-10-05",
  "2026-10-09",
  "2026-12-25",
  "2026-12-31",
  "2027-01-01",
  "2027-02-08",
  "2027-02-09",
  "2027-03-01",
  "2027-05-03",
  "2027-05-05",
  "2027-05-13",
  "2027-07-19",
  "2027-08-16",
  "2027-09-14",
  "2027-09-15",
  "2027-09-16",
  "2027-10-04",
  "2027-10-11",
  "2027-12-27",
  "2027-12-31",
];

const HOLIDAY_SET = new Set(KRX_HOLIDAYS);

/** "YYYY-MM-DD" 가 KRX 휴장일인지 (주말 포함 여부는 isTradingDayStr 가 판단). */
export function isKrxHoliday(dateStr) {
  return HOLIDAY_SET.has(String(dateStr || "").slice(0, 10));
}

/** ISO 시각 → KST 날짜 문자열 "YYYY-MM-DD" */
export function kstDateOf(iso) {
  if (!iso) return "";
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Seoul",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(new Date(iso));
    const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
    return `${map.year}-${map.month}-${map.day}`;
  } catch {
    return String(iso).slice(0, 10);
  }
}

/** "YYYY-MM-DD" 의 요일 (0=일 … 6=토) — 시간대 영향 없는 UTC 정오 기준 */
export function weekdayOf(dateStr) {
  const d = new Date(`${String(dateStr || "").slice(0, 10)}T12:00:00Z`);
  return Number.isNaN(d.getTime()) ? -1 : d.getUTCDay();
}

/** KRX 거래일 여부 = 평일이고 휴장일 목록에 없음 */
export function isTradingDayStr(dateStr) {
  const s = String(dateStr || "").slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
  const wd = weekdayOf(s);
  if (wd === 0 || wd === 6) return false;
  return !HOLIDAY_SET.has(s);
}

/** dateStr 하루 전 "YYYY-MM-DD" */
export function addDaysStr(dateStr, delta) {
  const d = new Date(`${String(dateStr || "").slice(0, 10)}T12:00:00Z`);
  if (Number.isNaN(d.getTime())) return "";
  d.setUTCDate(d.getUTCDate() + delta);
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
}

/** dateStr 당일 또는 그 이전의 가장 가까운 KRX 거래일 (최대 30일 탐색) */
export function lastTradingDayOnOrBefore(dateStr) {
  let cur = String(dateStr || "").slice(0, 10);
  for (let i = 0; i < 30 && cur; i += 1) {
    if (isTradingDayStr(cur)) return cur;
    cur = addDaysStr(cur, -1);
  }
  return "";
}

const WD_KO = ["일", "월", "화", "수", "목", "금", "토"];

/** "2026-12-30" → "12-30(수)" */
export function fmtMonthDayWeekday(dateStr) {
  const s = String(dateStr || "").slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return s || "—";
  return `${s.slice(5, 7)}-${s.slice(8, 10)}(${WD_KO[weekdayOf(s)] || ""})`;
}
