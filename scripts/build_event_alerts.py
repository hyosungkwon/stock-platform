#!/usr/bin/env python3
"""
scripts/build_event_alerts.py — 스냅샷 기반 이벤트 감지 + "왜 움직였나" 3줄 요약 (Phase 21 · 쓰론 1단계).

흐름:
  1) (DART_API_KEY 있으면) core.dart 로 당일 공시 수집 → docs/data/dart_disclosures.json
  2) core.event_alerts.detect_events(...) — 추가 시세 API 호출 0건(기존 docs/data 산출물만 사용)
  3) 신규 event_id 만 3줄 요약: sha256 캐시 키 · --max-calls 상한 · LLM 미가용/실패 시 룰 기반 폴백
  4) docs/data/alerts_events.json 원자적 쓰기(.tmp → replace)

- LLM 모델은 utils/llm.py 기본값(`GEMINI_MODEL`, 기본 gemini-3.6-flash)을 그대로 쓴다(모델명 하드코딩 없음).
- 이미 있는 같은 event_id 는 last_seen_at 만 갱신하고 요약을 다시 호출하지 않는다.
- 어떤 예외에서도 main() 은 return 0, 실패 시 직전 alerts_events.json 을 덮어쓰지 않는다.

사용 예:
    python scripts/build_event_alerts.py --dir docs/data --watchlist watchlist.json --max-calls 10
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core import dart, event_alerts as ea, investor_flow as invflow  # noqa: E402
from core.news import fetch_stock_news  # noqa: E402
from utils import llm  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("build_event_alerts")

MAX_LINE_CHARS = ea.MAX_SUMMARY_LINE_CHARS


# ────────────────────────────── 유틸 ──────────────────────────────

def _resolve(path_str: str) -> Path:
    p = Path(path_str)
    if p.is_absolute() or p.exists():
        return p
    alt = ROOT_DIR / p
    return alt if alt.exists() else p


def _read_json(path: Path) -> dict | None:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _atomic_write(path: Path, doc: dict) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("쓰기 실패 (기존 파일 유지) %s: %s", path.name, e)
        return False


def _fmt_int(v: Any, unit: str = "") -> str:
    f = ea._num(v)
    if f is None:
        return "—"
    return f"{int(round(f)):,}{unit}"


def _fmt_signed(v: Any) -> str:
    f = ea._num(v)
    if f is None:
        return "—"
    return f"{int(round(f)):+,}"


def _fmt_pct(v: Any) -> str:
    f = ea._num(v)
    if f is None:
        return "—"
    return f"{f:+.2f}%"


def type_label(ev: dict) -> str:
    return ea.EVENT_TYPE_LABELS.get(str(ev.get("type") or ""), str(ev.get("type") or ""))


# ────────────────────────────── 룰 기반 3줄 폴백 ──────────────────────────────

def rule_based_lines(ev: dict) -> list[str]:
    """항상 정확히 3줄(한국어) · 각 120자 이내 룰 요약."""
    name = str(ev.get("name") or ev.get("code") or "")
    code = str(ev.get("code") or "")
    m = ev.get("metrics") or {}
    pct = ev.get("price_pct_1d")
    price = ev.get("price")
    ma20 = m.get("ma20")
    vol_ratio = m.get("vol_ratio")

    parts: list[str] = []
    if ea._num(price) is not None:
        parts.append(f"종가 {int(round(ea._num(price))):,}원")
    if ea._num(ma20) is not None:
        parts.append(f"20일선 {int(round(ea._num(ma20))):,}원")
    if ea._num(vol_ratio) is not None:
        parts.append(f"거래량 {ea._num(vol_ratio):.2f}배")
    pct_txt = _fmt_pct(pct) if ea._num(pct) is not None else "등락률 —"
    line1 = f"{name}({code}) {pct_txt} · {type_label(ev)}"
    if parts:
        line1 += " — " + ", ".join(parts)

    flow = (ev.get("signals") or {}).get("flow")
    if isinstance(flow, dict) and (
        flow.get("foreign_net") is not None or flow.get("institution_net") is not None
    ):
        biz = str(flow.get("bizdate") or "")
        line2 = (
            f"전일({biz}) 외국인 {_fmt_signed(flow.get('foreign_net'))}주 · "
            f"기관 {_fmt_signed(flow.get('institution_net'))}주 "
            f"(5일 누적 외국인 {_fmt_signed(flow.get('foreign_5d_net'))}주)"
        )
    else:
        line2 = "수급 데이터 미수집(장 마감 후 갱신 예정)"

    darts = (ev.get("signals") or {}).get("dart") or []
    news = (ev.get("signals") or {}).get("news") or []
    if darts:
        items = []
        for d in darts[:2]:
            if isinstance(d, dict):
                items.append(f"{d.get('report_nm', '')} ({d.get('rcept_dt', '')})")
        line3 = "공시: " + " · ".join(items) if items else "공시: 상세 정보 없음"
    elif news and isinstance(news[0], dict) and news[0].get("title"):
        line3 = f"당일 공시 없음 · 뉴스: {news[0]['title']}"
    else:
        line3 = "당일 공시·뉴스 없음 — 가격·거래량 변동 중심"

    return [str(line1)[:MAX_LINE_CHARS], str(line2)[:MAX_LINE_CHARS], str(line3)[:MAX_LINE_CHARS]]


# ────────────────────────────── LLM 프롬프트·파싱 ──────────────────────────────

def build_prompt(ev: dict) -> str:
    m = ev.get("metrics") or {}
    flow = (ev.get("signals") or {}).get("flow")
    darts = (ev.get("signals") or {}).get("dart") or []
    news = (ev.get("signals") or {}).get("news") or []
    dart_txt = "; ".join(
        f"{d.get('report_nm', '')} / {d.get('rcept_dt', '')}" for d in darts[:3] if isinstance(d, dict)
    ) or "없음"
    news_txt = "; ".join(
        f"{n.get('title', '')} / {n.get('source', '')} / {n.get('published', '')}"
        for n in news[:3]
        if isinstance(n, dict)
    ) or "없음"
    if isinstance(flow, dict) and any(flow.get(k) is not None for k in ("foreign_net", "institution_net", "foreign_5d_net")):
        flow_txt = (
            f"- 수급({flow.get('bizdate', '')}): 외국인 {_fmt_signed(flow.get('foreign_net'))}주, "
            f"기관 {_fmt_signed(flow.get('institution_net'))}주, "
            f"5일 외국인 {_fmt_signed(flow.get('foreign_5d_net'))}주\n"
        )
    else:
        flow_txt = "- 수급: 미수집(장 마감 후 갱신 예정)\n"

    rsi = ea._num(m.get("rsi"))
    rsi_txt = f"{rsi:.1f}" if rsi is not None else "—"
    vol = ea._num(m.get("vol_ratio"))
    vol_txt = f"{vol:.2f}배" if vol is not None else "—"
    ma20 = ea._num(m.get("ma20"))
    ma20_txt = f"{int(round(ma20)):,}원" if ma20 is not None else "—"
    price = ea._num(ev.get("price"))
    price_txt = f"{int(round(price)):,}원" if price is not None else "—"
    pct = ea._num(ev.get("price_pct_1d"))
    pct_txt = f"{pct:+.2f}%" if pct is not None else "—"

    return (
        "한국 주식 종목에서 방금 감지된 이벤트의 '왜 움직였나'를 한국어 3줄로 요약하세요.\n"
        "아래 공개 데이터만 근거로 하고, 추측·과장·매수/매도 권유·목표가 제시는 금지합니다.\n"
        '응답은 JSON 한 객체만: {"lines": ["첫째 줄", "둘째 줄", "셋째 줄"]}\n'
        f"- 종목: {ev.get('name', '')} ({ev.get('code', '')})\n"
        f"- 이벤트: {type_label(ev)} (감지 시각 {ev.get('detected_at', '')})\n"
        f"- 가격: {price_txt} ({pct_txt}) · 20일선 {ma20_txt} · 거래량비 {vol_txt} · RSI {rsi_txt}\n"
        f"{flow_txt}"
        f"- 공시: {dart_txt}\n"
        f"- 뉴스 헤드라인: {news_txt}\n"
        "각 줄 120자 이내, 3줄 고정, 사실 위주. 투자 권유·목표가·수익 보장 표현 금지."
    )


def _parse_llm_lines(raw_text: str) -> list[str] | None:
    """LLM 응답에서 3줄 추출 — 코드펜스/텍스트에서 JSON {"lines": [...]} 우선, 실패 시 줄 단위 폴백."""
    if not raw_text or not str(raw_text).strip():
        return None
    cleaned = str(raw_text).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.S)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"\{.*\}", cleaned, flags=re.S)
        if brace:
            cleaned = brace.group(0)
    parsed = None
    try:
        parsed = json.loads(cleaned)
    except Exception:  # noqa: BLE001
        parsed = None
    if isinstance(parsed, dict) and isinstance(parsed.get("lines"), list):
        lines = [str(x).strip() for x in parsed["lines"] if str(x).strip()]
        if lines:
            return lines
    # JSON 이 아니면 일반 텍스트 줄 단위(번호/불릿 제거)
    out: list[str] = []
    for raw in str(raw_text).splitlines():
        s = raw.strip()
        s = re.sub(r"^[-*•\d\)\.]+\s*", "", s).strip()
        if s:
            out.append(s)
    return out[:6] if out else None


def _normalize_lines(lines: list[str], fallback: list[str]) -> list[str]:
    """정확히 3줄 · 빈 줄은 룰 문장으로 채움 · 120자 제한."""
    out: list[str] = []
    for i in range(3):
        val = str(lines[i]).strip() if i < len(lines) and lines[i] is not None else ""
        if not val:
            val = fallback[i]
        out.append(val[:MAX_LINE_CHARS])
    return out


def _llm_model_name(provider: str) -> str:
    if provider == "gemini":
        return llm.get_gemini_model()
    return provider or "rule"


def _valid_summary(s: Any) -> bool:
    if not isinstance(s, dict):
        return False
    lines = s.get("lines")
    if not isinstance(lines, list) or len(lines) != 3:
        return False
    if any(not str(x).strip() for x in lines):
        return False
    return s.get("source") in ("llm", "rule")


# ────────────────────────────── 메인 빌드 ──────────────────────────────

def build_event_alerts(
    data_dir: Path,
    watchlist_path: Path,
    max_calls: int = 10,
    force: bool = False,
    skip_dart: bool = False,
    now: datetime | None = None,
    generate_fn: Callable[..., str] | None = None,
    available_fn: Callable[[], bool] | None = None,
    fetch_news: bool = True,
    holidays_path: Path | None = invflow.HOLIDAYS_PATH,
    corp_cache_path: Path = dart.DEFAULT_CORP_CACHE,
    dart_max_calls: int = dart.DEFAULT_MAX_CALLS,
) -> dict:
    now = now or ea.now_kst()
    now_iso = now.isoformat()
    data_dir = Path(data_dir)
    out: dict = {
        "ok": False, "written": False, "candidates": 0, "new_events": 0, "total_events": 0,
        "llm_calls": 0, "llm_hits": 0, "provider": "rule", "model": "rule",
        "dart_written": False, "reason": "",
    }

    wl_doc = _read_json(watchlist_path) if Path(watchlist_path).exists() else None
    wl_items = (wl_doc or {}).get("watchlist") if isinstance(wl_doc, dict) else None
    if not wl_items:
        wl_doc = _read_json(Path("watchlist.json")) or wl_doc
        wl_items = (wl_doc or {}).get("watchlist") if isinstance(wl_doc, dict) else None
    signals_doc = _read_json(data_dir / "signals.json")
    if not isinstance(signals_doc, dict):
        logger.warning("signals.json 을 읽지 못해 이벤트 감지를 건너뜁니다: %s", data_dir / "signals.json")
        out["reason"] = "no_signals"
        return out
    if not wl_items:
        wl_items = signals_doc.get("watchlist") or []
        wl_doc = {"watchlist": wl_items}
    if not wl_items:
        logger.warning("watchlist 가 비어 있어 이벤트 감지를 건너뜁니다.")
        out["reason"] = "no_watchlist"
        return out

    details: dict[str, dict] = {}
    charts: dict[str, dict] = {}
    for w in wl_items:
        code = str((w or {}).get("code") or "").strip()
        if not code:
            continue
        d = _read_json(data_dir / "detail" / f"{code}.json")
        if isinstance(d, dict):
            details[code] = d
        c = _read_json(data_dir / "charts" / f"{code}.json")
        if isinstance(c, dict):
            charts[code] = c

    investor_flow_doc = _read_json(data_dir / "investor_flow.json")
    dart_doc = _read_json(data_dir / "dart_disclosures.json")

    # 1) DART 공시 수집 (키가 있을 때만 — 없으면 네트워크 0건 · 기존 캐시 유지)
    if not skip_dart:
        api_key = dart.get_api_key()
        if api_key:
            res = dart.collect_dart_disclosures(
                watchlist_items=wl_items,
                api_key=api_key,
                corp_cache_path=corp_cache_path,
                now=now,
                max_calls=dart_max_calls,
            )
            if isinstance(res.get("doc"), dict):
                dart_doc = res["doc"]
                out["dart_written"] = _atomic_write(data_dir / "dart_disclosures.json", dart_doc)
                logger.info("DART 공시 수집 완료 (calls=%s, status=%s)", res.get("calls"), res.get("status"))
            else:
                logger.warning("DART 공시 수집 건너뜀(%s) — 기존 dart_disclosures.json 유지", res.get("status"))
        else:
            logger.info("DART_API_KEY 미설정 — DART 공시 수집 생략(네트워크 0건, 기존 캐시 유지)")

    # 2) 이벤트 감지 (추가 시세 API 호출 0건)
    candidates = ea.detect_events(
        signals_doc=signals_doc,
        watchlist_doc=wl_doc,
        details=details,
        charts=charts,
        investor_flow=investor_flow_doc,
        dart_doc=dart_doc,
        now=now,
    )
    out["candidates"] = len(candidates)

    existing_doc = _read_json(data_dir / "alerts_events.json")
    existing_events = existing_doc.get("events") if isinstance(existing_doc, dict) else []
    if not isinstance(existing_events, list):
        existing_events = []

    holidays = invflow.load_holidays(holidays_path) if holidays_path else set()
    merged, newly_added = ea.merge_dedup(existing_events, candidates, now=now, holidays=holidays)
    out["new_events"] = len(newly_added)

    # 3) 뉴스 보강 — detail.news 가 비어 있을 때만 Google News RSS 호출(추가 호출 최소화)
    if fetch_news:
        news_by_code: dict[str, list[dict]] = {}
        for ev in newly_added:
            if (ev.get("signals") or {}).get("news"):
                continue
            code = str(ev.get("code") or "")
            if code not in news_by_code:
                try:
                    news_by_code[code] = fetch_stock_news(str(ev.get("name") or code), code, "KR", 3) or []
                except Exception as e:  # noqa: BLE001
                    logger.warning("뉴스 조회 실패 (%s): %s", code, e)
                    news_by_code[code] = []
            if news_by_code[code]:
                ev.setdefault("signals", {})["news"] = [
                    {
                        "title": str(n.get("title") or "")[:120],
                        "url": str(n.get("url") or ""),
                        "source": str(n.get("source") or "")[:32],
                        "published": str(n.get("published") or "")[:16],
                    }
                    for n in news_by_code[code][: ea.NEWS_LIMIT]
                    if isinstance(n, dict)
                ]

    # 4) 신규 이벤트만 3줄 요약 (캐시 키 · --max-calls · 룰 폴백)
    avail_fn = available_fn or llm.available
    gen_fn = generate_fn or llm.generate
    try:
        llm_ok = bool(avail_fn())
    except Exception:  # noqa: BLE001
        llm_ok = False
    provider_name = llm.get_provider() if llm_ok else "rule"
    model_name = _llm_model_name(provider_name) if llm_ok else "rule"

    summary_cache: dict[str, dict] = {}
    for ev in existing_events:
        if not isinstance(ev, dict):
            continue
        s = ev.get("summary")
        if _valid_summary(s) and s.get("cache_key"):
            summary_cache.setdefault(str(s["cache_key"]), s)

    calls_used = 0
    llm_hits = 0
    for ev in newly_added:
        cache_key = ea.compute_event_cache_key(ev)
        if not force and cache_key in summary_cache:
            cached = dict(summary_cache[cache_key])
            cached["cache_key"] = cache_key
            ev["summary"] = _normalize_summary(cached, ev, now_iso)
            continue
        rule_lines = rule_based_lines(ev)
        lines = rule_lines
        source = "rule"
        model = "rule"
        if llm_ok and calls_used < max(0, int(max_calls)):
            calls_used += 1
            raw = ""
            try:
                raw = gen_fn(build_prompt(ev), temperature=0.2) or ""
            except Exception as e:  # noqa: BLE001
                logger.warning("LLM 3줄 요약 실패 (%s) — 룰 폴백: %s", ev.get("event_id"), e)
                raw = ""
            parsed = _parse_llm_lines(raw)
            if parsed:
                lines = _normalize_lines(parsed, rule_lines)
                source = "llm"
                model = model_name
                llm_hits += 1
        ev["summary"] = {
            "lines": [str(x)[:MAX_LINE_CHARS] for x in lines[:3]],
            "source": source,
            "model": model,
            "cache_key": cache_key,
            "generated_at": now_iso,
        }

    out["llm_calls"] = calls_used
    out["llm_hits"] = llm_hits
    out["provider"] = provider_name if llm_hits > 0 else "rule"
    out["model"] = model_name if llm_hits > 0 else "rule"

    # 기존 이벤트에 요약이 없거나 깨진 경우(레거시)만 룰 요약 보강 — LLM 재호출 없음
    for ev in merged:
        if not _valid_summary(ev.get("summary")):
            ck = ea.compute_event_cache_key(ev)
            ev["summary"] = {
                "lines": [str(x)[:MAX_LINE_CHARS] for x in rule_based_lines(ev)],
                "source": "rule",
                "model": "rule",
                "cache_key": ck,
                "generated_at": now_iso,
            }

    # 5) 보관·크기 예산 → 검증 → 원자적 쓰기
    events_final = ea.enforce_size_budget(merged, now=now)
    doc = ea.build_alerts_doc(events_final, now=now)
    errors = ea.validate_events_doc(doc)
    if errors:
        logger.warning("alerts_events.json 계약 검증 실패 — 쓰기 중단(기존 파일 유지): %s", errors[:5])
        out["reason"] = "validation_failed"
        return out

    if _atomic_write(data_dir / "alerts_events.json", doc):
        out["ok"] = True
        out["written"] = True
        out["total_events"] = len(events_final)
        logger.info(
            "alerts_events.json 생성 완료 (시장일=%s, 감지=%d, 신규=%d, 전체=%d, llm_calls=%d, provider=%s)",
            doc.get("market_date"),
            out["candidates"],
            out["new_events"],
            out["total_events"],
            calls_used,
            out["provider"],
        )
    else:
        out["reason"] = "write_failed"
    return out


def _normalize_summary(summary: dict, ev: dict, now_iso: str) -> dict:
    lines = summary.get("lines") if isinstance(summary.get("lines"), list) else []
    fb = rule_based_lines(ev)
    norm = _normalize_lines([str(x) for x in lines], fb)
    return {
        "lines": norm,
        "source": summary.get("source") if summary.get("source") in ("llm", "rule") else "rule",
        "model": str(summary.get("model") or "rule"),
        "cache_key": str(summary.get("cache_key") or ea.compute_event_cache_key(ev)),
        "generated_at": str(summary.get("generated_at") or now_iso),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Detect snapshot-based events and build 3-line summaries (alerts_events.json).")
    ap.add_argument("--dir", default="docs/data", help="스냅샷 디렉터리 (기본: docs/data)")
    ap.add_argument("--watchlist", default="watchlist.json", help="watchlist.json 경로")
    ap.add_argument("--max-calls", type=int, default=10, help="최대 LLM 호출 수 (기본: 10)")
    ap.add_argument("--force", action="store_true", help="요약 캐시 무시하고 신규 이벤트 재요약")
    ap.add_argument("--skip-dart", action="store_true", help="DART 공시 수집 생략(기존 dart_disclosures.json만 사용)")
    ap.add_argument("--no-news-fetch", action="store_true", help="detail.news 가 비어도 뉴스 RSS 호출 안 함")
    ap.add_argument("--holidays", default=str(invflow.HOLIDAYS_PATH), help="KRX 휴장일 JSON")
    ap.add_argument("--corp-cache", default=str(dart.DEFAULT_CORP_CACHE), help="DART corpCode 캐시 경로")
    ap.add_argument("--max-dart-calls", type=int, default=dart.DEFAULT_MAX_CALLS, help="DART 호출 상한")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        build_event_alerts(
            data_dir=Path(args.dir),
            watchlist_path=_resolve(args.watchlist),
            max_calls=max(0, args.max_calls),
            force=args.force,
            skip_dart=args.skip_dart,
            fetch_news=not args.no_news_fetch,
            holidays_path=_resolve(args.holidays),
            corp_cache_path=Path(args.corp_cache),
            dart_max_calls=max(0, args.max_dart_calls),
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("build_event_alerts 예외 (파이프라인 유지): %s", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
