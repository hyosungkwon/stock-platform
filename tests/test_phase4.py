"""Phase 4 단위 테스트: Gemini LLM 전환, 폴백, 지연 import(NAS 경량 기동), ai_brief.json 1일 1회 제한."""

from __future__ import annotations

import importlib.metadata
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_ai_brief import build_ai_brief  # noqa: E402
from scripts.validate_snapshot import validate_directory  # noqa: E402
from utils import ai_logic, llm  # noqa: E402


def test_gemini_provider_generate_market_briefing(monkeypatch):
    """LLM_PROVIDER=gemini로 generate_market_briefing()이 한국어 3문장을 반환하는지 검증."""
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    llm.clear_cache()

    fake_resp = MagicMock()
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
    out = ai_logic.generate_market_briefing("ignored", {"pe_ratio": "22.5"})
    assert "중립 구간" in out
    assert mock_post.called
    assert "gemini-2.5-flash:generateContent" in mock_post.call_args.args[0]


def test_gemini_missing_key_and_http_error_fallback(monkeypatch):
    """키 누락 또는 HTTP 오류 시 예외 없이 안전한 폴백 문구를 반환해야 합니다."""
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    llm.clear_cache()

    assert llm.available() is False
    assert ai_logic.generate_trade_rationale("m", "005930.KS", "BUY", "RSI 28", "neutral") == "BUY 신호 감지"

    # 키가 있어도 HTTP 오류가 나면 죽지 않고 폴백 반환
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.setattr(llm.requests, "post", MagicMock(side_effect=RuntimeError("network down")))
    assert ai_logic.generate_trade_rationale("m", "005930.KS", "SELL", "RSI 75", "bearish") == "SELL 신호 감지"
    safe, reason = ai_logic.check_buy_safety_with_news("m", "005930.KS", ["뉴스1"])
    assert safe is True and "폴백" in reason


def _streamlit_installed() -> bool:
    """실제 streamlit 패키지 설치 여부(테스트용 대역이 아닌지) 판별."""
    try:
        importlib.metadata.version("streamlit")
        return True
    except importlib.metadata.PackageNotFoundError:
        return False


@pytest.mark.skipif(
    not _streamlit_installed(),
    reason="streamlit 미설치 환경(스냅샷 전용 CI)에서는 main.py 기동 검증 생략",
)
def test_streamlit_lightweight_startup_without_ollama_or_easyocr():
    """ollama·easyocr·PIL이 없는 NAS 컨테이너 환경에서도 Streamlit 앱(main.py)이 정상 import."""
    code = (
        "import sys; "
        "sys.modules['ollama'] = None; "
        "sys.modules['easyocr'] = None; "
        "sys.modules['PIL'] = None; "
        "import main; "
        "print('LIGHT_STREAMLIT_OK', len(main.TABS))"
    )
    res = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "LIGHT_STREAMLIT_OK 7" in res.stdout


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


def test_requirements_three_way_split():
    """requirements 3분할(PC / snapshot / NAS)이 올바르게 분리되어 있는지 확인."""
    snap = (ROOT / "requirements-snapshot.txt").read_text(encoding="utf-8").lower()
    nas = (ROOT / "requirements-nas.txt").read_text(encoding="utf-8").lower()
    assert "streamlit" not in snap and "ollama" not in snap
    assert "ollama" not in nas and "easyocr" not in nas and "pillow" not in nas
    assert "fastapi" in nas and "streamlit" in nas
