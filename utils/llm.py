"""
utils/llm.py — LLM Provider 추상화 계층 (Gemini REST API / Ollama 로컬).

환경변수:
  - LLM_PROVIDER   : "gemini" | "ollama" | "none" (기본: "gemini" — 2026-12-23 기본 모델 Gemini 통일)
  - GEMINI_MODEL   : Gemini 모델명 (기본: "gemini-3.6-flash")
  - GEMINI_API_KEY : Gemini API 키 (NAS .env 또는 GitHub Secrets 전용)
"""

from __future__ import annotations

import logging
import os
import time

import requests

logger = logging.getLogger(__name__)

TIMEOUT = 25
_CACHE_TTL_SEC = 300
_avail_cache: dict[tuple[str, str], tuple[bool, float]] = {}


def get_provider() -> str:
    return os.getenv("LLM_PROVIDER", "gemini").strip().lower() or "gemini"


def get_gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-3.6-flash").strip() or "gemini-3.6-flash"


def get_gemini_key() -> str:
    return os.getenv("GEMINI_API_KEY", "").strip()


def clear_cache() -> None:
    _avail_cache.clear()


def available(model: str = "") -> bool:
    """현재 선택된 LLM provider가 호출 가능한지 확인 (5분 TTL 캐시)."""
    provider = get_provider()
    if provider in ("none", "off", "disabled"):
        return False
    if provider == "gemini":
        return bool(get_gemini_key())

    cache_key = (provider, model)
    now = time.time()
    cached = _avail_cache.get(cache_key)
    if cached and (now - cached[1]) < _CACHE_TTL_SEC:
        return cached[0]

    try:
        import ollama  # 지연 import (NAS 미설치 환경 대응)
        models = [m.model for m in ollama.list().models]
        ok = (model in models) if model else bool(models)
        _avail_cache[cache_key] = (ok, now)
        return ok
    except Exception:
        _avail_cache[cache_key] = (False, now)
        return False


def provider_name() -> str:
    """현재 선택된 provider 이름 (로깅·ai_debate.json 메타용)."""
    return get_provider()


def model_name() -> str:
    """현재 provider 의 모델 이름."""
    if get_provider() == "gemini":
        return get_gemini_model()
    return os.getenv("AI_MODEL", "llama3.1:latest").strip() or "llama3.1:latest"


def generate(prompt: str, model: str = "", temperature: float = 0.1, max_tokens: int | None = None) -> str:
    """
    텍스트 생성. 실패 시 예외를 전파하지 않고 빈 문자열("")을 반환하여
    상위 호출부(알림·대시보드)가 폴백 문구로 안전하게 이어가도록 합니다.

    max_tokens: 있으면 Gemini generationConfig.maxOutputTokens 로 전달합니다.
      (2027-01-01 P2: build_ai_debate 가 max_tokens=450 을 넘기는데 이 인자가 없어
       TypeError → 규칙 폴백으로 떨어지던 버그를 고치며 추가)
    """
    provider = get_provider()
    if provider in ("none", "off", "disabled"):
        return ""
    if provider == "gemini":
        api_key = get_gemini_key()
        if not api_key:
            logger.warning("GEMINI_API_KEY가 설정되지 않아 생성 요청을 건너뜁니다.")
            return ""
        fallback_model = "gemini-3.6-flash"
        gemini_model = get_gemini_model()
        models_to_try = [gemini_model]
        if gemini_model != fallback_model:
            models_to_try.append(fallback_model)

        gen_cfg: dict = {"temperature": temperature}
        if isinstance(max_tokens, int) and max_tokens > 0:
            gen_cfg["maxOutputTokens"] = int(max_tokens)
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
        }
        for idx, target_model in enumerate(models_to_try):
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{target_model}:generateContent?key={api_key}"
            )
            try:
                r = requests.post(url, json=body, timeout=TIMEOUT)
                if r.status_code == 404 and idx == 0 and len(models_to_try) > 1:
                    logger.warning(
                        "Gemini 모델 404(%s) — model_fallback=True (%s로 1회 재시도)",
                        target_model,
                        fallback_model,
                    )
                    continue
                r.raise_for_status()
                data = r.json()
                candidates = data.get("candidates") or []
                if not candidates:
                    return ""
                parts = candidates[0].get("content", {}).get("parts") or []
                text = "".join(str(p.get("text", "")) for p in parts).strip()
                return text
            except Exception as e:
                logger.warning("Gemini API 호출 실패 (%s): %s", target_model, e)
                return ""
        return ""

    try:
        import ollama  # 지연 import
        target_model = model or os.getenv("AI_MODEL", "llama3.1:latest")
        res = ollama.generate(
            model=target_model,
            prompt=prompt,
            options={"temperature": temperature},
        )
        return str(res.get("response", "")).strip()
    except Exception as e:
        logger.warning("Ollama 호출 실패: %s", e)
        return ""
