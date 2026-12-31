"""Phase 4 단위 테스트: Gemini LLM 전환, 폴백, ai_brief.json 1일 1회 제한.

P1(2A)에서 레거시 Streamlit 앱(main.py·views·utils/ai_logic.py)을 삭제하면서
Streamlit 기동·ai_logic 래퍼 검증을 제거하고, 운영에서 실제로 쓰는 `utils/llm.py`
직접 검증으로 바꿨습니다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_ai_brief import build_ai_brief  # noqa: E402
from utils import llm  # noqa: E402


def test_get_provider_defaults_to_gemini(monkeypatch):
    """12-23 결정: 코드 기본 LLM provider 는 gemini (미설정 시 ollama 아님)."""
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert llm.get_provider() == "gemini"


def test_gemini_provider_generate_returns_text(monkeypatch):
    """LLM_PROVIDER=gemini로 generate()가 응답 본문 텍스트를 반환하는지 검증."""
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    llm.clear_cache()

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = {
        "candidates": [{
            "content": {
                "parts": [{
                    "text": "현재 시장은 중립 구간입니다. 금리 변동성을 주시해야 합니다. 분할 매수 전략이 유효합니다."
                }]
            }
        }]
    }
    mock_post = MagicMock(return_value=fake_resp)
    monkeypatch.setattr(llm.requests, "post", mock_post)

    assert llm.available() is True
    out = llm.generate("시장 브리핑을 3문장으로 써라", temperature=0.1)
    assert "중립 구간" in out
    assert mock_post.called
    assert "gemini-2.5-flash:generateContent" in mock_post.call_args.args[0]


def test_gemini_missing_key_and_http_error_fallback(monkeypatch):
    """키 누락 또는 HTTP 오류 시 예외 없이 빈 문자열을 반환해야 합니다(상위에서 폴백)."""
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    llm.clear_cache()

    assert llm.available() is False
    assert llm.generate("프롬프트") == ""

    # 키가 있어도 HTTP 오류가 나면 죽지 않고 빈 문자열 반환
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.setattr(llm.requests, "post", MagicMock(side_effect=RuntimeError("network down")))
    assert llm.generate("프롬프트") == ""


def test_build_ai_brief_once_per_day_and_validator_clean(tmp_path: Path, monkeypatch):
    """ai_brief.json이 하루 1회만 LLM을 호출하고, L2 누출 없이 생성되는지 검증."""
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    llm.clear_cache()

    (tmp_path / "market.json").write_text(json.dumps({
        "schema": 1, "usdkrw": 1350.0,
        "indices": [{"name": "KOSPI", "price": 5300, "change_pct_1d": 0.5}],
        "top_candidates": [{"name": "셀트리온", "final_score": 5, "rsi": 45.0}],
    }), encoding="utf-8")
    (tmp_path / "signals.json").write_text(json.dumps({
        "schema": 1, "market": {"KOSPI": {"description": "KOSPI 중립"}, "SPY": {"description": "SPY 약세"}},
    }), encoding="utf-8")

    call_count = {"n": 0}

    def _fake_generate(prompt, model="", temperature=0.1):
        call_count["n"] += 1
        return "테스트 AI 시장 브리핑 1문장. 2문장. 3문장."

    monkeypatch.setattr(llm, "generate", _fake_generate)

    first = build_ai_brief(tmp_path)
    second = build_ai_brief(tmp_path)
    assert first["source"] == "llm"
    assert second["summary"] == first["summary"]
    assert call_count["n"] == 1  # 하루 1회 캐시 적중


def test_requirements_split_and_legacy_removed():
    """레거시 requirements.txt 는 삭제됐고, snapshot / NAS 요구사항 분리는 유지."""
    assert not (ROOT / "requirements.txt").exists()
    assert not (ROOT / "main.py").exists()
    assert not (ROOT / "views").exists()
    snap = (ROOT / "requirements-snapshot.txt").read_text(encoding="utf-8").lower()
    nas = (ROOT / "requirements-nas.txt").read_text(encoding="utf-8").lower()
    assert "streamlit" not in snap and "ollama" not in snap
    assert "ollama" not in nas and "easyocr" not in nas and "pillow" not in nas
    assert "fastapi" in nas
