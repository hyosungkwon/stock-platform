"""
ai_logic.py — Ollama 기반 AI 분석 로직 (v3 최종 통합판)
"""
import re
import json
import logging
import time
from typing import TypedDict
from data.ai import save_ai_analysis

logger = logging.getLogger(__name__)

try:
    import ollama
    OLLAMA_AVAILABLE = True
except ImportError:
    OLLAMA_AVAILABLE = False
    logger.warning("ollama 패키지가 설치되지 않았습니다.")

# 설정값
MAX_CONTEXT_LENGTH  = 3000
MAX_NEWS_FOR_SAFETY = 20
INFERENCE_TEMPERATURE = 0.1

_ollama_cache = {}
_CACHE_TTL_SEC = 300

def _check_ollama(model: str) -> bool:
    if not OLLAMA_AVAILABLE: return False
    now = time.time()
    if model in _ollama_cache and (now - _ollama_cache[model][1]) < _CACHE_TTL_SEC:
        return _ollama_cache[model][0]
    try:
        available = [m.model for m in ollama.list().models]
        ok = model in available
        _ollama_cache[model] = (ok, now)
        return ok
    except:
        return False

def _generate(model: str, prompt: str) -> str:
    response = ollama.generate(model=model, prompt=prompt, options={"temperature": INFERENCE_TEMPERATURE})
    return response.get('response', '').strip()

def _extract_json(raw: str) -> dict | None:
    match = re.search(r'\{.*\}', raw, re.DOTALL)
    if not match: return None
    try: return json.loads(match.group())
    except: return None

# --- 기존 함수들 복구 ---

def generate_ai_analysis(model: str, ticker: str, name: str, context: str) -> str | None:
    if not _check_ollama(model): return None
    prompt = f"당신은 주식 분석가입니다. {ticker}에 대해 분석하세요.\n{context}"
    return _generate(model, prompt)

def generate_market_briefing(model: str, market_data: dict) -> str:
    """거시 지표 데이터를 바탕으로 AI 시장 브리핑 생성"""
    if not _check_ollama(model): return "AI 브리핑 도구 준비 중..."
    
    prompt = (
        f"당신은 글로벌 매크로 분석가입니다. 아래 지표를 종합하여 현재 시장 상황을 딱 3문장으로 브리핑하세요.\n\n"
        f"- S&P 500 P/E: {market_data.get('pe_ratio', 'N/A')}\n"
        f"- 시장 건강도(50일 상회%): {market_data.get('breadth_50', 'N/A')}%\n"
        f"- 장단기 금리차(10Y-3M): {market_data.get('yield_spread', 'N/A')}\n"
        f"- Fear & Greed 지수: {market_data.get('fear_greed', 'N/A')}\n"
        f"- 주요 뉴스: {market_data.get('news_titles', 'N/A')}\n\n"
        f"지침: 현재 시장의 핵심 성격(과열/침체/중립), 주의해야 할 리스크, 그리고 투자자가 취해야 할 태도를 한국어로 간결하게 답하세요."
    )
    return _generate(model, prompt)

def analyze_news_sentiment(model: str, news_titles: list[str]) -> dict | None:
    if not _check_ollama(model): return None
    prompt = f"뉴스 분석하세요. JSON으로 답하세요: {news_titles}"
    raw = _generate(model, prompt)
    return _extract_json(raw)

def generate_trade_rationale(model: str, ticker: str, action: str, sig_details: str, market_trend: str) -> str:
    if not _check_ollama(model): return f"{action} 신호 감지"
    prompt = f"전문 트레이더로서 {ticker} {action} 이유를 한 문장으로 요약하세요. 지표: {sig_details}, 시장: {market_trend}"
    return _generate(model, prompt)

def check_buy_safety_with_news(model: str, ticker: str, news_list: list) -> tuple[bool, str]:
    """[백그라운드 전용] 뉴스 악재 점검 — 매매 판단 메인 흐름에서 호출하지 말 것."""
    if not news_list or not _check_ollama(model): return True, "안전"
    prompt = f"전문가로서 {ticker} 뉴스 확인. 악재가 있나? 결과: SAFE/DANGER, 이유: <30자> 형식으로 답하라. 뉴스: {news_list[:5]}"
    reply = _generate(model, prompt)
    is_safe = "SAFE" in reply.upper()
    return is_safe, reply


