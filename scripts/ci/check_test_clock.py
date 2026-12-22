#!/usr/bin/env python3
"""Tests never read the real clock at import (brief 320).

A value made at import is computed when pytest collects the suite, possibly on the other side of midnight from the code
it is compared with. Read the clock inside a test or a fixture. Checked: module bodies, class bodies, decorators and
argument defaults, including calls to test helpers that read the clock.

    python scripts/ci/check_test_clock.py
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_FILE = re.compile(r"(^|/)(tests?/.*|test_[^/]*|conftest)\.py$")
CLOCK = re.compile(r"\b(datetime|date|Timestamp)\.(now|utcnow|today)$|^time\.(time|time_ns)$")


def _at_import(node):
    """Calls that run when the module is imported."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        for child in [*getattr(node, "decorator_list", []), *node.args.defaults, *filter(None, node.args.kw_defaults)]:
            yield from _at_import(child)
        return
    if isinstance(node, ast.Call):
        yield node
    for child in ast.iter_child_nodes(node):
        yield from _at_import(child)


def _reads(node: ast.Call, helpers: set[str]) -> bool:
    name = ast.unparse(node.func)
    return bool(CLOCK.search(name)) or name in helpers


def _helpers(tree: ast.Module, imported: set[str]) -> set[str]:
    """Module-level functions that read the clock, directly or through each other."""
    functions = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    found = set(imported)
    while True:
        more = {name for name, f in functions.items() if name not in found
                and any(isinstance(c, ast.Call) and _reads(c, found) for c in ast.walk(f))}
        if not more:
            return found
        found |= more


def find(root: Path = ROOT, files: list[str] | None = None) -> list[tuple[str, int, str]]:
    if files is None:
        listed = subprocess.check_output(["git", "ls-files", "*.py"], cwd=root, text=True).splitlines()
        files = [f for f in listed if TEST_FILE.search(f) and (root / f).is_file()]
    trees = {f: ast.parse((root / f).read_text(encoding="utf-8-sig"), f) for f in files}
    cache: dict[str, set[str]] = {}

    def helpers(file: str) -> set[str]:
        if file not in cache:
            cache[file] = set()                              # a cycle of imports ends here
            imported: set[str] = set()
            for node in trees[file].body:
                if not isinstance(node, ast.ImportFrom) or not node.module:
                    continue
                path = node.module.replace(".", "/") + ".py"
                source = next((s for s in (f"{Path(file).parent.as_posix()}/{path}", path) if s in trees), None)
                if source:
                    theirs = helpers(source)
                    imported |= {a.asname or a.name for a in node.names if a.name in theirs}
            cache[file] = _helpers(trees[file], imported)
        return cache[file]

    out = []
    for file, tree in trees.items():
        known = helpers(file)
        for statement in tree.body:
            if isinstance(statement, ast.If) and "__name__" in ast.unparse(statement.test):
                continue                                     # run as a script, not at import
            hit = next((c for c in _at_import(statement) if _reads(c, known)), None)
            if hit:
                out.append((file, hit.lineno, ast.unparse(hit)[:100]))
    return sorted(out)


if __name__ == "__main__":
    bad = find()
    for file, line, code in bad:
        print(f"{file}:{line}: reads the clock at import: {code}")
    print(f"{len(bad)} problem(s)" if bad else "no test reads the clock at import")
    sys.exit(1 if bad else 0)
