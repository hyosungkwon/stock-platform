"""pytest 공통 설정.

저장소 루트를 sys.path 에 넣는다.
`pytest -q tests`(콘솔 스크립트)로 실행하면 현재 디렉터리가 sys.path 에 자동으로
들어가지 않아 `from core...`, `from utils...` 가 ModuleNotFoundError 로 수집 단계에서
실패한다(`python -m pytest` 는 cwd 가 들어가서 우연히 통과). 루트를 직접 넣어 실행
방식과 무관하게 같은 결과가 나오도록 한다.

(P1 2A: 레거시 Streamlit 앱 삭제로 streamlit 을 import 하는 모듈이 저장소에서 사라져
Streamlit 대역 스텁은 제거했습니다.)
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
