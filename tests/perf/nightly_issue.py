"""Brief 327: a nightly run that fails on main opens one GitHub issue, or comments on it, with the numbers.

    GH_TOKEN=... python3 tests/perf/nightly_issue.py "Perf (load seed)" tests/perf/out/load.md [more files]

Standard library and the runner's ``gh`` only. Writes to this repository's issues, nowhere else.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

TITLE = "Nightly run failing on main"
MAX_NUMBERS = 60_000          # GitHub refuses a body over 65,536 characters

Gh = Callable[..., str]


def gh(args: list[str], body: Optional[str] = None) -> str:
    extra = [] if body is None else ["--body-file", "-"]
    return subprocess.run(["gh", *args, *extra], input=body, text=True, encoding="utf-8", capture_output=True,
                          check=True).stdout


def report(workflow: str, numbers: str, run_url: str, run: Gh = gh) -> None:
    if len(numbers) > MAX_NUMBERS:
        numbers = numbers[:MAX_NUMBERS] + "\n\n(cut: the rest is in the run)"
    body = f"### {workflow} failed\n\nRun: {run_url}\n\n{numbers.strip() or 'No numbers were written: read the run.'}\n"
    open_ = json.loads(run(["issue", "list", "--state", "open", "--limit", "200", "--json", "number,title"]))
    number = next((i["number"] for i in open_ if i["title"] == TITLE), None)
    if number is None:
        run(["issue", "create", "--title", TITLE], body)
    else:
        run(["issue", "comment", str(number)], body)


def main(argv: list[str]) -> None:
    workflow, files = argv[0], [Path(a) for a in argv[1:]]
    numbers = "\n\n".join(f.read_text(encoding="utf-8", errors="replace") for f in files if f.is_file())
    env = os.environ
    url = f"{env.get('GITHUB_SERVER_URL', '')}/{env.get('GITHUB_REPOSITORY', '')}/actions/runs/{env.get('GITHUB_RUN_ID', '')}"
    report(workflow, numbers, url)


if __name__ == "__main__":
    main(sys.argv[1:])
