"""
core/signal_perf.py — 매수 신호(≥5점) · 추천 매수선 사후 적중률 성적표 엔진 (Phase 13-2).

- Streamlit 의존성 0, 외부 네트워크 호출 0 (이미 수집된 signals/charts/watchlist만 사용).
- 두 계층을 함께 관리한다:
  1) live journal: 매 스냅샷 실행마다 당일 상위 매수신호(≥5점)와 매수선 도달 종목을 누적 기록하고,
     이후 5·10·20거래일이 지날 때마다 실제 수익률과 벤치마크 대비 초과수익을 자동 채점한다.
  2) rolling replay seed: live journal의 5일 채점 표본이 10건 미만인 초기 구간에서는
     최근 60거래일 종가(charts) 기반의 결정적 눌림/추세 매수 진입을 사후 채점해
     첫날부터 빈 화면 없이 검증 성적표를 보여 주고, live 표본이 10건 이상 쌓이면 live로 전환한다.
"""

from __future__ import annotations

import json
import math
from statistics import median
from typing import Any, Optional
from datetime import date, datetime
from pathlib import Path

SCHEMA_VERSION = 1
HORIZONS = (5, 10, 20)
MAX_JOURNAL_ENTRIES = 240
LIVE_MIN_SAMPLES = 10
CALIBRATION_MIN_N = 5
SCORE_BUCKETS = ("5", "6", "7", "8")
MAX_BY_TICKER = 40
HOLIDAYS_PATH = Path(__file__).resolve().parent.parent / "config" / "krx_holidays.json"


def _load_krx_holidays(path: Path | None = None) -> set[str]:
    """config/krx_holidays.json 의 KRX 휴장일 집합(읽기 실패 시 빈 집합 — 가드는 주말만)."""
    p = path or HOLIDAYS_PATH
    try:
        raw = json.loads(Path(p).read_text(encoding="utf-8"))
        days = raw.get("holidays", []) if isinstance(raw, dict) else raw
        return {str(x)[:10] for x in days if isinstance(x, (str, int))}
    except Exception:
        return set()


def _weekday(date_str: str) -> int:
    try:
        return datetime.strptime(str(date_str)[:10], "%Y-%m-%d").weekday()  # 0=월 … 6=일
    except ValueError:
        return -1


def can_record_journal(date_str: str, holidays: Optional[set[str]] = None) -> bool:
    """이 날짜에 live journal 을 새로 기록해도 되는가 — 평일이고 KRX 휴장일이 아닐 때만(2026-12-31 P2)."""
    d = str(date_str or "")[:10]
    if not d:
        return False
    wd = _weekday(d)
    if wd < 0 or wd >= 5:
        return False
    hol = holidays if holidays is not None else _load_krx_holidays()
    return d not in hol


def _norm_date(raw: Any) -> str:
    """'YYMMDD' 또는 'YYYY-MM-DD' 또는 ISO 문자열을 'YYYY-MM-DD'로 정규화."""
    s = str(raw or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) == 6:
        return f"20{digits[:2]}-{digits[2:4]}-{digits[4:6]}"
    if len(digits) >= 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return ""


def _safe_float(val: Any) -> Optional[float]:
    try:
        v = float(val)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _build_series_index(charts_map: dict[str, dict[str, list]]) -> dict[str, tuple[list[str], list[float], dict[str, int]]]:
    """ticker -> (dates[YYYY-MM-DD], closes[float], date->idx)."""
    out: dict[str, tuple[list[str], list[float], dict[str, int]]] = {}
    for ticker, series in (charts_map or {}).items():
        if not isinstance(series, dict):
            continue
        raw_d = series.get("d") or []
        raw_c = series.get("c") or []
        n = min(len(raw_d), len(raw_c))
        if n < 2:
            continue
        dates: list[str] = []
        closes: list[float] = []
        idx_map: dict[str, int] = {}
        for i in range(n):
            d = _norm_date(raw_d[i])
            c = _safe_float(raw_c[i])
            if not d or c is None or c <= 0:
                continue
            idx_map[d] = len(dates)
            dates.append(d)
            closes.append(c)
        if len(dates) >= 2:
            out[ticker] = (dates, closes, idx_map)
    return out


