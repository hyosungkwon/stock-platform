/**
 * docs/js/compare_core.js — 2~3종목 비교 · 포트폴리오 편중/상관관계 순수 계산 모듈 (Phase 13-3).
 * DOM·localStorage 의존 0 -> node에서 단위 테스트 가능.
 */

export const MAX_COMPARE = 3;

export function calcNormalizedSeries(closes) {
  if (!Array.isArray(closes) || !closes.length) return [];
  const base = Number(closes[0]);
  if (!Number.isFinite(base) || base <= 0) return closes.map(() => null);
  return closes.map((v) => {
    const n = Number(v);
    if (!Number.isFinite(n) || n <= 0) return null;
    return Number((((n / base) - 1) * 100).toFixed(2));
  });
}

export function calcDailyReturns(closes) {
  if (!Array.isArray(closes) || closes.length < 2) return [];
  const out = [];
  for (let i = 1; i < closes.length; i += 1) {
    const prev = Number(closes[i - 1]);
    const cur = Number(closes[i]);
    if (Number.isFinite(prev) && prev > 0 && Number.isFinite(cur) && cur > 0) {
      out.push((cur / prev) - 1);
    } else {
      out.push(null);
    }
  }
  return out;
}

export function calcPearsonCorr(arrA, arrB, minPoints = 15) {
  if (!Array.isArray(arrA) || !Array.isArray(arrB)) return null;
  const len = Math.min(arrA.length, arrB.length);
  if (len < minPoints) return null;
  // 뒤쪽(최근) 구간 정렬
  const aSlice = arrA.slice(arrA.length - len);
  const bSlice = arrB.slice(arrB.length - len);
  const xs = [];
  const ys = [];
  for (let i = 0; i < len; i += 1) {
    const x = aSlice[i];
    const y = bSlice[i];
    if (Number.isFinite(x) && Number.isFinite(y)) {
      xs.push(x);
      ys.push(y);
    }
  }
  const n = xs.length;
  if (n < minPoints) return null;
  let sx = 0;
  let sy = 0;
  for (let i = 0; i < n; i += 1) {
    sx += xs[i];
    sy += ys[i];
  }
  const mx = sx / n;
  const my = sy / n;
  let num = 0;
  let vx = 0;
  let vy = 0;
  for (let i = 0; i < n; i += 1) {
    const dx = xs[i] - mx;
    const dy = ys[i] - my;
    num += dx * dy;
    vx += dx * dx;
    vy += dy * dy;
  }
  const denom = Math.sqrt(vx * vy);
  if (!Number.isFinite(denom) || denom <= 1e-12) return null;
  return Number(Math.max(-1, Math.min(1, num / denom)).toFixed(2));
}

/**
 * 보유 포지션 목록에서 시장(KR/US) 비중 · 섹터 편중 · 종목 쌍별 1년 상관계수를 계산한다.
 */
export function analyzePortfolioDiagnostics(positions, signalsByTicker, chartsByTicker) {
  const list = Array.isArray(positions) ? positions.filter((p) => p && Number(p.eval_krw ?? p.value_krw ?? 0) > 0 || Number(p.shares) > 0) : [];
  if (!list.length) {
    return {
      count: 0,
      krWeightPct: 0,
      usWeightPct: 0,
      sectors: [],
      topSector: null,
      sectorWarn: false,
      pairs: [],
      avgCorr: null,
      corrWarn: false,
    };
  }

  let totalVal = 0;
  let krVal = 0;
  let usVal = 0;
  const sectorMap = new Map();

  for (const pos of list) {
    const ticker = String(pos.ticker || "");
    const sig = signalsByTicker instanceof Map ? signalsByTicker.get(ticker) : (signalsByTicker || {})[ticker];
    const market = String(pos.market || sig?.market || (ticker.endsWith(".KS") || ticker.endsWith(".KQ") ? "KR" : "US"));
    const sector = String(pos.sector || sig?.sector || (market === "KR" ? "국내 기타" : "미국 기타"));
    const w = Math.max(0, Number(pos.eval_krw ?? pos.sim_value_krw ?? (Number(pos.shares || 0) * Number(pos.current_price || pos.avg_price || 0)) ?? 0));
    totalVal += w;
    if (market === "KR") krVal += w;
    else usVal += w;
    const prev = sectorMap.get(sector) || { sector, val: 0, count: 0 };
    prev.val += w;
    prev.count += 1;
    sectorMap.set(sector, prev);
  }

  const krWeightPct = totalVal > 0 ? Number(((krVal / totalVal) * 100).toFixed(1)) : 0;
  const usWeightPct = totalVal > 0 ? Number(((usVal / totalVal) * 100).toFixed(1)) : 0;
  const sectors = [...sectorMap.values()]
    .map((s) => ({
      sector: s.sector,
      count: s.count,
      weightPct: totalVal > 0 ? Number(((s.val / totalVal) * 100).toFixed(1)) : 0,
    }))
    .sort((a, b) => b.weightPct - a.weightPct);

  const namedSectors = sectors.filter((s) => s.sector !== "국내 기타" && s.sector !== "미국 기타");
  const topSector = namedSectors[0] || null;
  const sectorWarn = Boolean(list.length >= 2 && topSector && topSector.weightPct >= 50);

  // 쌍별 상관계수
  const returnsByTicker = new Map();
  for (const pos of list) {
    const t = String(pos.ticker || "");
    const ch = chartsByTicker instanceof Map ? chartsByTicker.get(t) : (chartsByTicker || {})[t];
    if (ch && Array.isArray(ch.c) && ch.c.length >= 20) {
      returnsByTicker.set(t, calcDailyReturns(ch.c));
    }
  }

  const pairs = [];
  for (let i = 0; i < list.length; i += 1) {
    for (let j = i + 1; j < list.length; j += 1) {
      const a = list[i];
      const b = list[j];
      const ra = returnsByTicker.get(a.ticker);
      const rb = returnsByTicker.get(b.ticker);
      if (!ra || !rb) continue;
      const r = calcPearsonCorr(ra, rb);
      if (r === null) continue;
      pairs.push({
        a: a.ticker,
        b: b.ticker,
        nameA: a.name || a.ticker,
        nameB: b.name || b.ticker,
        r,
      });
    }
  }
  pairs.sort((x, y) => Math.abs(y.r) - Math.abs(x.r));
  const avgCorr = pairs.length
    ? Number((pairs.reduce((acc, p) => acc + p.r, 0) / pairs.length).toFixed(2))
    : null;
  const corrWarn = pairs.some((p) => p.r >= 0.7);

  return {
    count: list.length,
    krWeightPct,
    usWeightPct,
    sectors,
    topSector,
    sectorWarn,
    pairs,
    avgCorr,
    corrWarn,
  };
}
