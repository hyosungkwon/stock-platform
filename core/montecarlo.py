"""
core/montecarlo.py — 목표가·손절가 20거래일 선도달 확률 몬테카를로 엔진 (Phase 17-A).

- 순수 함수 · 신규 네트워크 호출 0 · Streamlit 의존 0.
- 최근 60거래일 로그수익률(종가 61개) 기반 GBM 10,000경로 × 20거래일 first-touch 시뮬레이션.
- 같은 날 목표·손절 동시 도달 시 보수적으로 손절로 집계한다.
- 표본 부족·변동성 0·방향 오류·미설정 시 추정하지 않고 null + reason을 반환한다.
"""

from __future__ import annotations

import hashlib
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import numpy as np

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1
MC_HORIZON = 20            # 거래일
MC_PATHS = 10_000          # 경로 수
MC_LOOKBACK = 60           # 일간 로그수익률 표본(종가 61개 필요)
MC_SEED = 20261211
MC_MAX_ITEMS = 25
MC_MU_CLIP = 0.002         # 하루 ±0.2% 드리프트 클립
MC_MIN_SIGMA = 0.0005      # 일간 변동성 하한 (미만이면 변동성 0 처리)
MC_DISCLAIMER = "과거 변동성 기반 시뮬레이션 · 미래 예측·투자 조언 아님"
VALID_BASES = frozenset({"entry_plan", "watchlist_tp", "sim_strategy", None})


def _opt_num(val: Any) -> Optional[float]:
    if isinstance(val, bool) or val is None:
        return None
    try:
        v = float(val)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _sanitize_json(obj: Any) -> Any:
    """NaN/Inf·numpy 스칼라를 JSON 호환 타입으로 정규화한다."""
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        v = float(obj)
        return v if math.isfinite(v) else None
    return obj


def _format_now(now: Any) -> str:
    if isinstance(now, datetime):
        dt = now if now.tzinfo else now.replace(tzinfo=KST)
        return dt.astimezone(KST).replace(microsecond=0).isoformat()
    if isinstance(now, str) and now.strip():
        return now.strip()
    return datetime.now(KST).replace(microsecond=0).isoformat()


def _ticker_seed(base_seed: int, ticker: str) -> int:
    digest = hashlib.sha256(f"{base_seed}|{ticker}".encode("utf-8")).hexdigest()[:8]
    return int(digest, 16)


def _clean_closes(closes: Any, need: int) -> list[float]:
    if not isinstance(closes, (list, tuple, np.ndarray)):
        return []
    out: list[float] = []
    for x in closes:
        v = _opt_num(x)
        if v is not None and v > 0:
            out.append(v)
    return out[-need:]


def _null_sim_result(
    *,
    reason: str,
    target_pct: Optional[float] = None,
    stop_pct: Optional[float] = None,
    sample_days: int = 0,
    mu_daily_pct: Optional[float] = None,
    sigma_daily_pct: Optional[float] = None,
    mu_clipped: bool = False,
) -> dict[str, Any]:
    return {
        "target_pct": target_pct,
        "stop_pct": stop_pct,
        "mu_daily_pct": mu_daily_pct,
        "sigma_daily_pct": sigma_daily_pct,
        "sample_days": int(sample_days),
        "mu_clipped": bool(mu_clipped),
        "target_hit_prob": None,
        "stop_hit_prob": None,
        "neither_prob": None,
        "median_20d_pct": None,
        "p10_20d_pct": None,
        "p90_20d_pct": None,
        "var_95_20d_pct": None,
        "reason": reason,
    }


