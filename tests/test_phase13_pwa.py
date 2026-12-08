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