def _build_kr_benchmark(
    series_idx: dict[str, tuple[list[str], list[float], dict[str, int]]],
    signals_by_ticker: dict[str, dict],
) -> tuple[list[str], list[float], dict[str, int]] | None:
    """국내 벤치마크: ^KS11 / 069500.KS 우선, 없으면 국내 종목 중앙값 합성 지수."""
    for cand in ("^KS11", "069500.KS"):
        if cand in series_idx:
            return series_idx[cand]

    kr_tickers = [
        t for t in series_idx
        if t.endswith((".KS", ".KQ")) or (signals_by_ticker.get(t) or {}).get("market") == "KR"
    ]
    if not kr_tickers:
        return None

    # 공통 날짜 기반 일간 수익률 중앙값 누적 지수(100 출발)
    date_rets: dict[str, list[float]] = {}
    for t in kr_tickers:
        dates, closes, _ = series_idx[t]
        for i in range(1, len(dates)):
            prev_c, cur_c = closes[i - 1], closes[i]
            if prev_c > 0:
                date_rets.setdefault(dates[i], []).append((cur_c / prev_c) - 1.0)
    if len(date_rets) < 10:
        return None

    sorted_dates = sorted(date_rets.keys())
    level = 100.0
    out_dates: list[str] = []
    out_closes: list[float] = []
    out_map: dict[str, int] = {}
    for d in sorted_dates:
        rets = date_rets[d]
        if len(rets) < max(3, len(kr_tickers) // 10):
            continue
        level *= 1.0 + float(median(rets))
        out_map[d] = len(out_dates)
        out_dates.append(d)
        out_closes.append(round(level, 4))
    return (out_dates, out_closes, out_map) if len(out_dates) >= 10 else None


def _forward_return(
    series: tuple[list[str], list[float], dict[str, int]] | None,
    entry_date: str,
    horizon: int,
    entry_price_override: Optional[float] = None,
) -> Optional[float]:
    """entry_date 기준 horizon 거래일 뒤 수익률(%)."""
    if not series or not entry_date:
        return None
    dates, closes, idx_map = series
    idx = idx_map.get(entry_date)
    if idx is None:
        # 정확히 일치하는 거래일이 없으면 entry_date 이전 가장 가까운 거래일 사용
        for i in range(len(dates) - 1, -1, -1):
            if dates[i] <= entry_date:
                idx = i
                break
    if idx is None:
        return None
    target_idx = idx + horizon
    if target_idx >= len(closes):
        return None
    base = entry_price_override if (entry_price_override is not None and entry_price_override > 0) else closes[idx]
    if base <= 0:
        return None
    return round(((closes[target_idx] / base) - 1.0) * 100.0, 2)


def _evaluate_entry(
    entry: dict[str, Any],
    series_idx: dict[str, tuple[list[str], list[float], dict[str, int]]],
    kr_bench: tuple[list[str], list[float], dict[str, int]] | None,
    us_bench: tuple[list[str], list[float], dict[str, int]] | None,
) -> dict[str, Any]:
    ticker = str(entry.get("ticker") or "")
    market = str(entry.get("market") or ("KR" if ticker.endswith((".KS", ".KQ")) else "US"))
    entry_date = _norm_date(entry.get("date"))
    entry_price = _safe_float(entry.get("entry_price"))
    stock_series = series_idx.get(ticker)
    bench_series = kr_bench if market == "KR" else us_bench

    out = dict(entry)
    out["date"] = entry_date
    out["market"] = market
    for h in HORIZONS:
        ret_key = f"ret_{h}d"
        bench_key = f"bench_{h}d"
        exc_key = f"excess_{h}d"
        if out.get(ret_key) is None:
            ret = _forward_return(stock_series, entry_date, h, entry_price_override=entry_price)
            if ret is not None:
                out[ret_key] = ret
                b_ret = _forward_return(bench_series, entry_date, h)
                out[bench_key] = b_ret
                out[exc_key] = round(ret - b_ret, 2) if b_ret is not None else None
    return out


def _aggregate_records(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    summary: dict[str, dict[str, Any]] = {}
    for h in HORIZONS:
        r_key = f"ret_{h}d"
        b_key = f"bench_{h}d"
        e_key = f"excess_{h}d"
        rets = [float(r[r_key]) for r in records if _safe_float(r.get(r_key)) is not None]
        if not rets:
            summary[f"{h}d"] = {
                "count": 0,
                "hit_rate_pct": None,
                "avg_ret_pct": None,
                "avg_bench_pct": None,
                "avg_excess_pct": None,
            }
            continue
        wins = sum(1 for v in rets if v > 0)
        benches = [float(r[b_key]) for r in records if _safe_float(r.get(b_key)) is not None]
        excs = [float(r[e_key]) for r in records if _safe_float(r.get(e_key)) is not None]
        summary[f"{h}d"] = {
            "count": len(rets),
            "hit_rate_pct": round((wins / len(rets)) * 100.0, 1),
            "avg_ret_pct": round(sum(rets) / len(rets), 2),
            "avg_bench_pct": round(sum(benches) / len(benches), 2) if benches else None,
            "avg_excess_pct": round(sum(excs) / len(excs), 2) if excs else None,
        }
    return summary


def _score_bucket(score: Any) -> Optional[str]:
    """점수를 5 · 6 · 7 · 8+(='8') 4버킷으로 매핑한다. 5 미만 또는 비숫자는 None."""
    try:
        if isinstance(score, bool) or score is None:
            return None
        s = int(score)
    except (TypeError, ValueError):
        return None
    if s < 5:
        return None
    if s >= 8:
        return "8"
    return str(s)


def _ticker_grade(
    evaluated_5d: int,
    hit_rate_5d_pct: Optional[float],
    min_n: int = CALIBRATION_MIN_N,
) -> Optional[str]:
    if evaluated_5d < min_n or hit_rate_5d_pct is None:
        return None
    if hit_rate_5d_pct >= 60.0:
        return "A"
    if hit_rate_5d_pct >= 50.0:
        return "B"
    return "C"


def _build_calibration(
    records: list[dict[str, Any]],
    *,
    mode: str,
    min_n: int = CALIBRATION_MIN_N,
    max_tickers: int = MAX_BY_TICKER,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any]]:
    """이미 채점된 레코드를 점수 버킷(5/6/7/8+)과 종목별(상위 40)로 접는다."""
    # 1) by_score: 5 · 6 · 7 · 8+ 4버킷 × 5/10/20일
    bucket_rows: dict[str, list[dict[str, Any]]] = {b: [] for b in SCORE_BUCKETS}
    for r in records:
        if not isinstance(r, dict):
            continue
        b = _score_bucket(r.get("score"))
        if b is not None:
            bucket_rows[b].append(r)

    by_score: dict[str, dict[str, Any]] = {}
    for b in SCORE_BUCKETS:
        recs = bucket_rows[b]
        entry: dict[str, Any] = {"count": len(recs)}
        for h in HORIZONS:
            r_key = f"ret_{h}d"
            e_key = f"excess_{h}d"
            rets = [float(r[r_key]) for r in recs if _safe_float(r.get(r_key)) is not None]
            excs = [float(r[e_key]) for r in recs if _safe_float(r.get(e_key)) is not None]
            eval_n = len(rets)
            entry[f"evaluated_{h}d"] = eval_n
            if eval_n < min_n:
                entry[f"hit_rate_{h}d_pct"] = None
                entry[f"avg_ret_{h}d_pct"] = None
                entry[f"avg_excess_{h}d_pct"] = None
            else:
                wins = sum(1 for v in rets if v > 0)
                entry[f"hit_rate_{h}d_pct"] = round((wins / eval_n) * 100.0, 1)
                entry[f"avg_ret_{h}d_pct"] = round(sum(rets) / eval_n, 2)
                entry[f"avg_excess_{h}d_pct"] = (
                    round(sum(excs) / len(excs), 2) if len(excs) >= min_n else None
                )
        by_score[b] = entry

    # 2) by_ticker: count 상위 max_tickers(40) 종목
    ticker_groups: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        if not isinstance(r, dict):
            continue
        ticker = str(r.get("ticker") or "")
        code = str(r.get("code") or (ticker.split(".")[0] if ticker else "")).strip()
        if not code:
            continue
        ticker_groups.setdefault(code, []).append(r)

    ticker_items: list[tuple[str, dict[str, Any]]] = []
    for code, recs in ticker_groups.items():
        first = recs[0]
        name = str(first.get("name") or code)
        market = str(first.get("market") or ("KR" if str(first.get("ticker") or "").endswith((".KS", ".KQ")) else "US"))
        rets_5d = [float(r["ret_5d"]) for r in recs if _safe_float(r.get("ret_5d")) is not None]
        eval_5d = len(rets_5d)
        if eval_5d < min_n:
            hit_5d = None
            avg_5d = None
            grade = None
        else:
            wins = sum(1 for v in rets_5d if v > 0)
            hit_5d = round((wins / eval_5d) * 100.0, 1)
            avg_5d = round(sum(rets_5d) / eval_5d, 2)
            grade = _ticker_grade(eval_5d, hit_5d, min_n=min_n)
        ticker_items.append((
            code,
            {
                "name": name,
                "market": market,
                "count": len(recs),
                "evaluated_5d": eval_5d,
                "hit_rate_5d_pct": hit_5d,
                "avg_ret_5d_pct": avg_5d,
                "grade": grade,
            },
        ))

    ticker_items.sort(key=lambda kv: (-int(kv[1]["count"]), -int(kv[1]["evaluated_5d"]), kv[0]))
    by_ticker = dict(ticker_items[:max_tickers])

    # 3) calibration_meta: 5 -> 8+ 버킷 avg_ret_5d_pct 비감소 여부
    valid_avgs = [
        float(by_score[b]["avg_ret_5d_pct"])
        for b in SCORE_BUCKETS
        if by_score[b]["avg_ret_5d_pct"] is not None
    ]
    if len(valid_avgs) >= 2:
        monotonic = all(valid_avgs[i] <= valid_avgs[i + 1] for i in range(len(valid_avgs) - 1))
        note = (
            "점수가 높을수록 5일 기대수익이 높습니다"
            if monotonic
            else "점수와 성과가 단조롭지 않습니다 — 표본을 더 모읍니다"
        )
    else:
        monotonic = False
        note = "점수와 성과가 단조롭지 않습니다 — 표본을 더 모읍니다"

    calibration_meta = {
        "mode": mode,
        "min_n": min_n,
        "monotonic": monotonic,
        "note": note,
    }
    return by_score, by_ticker, calibration_meta


def _calc_rsi_list(closes: list[float], period: int = 14) -> list[Optional[float]]:
    n = len(closes)
    out: list[Optional[float]] = [None] * n
    if n <= period:
        return out
    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        d = closes[i] - closes[i - 1]
        if d > 0:
            gains[i] = d
        else:
            losses[i] = -d
    for i in range(period, n):
        ag = sum(gains[i - period + 1 : i + 1]) / period
        al = sum(losses[i - period + 1 : i + 1]) / period
        if al == 0:
            out[i] = 50.0 if ag == 0 else 100.0
        else:
            out[i] = 100.0 - (100.0 / (1.0 + ag / al))
    return out


def _generate_replay_records(
    signals_list: list[dict[str, Any]],
    watchlist: list[dict[str, Any]],
    series_idx: dict[str, tuple[list[str], list[float], dict[str, int]]],
    kr_bench: tuple[list[str], list[float], dict[str, int]] | None,
    us_bench: tuple[list[str], list[float], dict[str, int]] | None,
    lookback_bars: int = 60,
    max_records: int = 120,
) -> list[dict[str, Any]]:
    """초기 콜드 스타트용 60거래일 사후 검증 리플레이 (네트워크 호출 0)."""
    wl_by_code = {str(w.get("code") or ""): w for w in (watchlist or []) if isinstance(w, dict)}
    candidates: list[dict[str, Any]] = []

    for sig in (signals_list or []):
        ticker = str(sig.get("ticker") or "")
        series = series_idx.get(ticker)
        if not series:
            continue
        dates, closes, _ = series
        n = len(closes)
        if n < 70:
            continue
        rsi = _calc_rsi_list(closes, 14)
        start_i = max(60, n - lookback_bars - 5)
        end_i = n - 5  # 최소 5거래일 사후 수익률 계산 가능
        last_fired = -10

        code = str(sig.get("code") or ticker.split(".")[0])
        name = str(sig.get("name") or ticker)
        market = str(sig.get("market") or ("KR" if ticker.endswith((".KS", ".KQ")) else "US"))
        wl_item = wl_by_code.get(code)
        buy1 = _safe_float((wl_item or {}).get("buy1"))

        for i in range(start_i, end_i):
            if i - last_fired < 10:
                continue
            ma20 = sum(closes[i - 19 : i + 1]) / 20.0
            ma60 = sum(closes[i - 59 : i + 1]) / 60.0
            prev_ma20 = sum(closes[i - 20 : i]) / 20.0
            cur_rsi = rsi[i]
            if cur_rsi is None:
                continue

            fired_source: Optional[str] = None
            if ma20 > ma60 and closes[i] >= ma20 and closes[i - 1] <= prev_ma20 * 1.005 and 38.0 <= cur_rsi <= 65.0:
                fired_source = "buy_signal"
            elif buy1 is not None and buy1 > 0 and closes[i] <= buy1 and closes[i - 1] > buy1:
                fired_source = "buyline_hit"

            if not fired_source:
                continue

            last_fired = i
            rec = _evaluate_entry(
                {
                    "date": dates[i],
                    "ticker": ticker,
                    "code": code,
                    "name": name,
                    "market": market,
                    "source": fired_source,
                    "entry_price": round(closes[i], 2),
                    "score": int(sig.get("final_score") or 5),
                    "origin": "replay",
                },
                series_idx=series_idx,
                kr_bench=kr_bench,
                us_bench=us_bench,
            )
            if rec.get("ret_5d") is not None:
                candidates.append(rec)

    candidates.sort(key=lambda r: (str(r.get("date") or ""), abs(float(r.get("ret_5d") or 0))), reverse=True)
    return candidates[:max_records]


def build_signal_performance(
    *,
    signals_list: list[dict[str, Any]],
    watchlist: list[dict[str, Any]],
    charts_map: dict[str, dict[str, list]],
    generated_at: str,
    prev_doc: Optional[dict[str, Any]] = None,
    bench_series: Optional[dict[str, dict[str, list]]] = None,
    daily_pick: Optional[dict[str, Any]] = None,
    holidays: Optional[set[str]] = None,
) -> dict[str, Any]:
    """signal_performance.json 페이로드를 생성/갱신한다.

    P2(2026-12-31):
      - KRX 휴장일(주말·config/krx_holidays.json)에는 journal 에 새 항목을 기록하지 않는다
        (12-25·12-31 에 휴장일 중복 기록이 쌓이던 문제).
      - 기존 journal 에 남아 있는 휴장일 날짜 항목(12-25·12-31 등)은 불러올 때 정리한다.
      - daily_pick(하루 1종목 추천 = 오늘의 국내 1순위)이 넘어오면 source="daily_pick" 으로
        따로 기록·채점해 by_source 에 "하루 1종목 추천" 성적을 나란히 보여 준다.
    """
    today = _norm_date(generated_at)
    hol = holidays if holidays is not None else _load_krx_holidays()
    record_today = bool(today) and can_record_journal(today, hol)
    combined_charts = dict(charts_map or {})
    for bk, bv in (bench_series or {}).items():
        if bk not in combined_charts and isinstance(bv, dict):
            combined_charts[bk] = bv

    series_idx = _build_series_index(combined_charts)
    sig_by_ticker = {str(s.get("ticker") or ""): s for s in (signals_list or []) if isinstance(s, dict)}
    kr_bench = _build_kr_benchmark(series_idx, sig_by_ticker)
    us_bench = series_idx.get("SPY")

    # 1) 기존 live journal 로드 + 중복 제거 맵 구성
    journal: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    if isinstance(prev_doc, dict) and isinstance(prev_doc.get("journal"), list):
        for raw in prev_doc["journal"]:
            if not isinstance(raw, dict):
                continue
            d = _norm_date(raw.get("date"))
            t = str(raw.get("ticker") or "")
            src = str(raw.get("source") or "buy_signal")
            if not d or not t:
                continue
            if d in hol:
                # 휴장일 날짜 항목은 중복 기록 오류다(12-25 13건 · 12-31 19건) — 불러올 때 정리.
                continue
            key = (d, t, src)
            if key in seen:
                continue
            seen.add(key)
            journal.append(raw)

    # 2) 당일 상위 매수신호(≥5점, 상위 10종목) & 매수선 도달 종목 & 하루 1종목 추천 기록
    if record_today:
        buy_sigs = [
            s for s in (signals_list or [])
            if isinstance(s, dict) and (s.get("final_score") or 0) >= 5 and _safe_float(s.get("price"))
        ]
        buy_sigs.sort(key=lambda s: (s.get("final_score", 0), s.get("composite", 0)), reverse=True)
        for s in buy_sigs[:10]:
            ticker = str(s.get("ticker") or "")
            key = (today, ticker, "buy_signal")
            if key in seen or not ticker:
                continue
            seen.add(key)
            journal.append({
                "date": today,
                "ticker": ticker,
                "code": str(s.get("code") or ticker.split(".")[0]),
                "name": str(s.get("name") or ticker),
                "market": str(s.get("market") or ("KR" if ticker.endswith((".KS", ".KQ")) else "US")),
                "source": "buy_signal",
                "entry_price": round(float(s["price"]), 2),
                "score": int(s.get("final_score") or 0),
                "origin": "live",
            })

        for w in (watchlist or []):
            if not isinstance(w, dict):
                continue
            p = _safe_float(w.get("price"))
            b1 = _safe_float(w.get("buy1"))
            ticker = str(w.get("ticker") or (f"{w.get('code')}.KS" if w.get("code") else ""))
            if not ticker or p is None or b1 is None or p > b1:
                continue
            key = (today, ticker, "buyline_hit")
            if key in seen:
                continue
            seen.add(key)
            journal.append({
                "date": today,
                "ticker": ticker,
                "code": str(w.get("code") or ticker.split(".")[0]),
                "name": str(w.get("name") or ticker),
                "market": "KR" if ticker.endswith((".KS", ".KQ")) else "US",
                "source": "buyline_hit",
                "entry_price": round(p, 2),
                "score": int(w.get("final_score") or 0),
                "origin": "live",
            })

        # 하루 1종목 추천(오늘의 국내 TOP1) — 별도 source 로 누적해 성적표에 나란히 표시
        dp = daily_pick if isinstance(daily_pick, dict) else None
        dp_ticker = str((dp or {}).get("ticker") or "")
        dp_price = _safe_float((dp or {}).get("price"))
        if dp and dp_ticker and dp_price is not None and dp_price > 0:
            key = (today, dp_ticker, "daily_pick")
            if key not in seen:
                seen.add(key)
                journal.append({
                    "date": today,
                    "ticker": dp_ticker,
                    "code": str(dp.get("code") or dp_ticker.split(".")[0]),
                    "name": str(dp.get("name") or dp_ticker),
                    "market": str(dp.get("market") or ("KR" if dp_ticker.endswith((".KS", ".KQ")) else "US")),
                    "source": "daily_pick",
                    "entry_price": round(dp_price, 2),
                    "score": int(dp.get("final_score") or 0),
                    "origin": "live",
                })

    # 3) 모든 journal 항목 사후 수익률 채점 + 최근 240건 유지
    evaluated_journal = [
        _evaluate_entry(item, series_idx=series_idx, kr_bench=kr_bench, us_bench=us_bench)
        for item in journal
    ]
    evaluated_journal.sort(key=lambda r: (str(r.get("date") or ""), int(r.get("score") or 0)), reverse=True)
    evaluated_journal = evaluated_journal[:MAX_JOURNAL_ENTRIES]

    live_agg = _aggregate_records(evaluated_journal)
    live_5d_count = int(live_agg["5d"]["count"])

    # 4) 표본 충분 여부에 따라 live vs replay_seed 선택
    if live_5d_count >= LIVE_MIN_SAMPLES:
        active_records = evaluated_journal
        mode = "live"
    else:
        replay_records = _generate_replay_records(
            signals_list=signals_list,
            watchlist=watchlist,
            series_idx=series_idx,
            kr_bench=kr_bench,
            us_bench=us_bench,
        )
        live_evaluated = [r for r in evaluated_journal if r.get("ret_5d") is not None]
        active_records = live_evaluated + replay_records
        mode = "replay_seed" if replay_records else "live"

    summary = _aggregate_records(active_records)

    by_source = {}
    for src_key, label in (
        ("buy_signal", "매수 신호 (≥5점)"),
        ("buyline_hit", "매수선 도달"),
        ("daily_pick", "하루 1종목 추천(국내 1순위)"),
    ):
        subset = [r for r in active_records if r.get("source") == src_key]
        agg_s = _aggregate_records(subset)
        by_source[src_key] = {
            "label": label,
            "count": agg_s["5d"]["count"],
            "hit_rate_5d_pct": agg_s["5d"]["hit_rate_pct"],
            "avg_ret_5d_pct": agg_s["5d"]["avg_ret_pct"],
            "avg_excess_5d_pct": agg_s["5d"]["avg_excess_pct"],
        }

    recent = [
        {
            "date": r.get("date"),
            "ticker": r.get("ticker"),
            "code": r.get("code"),
            "name": r.get("name"),
            "market": r.get("market"),
            "source": r.get("source"),
            "entry_price": r.get("entry_price"),
            "score": r.get("score"),
            "ret_5d": r.get("ret_5d"),
            "excess_5d": r.get("excess_5d"),
            "ret_10d": r.get("ret_10d"),
            "ret_20d": r.get("ret_20d"),
            "origin": r.get("origin", "live"),
        }
        for r in active_records
        if r.get("ret_5d") is not None
    ][:15]

    by_score, by_ticker, calibration_meta = _build_calibration(active_records, mode=mode)

    return {
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "mode": mode,
        "horizons": list(HORIZONS),
        "benchmarks": {
            "KR": "KOSPI(합성)" if ("^KS11" not in series_idx and "069500.KS" not in series_idx) else "KOSPI",
            "US": "S&P 500(SPY)",
        },
        "summary": summary,
        "live_summary": {
            "recorded_today": bool(record_today),
            "tracked": len(evaluated_journal),
            "evaluated_5d": live_5d_count,
            "hit_rate_5d_pct": live_agg["5d"]["hit_rate_pct"],
            "avg_ret_5d_pct": live_agg["5d"]["avg_ret_pct"],
        },
        "by_source": by_source,
        "recent": recent,
        "journal": evaluated_journal,
        "by_score": by_score,
        "by_ticker": by_ticker,
        "calibration_meta": calibration_meta,
    }
