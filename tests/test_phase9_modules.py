"""Phase 9.4 단위 테스트: ES 모듈 정합성 점검 스크립트(check_es_modules) 자기 검증."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.check_es_modules import (  # noqa: E402
    find_cycles,
    parse_exports,
    parse_imports,
    run_checks,
)


def test_parse_imports_named_and_default():
    src = (
        'import { a, b as c } from "./x.js";\n'
        'import def from "./y.js";\n'
        'import "./side.js";\n'
        'import * as ns from "./z.js";\n'
    )
    imps = parse_imports(src)
    specs = [i["spec"] for i in imps]
    assert specs == ["./x.js", "./y.js", "./side.js", "./z.js"]
    assert imps[0]["names"] == ["a", "c"]
    assert "default" in imps[1]["names"]
    assert imps[2]["names"] == []
    # namespace import 는 이름 검사 대상이 아니다
    assert "default" not in imps[3]["names"]


def test_parse_exports_forms():
    src = (
        "export const A = 1;\n"
        "export function b() {}\n"
        "export async function c() {}\n"
        "export class D {}\n"
        "const e = 1;\n"
        'export { e as f, e };\n'
    )
    names = parse_exports(src)
    for expected in ("A", "b", "c", "D", "f", "e"):
        assert expected in names


def test_find_cycles_detects_loop():
    graph = {"a": ["b"], "b": ["c"], "c": ["a"], "d": []}
    cycles = find_cycles(graph)
    assert len(cycles) == 1
    assert set(cycles[0][:-1]) == {"a", "b", "c"}


def test_live_docs_modules_pass():
    """실제 docs/ 모듈이 순환 0 · 미정의 import 0 으로 통과해야 한다."""
    ok, errors, stats = run_checks(verbose=False)
    assert ok, errors
    assert stats["modules"] >= 12
    assert stats["cycles"] == 0


def _write_fixture(tmp_path: Path, broken_import: str | None, cycle: bool = False) -> Path:
    docs = tmp_path / "docs"
    (docs / "js").mkdir(parents=True)
    (docs / "index.html").write_text(
        '<html><head><link rel="stylesheet" href="style.css"></head>'
        '<body><script type="module" src="app.js"></script></body></html>',
        encoding="utf-8",
    )
    (docs / "style.css").write_text("body{}", encoding="utf-8")
    a_extra = 'import { x } from "./b.js";\nexport const ax = x;\n' if cycle else ""
    (docs / "js" / "a.js").write_text(
        'export const foo = 1;\nexport function bar() {}\n' + a_extra, encoding="utf-8"
    )
    b_extra = 'import { bar } from "./a.js";\nexport const useBar = bar;\n' if cycle else ""
    (docs / "js" / "b.js").write_text('export const x = 2;\n' + b_extra, encoding="utf-8")
    bad = f'import {{ {broken_import} }} from "./js/a.js";\n' if broken_import else ""
    (docs / "app.js").write_text(
        bad + 'import { foo } from "./js/a.js";\nconsole.log(foo);\n', encoding="utf-8"
    )
    return docs


def test_detects_missing_export(tmp_path: Path):
    docs = _write_fixture(tmp_path, broken_import="nope")
    ok, errors, _stats = run_checks(verbose=False, docs_dir=docs)
    assert not ok
    assert any("'nope' export 가 없습니다" in e for e in errors)


def test_detects_cycle(tmp_path: Path):
    docs = _write_fixture(tmp_path, broken_import=None, cycle=True)
    ok, errors, _stats = run_checks(verbose=False, docs_dir=docs)
    assert not ok
    assert any("[cycle]" in e for e in errors)


def test_detects_missing_html_asset(tmp_path: Path):
    docs = _write_fixture(tmp_path, broken_import=None)
    (docs / "index.html").write_text('<script type="module" src="missing.js"></script>', encoding="utf-8")
    ok, errors, _stats = run_checks(verbose=False, docs_dir=docs)
    assert not ok
    assert any("index.html 참조 파일 없음" in e for e in errors)
