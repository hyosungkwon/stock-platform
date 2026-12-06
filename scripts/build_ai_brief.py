#!/usr/bin/env python3
"""
scripts/build_ai_brief.py — 공개 시장 AI 브리핑(docs/data/ai_brief.json) 생성기.

특징 (§6.3):
  - 하루 1회만 LLM 호출 (같은 KST 날짜에 이미 생성되어 있으면 API 호출 스킵)
  - GEMINI_API_KEY 미설정 또는 API 실패 시 룰 기반 한국어 3문장 폴백 반환
  - L1 공개 정보(지수·시장 필터·상위 신호)만 입력 — 개인 보유·금액 정보 일절 미포함
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from utils import llm  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("build_ai_brief")
KST = timezone(timedelta(hours=9))


def _now_kst() -> datetime:
    return datetime.now(KST).replace(microsecond=0)


def _rule_based_brief(market_doc: dict, signals_doc: dict) -> str:
    regimes = signals_doc.get("market") or market_doc.get("regimes") or {}
    kospi = regimes.get("KOSPI", {}).get("description") or "KOSPI 중립"
    spy = regimes.get("SPY", {}).get("description") or "SPY 중립"
    usdkrw = market_doc.get("usdkrw", 1400.0)

    tops = market_doc.get("top_candidates") or []
    if tops:
        top_names = ", ".join(f"{t['name']}({t['final_score']:+d}점)" for t in tops[:3])
        s2 = f"기술적 점수 상위 종목은 {top_names} 순으로 집계되었습니다."
    else:
        s2 = "현재 뚜렷한 과매수·과매도 쏠림 없이 관망 구간이 우세합니다."

    s1 = f"현재 주요 시장은 {kospi}, {spy} 흐름이며 원/달러 환율은 {usdkrw:,.1f}원 수준입니다."
    s3 = "지수 추세와 거래량 동반 여부를 함께 확인하며 분할 접근하는 보수적 대응이 유리합니다."
    return f"{s1}\n{s2}\n{s3}"


def build_ai_brief(data_dir: Path, force: bool = False, status: dict | None = None) -> dict:
    out_path = data_dir / "ai_brief.json"
    now = _now_kst()
    today = now.strftime("%Y-%m-%d")
    if status is not None:
        status.setdefault("skipped", False)

    # 하루 1회 제한: 같은 KST 날짜에 LLM 응답이 이미 있으면 재호출하지 않음
    if not force and out_path.exists():
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
            if (
                existing.get("date") == today
                and existing.get("summary")
                and (existing.get("source") == "llm" or not llm.available())
            ):
                logger.info("오늘(%s) ai_brief.json이 이미 존재해 호출을 건너뜁니다.", today)
                if status is not None:
                    status["skipped"] = True
                    status["date"] = today
                    status["source"] = existing.get("source")
                return existing
        except Exception:
            pass

    market_doc = json.loads((data_dir / "market.json").read_text(encoding="utf-8")) if (data_dir / "market.json").exists() else {}
    signals_doc = json.loads((data_dir / "signals.json").read_text(encoding="utf-8")) if (data_dir / "signals.json").exists() else {}

    regimes = signals_doc.get("market") or market_doc.get("regimes") or {}
    indices = market_doc.get("indices") or []
    idx_text = ", ".join(
        f"{i['name']} {i['price']}({i.get('change_pct_1d', 0):+.2f}%)"
        for i in indices[:6]
        if i.get("name")
    )
    tops = market_doc.get("top_candidates") or []
    top_text = ", ".join(f"{t['name']}({t['final_score']:+d}점, RSI {t['rsi']})" for t in tops[:5])

    summary = ""
    source = "fallback"
    provider = llm.get_provider()

    if llm.available():
        prompt = (
            "당신은 한국·미국 증시 매크로 분석가입니다. 아래 공개 지표 스냅샷을 보고 현재 시장 상황을 "
            "한국어 3문장으로 간결하게 브리핑하세요(과장·투자 권유 금지, 핵심 추세·리스크·대응 태도 순).\n\n"
            f"- 주요 지수: {idx_text or 'N/A'}\n"
            f"- 시장 필터: KOSPI={regimes.get('KOSPI', {}).get('description', 'N/A')} / "
            f"KOSDAQ={regimes.get('KOSDAQ', {}).get('description', 'N/A')} / "
            f"SPY={regimes.get('SPY', {}).get('description', 'N/A')}\n"
            f"- 기술적 신호 상위: {top_text or 'N/A'}\n"
        )
        summary = llm.generate(prompt, temperature=0.2)
        if summary:
            source = "llm"

    if not summary:
        summary = _rule_based_brief(market_doc, signals_doc)
        provider = "rule"

    payload = {
        "schema": 1,
        "date": today,
        "generated_at": now.isoformat(),
        "provider": provider,
        "source": source,
        "summary": summary,
    }

    tmp = out_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out_path)
    logger.info("ai_brief.json 생성 완료 (source=%s, provider=%s)", source, provider)
    if status is not None:
        status["skipped"] = False
        status["date"] = today
        status["source"] = source
    return payload


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build daily L1 AI market briefing JSON.")
    parser.add_argument("--dir", default="docs/data", help="스냅샷 디렉터리 (기본: docs/data)")
    parser.add_argument("--force", action="store_true", help="당일 캐시 무시하고 강제 재생성")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    status: dict = {}
    build_ai_brief(Path(args.dir), force=args.force, status=status)
    # Actions 실행 로그에 한 줄 요약(§9.6): 하루 1회 제한이 걸렸는지 바로 보이게
    if status.get("skipped"):
        print(f"ai_brief: skipped(already today) — date={status.get('date')} source={status.get('source')}")
    else:
        print(f"ai_brief: generated — date={status.get('date')} source={status.get('source')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
