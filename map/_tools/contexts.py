#!/usr/bin/env python3
"""Fail if a package, service or working folder has no CONTEXT.md (or one over 60 lines).

Run from the repo root:  python -I map/_tools/contexts.py
Every directory under packages/ and services/ counts, plus apps/web, db, contracts and tests.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
folders = [p for top in ("packages", "services") for p in sorted((ROOT / top).iterdir()) if p.is_dir()]
folders += [ROOT / x for x in ("apps/web", "db", "contracts", "tests")]
bad = []
for f in folders:
    c = f / "CONTEXT.md"
    if not c.is_file():
        bad.append(f"{f.relative_to(ROOT).as_posix()}: no CONTEXT.md")
    elif len(c.read_text(encoding="utf-8").splitlines()) >= 60:
        bad.append(f"{f.relative_to(ROOT).as_posix()}: CONTEXT.md is 60 lines or more")
for b in bad:
    print(b)
print(f"{len(folders)} folders checked, {len(bad)} problem(s)")
sys.exit(1 if bad else 0)