def simulate_target_stop(
    closes: list[float],
    *,
    price: float,
    target: Optional[float],
    stop: Optional[float],
    horizon: int = MC_HORIZON,
    n_paths: int = MC_PATHS,
    lookback: int = MC_LOOKBACK,
    seed: int = MC_SEED,
) -> dict[str, Any]:
    """
    GBM 몬테카를로로 horizon 거래일 내 목표가/손절가 선도달 확률을 계산한다.
    """
    p = _opt_num(price)
    t = _opt_num(target)
    s = _opt_num(stop)

    if p is None or p <= 0:
        return _null_sim_result(reason="가격 미설정")
    if t is None or s is None or t <= 0 or s <= 0:
        return _null_sim_result(reason="목표·손절 미설정")
    if t <= p or s >= p:
        return _null_sim_result(reason="목표·손절 방향 오류")

    target_pct = round((t / p - 1.0) * 100.0, 2)
    stop_pct = round((s / p - 1.0) * 100.0, 2)

    valid_closes = _clean_closes(closes, need=lookback + 1)
    sample_days = max(0, len(valid_closes) - 1)
    if len(valid_closes) < lookback + 1:
        return _null_sim_result(
            reason="표본 부족",
            target_pct=target_pct,
            stop_pct=stop_pct,
            sample_days=sample_days,
        )

    arr = np.asarray(valid_closes, dtype=np.float64)
    log_returns = np.diff(np.log(arr))
    if log_returns.size < lookback or not np.all(np.isfinite(log_returns)):
        return _null_sim_result(
            reason="표본 부족",
            target_pct=target_pct,
            stop_pct=stop_pct,
            sample_days=int(log_returns.size),
        )

    mu_raw = float(np.mean(log_returns))
    sigma = float(np.std(log_returns, ddof=1))
    if not math.isfinite(mu_raw) or not math.isfinite(sigma) or sigma < MC_MIN_SIGMA:
        return _null_sim_result(
            reason="변동성 0",
            target_pct=target_pct,
            stop_pct=stop_pct,
            sample_days=int(log_returns.size),
            mu_daily_pct=round(mu_raw * 100.0, 2) if math.isfinite(mu_raw) else None,
            sigma_daily_pct=round(sigma * 100.0, 2) if math.isfinite(sigma) else None,
        )

    mu_clipped = abs(mu_raw) > MC_MU_CLIP
    mu = float(np.clip(mu_raw, -MC_MU_CLIP, MC_MU_CLIP))

    rng = np.random.default_rng(int(seed))
    z = rng.standard_normal((int(n_paths), int(horizon)))
    drift = mu - 0.5 * sigma * sigma
    step_factors = np.exp(drift + sigma * z)
    paths = p * np.cumprod(step_factors, axis=1)

    hit_stop = paths <= s
    hit_target = paths >= t
    any_stop = hit_stop.any(axis=1)
    any_target = hit_target.any(axis=1)

    first_stop = np.where(any_stop, hit_stop.argmax(axis=1), horizon)
    first_target = np.where(any_target, hit_target.argmax(axis=1), horizon)

    # 같은 날 목표·손절 동시 도달 시 손절로 집계(보수적)
    stop_first = any_stop & (first_stop <= first_target)
    target_first = any_target & (first_target < first_stop)

    target_hit_prob = round(float(target_first.mean()) * 100.0, 1)
    stop_hit_prob = round(float(stop_first.mean()) * 100.0, 1)
    neither_prob = round(max(0.0, 100.0 - target_hit_prob - stop_hit_prob), 1)

    final_rets_pct = (paths[:, -1] / p - 1.0) * 100.0
    p10 = round(float(np.percentile(final_rets_pct, 10)), 2)
    median = round(float(np.percentile(final_rets_pct, 50)), 2)
    p90 = round(float(np.percentile(final_rets_pct, 90)), 2)
    var_95 = round(min(0.0, float(np.percentile(final_rets_pct, 5))), 2)

    return _sanitize_json({
        "target_pct": target_pct,
        "stop_pct": stop_pct,
        "mu_daily_pct": round(mu * 100.0, 2),
        "sigma_daily_pct": round(sigma * 100.0, 2),
        "sample_days": int(log_returns.size),
        "mu_clipped": mu_clipped,
        "target_hit_prob": target_hit_prob,
        "stop_hit_prob": stop_hit_prob,
        "neither_prob": neither_prob,
        "median_20d_pct": median,
        "p10_20d_pct": p10,
        "p90_20d_pct": p90,
        "var_95_20d_pct": var_95,
        "reason": None,
    })


