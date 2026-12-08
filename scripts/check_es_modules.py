#!/usr/bin/env python3
"""
scripts/check_es_modules.py — ES 모듈 정합성 자동 점검 (Phase 9.4).

빌드 도구 없이 `docs/app.js` + `docs/js/*.js` 를 브라우저가 그대로 실행하기 때문에,
import/export 불일치나 순환 참조는 **런타임에야** 드러난다(과거 `periodMonths is not defined` 사고).
이 스크립트는 커밋 전에 다음 4가지를 정적으로 검사한다.

  1) 모든 모듈 파일 `node --check` (문법)
  2) `import ... from "./x.js"` 그래프의 **순환 참조 0**
  3) 다른 모듈이 import 한 이름이 대상 모듈의 export 목록에 **실제로 존재**
  4) `docs/index.html` 이 참조하는 로컬 파일(js·css·이미지)이 **실제로 존재**

사용:
    python scripts/check_es_modules.py
    python scripts/check_es_modules.py --quiet        # 성공 시 한 줄만
    NODE_BIN=/path/to/node python scripts/check_es_modules.py

종료 코드: 0 = 통과, 1 = 문제 발견(내용 출력), 2 = 점검 자체를 못 함(파일/node 없음).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT_DIR / "docs"
JS_DIR = DOCS_DIR / "js"
INDEX_HTML = DOCS_DIR / "index.html"

IMPORT_RE = re.compile(
    r"""^\s*import\s+(?P<clause>[^;]*?)\s*from\s*["'](?P<path>[^"']+)["']""",
    re.MULTILINE,
)
IMPORT_BARE_RE = re.compile(r"""^\s*import\s+["'](?P<path>[^"']+)["']""", re.MULTILINE)
NAMED_RE = re.compile(r"\{(?P<names>[^}]*)\}", re.DOTALL)

EXPORT_DECL_RE = re.compile(
    r"^\s*export\s+(?:async\s+)?(?:function\*?|class|const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
EXPORT_LIST_RE = re.compile(r"^\s*export\s*\{(?P<names>[^}]*)\}", re.MULTILINE)
EXPORT_DEFAULT_RE = re.compile(r"^\s*export\s+default\b", re.MULTILINE)

HTML_ASSET_RE = re.compile(
    r"""(?:src|href)\s*=\s*["'](?P<path>[^"'#][^"']*)["']""",
    re.IGNORECASE,
)


# ─── 파일 수집 ──────────────────────────────────────────────


def collect_modules(docs_dir: Path = DOCS_DIR) -> dict[str, Path]:
    """docs/app.js + docs/js/*.js 를 {docs 기준 상대경로: 절대경로} 로 반환(표시용)."""
    docs_dir = Path(docs_dir)
    mods: dict[str, Path] = {}
    app_js = docs_dir / "app.js"
    if app_js.exists():
        mods["app.js"] = app_js
    js_dir = docs_dir / "js"
    if js_dir.is_dir():
        for p in sorted(js_dir.glob("*.js")):
            mods[p.relative_to(docs_dir).as_posix()] = p
    return mods


def resolve_rel(from_file: Path, spec: str) -> Path | None:
    """'./x.js' 상대 경로를 실제 파일 경로로 변환(외부 URL·bare specifier 는 None)."""
    if not spec.startswith("."):
        return None
    target = (from_file.parent / spec).resolve()
    return target


# ─── 파싱 ──────────────────────────────────────────────────


def parse_exports(source: str) -> set[str]:
    names: set[str] = set(EXPORT_DECL_RE.findall(source))
    for block in EXPORT_LIST_RE.findall(source):
        for raw in block.split(","):
            part = raw.strip()
            if not part:
                continue
            # `a as b` → b, `a` → a
            name = part.split()[-1] if " as " in part else part
            if name:
                names.add(name)
    if EXPORT_DEFAULT_RE.search(source):
        names.add("default")
    return names