def _build_chart_volume_context(sig: dict) -> str:
    """
    sig dict에서 차트 패턴·거래량·멀티타임프레임 정보를 추출해
    AI 프롬프트용 문자열로 반환합니다.
    """
    snap_d  = sig.get("daily",  {}).get("snapshot", {})
    snap_w  = sig.get("weekly", {}).get("snapshot", {})
    market  = sig.get("market_filter", {})

    # 거래량 관련
    vol_ratio  = sig.get("volume_ratio",    snap_d.get("volume_ratio",   "N/A"))  # 평균 대비 배율
    vol_surge  = sig.get("volume_surge",    snap_d.get("volume_surge",   False))  # 급등 여부
    breakout   = sig.get("breakout",        snap_d.get("breakout",       False))  # 돌파 여부
    atr        = sig.get("atr",             snap_d.get("atr",            "N/A"))  # 변동성

    # 차트 지표
    rsi_d      = snap_d.get("rsi",          "N/A")
    macd_d     = snap_d.get("macd",         "N/A")
    macd_hist  = snap_d.get("macd_hist",    "N/A")
    stoch_k    = snap_d.get("stoch_k",      "N/A")
    stoch_d    = snap_d.get("stoch_d",      "N/A")
    bb_upper   = snap_d.get("bb_upper",     "N/A")
    bb_lower   = snap_d.get("bb_lower",     "N/A")
    bb_width   = snap_d.get("bb_width",     "N/A")

    # 주봉
    rsi_w      = snap_w.get("rsi",          "N/A")
    macd_w     = snap_w.get("macd",         "N/A")
    bb_width_w = snap_w.get("bb_width",     "N/A")

    # 멀티타임프레임 합의
    tf_agreement = sig.get("tf_agreement", "N/A")

    lines = [
        f"[일봉] RSI={rsi_d}, MACD={macd_d}(hist={macd_hist}), Stoch K={stoch_k}/D={stoch_d}",
        f"[볼린저] Upper={bb_upper}, Lower={bb_lower}, Width={bb_width}",
        f"[주봉]  RSI={rsi_w}, MACD={macd_w}, BB폭={bb_width_w}",
        f"[거래량] 평균대비={vol_ratio}배, 급등={vol_surge}, 돌파={breakout}, ATR={atr}",
        f"[시장]  추세={market.get('trend','N/A')}, SPY RSI={market.get('spy_rsi','N/A')}, 점수보정={market.get('score_adj','N/A')}",
        f"[TF합의] {tf_agreement}",
        f"[신호목록] {'; '.join(sig.get('signals', []))}",
    ]
    return "\n".join(lines)


def check_buy_signal_with_chart(
    model: str, ticker: str, sig: dict, price_krw: float
) -> dict:
    """
    뉴스 없이 차트·거래량·지표만으로 매수 적합성을 판단합니다.
    반환값: {"should_buy": bool, "confidence": "HIGH"|"MEDIUM"|"LOW", "reason": str}
    """
    default = {"should_buy": True, "confidence": "MEDIUM", "reason": "AI 판단 불가 — 지표 신호 우선"}
    if not _check_ollama(model):
        return default

    ctx = _build_chart_volume_context(sig)
    score = sig.get("final_score", 0)

    prompt = (
        f"당신은 퀀트 트레이더입니다. 아래 차트·지표·거래량 데이터만으로 {ticker} 매수 적합성을 판단하세요.\n\n"
        f"[현재가] {price_krw:,.0f}원  [종합점수] {score}/10\n"
        f"{ctx}\n\n"
        f"판단 기준:\n"
        f"- 거래량 급등(volume_surge=True) + 돌파(breakout=True) 동반 시 신뢰도 높음\n"
        f"- RSI 30~60 구간에서의 매수가 과매수 위험 낮음\n"
        f"- 일봉·주봉 MACD 동시 양전환이면 confidence=HIGH\n"
        f"- BB폭 축소 후 확장 시작은 추세 전환 신호\n"
        f"- SPY 하락장(시장 추세=bearish)에서는 confidence를 한 단계 낮출 것\n\n"
        f"반드시 아래 JSON 형식으로만 답하세요:\n"
        f'{{"should_buy": true/false, "confidence": "HIGH/MEDIUM/LOW", "reason": "<이유 40자 이내>"}}'
    )
    raw = _generate(model, prompt)
    parsed = _extract_json(raw)
    if not parsed:
        return default
    return {
        "should_buy":  bool(parsed.get("should_buy", True)),
        "confidence":  parsed.get("confidence", "MEDIUM"),
        "reason":      parsed.get("reason", ""),
    }

