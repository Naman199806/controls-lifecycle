#!/usr/bin/env python3
"""Fail on key-shaped literals before Netlify's secret scan fails the deploy (brief 320).

Netlify reads the whole repository checkout and the build output and stops the deploy on anything shaped like a key,
real or not. So does this: every tracked file, plus any build folder given. There is no allowlist; build fake keys
from parts instead ("sk" + "-" + tail).

    python scripts/ci/check_key_shapes.py [apps/web/.next]
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHAPES = {
    "secret key (sk-)": re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{16,}"),
    "live key (sk_live / rk_live)": re.compile(r"(?<![A-Za-z0-9])[sr]k_live_?[A-Za-z0-9]{12,}"),
    "JWT": re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{8,}"),
}


def tracked(root: Path) -> list[str]:
    return subprocess.check_output(["git", "ls-files", "-z"], cwd=root, text=True, encoding="utf-8").split("\0")[:-1]


def walk(root: Path, folder: str) -> list[str]:
    """Files of a build folder; its compiler cache is not published."""
    base = root / folder
    return [p.relative_to(root).as_posix() for p in sorted(base.rglob("*"))
            if p.is_file() and not {"cache", "node_modules"} & set(p.relative_to(base).parts)]


def scan(root: Path, files: list[str]) -> list[str]:
    """``file:line: kind`` for every hit. The value itself is never printed."""
    out = []
    for name in files:
        path = root / name
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            out += [f"{name}:{number}: {kind}" for kind, shape in SHAPES.items() if shape.search(line)]
    return out


def main(argv: list[str]) -> int:
    files = tracked(ROOT)
    for folder in argv:
        if not (ROOT / folder).is_dir():
            print(f"{folder}: no such build folder")
            return 1
        files += walk(ROOT, folder)
    bad = scan(ROOT, files)
    for line in bad:
        print(line)
    print(f"{len(files)} files scanned, {len(bad)} key-shaped literal(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
