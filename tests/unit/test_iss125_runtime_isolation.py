"""ISS-125: only src/yuno/runtime/ knows OpenCode exists (AGENTS.md layout).

Found by: story audit (story 106) - the gateway read OpenCode's session header and skills imported yuno.runtime.opencode.

Scanned: string literals (not docstrings) and import paths in every module outside runtime/. Comments and docstrings
are prose and are ignored. settings.py is exempt: its defaults are the compose hostnames of the runtime services
(`http://opencode:4096`), deployment configuration rather than code that depends on the adapter.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "yuno"


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _leaks(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = _docstring_nodes(tree)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            if "opencode" in node.value.lower():
                found.append(f"{path.relative_to(SRC)}:{node.lineno} string {node.value!r}")
        elif isinstance(node, ast.ImportFrom) and "opencode" in (node.module or "").lower():
            found.append(f"{path.relative_to(SRC)}:{node.lineno} import {node.module}")
        elif isinstance(node, ast.Import):
            found += [f"{path.relative_to(SRC)}:{node.lineno} import {a.name}" for a in node.names
                      if "opencode" in a.name.lower()]
    return found


def test_iss125_nothing_outside_runtime_names_opencode_in_code() -> None:
    leaks = []
    for path in sorted(SRC.rglob("*.py")):
        if path.relative_to(SRC).parts[0] == "runtime" or path.name == "settings.py":
            continue
        leaks += _leaks(path)
    assert not leaks, "OpenCode named outside src/yuno/runtime/:\n" + "\n".join(leaks)