def build_montecarlo_report(
    entries: list[dict[str, Any]],
    *,
    now: Any = None,
    seed: int = MC_SEED,
    horizon: int = MC_HORIZON,
    n_paths: int = MC_PATHS,
    lookback: int = MC_LOOKBACK,
) -> dict[str, Any]:
    """
    관심·보유 종목 목록(최대 25종목)의 몬테카를로 리포트(montecarlo.json)를 생성한다.

    entries 항목:
      {"ticker", "code", "name", "market", "currency", "price", "target", "stop",
       "basis", "is_holding", "closes"}
    """
    items: dict[str, dict[str, Any]] = {}
    nulls: list[str] = []
    target_probs: list[float] = []
    stop_probs: list[float] = []

    seen: set[str] = set()
    for raw in entries or []:
        if len(items) >= MC_MAX_ITEMS:
            break
        if not isinstance(raw, dict):
            continue
        ticker = str(raw.get("ticker") or "").strip()
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)

        code = str(raw.get("code") or ticker.split(".")[0]).strip()
        name = str(raw.get("name") or ticker).strip()
        market = str(raw.get("market") or ("KR" if ticker.endswith((".KS", ".KQ")) else "US")).strip()
        currency = str(raw.get("currency") or ("KRW" if market == "KR" else "USD")).strip()
        price = _opt_num(raw.get("price"))
        target = _opt_num(raw.get("target"))
        stop = _opt_num(raw.get("stop"))
        basis_raw = raw.get("basis")
        basis = basis_raw if basis_raw in VALID_BASES else None
        is_holding = bool(raw.get("is_holding", False))
        closes = raw.get("closes") or []

        try:
            sim = simulate_target_stop(
                closes,
                price=price if price is not None else 0.0,
                target=target,
                stop=stop,
                horizon=horizon,
                n_paths=n_paths,
                lookback=lookback,
                seed=_ticker_seed(seed, ticker),
            )
        except Exception:  # noqa: BLE001
            sim = _null_sim_result(reason="계산 오류")

        price_dec = 0 if currency == "KRW" else 2
        def _rnd_price(v: Optional[float]) -> Optional[float | int]:
            if v is None or v <= 0:
                return None
            return round(v) if price_dec == 0 else round(v, price_dec)

        row = {
            "ticker": ticker,
            "code": code,
            "name": name,
            "market": market,
            "currency": currency,
            "price": _rnd_price(price),
            "target": _rnd_price(target),
            "stop": _rnd_price(stop),
            "target_pct": sim["target_pct"],
            "stop_pct": sim["stop_pct"],
            "basis": basis,
            "is_holding": is_holding,
            "mu_daily_pct": sim["mu_daily_pct"],
            "sigma_daily_pct": sim["sigma_daily_pct"],
            "sample_days": sim["sample_days"],
            "mu_clipped": sim["mu_clipped"],
            "target_hit_prob": sim["target_hit_prob"],
            "stop_hit_prob": sim["stop_hit_prob"],
            "neither_prob": sim["neither_prob"],
            "median_20d_pct": sim["median_20d_pct"],
            "p10_20d_pct": sim["p10_20d_pct"],
            "p90_20d_pct": sim["p90_20d_pct"],
            "var_95_20d_pct": sim["var_95_20d_pct"],
            "reason": sim["reason"],
        }
        items[ticker] = row

        if row["reason"] is not None or row["target_hit_prob"] is None:
            nulls.append(ticker)
        else:
            target_probs.append(float(row["target_hit_prob"]))
            stop_probs.append(float(row["stop_hit_prob"]))

    summary = {
        "count": len(target_probs),
        "avg_target_prob": round(sum(target_probs) / len(target_probs), 1) if target_probs else None,
        "avg_stop_prob": round(sum(stop_probs) / len(stop_probs), 1) if stop_probs else None,
    }

    return _sanitize_json({
        "schema": SCHEMA_VERSION,
        "generated_at": _format_now(now),
        "horizon_days": int(horizon),
        "n_paths": int(n_paths),
        "lookback_days": int(lookback),
        "seed": int(seed),
        "source": "charts/<코드>.json 일간 종가",
        "disclaimer": MC_DISCLAIMER,
        "items": items,
        "summary": summary,
        "nulls": nulls,
    })
