#!/usr/bin/env python3
"""
scripts/validate_snapshot.py — 공개 스냅샷 JSON 스키마 · NaN · 크기 · L2 누출 차단 검증기.

사용 예시:
    python scripts/validate_snapshot.py --dir docs/data
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

REQUIRED_FILES = ("meta.json", "market.json", "signals.json", "charts.json", "sim.json")

# §2.4 / §8 L2 개인 금융 정보 금지 키 목록 (공개 JSON 어디에도 존재 금지)
FORBIDDEN_L2_KEYS = frozenset({
    "value_krw",
    "quantity",
    "cost_krw",
    "total_krw",
    "liquid_krw",
    "have_krw",
    "gap_krw",
    "jeonse_deposit",
    "savings",
    "cash",
    "real_portfolio",
    "target_price_krw",
    "max_loan_krw",
    "down_payment_krw",
    "required_krw",
    "monthly_interest_krw",
})

# watchlist.json / signals.json watchlist[] 전용 추가 금지 키 (§2.4 L2)
#   - 금액이 아니라도 평단·수량·계좌 식별자는 공개 저장소에 두지 않는다.
#   - sim.json은 "가상" 모의투자라 shares/avg_price를 쓰므로 이 목록을 적용하지 않는다.
WATCHLIST_FORBIDDEN_KEYS = frozenset({
    "quantity",
    "shares",
    "avg_price",
    "buy_price",
    "value_krw",
    "cost_krw",
    "pnl_krw",
    "account",
    "account_no",
    "account_number",
    "account_id",
})

def _validate_watchlist_item(item: Any, label: str, errors: list[str]) -> None:
    """watchlist 항목의 L2 누출과 선택 필드(holding / tpPrice / slPrice) 타입 검증."""
    if not isinstance(item, dict):
        errors.append(f"{label}는 dict여야 합니다.")
        return
    for k in item:
        if str(k).lower() in WATCHLIST_FORBIDDEN_KEYS:
            errors.append(f"{label} L2 금지 키 발견: '{k}' (수량·평단·계좌는 NAS hub/data에만)")
    if "holding" in item and not isinstance(item["holding"], bool):
        errors.append(f"{label}.holding은 true/false 불리언이어야 합니다.")
    for key in ("tpPrice", "slPrice", "tp_pct", "sl_pct"):
        if key in item and item[key] is not None:
            if not isinstance(item[key], (int, float)) or isinstance(item[key], bool):
                errors.append(f"{label}.{key}는 숫자여야 합니다.")


def _reject_nonstandard_json_constant(token: str) -> Any:
    raise ValueError(f"허용되지 않는 JSON 상수 발견: {token}")


def _check_recursive(obj: Any, file_label: str, path: str, errors: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            cur_path = f"{path}.{k}" if path else str(k)
            if k in FORBIDDEN_L2_KEYS:
                errors.append(f"[{file_label}] L2 금지 키 발견: '{cur_path}'")
            _check_recursive(v, file_label, cur_path, errors)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_recursive(item, file_label, f"{path}[{idx}]", errors)
    elif isinstance(obj, float):
        if not math.isfinite(obj):
            errors.append(f"[{file_label}] NaN/Inf 수치 발견: '{path}'")


def _validate_meta(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[meta.json] schema는 1이어야 합니다.")
    if not isinstance(doc.get("generated_at"), str) or not doc["generated_at"]:
        errors.append("[meta.json] generated_at 누락")
    if "git_sha" in doc:
        errors.append("[meta.json] 커밋 폭주 방지를 위해 git_sha 키를 제외해야 합니다.")
    if not isinstance(doc.get("counts"), dict):
        errors.append("[meta.json] counts는 dict여야 합니다.")


def _validate_signals(doc: dict, watchlist_path: Path, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[signals.json] schema는 1이어야 합니다.")
    if not isinstance(doc.get("generated_at"), str) or not doc["generated_at"]:
        errors.append("[signals.json] generated_at 누락")

    market = doc.get("market")
    if not isinstance(market, dict):
        errors.append("[signals.json] market 누락")
    else:
        for key in ("usdkrw", "KOSPI", "KOSDAQ", "SPY"):
            if key not in market:
                errors.append(f"[signals.json] market.{key} 누락")

    signals = doc.get("signals")
    if not isinstance(signals, list) or len(signals) == 0:
        errors.append("[signals.json] signals는 비어있지 않은 리스트여야 합니다.")
        signals = []

    # 2026-12-07~ 목록 슬림화: 무거운 필드(tf_agreement·macd·bb·weekly·entry_plan·relative_strength·
    # 상세 스냅샷·전체 근거문장)는 detail/<code>.json 으로 분리했다. 여기서는 목록 계약만 검사한다.
    required_sig_keys = (
        "ticker", "code", "name", "market", "currency", "price",
        "status", "color", "final_score", "rsi", "factors", "daily", "signals",
    )
    sig_codes: set[str] = set()
    for i, item in enumerate(signals):
        if not isinstance(item, dict):
            errors.append(f"[signals.json] signals[{i}]는 dict여야 합니다.")
            continue
        for k in required_sig_keys:
            if k not in item:
                errors.append(f"[signals.json] signals[{i}] ({item.get('ticker', '?')}) 필수 키 누락: {k}")
        if not isinstance(item.get("final_score"), int):
            errors.append(f"[signals.json] signals[{i}].final_score는 int여야 합니다.")
        if item.get("composite") is not None:
            comp = item.get("composite")
            if not isinstance(comp, (int, float)) or not (0 <= comp <= 100):
                errors.append(f"[signals.json] signals[{i}].composite는 0~100 숫자여야 합니다.")
            factors = item.get("factors")
            if not isinstance(factors, dict):
                errors.append(f"[signals.json] signals[{i}].factors는 dict여야 합니다.")
            else:
                for fk in ("trend", "volume", "rs", "rr", "momentum", "risk"):
                    if fk not in factors:
                        errors.append(f"[signals.json] signals[{i}].factors.{fk} 누락")
            if "risk_reward" in item and not isinstance(item.get("risk_reward"), dict):
                errors.append(f"[signals.json] signals[{i}].risk_reward는 dict여야 합니다.")
        daily = item.get("daily", {})
        if not isinstance(daily, dict) or not isinstance(daily.get("snapshot"), dict):
            errors.append(f"[signals.json] signals[{i}].daily.snapshot 누락")
        # P2(2026-12-31): 시초 갭 · 추격 보류 플래그 · 기준일 (선택 필드 — 있으면 타입 검사)
        if "gap_open_pct" in item and item["gap_open_pct"] is not None:
            g = item["gap_open_pct"]
            if isinstance(g, bool) or not isinstance(g, (int, float)) or not (-50 <= float(g) <= 100):
                errors.append(f"[signals.json] signals[{i}].gap_open_pct가 비정상입니다: {g!r}")
            if bool(item.get("chase_gap_guard")) != (isinstance(g, (int, float)) and not isinstance(g, bool) and float(g) >= 2.0):
                errors.append(f"[signals.json] signals[{i}].chase_gap_guard가 gap_open_pct와 불일치합니다.")
        if "chase_gap_guard" in item and not isinstance(item["chase_gap_guard"], bool):
            errors.append(f"[signals.json] signals[{i}].chase_gap_guard는 bool이어야 합니다.")
        if "as_of" in item and item["as_of"] is not None and not isinstance(item["as_of"], str):
            errors.append(f"[signals.json] signals[{i}].as_of는 문자열 또는 null이어야 합니다.")
        if "code" in item:
            sig_codes.add(str(item["code"]))

    watchlist = doc.get("watchlist")
    if not isinstance(watchlist, list):
        errors.append("[signals.json] watchlist는 list여야 합니다.")
        watchlist = []
    for i, item in enumerate(watchlist):
        _validate_watchlist_item(item, f"[signals.json] watchlist[{i}]", errors)

    if watchlist_path.exists():
        try:
            raw_wl = json.loads(watchlist_path.read_text(encoding="utf-8")).get("watchlist", [])
            for i, raw_item in enumerate(raw_wl):
                _validate_watchlist_item(raw_item, f"[watchlist.json] watchlist[{i}]", errors)
            wl_codes_in_doc = {str(x.get("code")) for x in watchlist if isinstance(x, dict)}
            for raw_item in raw_wl:
                code = str(raw_item.get("code", ""))
                if code and code not in wl_codes_in_doc:
                    errors.append(f"[signals.json] watchlist.json의 감시 종목 {code}가 watchlist[]에 누락")
                if code and code not in sig_codes:
                    errors.append(f"[signals.json] watchlist.json의 감시 종목 {code}가 signals[]에 누락")
        except Exception as e:
            errors.append(f"[watchlist.json] 읽기 실패: {e}")


def _validate_market(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[market.json] schema는 1이어야 합니다.")
    if not isinstance(doc.get("generated_at"), str):
        errors.append("[market.json] generated_at 누락")
    usdkrw = doc.get("usdkrw")
    if not isinstance(usdkrw, (int, float)) or usdkrw <= 0:
        errors.append("[market.json] usdkrw는 양수여야 합니다.")
    if not isinstance(doc.get("indices"), list):
        errors.append("[market.json] indices는 list여야 합니다.")
    sectors = doc.get("sectors")
    if not isinstance(sectors, dict) or "us" not in sectors or "kr" not in sectors:
        errors.append("[market.json] sectors.us / sectors.kr 누락")
    if not isinstance(doc.get("top_candidates"), list):
        errors.append("[market.json] top_candidates는 list여야 합니다.")
    # P2(2026-12-31): 오늘의 추천 TOP 3 (선택 필드)
    if "top_picks" in doc and doc["top_picks"] is not None:
        tp = doc["top_picks"]
        if not isinstance(tp, dict):
            errors.append("[market.json] top_picks는 dict여야 합니다.")
        else:
            for mk in ("kr", "us"):
                rows = tp.get(mk)
                if not isinstance(rows, list):
                    errors.append(f"[market.json] top_picks.{mk}는 리스트여야 합니다.")
                    continue
                if len(rows) > 3:
                    errors.append(f"[market.json] top_picks.{mk}는 최대 3종목이어야 합니다 ({len(rows)})")
                for j, row in enumerate(rows):
                    if not isinstance(row, dict) or not row.get("ticker") or not isinstance(row.get("reason"), str):
                        errors.append(f"[market.json] top_picks.{mk}[{j}] 구조 오류")
                    elif not (0 <= float(row.get("composite") or 0) <= 100):
                        errors.append(f"[market.json] top_picks.{mk}[{j}].composite가 0~100이 아닙니다.")
            if not isinstance(tp.get("rule_note"), str):
                errors.append("[market.json] top_picks.rule_note는 문자열이어야 합니다.")


def _validate_charts(doc: dict, errors: list[str]) -> None:
    """
    schema 1: tickers.{sym} = {d:[YYMMDD...], c:[종가...]}
    schema 2(2026-12-07~): 매니페스트 — 공유 dates + tickers.{sym} = {points, last}.
      실제 시계열은 같은 폴더의 charts/<code>.json 으로 분리(지연 로딩).
    """
    schema = doc.get("schema")
    if schema not in (1, 2):
        errors.append("[charts.json] schema는 1 또는 2여야 합니다.")
    tickers = doc.get("tickers")
    if not isinstance(tickers, dict) or len(tickers) == 0:
        errors.append("[charts.json] tickers는 비어있지 않은 dict여야 합니다.")
        return
    if schema == 2:
        dates = doc.get("dates")
        if not isinstance(dates, list) or len(dates) == 0:
            errors.append("[charts.json] schema 2에는 dates(공유 날짜 배열)가 필요합니다.")
        for sym, item in tickers.items():
            if not isinstance(item, dict):
                errors.append(f"[charts.json] tickers.{sym}은 dict여야 합니다.")
                continue
            pts = item.get("points")
            if isinstance(pts, bool) or not isinstance(pts, int) or pts <= 0:
                errors.append(f"[charts.json] tickers.{sym}.points는 1 이상의 정수여야 합니다.")
        return
    for sym, series in tickers.items():
        if not isinstance(series, dict):
            errors.append(f"[charts.json] tickers.{sym}은 dict여야 합니다.")
            continue
        d = series.get("d")
        c = series.get("c")
        if not isinstance(d, list) or not isinstance(c, list) or len(d) != len(c) or len(d) == 0:
            errors.append(f"[charts.json] tickers.{sym}의 d/c 배열 길이 불일치 또는 비어있음")


def _validate_sim(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[sim.json] schema는 1이어야 합니다.")
    if doc.get("virtual") is not True:
        errors.append("[sim.json] virtual 플래그는 반드시 true여야 합니다.")
    for k in ("initial_capital_krw", "sim_total_krw", "sim_cash_krw", "sim_stock_krw", "return_pct"):
        if not isinstance(doc.get(k), (int, float)):
            errors.append(f"[sim.json] {k}는 숫자여야 합니다.")
    for k in ("positions", "trades", "equity_curve"):
        if not isinstance(doc.get(k), list):
            errors.append(f"[sim.json] {k}는 list여야 합니다.")

    sim_ver = doc.get("sim_version", 1)
    if sim_ver not in (1, 2):
        errors.append(f"[sim.json] sim_version은 1 또는 2여야 합니다 (현재: {sim_ver!r}).")
    if sim_ver == 2:
        if not isinstance(doc.get("engine"), dict):
            errors.append("[sim.json] v2에는 engine(dict)가 필수입니다.")
        strat = doc.get("strategy")
        if not isinstance(strat, dict):
            errors.append("[sim.json] v2에는 strategy(dict)가 필수입니다.")
        else:
            if not isinstance(strat.get("buy"), list):
                errors.append("[sim.json] strategy.buy는 list여야 합니다.")
            if not isinstance(strat.get("sell"), list):
                errors.append("[sim.json] strategy.sell은 list여야 합니다.")
            if not isinstance(strat.get("fee_policy"), dict):
                errors.append("[sim.json] strategy.fee_policy는 dict여야 합니다.")
        if not isinstance(doc.get("stats"), dict):
            errors.append("[sim.json] v2에는 stats(dict)가 필수입니다.")
        for i, tr in enumerate(doc.get("trades", [])):
            if isinstance(tr, dict) and "reason_code" in tr and not isinstance(tr.get("reason_code"), str):
                errors.append(f"[sim.json] trades[{i}].reason_code는 문자열이어야 합니다.")


def _validate_backtest_strategies(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[backtest_strategies.json] schema는 1이어야 합니다.")
    if not isinstance(doc.get("window"), dict):
        errors.append("[backtest_strategies.json] window는 dict여야 합니다.")
    else:
        win = doc["window"]
        for block_key in ("train", "test"):
            block = win.get(block_key)
            if block is not None and not isinstance(block, dict):
                errors.append(f"[backtest_strategies.json] window.{block_key}는 dict여야 합니다.")
    tickers = doc.get("tickers")
    if not isinstance(tickers, dict):
        errors.append("[backtest_strategies.json] tickers는 dict여야 합니다.")
        return
    for sym, item in tickers.items():
        label = f"[backtest_strategies.json] tickers.{sym}"
        if not isinstance(item, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        for strat_key in ("pullback", "breakout"):
            st = item.get(strat_key)
            if not isinstance(st, dict):
                errors.append(f"{label}.{strat_key} 누락")
                continue
            for num_k in ("trades", "win_rate_pct", "expectancy_pct", "mdd_pct"):
                v = st.get(num_k)
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    errors.append(f"{label}.{strat_key}.{num_k}는 숫자여야 합니다.")
            # Phase 9.3: train/test 블록(선택) — 있으면 숫자 필드 검사
            for block_key in ("train", "test"):
                block = st.get(block_key)
                if block is None:
                    continue
                if not isinstance(block, dict):
                    errors.append(f"{label}.{strat_key}.{block_key}는 dict여야 합니다.")
                    continue
                for num_k in ("trades", "win_rate_pct", "avg_ret_pct", "mdd_pct"):
                    v = block.get(num_k)
                    if isinstance(v, bool) or not isinstance(v, (int, float)):
                        errors.append(f"{label}.{strat_key}.{block_key}.{num_k}는 숫자여야 합니다.")
        # Phase 9.3: 벤치마크·검증 구간 지표(선택) — null 허용
        for opt_k in ("bench_pct", "excess_pct", "test_win_rate_pct"):
            if opt_k in item:
                v = item.get(opt_k)
                if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
                    errors.append(f"{label}.{opt_k}는 숫자 또는 null이어야 합니다.")
        rec = item.get("recommended")
        if not isinstance(rec, dict):
            errors.append(f"{label}.recommended 누락")
        else:
            b1 = rec.get("buy1")
            b2 = rec.get("buy2")
            px = item.get("price")
            if isinstance(b1, bool) or not isinstance(b1, (int, float)) or isinstance(b2, bool) or not isinstance(b2, (int, float)):
                errors.append(f"{label}.recommended.buy1/buy2는 숫자여야 합니다.")
            else:
                if b1 <= b2:
                    errors.append(f"{label}.recommended 불변식 위반: buy1({b1}) <= buy2({b2})")
                if isinstance(px, (int, float)) and not isinstance(px, bool) and px > 0 and b1 >= px:
                    errors.append(f"{label}.recommended 불변식 위반: buy1({b1}) >= price({px})")


def _validate_sim_history(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[sim_history.json] schema는 1이어야 합니다.")
    points = doc.get("points")
    if not isinstance(points, list):
        errors.append("[sim_history.json] points는 list여야 합니다.")
        return
    if len(points) > 250:
        errors.append(f"[sim_history.json] points 길이 초과: {len(points)} > 250")
    date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    seen_dates: set[str] = set()
    for i, pt in enumerate(points):
        label = f"[sim_history.json] points[{i}]"
        if not isinstance(pt, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        d = pt.get("date")
        if not isinstance(d, str) or not date_re.fullmatch(d):
            errors.append(f"{label}.date 형식 오류: {d!r}")
        elif d in seen_dates:
            errors.append(f"{label}.date 중복: {d}")
        else:
            seen_dates.add(d)
        tot = pt.get("sim_total_krw")
        if isinstance(tot, bool) or not isinstance(tot, (int, float)):
            errors.append(f"{label}.sim_total_krw는 숫자여야 합니다.")


def _validate_stock_ai_briefs(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[stock_ai_briefs.json] schema는 1이어야 합니다.")
    briefs = doc.get("briefs")
    if not isinstance(briefs, dict):
        errors.append("[stock_ai_briefs.json] briefs는 dict여야 합니다.")
        return
    valid_stances = {"buy", "watch", "reduce"}
    for key, item in briefs.items():
        label = f"[stock_ai_briefs.json] briefs.{key}"
        if not isinstance(item, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        if not isinstance(item.get("code"), str) or not item["code"].strip():
            errors.append(f"{label}.code 누락")
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            errors.append(f"{label}.name 누락")
        summary = item.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            errors.append(f"{label}.summary 누락")
        elif len(summary) > 400:
            errors.append(f"{label}.summary 길이 초과 ({len(summary)} > 400)")
        if item.get("stance") not in valid_stances:
            errors.append(f"{label}.stance는 buy|watch|reduce 중 하나여야 합니다.")


def _is_num_or_null(val: Any) -> bool:
    return val is None or (isinstance(val, (int, float)) and not isinstance(val, bool))


def _validate_investor_flow(doc: dict, errors: list[str]) -> None:
    """Phase 21 · 쓰론 1단계: 네이버 금융 투자자 매매동향 수급 캐시."""
    if doc.get("schema") != 1:
        errors.append("[investor_flow.json] schema는 1이어야 합니다.")
    if not isinstance(doc.get("generated_at"), str) or not doc["generated_at"]:
        errors.append("[investor_flow.json] generated_at 누락")
    if not re.fullmatch(r"\d{8}", str(doc.get("bizdate") or "")):
        errors.append("[investor_flow.json] bizdate는 YYYYMMDD 문자열이어야 합니다.")
    items = doc.get("items")
    if not isinstance(items, dict):
        errors.append("[investor_flow.json] items는 dict여야 합니다.")
        return
    for code, it in items.items():
        label = f"[investor_flow.json] items.{code}"
        if not isinstance(it, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        if str(it.get("code") or "") != str(code):
            errors.append(f"{label}.code 가 키와 다릅니다.")
        for k in ("foreign_net", "institution_net", "individual_net", "foreign_5d_net", "institution_5d_net"):
            if k in it and not _is_num_or_null(it.get(k)):
                errors.append(f"{label}.{k}는 숫자 또는 null이어야 합니다.")


def _validate_macro(doc: dict, errors: list[str]) -> None:
    """FRED·ECOS 거시지표 스냅샷(선택 파일, docs/data/macro.json).

    us/kr 는 {지표키: {value: 숫자|null, ...}} dict, spreads 는 {스프레드키: 숫자|null} dict.
    value·spread 는 유한한 숫자 또는 null 만 허용한다(NaN/Infinity 금지).
    """
    if doc.get("schema") != 1:
        errors.append("[macro.json] schema는 1이어야 합니다.")
    if not isinstance(doc.get("generated_at"), str) or not doc["generated_at"].strip():
        errors.append("[macro.json] generated_at 누락")
    mode = doc.get("mode")
    if not isinstance(mode, dict):
        errors.append("[macro.json] mode는 dict여야 합니다.")
    else:
        if mode.get("fred") not in ("api", "csv_fallback", "preserved", "unavailable"):
            errors.append(f"[macro.json] mode.fred 허용값 오류: {mode.get('fred')!r}")
        if mode.get("ecos") not in ("api", "sample", "preserved", "unavailable"):
            errors.append(f"[macro.json] mode.ecos 허용값 오류: {mode.get('ecos')!r}")
    err_list = doc.get("errors")
    if not isinstance(err_list, list) or any(not isinstance(e, str) for e in err_list):
        errors.append("[macro.json] errors는 문자열 리스트여야 합니다.")

    def _finite_or_null(v: Any) -> bool:
        if v is None:
            return True
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        return math.isfinite(float(v))

    for section in ("us", "kr"):
        block = doc.get(section)
        if not isinstance(block, dict):
            errors.append(f"[macro.json] {section}는 dict여야 합니다.")
            continue
        for key, item in block.items():
            label = f"[macro.json] {section}.{key}"
            if not isinstance(item, dict):
                errors.append(f"{label}는 dict여야 합니다.")
                continue
            if "value" not in item:
                errors.append(f"{label}.value 누락")
            elif not _finite_or_null(item.get("value")):
                errors.append(f"{label}.value는 숫자 또는 null이어야 합니다.")
            for nk in ("yoy_pct",):
                if nk in item and not _finite_or_null(item.get(nk)):
                    errors.append(f"{label}.{nk}는 숫자 또는 null이어야 합니다.")
            hist = item.get("history")
            if hist is not None:
                if not isinstance(hist, list):
                    errors.append(f"{label}.history는 list여야 합니다.")
                else:
                    for j, pt in enumerate(hist):
                        if (
                            not isinstance(pt, dict)
                            or "value" not in pt
                            or not isinstance(pt.get("date"), str)
                            or not _finite_or_null(pt.get("value"))
                        ):
                            errors.append(f"{label}.history[{j}]는 date(문자열)·value(숫자|null)여야 합니다.")
                            break

    spreads = doc.get("spreads")
    if not isinstance(spreads, dict):
        errors.append("[macro.json] spreads는 dict여야 합니다.")
    else:
        for key, val in spreads.items():
            if not _finite_or_null(val):
                errors.append(f"[macro.json] spreads.{key}는 숫자 또는 null이어야 합니다.")


def _validate_dart_disclosures(doc: dict, errors: list[str]) -> None:
    """Phase 21 · 쓰론 1단계: Open DART 공시 캐시(종목별 최근 5건)."""
    if doc.get("schema") != 1:
        errors.append("[dart_disclosures.json] schema는 1이어야 합니다.")
    if not isinstance(doc.get("generated_at"), str) or not doc["generated_at"]:
        errors.append("[dart_disclosures.json] generated_at 누락")
    items = doc.get("items")
    if not isinstance(items, dict):
        errors.append("[dart_disclosures.json] items는 dict여야 합니다.")
        return
    for code, it in items.items():
        label = f"[dart_disclosures.json] items.{code}"
        if not isinstance(it, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        discs = it.get("disclosures")
        if not isinstance(discs, list):
            errors.append(f"{label}.disclosures는 리스트여야 합니다.")
            continue
        if len(discs) > 5:
            errors.append(f"{label}.disclosures는 최대 5건이어야 합니다: {len(discs)}")
        for j, d in enumerate(discs):
            if not isinstance(d, dict) or not str(d.get("rcept_no") or "").strip():
                errors.append(f"{label}.disclosures[{j}].rcept_no 누락")


def _validate_alerts_events(doc: dict, errors: list[str]) -> None:
    """Phase 21 · 쓰론 1단계: 이벤트 감지 + 3줄 요약(“왜 움직였나”)."""
    if doc.get("schema") != 1:
        errors.append("[alerts_events.json] schema는 1이어야 합니다.")
    if not isinstance(doc.get("generated_at"), str) or not doc["generated_at"]:
        errors.append("[alerts_events.json] generated_at 누락")
    events = doc.get("events")
    if not isinstance(events, list):
        errors.append("[alerts_events.json] events는 리스트여야 합니다.")
        return
    if len(events) > 100:
        errors.append(f"[alerts_events.json] events 길이 초과: {len(events)} > 100")
    seen: set[str] = set()
    valid_types = {"ma20_cross_up", "ma20_cross_down", "surge", "drop", "vol_surge", "dart"}
    for i, ev in enumerate(events):
        label = f"[alerts_events.json] events[{i}]"
        if not isinstance(ev, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        eid = str(ev.get("event_id") or "")
        if not eid:
            errors.append(f"{label}.event_id 누락")
        elif eid in seen:
            errors.append(f"{label}.event_id 중복: {eid}")
        seen.add(eid)
        if ev.get("type") not in valid_types:
            errors.append(f"{label}.type 허용 값 아님: {ev.get('type')!r}")
        summary = ev.get("summary")
        if not isinstance(summary, dict):
            errors.append(f"{label}.summary 누락")
            continue
        lines = summary.get("lines")
        if not isinstance(lines, list) or len(lines) != 3 or any(not str(x).strip() for x in lines):
            errors.append(f"{label}.summary.lines는 정확히 3줄이어야 합니다.")
        if summary.get("source") not in ("llm", "rule"):
            errors.append(f"{label}.summary.source는 llm|rule이어야 합니다.")


def _validate_buyline_backtest(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[buyline_backtest.json] schema는 1이어야 합니다.")
    win = doc.get("window")
    if not isinstance(win, dict):
        errors.append("[buyline_backtest.json] window는 dict여야 합니다.")
    else:
        bars = win.get("bars")
        eval_bars = win.get("eval_bars")
        if isinstance(bars, bool) or not isinstance(bars, int) or bars < 240:
            errors.append(f"[buyline_backtest.json] window.bars는 240 이상 정수여야 합니다 (현재: {bars!r}).")
        if isinstance(eval_bars, bool) or not isinstance(eval_bars, int) or eval_bars < 120:
            errors.append(f"[buyline_backtest.json] window.eval_bars는 120 이상 정수여야 합니다 (현재: {eval_bars!r}).")

    summary = doc.get("summary")
    if not isinstance(summary, dict):
        errors.append("[buyline_backtest.json] summary는 dict여야 합니다.")
    else:
        metric_keys = (
            "entries", "win_rate_pct", "avg_ret_pct", "avg_win_pct", "avg_loss_pct",
            "payoff", "profit_factor", "expectancy_pct", "mdd_pct", "avg_hold_days",
            "bench_pct", "excess_pct",
        )
        for lvl in ("buy1", "buy2"):
            blk = summary.get(lvl)
            if not isinstance(blk, dict):
                errors.append(f"[buyline_backtest.json] summary.{lvl} 누락")
                continue
            for part in ("all", "train", "test"):
                sub = blk.get(part)
                if not isinstance(sub, dict):
                    errors.append(f"[buyline_backtest.json] summary.{lvl}.{part} 누락")
                    continue
                for mk in metric_keys:
                    if mk in sub and not _is_num_or_null(sub.get(mk)):
                        errors.append(f"[buyline_backtest.json] summary.{lvl}.{part}.{mk}는 숫자 또는 null이어야 합니다.")

    sens = doc.get("sensitivity")
    combo_set: set[tuple[int, float, int]] = set()
    if not isinstance(sens, list) or len(sens) != 12:
        errors.append(f"[buyline_backtest.json] sensitivity는 12행 리스트여야 합니다 (현재: {len(sens) if isinstance(sens, list) else type(sens).__name__}).")
    else:
        for i, row in enumerate(sens):
            if not isinstance(row, dict):
                errors.append(f"[buyline_backtest.json] sensitivity[{i}]는 dict여야 합니다.")
                continue
            mw = row.get("ma_window")
            am = row.get("atr_mult")
            ms = row.get("min_score")
            if isinstance(mw, bool) or not isinstance(mw, int):
                errors.append(f"[buyline_backtest.json] sensitivity[{i}].ma_window 오류")
            if isinstance(am, bool) or not isinstance(am, (int, float)):
                errors.append(f"[buyline_backtest.json] sensitivity[{i}].atr_mult 오류")
            if isinstance(ms, bool) or not isinstance(ms, int):
                errors.append(f"[buyline_backtest.json] sensitivity[{i}].min_score 오류")
            if isinstance(mw, int) and not isinstance(mw, bool) and isinstance(am, (int, float)) and not isinstance(am, bool) and isinstance(ms, int) and not isinstance(ms, bool):
                combo_set.add((int(mw), float(am), int(ms)))
            for part in ("train", "test"):
                sub = row.get(part)
                if not isinstance(sub, dict):
                    errors.append(f"[buyline_backtest.json] sensitivity[{i}].{part} 누락")
                    continue
                for mk in ("entries", "expectancy_pct"):
                    if not _is_num_or_null(sub.get(mk)):
                        errors.append(f"[buyline_backtest.json] sensitivity[{i}].{part}.{mk}는 숫자 또는 null이어야 합니다.")

    chosen = doc.get("chosen")
    if not isinstance(chosen, dict):
        errors.append("[buyline_backtest.json] chosen 누락")
    else:
        cmw = chosen.get("ma_window")
        cam = chosen.get("atr_mult")
        cms = chosen.get("min_score")
        if (
            isinstance(cmw, bool) or not isinstance(cmw, int)
            or isinstance(cam, bool) or not isinstance(cam, (int, float))
            or isinstance(cms, bool) or not isinstance(cms, int)
            or (int(cmw), float(cam), int(cms)) not in combo_set
        ):
            errors.append(f"[buyline_backtest.json] chosen 조합({cmw}, {cam}, {cms})이 sensitivity 12조합에 없습니다.")


SIM_JOURNAL_FORBIDDEN_KEYS = frozenset({
    "quantity",
    "avg_price",
    "cost_krw",
    "value_krw",
    "cash",
})


def _check_journal_forbidden(obj: Any, path: str, errors: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            cur = f"{path}.{k}" if path else str(k)
            if k in SIM_JOURNAL_FORBIDDEN_KEYS:
                errors.append(f"[sim_journal.json] L2 금지 키 발견: '{cur}'")
            _check_journal_forbidden(v, cur, errors)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _check_journal_forbidden(item, f"{path}[{i}]", errors)


def _validate_sim_journal(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[sim_journal.json] schema는 1이어야 합니다.")
    _check_journal_forbidden(doc, "", errors)

    months = doc.get("months")
    if not isinstance(months, list):
        errors.append("[sim_journal.json] months는 list여야 합니다.")
    else:
        ym_re = re.compile(r"^\d{4}-\d{2}$")
        seen_m: set[str] = set()
        prev_m: str | None = None
        for i, m in enumerate(months):
            label = f"[sim_journal.json] months[{i}]"
            if not isinstance(m, dict):
                errors.append(f"{label}는 dict여야 합니다.")
                continue
            ym = m.get("month")
            if not isinstance(ym, str) or not ym_re.fullmatch(ym):
                errors.append(f"{label}.month 형식 오류: {ym!r}")
                continue
            if ym in seen_m:
                errors.append(f"{label}.month 중복: {ym}")
            seen_m.add(ym)
            if prev_m is not None and ym > prev_m:
                errors.append(f"{label}.month 최신순 위반: {ym} > {prev_m}")
            prev_m = ym

    rts = doc.get("round_trips")
    if not isinstance(rts, list):
        errors.append("[sim_journal.json] round_trips는 list여야 합니다.")
    elif len(rts) > 200:
        errors.append(f"[sim_journal.json] round_trips 길이 초과: {len(rts)} > 200")


def _validate_signal_performance(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[signal_performance.json] schema는 1이어야 합니다.")
    if not isinstance(doc.get("summary"), dict):
        errors.append("[signal_performance.json] summary는 dict여야 합니다.")
    else:
        for h in ("5d", "10d", "20d"):
            if h not in doc["summary"] or not isinstance(doc["summary"][h], dict):
                errors.append(f"[signal_performance.json] summary.{h} 누락")
    if not isinstance(doc.get("journal"), list):
        errors.append("[signal_performance.json] journal은 리스트여야 합니다.")
    if not isinstance(doc.get("recent"), list):
        errors.append("[signal_performance.json] recent는 리스트여야 합니다.")

    # Phase 16-B: by_score / by_ticker / calibration_meta가 있을 때만 구조 검사(하위 호환)
    min_n = 5
    if "calibration_meta" in doc and doc["calibration_meta"] is not None:
        meta = doc["calibration_meta"]
        if not isinstance(meta, dict):
            errors.append("[signal_performance.json] calibration_meta는 dict여야 합니다.")
        else:
            if meta.get("mode") not in ("live", "replay_seed"):
                errors.append(f"[signal_performance.json] calibration_meta.mode 오류: {meta.get('mode')!r}")
            mn = meta.get("min_n")
            if isinstance(mn, bool) or not isinstance(mn, int) or mn <= 0:
                errors.append("[signal_performance.json] calibration_meta.min_n은 양의 정수여야 합니다.")
            else:
                min_n = mn
            if not isinstance(meta.get("monotonic"), bool):
                errors.append("[signal_performance.json] calibration_meta.monotonic은 bool이어야 합니다.")

    if "by_score" in doc and doc["by_score"] is not None:
        bs = doc["by_score"]
        if not isinstance(bs, dict):
            errors.append("[signal_performance.json] by_score는 dict여야 합니다.")
        else:
            for b in ("5", "6", "7", "8"):
                if b not in bs or not isinstance(bs[b], dict):
                    errors.append(f"[signal_performance.json] by_score.{b} 누락 또는 dict 아님")
                    continue
                row = bs[b]
                cnt = row.get("count")
                if isinstance(cnt, bool) or not isinstance(cnt, int) or cnt < 0:
                    errors.append(f"[signal_performance.json] by_score.{b}.count는 0 이상 정수여야 합니다.")
                for h in (5, 10, 20):
                    ev_k = f"evaluated_{h}d"
                    hr_k = f"hit_rate_{h}d_pct"
                    ar_k = f"avg_ret_{h}d_pct"
                    ex_k = f"avg_excess_{h}d_pct"
                    ev = row.get(ev_k)
                    if isinstance(ev, bool) or not isinstance(ev, int) or ev < 0:
                        errors.append(f"[signal_performance.json] by_score.{b}.{ev_k}는 0 이상 정수여야 합니다.")
                        continue
                    for rk in (hr_k, ar_k):
                        if rk not in row or not _is_num_or_null(row.get(rk)):
                            errors.append(f"[signal_performance.json] by_score.{b}.{rk}는 숫자 또는 null이어야 합니다.")
                    if ex_k in row and not _is_num_or_null(row.get(ex_k)):
                        errors.append(f"[signal_performance.json] by_score.{b}.{ex_k}는 숫자 또는 null이어야 합니다.")
                    if ev < min_n and (row.get(hr_k) is not None or row.get(ar_k) is not None):
                        errors.append(f"[signal_performance.json] by_score.{b} {h}d 표본 부족({ev}<{min_n})은 null이어야 합니다.")

    if "by_ticker" in doc and doc["by_ticker"] is not None:
        bt = doc["by_ticker"]
        if not isinstance(bt, dict):
            errors.append("[signal_performance.json] by_ticker는 dict여야 합니다.")
        else:
            if len(bt) > 40:
                errors.append(f"[signal_performance.json] by_ticker 길이 초과: {len(bt)} > 40")
            for tk, row in bt.items():
                label = f"[signal_performance.json] by_ticker.{tk}"
                if not isinstance(row, dict):
                    errors.append(f"{label}는 dict여야 합니다.")
                    continue
                if not isinstance(row.get("name"), str) or not row["name"]:
                    errors.append(f"{label}.name 누락")
                if not isinstance(row.get("market"), str) or not row["market"]:
                    errors.append(f"{label}.market 누락")
                for ik in ("count", "evaluated_5d"):
                    v = row.get(ik)
                    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                        errors.append(f"{label}.{ik}는 0 이상 정수여야 합니다.")
                for nk in ("hit_rate_5d_pct", "avg_ret_5d_pct"):
                    if nk not in row or not _is_num_or_null(row.get(nk)):
                        errors.append(f"{label}.{nk}는 숫자 또는 null이어야 합니다.")
                grade = row.get("grade")
                if grade not in ("A", "B", "C", None):
                    errors.append(f"{label}.grade는 A/B/C/null 중 하나여야 합니다.")
                ev5 = row.get("evaluated_5d")
                if isinstance(ev5, int) and not isinstance(ev5, bool) and ev5 < min_n:
                    if row.get("hit_rate_5d_pct") is not None or row.get("avg_ret_5d_pct") is not None or grade is not None:
                        errors.append(f"{label} 표본 부족({ev5}<{min_n})은 비율·grade가 null이어야 합니다.")


def _validate_risk(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[risk.json] schema는 1이어야 합니다.")

    totals = doc.get("totals")
    stock_pct_val: float | None = None
    if not isinstance(totals, dict):
        errors.append("[risk.json] totals는 dict여야 합니다.")
    else:
        for k in ("sim_total_krw", "cash_krw", "usdkrw"):
            if not _is_num_or_null(totals.get(k)):
                errors.append(f"[risk.json] totals.{k}는 숫자 또는 null이어야 합니다.")
        cp = totals.get("cash_pct")
        sp = totals.get("stock_pct")
        if isinstance(cp, bool) or not isinstance(cp, (int, float)):
            errors.append("[risk.json] totals.cash_pct는 숫자여야 합니다.")
        if isinstance(sp, bool) or not isinstance(sp, (int, float)):
            errors.append("[risk.json] totals.stock_pct는 숫자여야 합니다.")
        if (
            not isinstance(cp, bool) and isinstance(cp, (int, float))
            and not isinstance(sp, bool) and isinstance(sp, (int, float))
        ):
            stock_pct_val = float(sp)
            if abs((float(cp) + float(sp)) - 100.0) > 0.5:
                errors.append(f"[risk.json] totals.cash_pct + stock_pct 합 오류: {cp} + {sp} != 100(±0.5)")

    exposure = doc.get("exposure")
    if not isinstance(exposure, dict):
        errors.append("[risk.json] exposure는 dict여야 합니다.")
    else:
        if not _is_num_or_null(exposure.get("hhi_sector")):
            errors.append("[risk.json] exposure.hhi_sector는 숫자 또는 null이어야 합니다.")
        for key in ("by_market", "by_currency", "by_sector"):
            bucket = exposure.get(key)
            if not isinstance(bucket, dict):
                errors.append(f"[risk.json] exposure.{key}는 dict여야 합니다.")
                continue
            vals_ok = True
            total_b = 0.0
            for bk, bv in bucket.items():
                if isinstance(bv, bool) or not isinstance(bv, (int, float)):
                    errors.append(f"[risk.json] exposure.{key}.{bk}는 숫자여야 합니다.")
                    vals_ok = False
                else:
                    total_b += float(bv)
            if vals_ok:
                must_sum = (key == "by_currency") or bool(bucket) or (stock_pct_val is not None and stock_pct_val > 0)
                if must_sum and abs(total_b - 100.0) > 0.5:
                    errors.append(f"[risk.json] exposure.{key} 합 오류: {total_b:.2f} != 100(±0.5)")

    warnings = doc.get("warnings")
    if not isinstance(warnings, list):
        errors.append("[risk.json] warnings는 list여야 합니다.")
    elif len(warnings) > 5:
        errors.append(f"[risk.json] warnings 개수 초과: {len(warnings)} > 5")

    vol = doc.get("volatility")
    if not isinstance(vol, dict):
        errors.append("[risk.json] volatility는 dict여야 합니다.")
    else:
        if not _is_num_or_null(vol.get("portfolio_annual_pct")):
            errors.append("[risk.json] volatility.portfolio_annual_pct는 숫자 또는 null이어야 합니다.")
        vpos = vol.get("positions")
        if not isinstance(vpos, dict):
            errors.append("[risk.json] volatility.positions는 dict여야 합니다.")
        else:
            for tk, vv in vpos.items():
                if not _is_num_or_null(vv):
                    errors.append(f"[risk.json] volatility.positions.{tk}는 숫자 또는 null이어야 합니다.")

    corrs = doc.get("correlations")
    if not isinstance(corrs, list):
        errors.append("[risk.json] correlations는 list여야 합니다.")
    else:
        for i, c in enumerate(corrs):
            if not isinstance(c, dict) or not _is_num_or_null(c.get("rho")):
                errors.append(f"[risk.json] correlations[{i}].rho는 숫자 또는 null이어야 합니다.")

    rb = doc.get("risk_budget")
    if not isinstance(rb, dict):
        errors.append("[risk.json] risk_budget은 dict여야 합니다.")
    else:
        for k in ("budget_pct", "budget_krw"):
            if not _is_num_or_null(rb.get(k)):
                errors.append(f"[risk.json] risk_budget.{k}는 숫자 또는 null이어야 합니다.")
        rb_pos = rb.get("positions")
        if not isinstance(rb_pos, list):
            errors.append("[risk.json] risk_budget.positions는 list여야 합니다.")
        else:
            for i, p in enumerate(rb_pos):
                if not isinstance(p, dict):
                    errors.append(f"[risk.json] risk_budget.positions[{i}]는 dict여야 합니다.")
                    continue
                for nk in ("stop_price", "stop_distance_pct", "allowed_shares", "shares", "diff_shares"):
                    if nk in p and not _is_num_or_null(p.get(nk)):
                        errors.append(f"[risk.json] risk_budget.positions[{i}].{nk}는 숫자 또는 null이어야 합니다.")

    rebalance = doc.get("rebalance")
    if not isinstance(rebalance, list):
        errors.append("[risk.json] rebalance는 list여야 합니다.")
    else:
        if len(rebalance) > 3:
            errors.append(f"[risk.json] rebalance 개수 초과: {len(rebalance)} > 3")
        for i, item in enumerate(rebalance):
            if not isinstance(item, dict):
                errors.append(f"[risk.json] rebalance[{i}]는 dict여야 합니다.")
                continue
            for nk in ("current_pct", "target_pct", "delta_krw"):
                if not _is_num_or_null(item.get(nk)):
                    errors.append(f"[risk.json] rebalance[{i}].{nk}는 숫자 또는 null이어야 합니다.")

    slines = doc.get("summary_lines")
    if not isinstance(slines, list) or len(slines) != 3 or not all(isinstance(s, str) and s.strip() for s in slines):
        errors.append("[risk.json] summary_lines는 비어있지 않은 문자열 3개 리스트여야 합니다.")


def _validate_montecarlo(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[montecarlo.json] schema는 1이어야 합니다.")
    if doc.get("horizon_days") != 20:
        errors.append(f"[montecarlo.json] horizon_days는 20이어야 합니다: {doc.get('horizon_days')!r}")
    if doc.get("n_paths") != 10000:
        errors.append(f"[montecarlo.json] n_paths는 10000이어야 합니다: {doc.get('n_paths')!r}")
    if doc.get("lookback_days") != 60:
        errors.append(f"[montecarlo.json] lookback_days는 60이어야 합니다: {doc.get('lookback_days')!r}")
    disc = doc.get("disclaimer")
    if not isinstance(disc, str) or not disc.strip():
        errors.append("[montecarlo.json] disclaimer는 비어있지 않은 문자열이어야 합니다.")

    items = doc.get("items")
    if not isinstance(items, dict):
        errors.append("[montecarlo.json] items는 dict여야 합니다.")
        return
    if len(items) > 25:
        errors.append(f"[montecarlo.json] items 개수 초과: {len(items)} > 25")

    allowed_bases = ("entry_plan", "watchlist_tp", "sim_strategy", None)
    for tk, row in items.items():
        label = f"[montecarlo.json] items.{tk}"
        if not isinstance(row, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        if row.get("ticker") != tk:
            errors.append(f"{label}.ticker 불일치: {row.get('ticker')!r} != {tk!r}")

        probs: list[float] = []
        probs_valid = True
        for pk in ("target_hit_prob", "stop_hit_prob", "neither_prob"):
            pv = row.get(pk)
            if pv is None:
                probs_valid = False
            elif isinstance(pv, bool) or not isinstance(pv, (int, float)) or not (0.0 <= float(pv) <= 100.0):
                errors.append(f"{label}.{pk}는 0~100 숫자 또는 null이어야 합니다: {pv!r}")
                probs_valid = False
            else:
                probs.append(float(pv))
        if probs_valid and len(probs) == 3:
            total_p = sum(probs)
            if abs(total_p - 100.0) > 0.5:
                errors.append(f"{label} 확률 합 오류: {total_p:.2f} != 100(±0.5)")

        for pos_k in ("price", "target", "stop"):
            v = row.get(pos_k)
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) <= 0):
                errors.append(f"{label}.{pos_k}는 양수 또는 null이어야 합니다: {v!r}")

        tp = row.get("target_pct")
        if tp is not None and (isinstance(tp, bool) or not isinstance(tp, (int, float)) or float(tp) <= 0):
            errors.append(f"{label}.target_pct는 양수(>0) 또는 null이어야 합니다: {tp!r}")
        sp = row.get("stop_pct")
        if sp is not None and (isinstance(sp, bool) or not isinstance(sp, (int, float)) or float(sp) >= 0):
            errors.append(f"{label}.stop_pct는 음수(<0) 또는 null이어야 합니다: {sp!r}")

        var95 = row.get("var_95_20d_pct")
        if var95 is not None and (isinstance(var95, bool) or not isinstance(var95, (int, float)) or float(var95) > 0):
            errors.append(f"{label}.var_95_20d_pct는 0 이하 또는 null이어야 합니다: {var95!r}")

        for dk in ("median_20d_pct", "p10_20d_pct", "p90_20d_pct"):
            if not _is_num_or_null(row.get(dk)):
                errors.append(f"{label}.{dk}는 숫자 또는 null이어야 합니다.")
        p10, med, p90 = row.get("p10_20d_pct"), row.get("median_20d_pct"), row.get("p90_20d_pct")
        if (
            isinstance(p10, (int, float)) and not isinstance(p10, bool)
            and isinstance(med, (int, float)) and not isinstance(med, bool)
            and isinstance(p90, (int, float)) and not isinstance(p90, bool)
        ):
            if not (float(p10) <= float(med) <= float(p90)):
                errors.append(f"{label} 분위 순서 오류: p10={p10}, median={med}, p90={p90}")

        if row.get("basis") not in allowed_bases:
            errors.append(f"{label}.basis 허용값 오류: {row.get('basis')!r}")
        reason = row.get("reason")
        if reason is not None and not isinstance(reason, str):
            errors.append(f"{label}.reason은 문자열 또는 null이어야 합니다.")


def _validate_ai_debate(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[ai_debate.json] schema는 1이어야 합니다.")
    kst_date = doc.get("kst_date")
    if not isinstance(kst_date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", kst_date):
        errors.append(f"[ai_debate.json] kst_date 형식 오류(YYYY-MM-DD): {kst_date!r}")
    disc = doc.get("disclaimer")
    if not isinstance(disc, str) or not disc.strip():
        errors.append("[ai_debate.json] disclaimer는 비어있지 않은 문자열이어야 합니다.")

    items = doc.get("items")
    if not isinstance(items, list):
        errors.append("[ai_debate.json] items는 list여야 합니다.")
        return
    if len(items) > 3:
        errors.append(f"[ai_debate.json] items 개수 초과: {len(items)} > 3")

    seen_tickers: set[str] = set()
    for i, item in enumerate(items):
        label = f"[ai_debate.json] items[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        tk = item.get("ticker")
        if not isinstance(tk, str) or not tk.strip():
            errors.append(f"{label}.ticker 누락")
        else:
            if tk in seen_tickers:
                errors.append(f"{label}.ticker 중복: {tk}")
            seen_tickers.add(tk)
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            errors.append(f"{label}.name 누락")

        for pk in ("bull", "bear", "risk"):
            txt = item.get(pk)
            if not isinstance(txt, str) or not txt.strip():
                errors.append(f"{label}.{pk}는 비어있지 않은 문자열이어야 합니다.")
            elif len(txt) > 400:
                errors.append(f"{label}.{pk} 길이 초과: {len(txt)} > 400")

        if "blind_score" in item and item["blind_score"] is not None:
            bs = item["blind_score"]
            if isinstance(bs, bool) or not isinstance(bs, (int, float)) or not (0.0 <= float(bs) <= 10.0):
                errors.append(f"{label}.blind_score는 0.0~10.0 숫자여야 합니다: {bs!r}")

        if item.get("stance") not in ("buy", "watch", "reduce"):
            errors.append(f"{label}.stance 허용값 오류: {item.get('stance')!r}")
        if item.get("source") not in ("llm", "rule"):
            errors.append(f"{label}.source 허용값 오류: {item.get('source')!r}")


def _validate_rsi2_signals(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[rsi2_signals.json] schema는 1이어야 합니다.")

    params = doc.get("params")
    if not isinstance(params, dict):
        errors.append("[rsi2_signals.json] params는 dict여야 합니다.")
    else:
        if params.get("trend_ma") != 200:
            errors.append(f"[rsi2_signals.json] params.trend_ma는 200이어야 합니다: {params.get('trend_ma')!r}")
        if params.get("rsi_period") != 2:
            errors.append(f"[rsi2_signals.json] params.rsi_period는 2여야 합니다: {params.get('rsi_period')!r}")
        if params.get("rsi_entry_max") != 10.0:
            errors.append(f"[rsi2_signals.json] params.rsi_entry_max는 10.0이어야 합니다: {params.get('rsi_entry_max')!r}")
        if params.get("exit_ma") != 5:
            errors.append(f"[rsi2_signals.json] params.exit_ma는 5여야 합니다: {params.get('exit_ma')!r}")

    disc = doc.get("disclaimer")
    if not isinstance(disc, str) or not disc.strip():
        errors.append("[rsi2_signals.json] disclaimer는 비어있지 않은 문자열이어야 합니다.")

    items = doc.get("items")
    if not isinstance(items, dict):
        errors.append("[rsi2_signals.json] items는 dict여야 합니다.")
        return
    if len(items) > 60:
        errors.append(f"[rsi2_signals.json] items 개수 초과: {len(items)} > 60")

    allowed_states = ("signal", "near", "in_trend", "below_ma200", "insufficient")
    for tk, row in items.items():
        label = f"[rsi2_signals.json] items.{tk}"
        if not isinstance(row, dict):
            errors.append(f"{label}는 dict여야 합니다.")
            continue
        if row.get("ticker") != tk:
            errors.append(f"{label}.ticker 불일치: {row.get('ticker')!r} != {tk!r}")
        if row.get("state") not in allowed_states:
            errors.append(f"{label}.state 허용값 오류: {row.get('state')!r}")
        rsi2 = row.get("rsi2")
        if rsi2 is not None and (isinstance(rsi2, bool) or not isinstance(rsi2, (int, float)) or not (0.0 <= float(rsi2) <= 100.0)):
            errors.append(f"{label}.rsi2는 0~100 숫자 또는 null이어야 합니다: {rsi2!r}")
        for pos_k in ("ma200", "ma5", "price"):
            v = row.get(pos_k)
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) <= 0):
                errors.append(f"{label}.{pos_k}는 양수 또는 null이어야 합니다: {v!r}")

    sigs = doc.get("signals")
    if not isinstance(sigs, list):
        errors.append("[rsi2_signals.json] signals는 list여야 합니다.")
    else:
        for tk in sigs:
            if tk not in items:
                errors.append(f"[rsi2_signals.json] signals 항목이 items에 없습니다: {tk!r}")
            elif isinstance(items[tk], dict) and items[tk].get("state") != "signal":
                errors.append(f"[rsi2_signals.json] signals 항목의 state가 signal이 아닙니다: {tk!r} ({items[tk].get('state')!r})")

    summary = doc.get("summary")
    if not isinstance(summary, dict):
        errors.append("[rsi2_signals.json] summary는 dict여야 합니다.")
    elif isinstance(sigs, list):
        sc = summary.get("signal_count")
        if isinstance(sc, bool) or not isinstance(sc, int) or sc != len(sigs):
            errors.append(f"[rsi2_signals.json] summary.signal_count({sc!r}) != len(signals)({len(sigs)})")


def _validate_rsi2_backtest(doc: dict, errors: list[str]) -> None:
    if doc.get("schema") != 1:
        errors.append("[rsi2_backtest.json] schema는 1이어야 합니다.")

    window = doc.get("window")
    if not isinstance(window, dict):
        errors.append("[rsi2_backtest.json] window는 dict여야 합니다.")
    else:
        yrs = window.get("years")
        if isinstance(yrs, bool) or not isinstance(yrs, (int, float)) or float(yrs) <= 0:
            errors.append(f"[rsi2_backtest.json] window.years는 양수여야 합니다: {yrs!r}")

    params = doc.get("params")
    if not isinstance(params, dict):
        errors.append("[rsi2_backtest.json] params는 dict여야 합니다.")
    else:
        if params.get("entry") not in ("open_next", "close"):
            errors.append(f"[rsi2_backtest.json] params.entry 허용값 오류: {params.get('entry')!r}")

    res = doc.get("result")
    if not isinstance(res, dict):
        errors.append("[rsi2_backtest.json] result는 dict여야 합니다.")
    else:
        trades = res.get("trades")
        if isinstance(trades, bool) or not isinstance(trades, int) or trades < 0:
            errors.append(f"[rsi2_backtest.json] result.trades는 0 이상 정수여야 합니다: {trades!r}")
        wr = res.get("win_rate_pct")
        if isinstance(wr, bool) or not isinstance(wr, (int, float)) or not (0.0 <= float(wr) <= 100.0):
            errors.append(f"[rsi2_backtest.json] result.win_rate_pct는 0~100 숫자여야 합니다: {wr!r}")
        if res.get("confidence") not in ("낮음", "보통", "높음"):
            errors.append(f"[rsi2_backtest.json] result.confidence 허용값 오류: {res.get('confidence')!r}")
        er = res.get("exit_reasons")
        if not isinstance(er, dict):
            errors.append("[rsi2_backtest.json] result.exit_reasons는 dict여야 합니다.")
        else:
            vals: list[float] = []
            er_ok = True
            for ek in ("ma5_pct", "stop_pct", "max_hold_pct"):
                ev = er.get(ek)
                if isinstance(ev, bool) or not isinstance(ev, (int, float)) or not (0.0 <= float(ev) <= 100.0):
                    errors.append(f"[rsi2_backtest.json] result.exit_reasons.{ek}는 0~100 숫자여야 합니다: {ev!r}")
                    er_ok = False
                else:
                    vals.append(float(ev))
            if er_ok and isinstance(trades, int) and not isinstance(trades, bool) and trades > 0:
                total_er = sum(vals)
                if abs(total_er - 100.0) > 0.5:
                    errors.append(f"[rsi2_backtest.json] result.exit_reasons 합 오류: {total_er:.2f} != 100(±0.5)")

    by_year = doc.get("by_year")
    if not isinstance(by_year, dict):
        errors.append("[rsi2_backtest.json] by_year는 dict여야 합니다.")
    else:
        for yk in by_year.keys():
            if not isinstance(yk, str) or not re.fullmatch(r"\d{4}", yk):
                errors.append(f"[rsi2_backtest.json] by_year 키는 YYYY 형식이어야 합니다: {yk!r}")

    caveats = doc.get("caveats")
    if not isinstance(caveats, list) or len(caveats) < 3 or not all(isinstance(c, str) and c.strip() for c in caveats):
        errors.append("[rsi2_backtest.json] caveats는 비어있지 않은 문자열 3개 이상이어야 합니다.")
    elif not any("생존편향" in c for c in caveats):
        errors.append("[rsi2_backtest.json] caveats에 '생존편향' 문구가 포함되어야 합니다.")

    by_ticker = doc.get("by_ticker")
    if not isinstance(by_ticker, dict):
        errors.append("[rsi2_backtest.json] by_ticker는 dict여야 합니다.")
    elif len(by_ticker) > 40:
        errors.append(f"[rsi2_backtest.json] by_ticker 개수 초과: {len(by_ticker)} > 40")

    disc = doc.get("disclaimer")
    if not isinstance(disc, str) or not disc.strip():
        errors.append("[rsi2_backtest.json] disclaimer는 비어있지 않은 문자열이어야 합니다.")


def _validate_future_2035(doc: dict, errors: list[str]) -> None:
    """future_2035.json — 「미래 산업 2035」 필터 페이로드(활성 24 + 대기 1 · JPY 활성 목록 금지)."""
    if doc.get("schema") != 1:
        errors.append("[future_2035.json] schema는 1이어야 합니다.")
    if doc.get("theme") != "future_2035":
        errors.append("[future_2035.json] theme은 future_2035여야 합니다.")
    counts = doc.get("counts")
    if not isinstance(counts, dict):
        errors.append("[future_2035.json] counts 누락")
        counts = {}
    tickers = doc.get("tickers")
    pending = doc.get("pending")
    if not isinstance(tickers, list) or not tickers:
        errors.append("[future_2035.json] tickers는 비어 있지 않은 배열이어야 합니다.")
        tickers = []
    if not isinstance(pending, list):
        errors.append("[future_2035.json] pending은 배열이어야 합니다.")
        pending = []

    total = counts.get("total")
    active_n = counts.get("active")
    pending_n = counts.get("pending")
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (total, active_n, pending_n)):
        errors.append("[future_2035.json] counts.total/active/pending은 정수여야 합니다.")
    else:
        if active_n != len(tickers):
            errors.append(f"[future_2035.json] counts.active({active_n}) != tickers({len(tickers)})")
        if pending_n != len(pending):
            errors.append(f"[future_2035.json] counts.pending({pending_n}) != pending({len(pending)})")
        if total != active_n + pending_n:
            errors.append(f"[future_2035.json] counts.total({total}) != active+pending({active_n + pending_n})")
    if "by_market" in counts and not isinstance(counts["by_market"], dict):
        errors.append("[future_2035.json] counts.by_market은 dict여야 합니다.")

    seen: set[str] = set()
    for i, t in enumerate(tickers):
        if not isinstance(t, dict):
            errors.append(f"[future_2035.json] tickers[{i}]는 dict여야 합니다.")
            continue
        for key in ("symbol", "code", "name_ko", "market", "currency"):
            v = t.get(key)
            if not isinstance(v, str) or not v.strip():
                errors.append(f"[future_2035.json] tickers[{i}].{key} 누락")
        if t.get("market") == "JP" or t.get("currency") == "JPY":
            errors.append(f"[future_2035.json] 활성 목록에 일본(JPY) 종목이 포함되면 안 됩니다: {t.get('symbol')}")
        if t.get("currency") not in ("KRW", "USD"):
            errors.append(f"[future_2035.json] tickers[{i}].currency는 KRW/USD여야 합니다: {t.get('currency')}")
        sym = str(t.get("symbol"))
        if sym in seen:
            errors.append(f"[future_2035.json] 중복 ticker: {sym}")
        seen.add(sym)

    for i, p in enumerate(pending):
        if not isinstance(p, dict):
            errors.append(f"[future_2035.json] pending[{i}]는 dict여야 합니다.")
            continue
        if not isinstance(p.get("symbol"), str) or not p["symbol"].strip():
            errors.append(f"[future_2035.json] pending[{i}].symbol 누락")
        if p.get("currency") != "JPY":
            errors.append(f"[future_2035.json] pending[{i}].currency는 JPY여야 합니다.")
        if p.get("symbol") in seen:
            errors.append(f"[future_2035.json] pending 종목이 tickers에도 있습니다: {p.get('symbol')}")

    note = doc.get("note")
    if not isinstance(note, str) or not note.strip():
        errors.append("[future_2035.json] note 누락")


def validate_directory(data_dir: Path, max_kb: int = 250, watchlist_path: Path = Path("watchlist.json")) -> list[str]:
    errors: list[str] = []
    max_bytes = max_kb * 1024

    if not data_dir.exists() or not data_dir.is_dir():
        return [f"디렉터리가 존재하지 않습니다: {data_dir}"]

    # 필수 파일 존재 확인
    for fname in REQUIRED_FILES:
        if not (data_dir / fname).exists():
            errors.append(f"필수 파일 누락: {data_dir / fname}")

    # 디렉터리 내 모든 JSON 파일 검증 (L2 금지 키, 크기, NaN 차단)
    loaded: dict[str, dict] = {}
    for jpath in sorted(data_dir.glob("*.json")):
        size = jpath.stat().st_size
        if size > max_bytes:
            errors.append(f"[{jpath.name}] 파일 크기 초과: {size / 1024:.1f}KB > {max_kb}KB")
        try:
            raw = jpath.read_text(encoding="utf-8")
            doc = json.loads(raw, parse_constant=_reject_nonstandard_json_constant)
        except Exception as e:
            errors.append(f"[{jpath.name}] JSON 파싱 실패: {e}")
            continue
        if not isinstance(doc, dict):
            errors.append(f"[{jpath.name}] 최상위 구조는 JSON 객체(dict)여야 합니다.")
            continue
        _check_recursive(doc, jpath.name, "", errors)
        loaded[jpath.name] = doc

    # 지연 로딩 파일(detail/·charts/·bt/) — 작은 파일이어야 하고 JSON이어야 한다
    for sub in ("detail", "charts", "bt"):
        subdir = data_dir / sub
        if not subdir.is_dir():
            continue
        for jpath in sorted(subdir.glob("*.json")):
            size = jpath.stat().st_size
            if size > 64 * 1024:
                errors.append(f"[{sub}/{jpath.name}] 파일 크기 초과: {size / 1024:.1f}KB > 64KB")
            try:
                json.loads(jpath.read_text(encoding="utf-8"), parse_constant=_reject_nonstandard_json_constant)
            except Exception as e:  # noqa: BLE001
                errors.append(f"[{sub}/{jpath.name}] JSON 파싱 실패: {e}")

    if "meta.json" in loaded:
        _validate_meta(loaded["meta.json"], errors)
    if "signals.json" in loaded:
        _validate_signals(loaded["signals.json"], watchlist_path, errors)
    if "market.json" in loaded:
        _validate_market(loaded["market.json"], errors)
    if "charts.json" in loaded:
        _validate_charts(loaded["charts.json"], errors)
    if "sim.json" in loaded:
        _validate_sim(loaded["sim.json"], errors)
    if "networth_public.json" in loaded:
        nw = loaded["networth_public.json"]
        if nw.get("show_amounts") is not False:
            errors.append("[networth_public.json] show_amounts는 반드시 false여야 합니다.")
        if not isinstance(nw.get("readiness_pct"), (int, float)):
            errors.append("[networth_public.json] readiness_pct는 숫자여야 합니다.")
    if "stock_ai_briefs.json" in loaded:
        _validate_stock_ai_briefs(loaded["stock_ai_briefs.json"], errors)
    if "investor_flow.json" in loaded:
        _validate_investor_flow(loaded["investor_flow.json"], errors)
    if "dart_disclosures.json" in loaded:
        _validate_dart_disclosures(loaded["dart_disclosures.json"], errors)
    if "macro.json" in loaded:
        _validate_macro(loaded["macro.json"], errors)
    if "alerts_events.json" in loaded:
        _validate_alerts_events(loaded["alerts_events.json"], errors)
    if "sim_history.json" in loaded:
        _validate_sim_history(loaded["sim_history.json"], errors)
    if "backtest_strategies.json" in loaded:
        _validate_backtest_strategies(loaded["backtest_strategies.json"], errors)
    if "signal_performance.json" in loaded:
        _validate_signal_performance(loaded["signal_performance.json"], errors)
    if "buyline_backtest.json" in loaded:
        bl_size = (data_dir / "buyline_backtest.json").stat().st_size
        if bl_size > 120 * 1024:
            errors.append(f"[buyline_backtest.json] 파일 크기 초과: {bl_size / 1024:.1f}KB > 120KB")
        _validate_buyline_backtest(loaded["buyline_backtest.json"], errors)
    if "sim_journal.json" in loaded:
        _validate_sim_journal(loaded["sim_journal.json"], errors)
    if "risk.json" in loaded:
        rk_size = (data_dir / "risk.json").stat().st_size
        if rk_size > 40 * 1024:
            errors.append(f"[risk.json] 파일 크기 초과: {rk_size / 1024:.1f}KB > 40KB")
        _validate_risk(loaded["risk.json"], errors)
    if "montecarlo.json" in loaded:
        mc_size = (data_dir / "montecarlo.json").stat().st_size
        if mc_size > 40 * 1024:
            errors.append(f"[montecarlo.json] 파일 크기 초과: {mc_size / 1024:.1f}KB > 40KB")
        _validate_montecarlo(loaded["montecarlo.json"], errors)
        if "meta.json" in loaded:
            mfiles = loaded["meta.json"].get("files")
            if not isinstance(mfiles, list) or "montecarlo.json" not in mfiles:
                errors.append("[meta.json] files[]에 montecarlo.json 누락")
    if "ai_debate.json" in loaded:
        ad_size = (data_dir / "ai_debate.json").stat().st_size
        if ad_size > 40 * 1024:
            errors.append(f"[ai_debate.json] 파일 크기 초과: {ad_size / 1024:.1f}KB > 40KB")
        _validate_ai_debate(loaded["ai_debate.json"], errors)
        if "meta.json" in loaded:
            mfiles = loaded["meta.json"].get("files")
            if not isinstance(mfiles, list) or "ai_debate.json" not in mfiles:
                errors.append("[meta.json] files[]에 ai_debate.json 누락")
    if "rsi2_signals.json" in loaded:
        r2_size = (data_dir / "rsi2_signals.json").stat().st_size
        if r2_size > 20 * 1024:
            errors.append(f"[rsi2_signals.json] 파일 크기 초과: {r2_size / 1024:.1f}KB > 20KB")
        _validate_rsi2_signals(loaded["rsi2_signals.json"], errors)
        if "meta.json" in loaded:
            mfiles = loaded["meta.json"].get("files")
            if not isinstance(mfiles, list) or "rsi2_signals.json" not in mfiles:
                errors.append("[meta.json] files[]에 rsi2_signals.json 누락")
    if "rsi2_backtest.json" in loaded:
        r2b_size = (data_dir / "rsi2_backtest.json").stat().st_size
        if r2b_size > 40 * 1024:
            errors.append(f"[rsi2_backtest.json] 파일 크기 초과: {r2b_size / 1024:.1f}KB > 40KB")
        _validate_rsi2_backtest(loaded["rsi2_backtest.json"], errors)
        if "meta.json" in loaded:
            mfiles = loaded["meta.json"].get("files")
            if not isinstance(mfiles, list) or "rsi2_backtest.json" not in mfiles:
                errors.append("[meta.json] files[]에 rsi2_backtest.json 누락")
    if "future_2035.json" in loaded:
        _validate_future_2035(loaded["future_2035.json"], errors)
        if "meta.json" in loaded:
            mfiles = loaded["meta.json"].get("files")
            if not isinstance(mfiles, list) or "future_2035.json" not in mfiles:
                errors.append("[meta.json] files[]에 future_2035.json 누락")

    return errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate generated public snapshot JSON files.")
    parser.add_argument("--dir", default="docs/data", help="검증 대상 디렉터리 (기본: docs/data)")
    parser.add_argument("--max-kb", type=int, default=250, help="파일당 최대 크기 KB (기본: 250 — 221종목 유니버스 signals.json 약 211KB 수용)")
    parser.add_argument("--watchlist", default="watchlist.json", help="watchlist.json 경로")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    errors = validate_directory(
        data_dir=Path(args.dir),
        max_kb=args.max_kb,
        watchlist_path=Path(args.watchlist),
    )
    if errors:
        print(f"VALIDATION FAILED ({len(errors)}건):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"VALIDATION PASSED: {args.dir} ({len(REQUIRED_FILES)}개 핵심 스냅샷 정상, L2 누출 없음)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
