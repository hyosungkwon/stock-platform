#!/usr/bin/env python3
"""평일 09:15 KST watchlist 매수선(-0.5/-1.0 ATR) 자동 재세팅. 실거래 없음.

- 현재가: 네이버 금융 실시간 API 우선(1회 재시도) → 실패 시 yfinance 폴백
- ATR: docs/data/signals.json `daily.snapshot.atr_ratio`(당일·90분 이내만) → 오래됐거나 없으면 OHLCV ATR14
- 계산: buy1 = floor_tick(price × (1 − max(0.5×ATR, 1.2%))), buy2 = price × (1 − max(1.0×ATR, 2.5%))
- 가드: 시초 +2% 갭상승(chase_guard)이면 buy1 상향 금지 / 불변식 위반 종목은 skipped(기존 값 보존)
- 안전장치: 휴장일 exit 0 무쓰기, 실패 30% 초과 exit 1 무쓰기, --dry-run 무쓰기
- 스키마: watchlist 항목의 기존 키·순서·미수정 필드(tp_pct·sl_pct·surgePct·dropPct 등)는 그대로 보존
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
GAP_GUARD_PCT = float(os.environ.get("GAP_GUARD_PCT", "2.0"))
FAIL_RATIO_LIMIT = 0.30
ATR_MAX_AGE_MIN = 90
HOLIDAYS_PATH = ROOT / "config" / "krx_holidays.json"
NAVER_URL = "https://polling.finance.naver.com/api/realtime/domestic/stock/{code}"

sys.path.insert(0, str(ROOT))
try:
    from scripts.backtest_strategies import krx_tick_size, floor_tick_price
except Exception:  # 단독 실행 폴백 (KRX 2023 호가)
    def krx_tick_size(p: float) -> int:
        for lim, tick in [(2_000, 1), (5_000, 5), (20_000, 10), (50_000, 50), (200_000, 100), (500_000, 500)]:
            if p < lim:
                return tick
        return 1_000

    def floor_tick_price(p: float) -> int:
        t = krx_tick_size(p)
        return int(p // t * t)


def _num(val) -> float:
    """'1,234' · '-9,000' 같은 네이버 문자열 숫자를 float로."""
    return float(str(val).replace(",", "").strip())


def compute_buyline(price: float, atr_ratio: float) -> tuple[int, int]:
    """1차(-0.5 ATR, 하한 -1.2%) · 2차(-1.0 ATR, 하한 -2.5%) 매수선을 호가 단위로 내림."""
    buy1 = floor_tick_price(price * (1 - max(0.5 * atr_ratio, 0.012)))
    buy2 = floor_tick_price(price * (1 - max(1.0 * atr_ratio, 0.025)))
    return int(buy1), int(buy2)


def valid(price: float, buy1: int, buy2: int) -> bool:
    """불변식: buy2 < buy1 < price, buy1 >= price×0.90, 양수, 호가 단위."""
    if not (price > 0 and 0 < buy2 < buy1 < price and buy1 >= price * 0.90):
        return False
    try:
        return buy1 % krx_tick_size(buy1) == 0 and buy2 % krx_tick_size(buy2) == 0
    except Exception:
        return True


def apply_updates(doc, quotes, now=None, gap_guard_pct=None):
    """quotes: {code: {price, atr_ratio, gap_open_pct, source}} -> (new_doc, log, changed)"""
    now = now or datetime.now(KST)
    guard_pct = GAP_GUARD_PCT if gap_guard_pct is None else gap_guard_pct
    items, rows, changed = [], [], False
    for it in doc["watchlist"]:
        q = quotes.get(it["code"]) or {}
        before = {"buy1": it.get("buy1"), "buy2": it.get("buy2")}
        gap = q.get("gap_open_pct")
        chase = gap is not None and gap >= guard_pct
        row = {
            "code": it["code"], "name": it.get("name"), "price": q.get("price"),
            "atr_ratio": q.get("atr_ratio"), "gap_open_pct": gap, "source": q.get("source"),
            "chase_guard": chase, "before": before, "after": dict(before),
            "action": "held", "reason": "",
        }
        price, atr = q.get("price"), q.get("atr_ratio")
        if not price or price <= 0 or not atr or atr <= 0:
            row["reason"] = "price/atr missing"
            items.append(it)
            rows.append(row)
            continue
        buy1, buy2 = compute_buyline(price, atr)
        if chase and before.get("buy1") and buy1 > before["buy1"]:
            row.update(action="held", reason=f"chase_guard: gap {gap}% >= {guard_pct}% · buy1 상향 금지")
            items.append(it)
            rows.append(row)
            continue
        if not valid(price, buy1, buy2):
            row.update(action="skipped", reason="invariant violated")
            items.append(it)
            rows.append(row)
            continue
        new = dict(it)
        new["buy1"], new["buy2"] = buy1, buy2
        row["after"] = {"buy1": buy1, "buy2": buy2}
        row["action"] = "updated" if (buy1, buy2) != (before["buy1"], before["buy2"]) else "held"
        changed = changed or row["action"] == "updated"
        items.append(new)
        rows.append(row)
    new_doc = dict(doc)
    new_doc["watchlist"] = items
    if changed:
        new_doc["updated_at"] = now.strftime("%Y-%m-%dT%H:%M:%S+09:00")
    log = {
        "executed_at": now.isoformat(),
        "rows": rows,
        "summary": {a: sum(r["action"] == a for r in rows) for a in ("updated", "held", "skipped")},
    }
    return new_doc, log, changed


def fetch_naver(code: str) -> dict:
    """네이버 금융 실시간 시세. 응답 필드: closePrice·compareToPreviousClosePrice·openPrice(쉼표 포함 문자열)."""
    url = NAVER_URL.format(code=code)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.load(r)["datas"][0]
    price = _num(d["closePrice"])
    if price <= 0:
        raise ValueError("closePrice <= 0")
    prev = price - _num(d.get("compareToPreviousClosePrice") or 0)
    open_ = _num(d.get("openPrice") or price)
    gap = round((open_ / prev - 1) * 100, 2) if (prev > 0 and open_ > 0) else None
    if prev > 0 and abs(price / prev - 1) > 0.30:
        raise ValueError("price out of ±30% band")
    vol = _num(d.get("accumulatedTradingVolume") or 0)
    return {
        "price": price, "gap_open_pct": gap, "source": "naver",
        "volume": vol, "prev_close": prev,
    }


def load_atrs(signals_path, now, max_age_min: int = ATR_MAX_AGE_MIN):
    """signals.json generated_at이 당일(KST)·max_age_min 이내일 때만 code→atr_ratio 사용."""
    try:
        sig = json.loads(Path(signals_path).read_text(encoding="utf-8"))
        gen = datetime.fromisoformat(str(sig["generated_at"]).replace("Z", "+00:00"))
        if gen.tzinfo is None:
            gen = gen.replace(tzinfo=KST)
        gen_kst = gen.astimezone(KST)
        age = (now - gen_kst).total_seconds()
        if gen_kst.date() != now.date() or age > max_age_min * 60 or age < -300:
            return {}, sig.get("generated_at")
        out = {}
        for s in sig.get("signals", sig.get("items", [])):
            atr = ((s.get("daily") or {}).get("snapshot") or {}).get("atr_ratio")
            if not s.get("code") or atr is None:
                continue
            try:
                atr = float(atr)
            except (TypeError, ValueError):
                continue
            if atr > 0:
                out[str(s["code"])] = atr
        return out, sig.get("generated_at")
    except Exception:
        return {}, None


def atr_fallback(code: str):
    """signals.json을 못 쓸 때 yfinance 일봉 2년 + calculate_atr(14)로 atr_ratio 계산."""
    try:
        from core.market import fetch_ohlcv, resolve_ticker
        from utils.indicators import calculate_atr
        df = fetch_ohlcv(resolve_ticker(code), period="2y")
        if df is None or df.empty or "Close" not in df.columns:
            return None
        close = df["Close"].dropna().astype(float)
        if len(close) < 20:
            return None
        last = float(close.iloc[-1])
        atr = float(calculate_atr(close, 14))
        if last <= 0 or atr <= 0:
            return None
        return atr / last
    except Exception:
        return None


def is_holiday(now, holidays_path=None) -> bool:
    """주말 또는 config/krx_holidays.json(KRX 휴장일)에 해당하면 True."""
    if now.weekday() >= 5:
        return True
    p = Path(holidays_path) if holidays_path else HOLIDAYS_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        days = data.get("holidays", []) if isinstance(data, dict) else data
        return now.strftime("%Y-%m-%d") in {str(x) for x in days}
    except Exception:
        return False


def _market_not_open(quotes: dict, total: int) -> bool:
    """보조 판별: 전 종목 네이버 조회 성공 · 거래량 0 · 시초 = 전일 종가 → 휴장/장 미개시로 보류."""
    if total <= 0 or len(quotes) < total:
        return False
    naver = list(quotes.values())
    if any(q.get("source") != "naver" for q in naver):
        return False
    return all((q.get("volume") or 0) <= 0 and (q.get("gap_open_pct") == 0) for q in naver)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="평일 09:15 KST watchlist 매수선(-0.5/-1.0 ATR) 자동 재세팅")
    ap.add_argument("--watchlist", default="watchlist.json")
    ap.add_argument("--signals", default="docs/data/signals.json")
    ap.add_argument("--log", default="logs/buyline_auto")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    now = datetime.now(KST)
    if is_holiday(now):
        print("holiday: no write")
        return 0

    doc = json.loads(Path(a.watchlist).read_text(encoding="utf-8"))
    atrs, gen = load_atrs(a.signals, now)
    quotes, fails = {}, 0
    total = max(len(doc.get("watchlist", [])), 1)
    for it in doc["watchlist"]:
        code = it["code"]
        try:
            try:
                q = fetch_naver(code)
            except Exception:
                time.sleep(1)
                q = fetch_naver(code)
        except Exception:
            try:
                from core.market import fetch_batch_prices
                px = fetch_batch_prices([code]).get(code)
                if not px or px <= 0:
                    raise ValueError("no price")
                q = {"price": float(px), "gap_open_pct": None, "source": "yfinance"}
            except Exception:
                fails += 1
                continue
        q["atr_ratio"] = atrs.get(code)
        if not q["atr_ratio"]:
            q["atr_ratio"] = atr_fallback(code)
        if not q["atr_ratio"]:
            fails += 1
        quotes[code] = q
        time.sleep(0.2)

    if _market_not_open(quotes, len(doc.get("watchlist", []))):
        print("market not open (volume 0 · no gap): no write")
        return 0
    if fails / total > FAIL_RATIO_LIMIT:
        print(f"too many failures: {fails}/{total} — no write")
        return 1

    new_doc, log, changed = apply_updates(doc, quotes, now)
    log["signal_generated_at"] = gen
    log["sources"] = sorted({str(r.get("source")) for r in log["rows"] if r.get("source")}) or ["none"]
    for r in log["rows"]:
        print(r["code"], r["action"], r["before"], "->", r["after"], r["reason"])

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("| 종목 | 현재가 | ATR% | buy1 | buy2 | action | gap% | chase | 사유 |\n|---|---|---|---|---|---|---|---|---|\n")
            for r in log["rows"]:
                f.write(
                    f"| {r['name']} | {r['price']} | {round((r['atr_ratio'] or 0) * 100, 2)} "
                    f"| {r['before']['buy1']}→{r['after']['buy1']} | {r['before']['buy2']}→{r['after']['buy2']} "
                    f"| {r['action']} | {r['gap_open_pct']} | {r['chase_guard']} | {r['reason']} |\n"
                )

    print("SUMMARY", json.dumps(log["summary"], ensure_ascii=False))
    if a.dry_run or not changed:
        print("no write", "dry-run" if a.dry_run else "unchanged")
        return 0

    text = json.dumps(new_doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    wl_path = Path(a.watchlist)
    fd, tmp = tempfile.mkstemp(dir=str(wl_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, wl_path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    log_dir = Path(a.log)
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{now:%Y-%m-%d}.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
