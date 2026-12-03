"""
data/ai.py — AI 분석 기록 저장소

변경 사항:
- type 파라미터를 entry_type으로 이름 변경 (Python 내장 이름 충돌 방지)
- save_json 실패 시 예외를 catch하고 False 반환 (무음 실패 방지)
- timestamp 형식을 daemon과 통일 ("%Y-%m-%d %H:%M:%S")
- 히스토리 삭제 기준 명확화: 최대 100건 (기존 50건에서 상향)
- load_ai_history 반환 타입 보장 (항상 list)
- 경로 오류 시 로깅으로 경고
"""
import logging
from datetime import datetime
from config import AI_HISTORY_FILE
from utils.file_io import load_json, save_json

logger = logging.getLogger(__name__)

MAX_HISTORY_SIZE = 100   # 보관할 최대 AI 분석 기록 수
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"   # daemon과 동일한 형식


def load_ai_history() -> list:
    """
    AI 분석 기록을 로드.

    Returns:
        분석 기록 리스트. 파일이 없거나 오류 시 빈 리스트 반환.
    """
    try:
        data = load_json(AI_HISTORY_FILE)
        if data is None:
            return []
        if not isinstance(data, list):
            logger.warning(f"AI 히스토리 파일 형식 오류: list가 아닌 {type(data).__name__} 반환됨. 빈 리스트로 초기화.")
            return []
        return data
    except Exception as e:
        logger.error(f"AI 히스토리 로드 실패 ({AI_HISTORY_FILE}): {e}")
        return []


def save_ai_analysis(entry_type: str, ticker: str, name: str, content: str) -> bool:
    """
    AI 분석 결과를 기록에 저장.

    Args:
        entry_type: 기록 유형 (예: "report", "sentiment", "strategy")
        ticker:     종목 티커 (예: "AAPL")
        name:       종목명 또는 분석 대상 이름
        content:    AI가 생성한 분석 내용

    Returns:
        저장 성공 여부 (True/False)
    """
    if not content or not content.strip():
        logger.warning(f"save_ai_analysis: {ticker} 빈 콘텐츠는 저장하지 않습니다.")
        return False

    history = load_ai_history()

    entry = {
        "timestamp": datetime.now().strftime(TIMESTAMP_FORMAT),
        "type":      entry_type,
        "ticker":    ticker,
        "name":      name,
        "content":   content.strip()
    }

    # 최신 기록을 앞에 삽입 후 최대 크기로 자름
    history.insert(0, entry)
    history = history[:MAX_HISTORY_SIZE]

    try:
        save_json(AI_HISTORY_FILE, history)
        return True
    except Exception as e:
        logger.error(f"AI 분석 기록 저장 실패 ({AI_HISTORY_FILE}): {e}")
        return False


def get_latest_analysis(ticker: str, entry_type: str = "report") -> dict | None:
    """
    특정 종목의 가장 최근 분석 기록 반환.

    Args:
        ticker:     종목 티커
        entry_type: 기록 유형 필터

    Returns:
        가장 최근 분석 기록 dict 또는 None
    """
    history = load_ai_history()
    for entry in history:
        if entry.get("ticker") == ticker and entry.get("type") == entry_type:
            return entry
    return None