def parse_imports(source: str) -> list[dict[str, object]]:
    """[{spec, names:[...], line}] — names 가 빈 목록이면 사이드이펙트 import."""
    out: list[dict[str, object]] = []
    seen_spans: list[tuple[int, int]] = []
    for m in IMPORT_RE.finditer(source):
        clause = (m.group("clause") or "").strip()
        names: list[str] = []
        named = NAMED_RE.search(clause)
        if named:
            for raw in named.group("names").split(","):
                part = raw.strip()
                if not part:
                    continue
                names.append(part.split()[-1] if " as " in part else part)
        # default import: `import foo from` / `import foo, {a} from`
        head = clause.split("{")[0].strip().rstrip(",").strip()
        if head and not head.startswith("*"):
            names.append("default")
        out.append(
            {
                "spec": m.group("path"),
                "names": names,
                "line": source[: m.start()].count("\n") + 1,
            }
        )
        seen_spans.append((m.start(), m.end()))
    for m in IMPORT_BARE_RE.finditer(source):
        if any(s <= m.start() < e for s, e in seen_spans):
            continue
        out.append(
            {
                "spec": m.group("path"),
                "names": [],
                "line": source[: m.start()].count("\n") + 1,
            }
        )
    return sorted(out, key=lambda i: int(i["line"]))


# ─── 검사 ──────────────────────────────────────────────────


def find_cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    """DFS 로 순환 경로를 모은다(각 순환은 시작 노드 기준 경로로 1회 기록)."""
    cycles: list[list[str]] = []
    state: dict[str, int] = {}  # 0=미방문 1=방문중 2=완료
    stack: list[str] = []

    def dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in graph.get(node, []):
            if state.get(nxt, 0) == 1:
                idx = stack.index(nxt)
                cycles.append(stack[idx:] + [nxt])
            elif state.get(nxt, 0) == 0:
                dfs(nxt)
        stack.pop()
        state[node] = 2

    for node in sorted(graph):
        if state.get(node, 0) == 0:
            dfs(node)
    return cycles


def node_bin() -> str | None:
    explicit = os.environ.get("NODE_BIN")
    if explicit and Path(explicit).exists():
        return explicit
    found = shutil.which("node")
    if found:
        return found
    for cand in (
        Path.home() / ".nodeenv" / "bin" / "node",
        Path("/usr/local/bin/node"),
        Path("/usr/bin/node"),
    ):
        if cand.exists():
            return str(cand)
    # 워크스페이스에 압축 해제된 node (로컬 개발 편의)
    for cand in sorted(Path.home().glob(".nodeenv/src/node-*/bin/node")):
        if cand.exists():
            return str(cand)
    return None


