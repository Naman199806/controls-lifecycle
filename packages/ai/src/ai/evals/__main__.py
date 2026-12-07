"""CLI: python -m ai.evals <task> <golden.jsonl> [--scorer NAME] [--provider NAME] [--out report.md]

Calls the real provider configured by `ai.core.config.get_llm` (costs money). Tests never use this path.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from .harness import run_eval
from .scorers import SCORERS
from .tasks import TASKS


def main(argv: Optional[list[str]] = None, llm=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ai.evals")
    ap.add_argument("task", choices=sorted(TASKS))
    ap.add_argument("golden", type=Path)
    ap.add_argument("--scorer", choices=sorted(SCORERS))
    ap.add_argument("--provider", help="override $AI_PROVIDER")
    ap.add_argument("--model", default="", help="model id for costing if the provider omits it")
    ap.add_argument("--out", type=Path, help="markdown report path (default: <golden>.report.md)")
    args = ap.parse_args(argv)

    factory, default_scorer = TASKS[args.task]
    if llm is None:
        from ai.core.config import get_llm
        llm = get_llm(args.provider)
    out = args.out or args.golden.with_suffix(".report.md")
    report = run_eval(factory(llm, args.golden), args.golden, SCORERS[args.scorer or default_scorer],
                      task_name=args.task, model=args.model, report_path=out)
    print(report.to_markdown())
    print(f"Report written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
