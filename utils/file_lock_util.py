"""
file_lock_util.py — 크로스 플랫폼 안전 JSON I/O 유틸

Windows에는 fcntl이 없으므로 filelock 라이브러리를 사용합니다.
설치: pip install filelock
"""
import json
import os
import logging

try:
    from filelock import FileLock
    FILELOCK_AVAILABLE = True
except ImportError:
    FILELOCK_AVAILABLE = False
    logging.warning("filelock 미설치. 파일 잠금 없이 동작합니다. `pip install filelock`을 권장합니다.")

logger = logging.getLogger(__name__)


def load_json_safe(file_path: str, default_type: str = "list"):
    """
    JSON 파일을 안전하게 로드. 파일 잠금 적용.

    Args:
        file_path:    읽을 JSON 파일 경로
        default_type: 기본값 타입 ("list" 또는 "dict")

    Returns:
        파싱된 데이터 또는 기본값
    """
    default = [] if default_type == "list" else {"balance": 10_000_000.0, "holdings": {}}

    if not os.path.exists(file_path):
        return default

    def _read():
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if default_type == "dict" and "balance" not in data:
            return default
        return data

    try:
        if FILELOCK_AVAILABLE:
            lock = FileLock(file_path + ".lock", timeout=10)
            with lock:
                return _read()
        else:
            return _read()
    except Exception as e:
        logger.error(f"JSON 로드 실패 ({file_path}): {e}")
        return default


def save_json_safe(file_path: str, data) -> bool:
    """
    JSON 파일을 원자적으로 저장 (tmp → replace). 파일 잠금 적용.

    Args:
        file_path: 저장할 JSON 파일 경로
        data:      저장할 데이터

    Returns:
        성공 여부
    """
    temp_file = file_path + ".tmp"

    def _write():
        with open(temp_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
        os.replace(temp_file, file_path)

    try:
        if FILELOCK_AVAILABLE:
            lock = FileLock(file_path + ".lock", timeout=10)
            with lock:
                _write()
        else:
            _write()
        return True
    except Exception as e:
        logger.error(f"JSON 저장 실패 ({file_path}): {e}")
        if os.path.exists(temp_file):
            try:
                os.remove(temp_file)
            except OSError:
                pass
        return False
