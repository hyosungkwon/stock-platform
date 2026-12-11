"""pytest 공통 설정.

1) 저장소 루트를 sys.path 에 넣는다.
   `pytest -q tests`(콘솔 스크립트)로 실행하면 현재 디렉터리가 sys.path 에 자동으로
   들어가지 않아 `from core...`, `from utils...` 가 ModuleNotFoundError 로 수집 단계에서
   실패한다(`python -m pytest` 는 cwd 가 들어가서 우연히 통과). 루트를 직접 넣어 실행
   방식과 무관하게 같은 결과가 나오도록 한다.

2) streamlit 이 설치되지 않은 환경(CI, NAS 경량 컨테이너)에서는 최소 대역을 등록한다.
   `utils/file_io.py` 가 파일 상단에서 `import streamlit as st` 를 하고 `st.error` 를
   저장 실패 경로에서만 쓰기 때문에, 앱 로직 테스트(core/utils/scripts)까지 streamlit
   설치 요구로 막히지 않게 한다. 실제 streamlit 이 있으면 아무 것도 하지 않는다.
   ※ streamlit 자체 동작을 검증하는 테스트는 이 대역으로 통과시키지 말고
     `pytest.mark.skipif` 로 실제 설치 여부를 확인해 건너뛴다.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _install_streamlit_stub() -> None:
    try:
        import streamlit  # noqa: F401
        return
    except ModuleNotFoundError:
        pass

    stub = MagicMock(name="streamlit")
    stub._ci_stub = True
    sys.modules["streamlit"] = stub


_install_streamlit_stub()