def generate_trading_strategy(model: str, ticker: str, current_price: float, sig: dict) -> str:
    if not _check_ollama(model): return "AI 전략 분석 도구 준비 중..."
    sig_summary = "; ".join(sig.get("signals", []))
    prompt = (
        f"전문 애널리스트로서 {ticker} 현재가 {current_price:,.2f}원과 지표({sig_summary})를 보고 매매 전략을 수립하세요.\n"
        f"반드시 다음 항목을 포함하여 리포트 형식으로 작성:\n"
        f"- 적정 매수가: (가격대)\n- 1차 목표가: (가격)\n- 손절가: (가격)\n- 매매 전략 요약: (한 문장)\n"
    )
    return _generate(model, prompt)

def generate_weekly_report(model: str, portfolio_ctx: str) -> str | None:
    """포트폴리오 주간 리포트 생성. Ollama 미사용 시 None 반환."""
    if not _check_ollama(model):
        return None
    prompt = (
        "당신은 전문 포트폴리오 매니저입니다. 아래 포트폴리오 데이터를 바탕으로 "
        "주간 리포트를 한국어 마크다운으로 작성하세요.\n\n"
        f"{portfolio_ctx}\n\n"
        "다음 구조를 반드시 지키세요 (각 섹션 2~4문장):\n"
        "## 🎯 주간 종합 평가\n"
        "## 📈 강점 종목\n"
        "## ⚠️ 주의 종목\n"
        "## 📋 이번 주 액션 아이템 (구체적 3가지)\n"
        "## 🌐 시장 환경 코멘트"
    )
    return _generate(model, prompt)


# --- 누락되었던 함수 복구 ---

class RebalancePlan(TypedDict):
    sell: list[str]
    buy: list[str]
    rationale: str
    raw: str

def generate_rich_trade_analysis(
    model: str, ticker: str, action: str, sig: dict,
    raw_news: list, price_krw: float, exchange_rate: float
) -> dict:
    """
    매매 체결 후 백그라운드에서 호출되는 종합 분석 리포트.
    차트·거래량·지표 + 뉴스 맥락을 모두 포함합니다.
    반환값 키: chart_pattern, volume_analysis, indicator_interp,
               news_context, market_context, risk_factors, conclusion
    """
    empty = {
        "chart_pattern":    "분석 불가",
        "volume_analysis":  "분석 불가",
        "indicator_interp": "분석 불가",
        "news_context":     "뉴스 없음",
        "market_context":   "분석 불가",
        "risk_factors":     "분석 불가",
        "conclusion":       f"{ticker} {action} 신호 감지",
    }
    if not _check_ollama(model):
        return empty

    news_titles = [n.get("title", "") for n in raw_news[:5] if n.get("title")]
    ctx         = _build_chart_volume_context(sig)

    prompt = (
        f"당신은 전문 퀀트 애널리스트입니다. {ticker}의 {action} 매매에 대해 종합 분석 리포트를 작성하세요.\n\n"
        f"[현재가] {price_krw:,.0f}원 (환율: {exchange_rate:,.0f})\n"
        f"{ctx}\n"
        f"[최근 뉴스] {news_titles}\n\n"
        f"반드시 아래 JSON 형식으로만 답하세요:\n"
        f'{{"chart_pattern":"<차트 패턴 분석>","volume_analysis":"<거래량 해석>",'
        f'"indicator_interp":"<지표 해석>","news_context":"<뉴스 맥락>",'
        f'"market_context":"<시장 환경>","risk_factors":"<리스크 요인>",'
        f'"conclusion":"<최종 결론 한 문장>"}}'
    )
    raw = _generate(model, prompt)
    parsed = _extract_json(raw)
    if not parsed:
        return empty
    for key in empty:
        parsed.setdefault(key, empty[key])
    return parsed