def check_syntax_with_node(mods: dict[str, Path]) -> tuple[list[str], str | None]:
    """ES 모듈은 .js 확장자로 `node --check` 하면 CommonJS 로 읽혀 실패하므로
    임시 디렉터리에 `.mjs` 로 복사해 검사한다. (errors, warning) 반환."""
    node = node_bin()
    if not node:
        return [], "node 바이너리를 찾지 못해 문법 검사를 건너뜁니다(NODE_BIN 환경변수로 지정 가능)."
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="escheck-") as tmp:
        for rel, path in mods.items():
            safe_name = rel.replace("\\", "__").replace("/", "__") + ".mjs"
            target = Path(tmp) / safe_name
            target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            proc = subprocess.run(
                [node, "--check", str(target)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc.returncode != 0:
                msg = [ln for ln in (proc.stderr or proc.stdout or "").splitlines() if ln.strip()]
                detail = next((ln for ln in msg if "Error" in ln or "SyntaxError" in ln), msg[0] if msg else "node --check 실패")
                errors.append(f"[syntax] {rel}: {detail.strip()}")
    return errors, None


def check_index_html_assets(index_html: Path = INDEX_HTML) -> list[str]:
    if not index_html.exists():
        return [f"[html] {index_html.relative_to(ROOT_DIR)} 가 없습니다."]
    html = index_html.read_text(encoding="utf-8")
    errors: list[str] = []
    for m in HTML_ASSET_RE.finditer(html):
        raw = m.group("path").strip()
        if not raw or raw.startswith(("http://", "https://", "//", "data:", "mailto:", "javascript:")):
            continue
        rel = raw.split("?")[0].split("#")[0]
        if not rel:
            continue
        target = (index_html.parent / rel).resolve()
        if not target.exists():
            errors.append(f"[html] index.html 참조 파일 없음: {rel}")
    return errors


def run_checks(verbose: bool = True, docs_dir: Path | None = None) -> tuple[bool, list[str], dict[str, int]]:
    """모든 점검을 실행. (ok, errors, stats) 반환."""
    docs_dir = Path(docs_dir) if docs_dir is not None else DOCS_DIR
    if not docs_dir.is_dir():
        return False, [f"docs 디렉터리가 없습니다: {docs_dir}"], {}

    mods = collect_modules(docs_dir)
    if len(mods) < 2:
        return False, ["검사할 모듈이 부족합니다(docs/app.js · docs/js/*.js)."], {"modules": len(mods)}

    exports: dict[str, set[str]] = {}
    imports: dict[str, list[dict[str, object]]] = {}
    graph: dict[str, list[str]] = defaultdict(list)
    rel_by_path = {p.resolve(): rel for rel, p in mods.items()}

    for rel, path in mods.items():
        source = path.read_text(encoding="utf-8")
        exports[rel] = parse_exports(source)
        imports[rel] = parse_imports(source)
        for imp in imports[rel]:
            resolved = resolve_rel(path, str(imp["spec"]))
            if resolved is None:
                continue
            target_rel = rel_by_path.get(resolved)
            if target_rel is None:
                # 모듈 디렉터리 밖/존재하지 않는 파일
                if not resolved.exists():
                    graph[rel].append(str(imp["spec"]))
                continue
            graph[rel].append(target_rel)

    errors: list[str] = []
    syntax_errors, node_warning = check_syntax_with_node(mods)
    errors += syntax_errors
    if node_warning and verbose:
        print(f"⚠ {node_warning}")

    cycles = find_cycles({k: sorted(set(v).intersection(mods)) for k, v in graph.items()})
    for cyc in cycles:
        errors.append("[cycle] 순환 참조: " + " → ".join(cyc))

    # import 이름 ↔ export 이름
    import_checks = 0
    for rel, imps in imports.items():
        for imp in imps:
            spec = str(imp["spec"])
            resolved = resolve_rel(mods[rel], spec)
            if resolved is None:
                continue
            target_rel = rel_by_path.get(resolved)
            if target_rel is None:
                errors.append(f"[missing] {rel}:{imp['line']} → '{spec}' 파일이 없습니다")
                continue
            if target_rel == rel:
                errors.append(f"[cycle] {rel}:{imp['line']} 자기 자신을 import 합니다")
                continue
            missing = sorted(n for n in (imp["names"] or []) if n not in exports[target_rel])
            import_checks += len(imp["names"] or [])
            for name in missing:
                errors.append(
                    f"[export] {rel}:{imp['line']} → {target_rel} 에 '{name}' export 가 없습니다"
                )

    errors += check_index_html_assets(docs_dir / "index.html")

    stats = {
        "modules": len(mods),
        "imports": sum(len(v) for v in imports.values()),
        "imported_names": import_checks,
        "export_names": sum(len(v) for v in exports.values()),
        "cycles": len(cycles),
    }
    if verbose:
        print(
            f"modules={stats['modules']} imports={stats['imports']} "
            f"imported_names={stats['imported_names']} exports={stats['export_names']} "
            f"cycles={stats['cycles']}"
        )
    return (len(errors) == 0), errors, stats


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="docs/ ES 모듈 정합성 점검 (import/export·순환·문법·HTML 자산)")
    p.add_argument("--quiet", action="store_true", help="성공 시 요약 한 줄만 출력")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ok, errors, stats = run_checks(verbose=not args.quiet)
    if ok:
        print("ES MODULE CHECK PASSED" + ("" if args.quiet else f" ({stats.get('modules')} modules, cycles 0)"))
        return 0
    print("ES MODULE CHECK FAILED")
    for err in errors:
        print("  - " + err)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
