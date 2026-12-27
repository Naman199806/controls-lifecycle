#!/usr/bin/env python3
"""Outside build steps are pinned to a commit, not a tag or branch that can be moved under us.

GitHub's own `actions/*` may use a version tag. Local actions and reusable workflows (`./`) are ours.

    python scripts/ci/check_pinned_actions.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*[\"']?([^\s\"'#]+)")
PINNED = re.compile(r"@[0-9a-f]{40}$")


def unpinned(text: str) -> list[tuple[int, str]]:
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        m = USES.match(line)
        if m and not m[1].startswith(("./", "actions/")) and "/" in m[1] and not PINNED.search(m[1]):
            found.append((n, m[1]))
    return found


def main() -> int:
    files = sorted((ROOT / ".github").rglob("*.y*ml"))
    problems = [f"{f.relative_to(ROOT)}:{n}: {use} is not pinned to a commit"
                for f in files for n, use in unpinned(f.read_text(encoding="utf-8"))]
    print("\n".join(problems) or f"{len(files)} workflow files: every outside action is pinned")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
