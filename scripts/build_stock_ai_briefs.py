#!/usr/bin/env python3
"""
scripts/build_stock_ai_briefs.py — 종목별 사전 생성 AI 코멘트(docs/data/stock_ai_briefs.json) 생성기.

특징 (§6.5-a):
  - 입력: watchlist.json + docs/data/signals.json (L1 공개 지표만 사용, L2 금지)
  - 캐시 키: sha256(code + kst_date + final_score + round(price, -2) + rsi1) → 동일 시 기존 brief 재사용
  - 호출 상한: --max-calls (기본 20) 초과분 및 LLM 미가용/실패 시 룰 기반 2문장 폴백
  - 어떤 오류에서도 exit 0 (스냅샷 파이프라인을 실패시키지 않음)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from utils import llm  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("build_stock_ai_briefs")
KST = timezone(timedelta(hours=9))
VALID_STANCES = frozenset({"buy", "watch", "reduce"})


def _now_kst() -> datetime:
    return datetime.now(KST).replace(microsecond=0)


def _fmt_price(val: Any, currency: str = "KRW") -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "—"
    if currency == "KRW":
        return f"{round(num):,}원"
    return f"${num:,.2f}"


def compute_cache_key(code: str, kst_date: str, final_score: Any, price: Any, rsi: Any) -> str:
    try:
        p = float(price)
        p_bucket = round(p, -2) if p >= 1000 else round(p, 1)
    except (TypeError, ValueError):
        p_bucket = 0
    try:
        rsi1 = round(float(rsi), 1)
    except (TypeError, ValueError):
        rsi1 = "na"
    raw = f"{code}|{kst_date}|{int(final_score or 0)}|{p_bucket}|{rsi1}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _derive_stance(final_score: int) -> str:
    if final_score >= 5:
        return "buy"
    if final_score <= -5:
        return "reduce"
    return "watch"


def _rule_based_item(w: dict, sig: dict | None, now_iso: str, cache_key: str) -> dict:
    code = str(w.get("code", ""))
    name = str(w.get("name") or (sig or {}).get("name") or code)
    ticker = str((sig or {}).get("ticker") or w.get("ticker") or (f"{code}.KS" if code.isdigit() else code))
    currency = str((sig or {}).get("currency") or ("KRW" if code.isdigit() else "USD"))
    price = (sig or {}).get("price") or w.get("price")
    score = int((sig or {}).get("final_score") if sig and sig.get("final_score") is not None else (w.get("final_score") or 0))
    status = str((sig or {}).get("status") or ("매수 우위" if score >= 5 else "매도 우위" if score <= -5 else "관망"))
    rsi = (sig or {}).get("rsi") if sig else w.get("rsi")
    buy1 = w.get("buy1")
    buy2 = w.get("buy2")

    dist1 = None
    if price and buy1:
        try:
            dist1 = (float(price) / float(buy1) - 1.0) * 100.0
        except (TypeError, ValueError, ZeroDivisionError):
            dist1 = None

    rsi_txt = f"RSI {float(rsi):.1f}" if isinstance(rsi, (int, float)) else "RSI 데이터 없음"
    dist_txt = f"1차선 대비 {dist1:+.1f}%" if dist1 is not None else "1차선 비교 대기"

    s1 = f"점수 {score:+d}({status}) 구간이며 {dist_txt}, {rsi_txt}입니다."
    if buy2:
        s2 = f"2차 매수선 {_fmt_price(buy2, currency)} 부근 지지 여부를 확인하며 분할 대응을 점검하세요."
    elif buy1:
        s2 = f"1차 매수선 {_fmt_price(buy1, currency)} 부근 수급과 추세를 함께 확인하세요."
    else:
        s2 = "추세와 거래량 동반 여부를 함께 확인하며 보수적으로 점검하세요."
    summary = f"{s1} {s2}"[:400]

    key_points: list[str] = []
    if dist1 is not None:
        key_points.append(f"1차 매수선 {dist1:+.1f}%")
    rs = (sig or {}).get("relative_strength") or {}
    if isinstance(rs.get("sector_rel_20"), (int, float)):
        key_points.append(f"섹터 대비 {rs['sector_rel_20']:+.1f}%p")
    elif isinstance(rs.get("rel_20"), (int, float)):
        key_points.append(f"지수 대비 {rs['rel_20']:+.1f}%p")
    key_points.append(rsi_txt)

    flags = (sig or {}).get("flags") or []
    if "falling_knife" in flags:
        risk_note = "역배열 하락 구간이라 반등 지속성과 거래량 확인이 필요합니다."
    elif "overheated" in flags:
        risk_note = "단기 과열 신호가 있어 추격 매수보다 눌림 확인이 안전합니다."
    elif "volume_divergence" in flags:
        risk_note = "하락 구간 거래량 증가에 유의하며 지지선 이탈 여부를 점검하세요."
    else:
        risk_note = "지수 변동성과 거래량 유지 여부에 따라 신호가 달라질 수 있습니다."

    return {
        "code": code,
        "ticker": ticker,
        "name": name,
        "summary": summary,
        "stance": _derive_stance(score),
        "key_points": key_points[:3],
        "risk_note": risk_note[:200],
        "cache_key": cache_key,
        "generated_at": now_iso,
    }


def _parse_llm_json(raw_text: str) -> dict | None:
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.S)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"\{.*\}", cleaned, flags=re.S)
        if brace:
            cleaned = brace.group(0)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _build_prompt(w: dict, sig: dict | None) -> str:
    code = w.get("code", "")
    name = w.get("name") or (sig or {}).get("name") or code
    currency = (sig or {}).get("currency") or ("KRW" if str(code).isdigit() else "USD")
    price = (sig or {}).get("price") or w.get("price")
    score = (sig or {}).get("final_score", 0)
    comp = (sig or {}).get("composite")
    rsi = (sig or {}).get("rsi")
    rr = (sig or {}).get("risk_reward") or {}
    flags = (sig or {}).get("flags") or []
    factors = (sig or {}).get("factors") or {}
    f_str = ", ".join(f"{k}:{round(v.get('score', 50))}" for k, v in factors.items() if isinstance(v, dict))

    return (
        "당신은 한국·미국 주식 기술적 분석가입니다. 아래 공개 지표 스냅샷만 근거로 "
        "투자 권유나 수익 보장 없이 간결한 점검 코멘트를 JSON 한 객체로만 응답하세요.\n"
        '형식: {"summary": "한국어 2문장(260자 이내)", "stance": "buy|watch|reduce", '
        '"key_points": ["핵심1", "핵심2", "핵심3"], "risk_note": "리스크 1문장"}\n\n'
        f"- 종목: {name} ({code})\n"
        f"- 현재가: {_fmt_price(price, currency)} (1차선 {_fmt_price(w.get('buy1'), currency)}, 2차선 {_fmt_price(w.get('buy2'), currency)})\n"
        f"- 점수: final_score={score}, composite={comp}, RSI={rsi}\n"
        f"- 팩터: {f_str or 'N/A'}\n"
        f"- 손익비/플래그: RR={rr.get('rr')}, flags={flags}\n"
    )


def build_stock_ai_briefs(
    data_dir: Path,
    watchlist_path: Path = Path("watchlist.json"),
    max_calls: int = 20,
    force: bool = False,
) -> dict:
    out_path = data_dir / "stock_ai_briefs.json"
    now = _now_kst()
    today = now.strftime("%Y-%m-%d")
    now_iso = now.isoformat()

    existing_briefs: dict[str, dict] = {}
    existing_provider = "rule"
    if not force and out_path.exists():
        try:
            old_doc = json.loads(out_path.read_text(encoding="utf-8"))
            if isinstance(old_doc.get("briefs"), dict):
                existing_briefs = old_doc["briefs"]
                existing_provider = str(old_doc.get("provider") or "rule")
        except Exception:
            existing_briefs = {}

    wl_items: list[dict] = []
    if watchlist_path.exists():
        try:
            wl_doc = json.loads(watchlist_path.read_text(encoding="utf-8"))
            wl_items = wl_doc.get("watchlist") or []
        except Exception as e:
            logger.warning("watchlist.json 읽기 실패: %s", e)

    signals_doc: dict = {}
    sig_path = data_dir / "signals.json"
    if sig_path.exists():
        try:
            signals_doc = json.loads(sig_path.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning("signals.json 읽기 실패: %s", e)

    if not wl_items and isinstance(signals_doc.get("watchlist"), list):
        wl_items = signals_doc["watchlist"]

    sig_by_code = {str(s.get("code")): s for s in (signals_doc.get("signals") or []) if isinstance(s, dict)}
    llm_ok = llm.available()
    provider_name = llm.get_provider() if llm_ok else "rule"
    model_name = llm.get_gemini_model() if provider_name == "gemini" else ("rule" if provider_name == "rule" else provider_name)

    briefs: dict[str, dict] = {}
    calls_used = 0
    llm_hits = 0

    for w in wl_items:
        code = str(w.get("code", "")).strip()
        if not code:
            continue
        sig = sig_by_code.get(code)
        price = (sig or {}).get("price") or w.get("price")
        score = int((sig or {}).get("final_score") if sig and sig.get("final_score") is not None else (w.get("final_score") or 0))
        rsi = (sig or {}).get("rsi") if sig else w.get("rsi")
        cache_key = compute_cache_key(code, today, score, price, rsi)

        cached = existing_briefs.get(code)
        if (
            not force
            and isinstance(cached, dict)
            and cached.get("cache_key") == cache_key
            and isinstance(cached.get("summary"), str)
            and cached["summary"]
            and cached.get("stance") in VALID_STANCES
            and (not llm_ok or existing_provider != "rule")
        ):
            briefs[code] = cached
            if existing_provider != "rule":
                llm_hits += 1
            continue

        fallback = _rule_based_item(w, sig, now_iso, cache_key)
        item = fallback

        if llm_ok and calls_used < max_calls:
            calls_used += 1
            raw = llm.generate(_build_prompt(w, sig), temperature=0.25)
            parsed = _parse_llm_json(raw)
            if parsed and isinstance(parsed.get("summary"), str) and parsed["summary"].strip():
                stance = str(parsed.get("stance", "")).strip().lower()
                if stance not in VALID_STANCES:
                    stance = fallback["stance"]
                kp = parsed.get("key_points")
                if not isinstance(kp, list) or not kp:
                    kp = fallback["key_points"]
                kp = [str(x).strip()[:80] for x in kp if str(x).strip()][:3]
                rn = str(parsed.get("risk_note") or fallback["risk_note"]).strip()[:200]
                item = {
                    "code": fallback["code"],
                    "ticker": fallback["ticker"],
                    "name": fallback["name"],
                    "summary": parsed["summary"].strip()[:400],
                    "stance": stance,
                    "key_points": kp,
                    "risk_note": rn,
                    "cache_key": cache_key,
                    "generated_at": now_iso,
                }
                llm_hits += 1
            elif raw and raw.strip():
                # Plain text fallback from LLM without broken formatting
                item = {
                    **fallback,
                    "summary": raw.strip().replace("\n", " ")[:400],
                }
                llm_hits += 1

        briefs[code] = item

    effective_provider = provider_name if llm_hits > 0 else "rule"
    effective_model = model_name if llm_hits > 0 else "rule"

    payload = {
        "schema": 1,
        "generated_at": now_iso,
        "provider": effective_provider,
        "model": effective_model,
        "briefs": briefs,
    }

    data_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out_path)
    logger.info(
        "stock_ai_briefs.json 생성 완료 (종목=%d, llm_calls=%d, provider=%s, model=%s)",
        len(briefs),
        calls_used,
        effective_provider,
        effective_model,
    )
    return payload


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build per-stock cached L1 AI briefs JSON.")
    parser.add_argument("--dir", default="docs/data", help="스냅샷 디렉터리 (기본: docs/data)")
    parser.add_argument("--watchlist", default="watchlist.json", help="watchlist.json 경로")
    parser.add_argument("--max-calls", type=int, default=20, help="최대 LLM 호출 수 (기본: 20)")
    parser.add_argument("--force", action="store_true", help="캐시 무시하고 재생성")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        build_stock_ai_briefs(
            data_dir=Path(args.dir),
            watchlist_path=Path(args.watchlist),
            max_calls=max(0, args.max_calls),
            force=args.force,
        )
    except Exception as e:
        logger.warning("stock_ai_briefs.json 생성 중 예외 발생 (파이프라인 유지): %s", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
