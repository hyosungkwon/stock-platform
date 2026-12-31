#!/usr/bin/env python3
"""
scripts/build_ai_debate.py — 핵심 종목 3관점 AI 토론(docs/data/ai_debate.json) 생성기 (Phase 17-B).

특징:
  - 대상: watchlist.json ∪ sim.json positions 중 최대 3종목
    ① final_score 최대(매수 우위 대표) ② final_score 최소(약세 대표) ③ 보유 weight_pct 최대(보유 비중 최대)
    중복 제거 후 남는 자리는 |final_score| → composite 내림차순으로 채운다.
  - 종목당 llm.generate 1회로 {"bull","bear","risk","blind_score","stance"} JSON 요구.
  - 캐시 키: sha256(code|kst_date|final_score|price_bucket|target_hit_prob_bucket) → 동일 시 재호출 0.
  - --max-calls 3 기본, LLM 미가용·한도·파싱 실패 시 규칙 기반 폴백(source:"rule", 빈 문자열 금지).
  - 어떤 오류에서도 exit 0 (스냅샷 파이프라인을 실패시키지 않는다).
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
logger = logging.getLogger("build_ai_debate")

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 1
MAX_DEBATE_ITEMS = 3
DEBATE_DISCLAIMER = "AI 3관점 의견 · 공개 지표만 사용 · 투자 조언 아님"
VALID_STANCES = frozenset({"buy", "watch", "reduce"})
STANCE_LABELS = {"buy": "매수 우위", "watch": "관망", "reduce": "매도 우위"}
FACTOR_LABELS = {
    "trend": "추세",
    "volume": "거래량",
    "rs": "상대강도",
    "rr": "손익비",
    "momentum": "모멘텀",
    "risk": "리스크",
}


def _now_kst() -> datetime:
    return datetime.now(KST).replace(microsecond=0)


def _sf(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _fmt_price(val: Any, currency: str = "KRW") -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "—"
    if currency == "KRW":
        return f"{round(num):,}원"
    return f"${num:,.2f}"


def _derive_stance(final_score: int) -> str:
    if final_score >= 5:
        return "buy"
    if final_score <= -5:
        return "reduce"
    return "watch"


def _derive_blind_score(final_score: int) -> float:
    return round(max(0.0, min(10.0, (float(final_score) + 10.0) / 2.0)), 1)


def compute_cache_key(
    code: str,
    kst_date: str,
    final_score: Any,
    price: Any,
    target_hit_prob: Any = None,
) -> str:
    try:
        p = float(price)
        p_bucket: Any = round(p, -2) if p >= 1000 else round(p, 1)
    except (TypeError, ValueError):
        p_bucket = 0
    if isinstance(target_hit_prob, (int, float)) and not isinstance(target_hit_prob, bool):
        mc_bucket: Any = round(float(target_hit_prob))
    else:
        mc_bucket = "na"
    raw = f"{code}|{kst_date}|{int(final_score or 0)}|{p_bucket}|{mc_bucket}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _parse_llm_json(raw_text: str) -> dict | None:
    if not raw_text or not isinstance(raw_text, str):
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


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def select_debate_candidates(
    watchlist: list[dict],
    positions: list[dict],
    signals_list: list[dict],
) -> tuple[list[dict], int]:
    """
    watchlist ∪ sim positions 후보 중 정확히 다음 순서로 최대 3종목 선정:
      A: final_score 최대 ("매수 우위 대표")
      B: final_score 최소 ("약세 대표")
      C: 보유 중 weight_pct 최대 ("보유 비중 최대")
      중복 제거 후 남는 자리는 |final_score| → composite 내림차순 ("차순위 신호")
    """
    sig_by_ticker = {str(s["ticker"]): s for s in signals_list if isinstance(s, dict) and s.get("ticker")}
    sig_by_code = {str(s["code"]): s for s in signals_list if isinstance(s, dict) and s.get("code")}

    pool: dict[str, dict[str, Any]] = {}

    for w in watchlist or []:
        if not isinstance(w, dict):
            continue
        code = str(w.get("code") or "").strip()
        tk = str(w.get("ticker") or "").strip()
        sig = sig_by_ticker.get(tk) if tk else sig_by_code.get(code)
        if not tk and sig:
            tk = str(sig.get("ticker") or "").strip()
        if not tk and code:
            tk = f"{code}.KS" if code.isdigit() else code
        if not tk:
            continue
        pool[tk] = {
            "ticker": tk,
            "code": str((sig or {}).get("code") or code or tk.split(".")[0]),
            "name": str((sig or {}).get("name") or w.get("name") or tk),
            "currency": str((sig or {}).get("currency") or ("KRW" if tk.endswith((".KS", ".KQ")) else "USD")),
            "price": (sig or {}).get("price") if (sig and sig.get("price") is not None) else w.get("price"),
            "final_score": int((sig or {}).get("final_score", 0) or 0),
            "composite": _sf((sig or {}).get("composite"), 50.0),
            "weight_pct": 0.0,
            "is_holding": False,
            "sig": sig or {},
        }

    for pos in positions or []:
        if not isinstance(pos, dict):
            continue
        tk = str(pos.get("ticker") or "").strip()
        code = str(pos.get("code") or "").strip()
        sig = sig_by_ticker.get(tk) if tk else sig_by_code.get(code)
        if not tk and sig:
            tk = str(sig.get("ticker") or "").strip()
        if not tk:
            continue
        weight = _sf(pos.get("weight_pct"), 0.0)
        if tk in pool:
            pool[tk]["weight_pct"] = max(pool[tk]["weight_pct"], weight)
            pool[tk]["is_holding"] = True
            if pool[tk]["price"] is None:
                pool[tk]["price"] = pos.get("current_price")
        else:
            pool[tk] = {
                "ticker": tk,
                "code": str((sig or {}).get("code") or code or tk.split(".")[0]),
                "name": str((sig or {}).get("name") or pos.get("name") or tk),
                "currency": str((sig or {}).get("currency") or pos.get("currency") or ("KRW" if tk.endswith((".KS", ".KQ")) else "USD")),
                "price": (sig or {}).get("price") if (sig and sig.get("price") is not None) else pos.get("current_price"),
                "final_score": int((sig or {}).get("final_score", 0) or 0),
                "composite": _sf((sig or {}).get("composite"), 50.0),
                "weight_pct": weight,
                "is_holding": True,
                "sig": sig or {},
            }

    candidates = list(pool.values())
    if not candidates:
        return [], 0

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _pick(cand: dict[str, Any] | None, reason: str) -> None:
        if not cand or cand["ticker"] in seen or len(selected) >= MAX_DEBATE_ITEMS:
            return
        seen.add(cand["ticker"])
        row = dict(cand)
        row["selected_reason"] = reason
        selected.append(row)

    # A: final_score 최대
    cand_a = max(candidates, key=lambda c: (c["final_score"], c["composite"], c["ticker"]))
    _pick(cand_a, "매수 우위 대표")

    # B: final_score 최소
    cand_b = min(candidates, key=lambda c: (c["final_score"], c["composite"], c["ticker"]))
    _pick(cand_b, "약세 대표")

    # C: 보유 중 weight_pct 최대
    holdings = [c for c in candidates if c["is_holding"]]
    if holdings:
        cand_c = max(holdings, key=lambda c: (c["weight_pct"], c["composite"], c["ticker"]))
        _pick(cand_c, "보유 비중 최대")

    # 남는 자리는 |final_score| → composite 내림차순
    if len(selected) < MAX_DEBATE_ITEMS:
        remaining = [c for c in candidates if c["ticker"] not in seen]
        remaining.sort(key=lambda c: (abs(c["final_score"]), c["composite"], c["ticker"]), reverse=True)
        for cand in remaining:
            _pick(cand, "차순위 신호")
            if len(selected) >= MAX_DEBATE_ITEMS:
                break

    return selected, len(candidates)


def _rule_based_debate(cand: dict[str, Any], detail: dict | None, mc_item: dict | None) -> dict[str, Any]:
    sig = cand.get("sig") or {}
    score = int(cand.get("final_score", 0))
    comp = _sf(cand.get("composite"), 50.0)
    rsi = sig.get("rsi")
    flags = sig.get("flags") or []
    factors = (detail or {}).get("factors") or sig.get("factors") or {}
    ep = (detail or {}).get("entry_plan") or {}
    currency = cand.get("currency", "KRW")
    price = cand.get("price")

    scored_factors: list[tuple[float, str, list[str]]] = []
    for fk, fv in factors.items():
        if isinstance(fv, dict) and isinstance(fv.get("score"), (int, float)):
            notes = [str(n).strip() for n in (fv.get("notes") or []) if str(n).strip()]
            scored_factors.append((float(fv["score"]), fk, notes))
    scored_factors.sort(key=lambda x: x[0], reverse=True)

    # Bull: 상위 2개 팩터 notes 또는 점수 요약
    bull_parts: list[str] = []
    for fscore, fk, notes in scored_factors[:2]:
        lbl = FACTOR_LABELS.get(fk, fk)
        if notes:
            bull_parts.append(f"{lbl}({round(fscore)}점): {notes[0]}")
        else:
            bull_parts.append(f"{lbl} {round(fscore)}점")
    if bull_parts:
        bull = f"상위 팩터({'; '.join(bull_parts)})가 지지력을 제공합니다."
    else:
        bull = f"종합 점수 {score:+d}(복합 {comp:.1f}) 기준으로 추세·수급 회복 시 반등 여지를 점검할 수 있습니다."

    # Bear: 최하위 팩터 + 매도자 논리
    bear_parts: list[str] = []
    if scored_factors:
        low_score, low_fk, low_notes = scored_factors[-1]
        lbl = FACTOR_LABELS.get(low_fk, low_fk)
        if low_notes:
            bear_parts.append(f"{lbl}({round(low_score)}점: {low_notes[0]})")
        else:
            bear_parts.append(f"{lbl}({round(low_score)}점)")
    if isinstance(rsi, (int, float)) and float(rsi) >= 70:
        bear_parts.append(f"RSI {float(rsi):.1f} 단기 과열")
    elif "falling_knife" in flags:
        bear_parts.append("역배열 하락 추세(falling_knife)")
    elif "overheated" in flags:
        bear_parts.append("단기 과열 신호(overheated)")
    if bear_parts:
        bear = f"매도 관점에서는 {', '.join(bear_parts)} 부담으로 차익 실현이나 비중 축소 유인이 있습니다."
    else:
        bear = f"매도 관점에서는 현재가 {_fmt_price(price, currency)} 부근 추세 지속성 불확실성과 변동성 확대를 경계합니다."

    # Risk: 손절선 타당성 + 변동성/플래그/몬테카를로
    stop_p = ep.get("stop")
    risk_parts: list[str] = []
    if isinstance(stop_p, (int, float)) and isinstance(price, (int, float)) and float(price) > 0:
        dist = (float(stop_p) / float(price) - 1.0) * 100.0
        risk_parts.append(f"손절선 {_fmt_price(stop_p, currency)}(현재가 대비 {dist:+.1f}%) 이탈 시 손실 확대에 유의")
    else:
        risk_parts.append("명시적 손절선 미설정 상태로 포지션별 최대 허용 손실 기준 사전 점검 필요")
    if mc_item and isinstance(mc_item.get("stop_hit_prob"), (int, float)):
        risk_parts.append(f"20일 손절 선도달 확률 {mc_item['stop_hit_prob']:.1f}%")
    if "high_volatility" in flags:
        risk_parts.append("고변동성 구간(high_volatility)")
    elif "falling_knife" in flags:
        risk_parts.append("하락 가속 구간(falling_knife)")
    risk = f"{', '.join(risk_parts)}."

    stance = _derive_stance(score)
    return {
        "bull": bull[:400],
        "bear": bear[:400],
        "risk": risk[:400],
        "blind_score": _derive_blind_score(score),
        "stance": stance,
        "stance_label": STANCE_LABELS[stance],
        "source": "rule",
    }


def _build_prompt(cand: dict[str, Any], detail: dict | None, mc_item: dict | None) -> str:
    sig = cand.get("sig") or {}
    factors = (detail or {}).get("factors") or sig.get("factors") or {}
    f_str = ", ".join(
        f"{k}:{round(v.get('score', 50))}" for k, v in factors.items() if isinstance(v, dict)
    )
    ep = (detail or {}).get("entry_plan") or {}
    rr = (detail or {}).get("risk_reward") or sig.get("risk_reward") or {}
    currency = cand.get("currency", "KRW")
    mc_txt = "없음"
    if mc_item and isinstance(mc_item.get("target_hit_prob"), (int, float)):
        mc_txt = (
            f"목표 먼저 {mc_item['target_hit_prob']:.1f}% / "
            f"손절 먼저 {mc_item.get('stop_hit_prob', 0):.1f}%"
        )

    return (
        "당신은 한국·미국 주식 3관점 토론 패널(강세론자·약세론자·리스크 관리자)입니다.\n"
        "공개 지표 기반 점검이며 투자 조언이 아니다. 매수·매도 권유나 수익률 약속, 가격 예측 단정을 금지합니다.\n"
        "아래 공개 지표만 근거로 JSON 객체 1개만 응답하세요(설명·마크다운 코드블록 외 텍스트 금지).\n"
        '형식: {"bull":"강세 관점 1~2문장(160자 이내)","bear":"약세 관점 및 지금 파는 사람들의 매도 논리 1~2문장",'
        '"risk":"리스크 및 손절선 타당성·이탈 시나리오 1~2문장","blind_score":7.5,"stance":"buy|watch|reduce"}\n'
        "- blind_score: 종목명 편향을 배제한 순수 지표 매력도(0.0~10.0 소수 1자리)\n\n"
        f"- 종목: {cand['name']} ({cand['code']})\n"
        f"- 현재가: {_fmt_price(cand.get('price'), currency)}\n"
        f"- 점수: final_score={cand['final_score']}, composite={cand['composite']}, RSI={sig.get('rsi')}\n"
        f"- 팩터 6종: {f_str or 'N/A'}\n"
        f"- 손익비/플래그: RR={rr.get('rr')}, flags={sig.get('flags') or []}\n"
        f"- 목표/손절선: target={ep.get('target')}, stop={ep.get('stop')}\n"
        f"- 몬테카를로(20거래일): {mc_txt}\n"
    )


def build_ai_debate(
    data_dir: Path,
    watchlist_path: Path = Path("watchlist.json"),
    max_calls: int = 3,
    force: bool = False,
) -> dict:
    data_dir = Path(data_dir)
    out_path = data_dir / "ai_debate.json"
    now = _now_kst()
    today = now.strftime("%Y-%m-%d")
    now_iso = now.isoformat()

    signals_doc = _load_json(data_dir / "signals.json") or {}
    signals_list = signals_doc.get("signals") if isinstance(signals_doc.get("signals"), list) else []

    wl_doc = _load_json(watchlist_path) if watchlist_path.exists() else None
    if wl_doc and isinstance(wl_doc.get("watchlist"), list):
        watchlist = wl_doc["watchlist"]
    else:
        watchlist = signals_doc.get("watchlist") if isinstance(signals_doc.get("watchlist"), list) else []

    sim_doc = _load_json(data_dir / "sim.json") or {}
    positions = sim_doc.get("positions") if isinstance(sim_doc.get("positions"), list) else []

    mc_doc = _load_json(data_dir / "montecarlo.json") or {}
    mc_items = mc_doc.get("items") if isinstance(mc_doc.get("items"), dict) else {}

    existing_by_ticker: dict[str, dict] = {}
    existing_provider = "rule"
    existing_model = "rule"
    if not force and out_path.exists():
        old_doc = _load_json(out_path)
        if old_doc and isinstance(old_doc.get("items"), list):
            existing_provider = str(old_doc.get("provider") or "rule")
            existing_model = str(old_doc.get("model") or "rule")
            for it in old_doc["items"]:
                if isinstance(it, dict) and it.get("ticker"):
                    existing_by_ticker[str(it["ticker"])] = it

    selected, candidate_count = select_debate_candidates(watchlist, positions, signals_list)

    llm_ok = False
    try:
        llm_ok = bool(llm.available())
    except Exception:
        llm_ok = False

    calls_used = 0
    used_llm_any = False
    items_out: list[dict[str, Any]] = []

    for cand in selected:
        tk = cand["ticker"]
        code = cand["code"]
        mc_item = mc_items.get(tk) if isinstance(mc_items, dict) else None
        target_prob = (mc_item or {}).get("target_hit_prob")
        cache_key = compute_cache_key(code, today, cand["final_score"], cand.get("price"), target_prob)

        cached = existing_by_ticker.get(tk)
        if (
            not force
            and cached
            and cached.get("cache_key") == cache_key
            and isinstance(cached.get("bull"), str) and cached["bull"].strip()
            and isinstance(cached.get("bear"), str) and cached["bear"].strip()
            and isinstance(cached.get("risk"), str) and cached["risk"].strip()
        ):
            reused = dict(cached)
            reused["selected_reason"] = cand["selected_reason"]
            if reused.get("source") == "llm":
                used_llm_any = True
            items_out.append(reused)
            continue

        detail = _load_json(data_dir / "detail" / f"{code}.json")
        result: dict[str, Any] | None = None

        if llm_ok and calls_used < max(0, int(max_calls)):
            calls_used += 1
            try:
                prompt = _build_prompt(cand, detail, mc_item)
                raw = llm.generate(prompt, temperature=0.3, max_tokens=450)
                parsed = _parse_llm_json(raw or "")
                if not parsed:
                    # 원인 로그 강화(P2): 빈 응답인지, JSON 이 아닌지 구분해 남긴다.
                    logger.warning(
                        "LLM debate 응답 파싱 실패 (%s): 응답 길이=%d, 머리=%r",
                        tk, len(str(raw or "")), str(raw or "")[:120],
                    )
                if parsed:
                    bull = str(parsed.get("bull") or "").strip()[:400]
                    bear = str(parsed.get("bear") or "").strip()[:400]
                    risk = str(parsed.get("risk") or "").strip()[:400]
                    if bull and bear and risk:
                        raw_stance = str(parsed.get("stance") or "").strip().lower()
                        stance = raw_stance if raw_stance in VALID_STANCES else _derive_stance(cand["final_score"])
                        bs_raw = parsed.get("blind_score")
                        if isinstance(bs_raw, (int, float)) and not isinstance(bs_raw, bool) and 0.0 <= float(bs_raw) <= 10.0:
                            blind_score = round(float(bs_raw), 1)
                        else:
                            blind_score = _derive_blind_score(cand["final_score"])
                        result = {
                            "bull": bull,
                            "bear": bear,
                            "risk": risk,
                            "blind_score": blind_score,
                            "stance": stance,
                            "stance_label": STANCE_LABELS[stance],
                            "source": "llm",
                        }
                        used_llm_any = True
                    else:
                        logger.warning(
                            "LLM debate JSON 필드 누락 (%s): bull=%s bear=%s risk=%s",
                            tk, bool(bull), bool(bear), bool(risk),
                        )
            except Exception as e:  # noqa: BLE001
                logger.warning("LLM debate call failed (%s): %s: %s", tk, type(e).__name__, e)

        if result is None:
            result = _rule_based_debate(cand, detail, mc_item)

        items_out.append({
            "ticker": tk,
            "code": code,
            "name": cand["name"],
            "price": cand.get("price"),
            "currency": cand.get("currency", "KRW"),
            "final_score": cand["final_score"],
            "composite": round(_sf(cand.get("composite"), 50.0), 1),
            "blind_score": result["blind_score"],
            "selected_reason": cand["selected_reason"],
            "bull": result["bull"],
            "bear": result["bear"],
            "risk": result["risk"],
            "stance": result["stance"],
            "stance_label": result["stance_label"],
            "source": result["source"],
            "cache_key": cache_key,
            "generated_at": now_iso,
        })

    if used_llm_any:
        provider = str(getattr(llm, "provider_name", lambda: "gemini")() if callable(getattr(llm, "provider_name", None)) else (existing_provider if existing_provider != "rule" else "gemini"))
        model = str(getattr(llm, "model_name", lambda: "gemini-3.6-flash")() if callable(getattr(llm, "model_name", None)) else (existing_model if existing_model != "rule" else "gemini-3.6-flash"))
    else:
        provider = "rule"
        model = "rule"

    doc = {
        "schema": SCHEMA_VERSION,
        "generated_at": now_iso,
        "kst_date": today,
        "provider": provider,
        "model": model,
        "calls_used": calls_used,
        "max_calls": int(max_calls),
        "selection": {
            "candidates": candidate_count,
            "rule": "score_max+score_min+holding_weight",
        },
        "disclaimer": DEBATE_DISCLAIMER,
        "items": items_out[:MAX_DEBATE_ITEMS],
    }

    _write_json_atomic(out_path, doc)

    # meta.json files[]에 ai_debate.json 등록 (검증기 및 웹 hasDebate 게이팅 연동)
    meta_path = data_dir / "meta.json"
    meta_doc = _load_json(meta_path)
    if meta_doc is not None and isinstance(meta_doc.get("files"), list):
        if "ai_debate.json" not in meta_doc["files"]:
            meta_doc["files"].append("ai_debate.json")
            _write_json_atomic(meta_path, meta_doc)

    logger.info(
        "ai_debate.json 생성 완료 — %d종목, LLM 호출 %d/%d, provider=%s",
        len(doc["items"]),
        calls_used,
        max_calls,
        provider,
    )
    return doc


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build 3-perspective AI debate JSON (max 3 LLM calls/day).")
    parser.add_argument("--dir", default="docs/data", help="스냅샷 데이터 디렉터리 (기본: docs/data)")
    parser.add_argument("--watchlist", default="watchlist.json", help="watchlist.json 경로")
    parser.add_argument("--max-calls", type=int, default=3, help="최대 LLM 호출 수 (기본: 3)")
    parser.add_argument("--force", action="store_true", help="캐시 무시하고 재생성")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        build_ai_debate(
            data_dir=Path(args.dir),
            watchlist_path=Path(args.watchlist),
            max_calls=max(0, int(args.max_calls)),
            force=bool(args.force),
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("build_ai_debate 실패(스냅샷 파이프라인 유지를 위해 exit 0): %s", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