def check_sell_signal_with_ai(
    model: str, ticker: str, sig: dict,
    buy_price: float, current_price: float,
    raw_news: list = None,   # 하위 호환용 — 판단에는 사용하지 않음
) -> dict:
    """
    차트·거래량·지표만으로 매도 여부를 판단합니다. (뉴스는 판단에서 제외)
    반환값: {"should_sell": bool, "urgency": "HIGH"|"MEDIUM"|"LOW", "reason": str}
    """
    default = {"should_sell": False, "urgency": "LOW", "reason": "AI 판단 불가"}
    if not _check_ollama(model):
        return default

    pnl_pct = ((current_price - buy_price) / buy_price * 100) if buy_price > 0 else 0.0
    ctx     = _build_chart_volume_context(sig)
    score   = sig.get("final_score", 0)

    prompt = (
        f"당신은 리스크 관리 전문가입니다. 차트·지표·거래량 데이터만으로 {ticker} 매도 여부를 판단하세요.\n\n"
        f"[매수가] {buy_price:,.0f}원 → [현재가] {current_price:,.0f}원 ({pnl_pct:+.1f}%)  [종합점수] {score}/10\n"
        f"{ctx}\n\n"
        f"매도 판단 기준:\n"
        f"- RSI 70 이상 과매수 + MACD 하향교차 → HIGH\n"
        f"- 거래량 급감 + 가격 횡보(BB폭 축소 지속) → MEDIUM\n"
        f"- 수익률 +15% 이상 + 주봉 RSI 과매수 → MEDIUM~HIGH\n"
        f"- 손실 -5% 이상 + 거래량 급증 하락 → HIGH\n"
        f"- 시장 하락장(bearish) + 종목 하락 신호 동시 → HIGH\n\n"
        f"반드시 아래 JSON 형식으로만 답하세요:\n"
        f'{{"should_sell": true/false, "urgency": "HIGH/MEDIUM/LOW", "reason": "<이유 40자 이내>"}}'
    )
    raw = _generate(model, prompt)
    parsed = _extract_json(raw)
    if not parsed:
        return default
    return {
        "should_sell": bool(parsed.get("should_sell", False)),
        "urgency":     parsed.get("urgency", "LOW"),
        "reason":      parsed.get("reason", ""),
    }


def generate_rebalance_strategy(model: str, portfolio_summary: str,
                                 candidates: str, cash_total: float,
                                 st_module=None) -> RebalancePlan | None:
    """리밸런싱 계획 생성."""
    if not _check_ollama(model): return None
    prompt = (
        f"당신은 퀀트 투자 전략가입니다. 아래 데이터를 분석하여 리밸런싱 계획을 JSON으로 반환하세요.\n\n"
        f"[현재 포트폴리오]\n{portfolio_summary}\n"
        f"[가용 현금] {cash_total:,.0f}원\n\n"
        f"[매수 후보군]\n{candidates}\n\n"
        f"반드시 아래 JSON 형식으로만 답변하세요:\n"
        f'{{"sell": ["<ticker1>"], "buy": ["<ticker1>"], "rationale": "<전략 근거>"}}'
    )
    raw = _generate(model, prompt)
    parsed = _extract_json(raw)
    if not parsed: return None
    return RebalancePlan(sell=parsed.get("sell", []), buy=parsed.get("buy", []), rationale=parsed.get("rationale", ""), raw=raw)