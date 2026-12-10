"""tests/test_phase13_pwa.py — Phase 13-5 PWA manifest · 아이콘 · Service Worker 검증."""

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


def test_pwa_manifest_and_icons_exist():
    manifest_path = DOCS / "manifest.json"
    assert manifest_path.exists()
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert doc["display"] == "standalone"
    assert doc["theme_color"] == "#0b1120"
    assert len(doc["icons"]) >= 2
    for icon in doc["icons"]:
        assert (DOCS / icon["src"]).exists(), f"icon missing: {icon['src']}"

    html = (DOCS / "index.html").read_text(encoding="utf-8")
    assert 'rel="manifest" href="manifest.json"' in html
    assert 'rel="apple-touch-icon"' in html


def test_service_worker_syntax_and_api_bypass():
    sw_path = DOCS / "sw.js"
    assert sw_path.exists()
    src = sw_path.read_text(encoding="utf-8")
    # 인증/외부 API는 절대 캐시하지 않아야 함
    for host in ("api.github.com", "api.telegram.org", "generativelanguage.googleapis.com"):
        assert host in src

    node_exe = shutil.which("node")
    if node_exe:
        proc = subprocess.run([node_exe, "--check", str(sw_path)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_service_worker_cache_version_and_shell_freshness():
    """배포 후 옛 JS 가 남지 않게: 캐시 이름에 버전이 들어가고 셸 코드는 Network-First."""
    src = (DOCS / "sw.js").read_text(encoding="utf-8")
    # 캐시 이름이 고정 문자열이 아니라 버전 상수를 포함한다.
    assert "const SW_VERSION = \"" in src
    assert "SHELL_CACHE = `stock-platform-shell-${SW_VERSION}`" in src
    # app.js·style.css·index.html 은 Network-First 로 새 배포를 바로 받는다.
    assert 'url.pathname.endsWith("/app.js")' in src
    assert 'cache: "no-cache"' in src

    app = (DOCS / "app.js").read_text(encoding="utf-8")
    # sw.js 자체를 HTTP 캐시(max-age=600)에 가두지 않고 매번 확인한다.
    assert 'updateViaCache: "none"' in app
    assert "controllerchange" in app


def test_sw_version_bump_script_advances_version():
    """scripts/bump_sw_cache.py — 같은 날 재실행하면 a→b, 라벨을 주면 라벨이 붙는다."""
    import sys
    sys.path.insert(0, str(ROOT))
    from scripts.bump_sw_cache import next_version, read_version

    src = (DOCS / "sw.js").read_text(encoding="utf-8")
    current = read_version(src)
    assert current
    bumped = next_version(current, None)
    assert bumped != current
    assert next_version("2026-12-10a", None).endswith(("a", "b"))
    assert next_version("2026-12-10a", "p1").endswith("p1")
    assert next_version("2026-12-10a", None) == next_version("2026-12-10a", None)
