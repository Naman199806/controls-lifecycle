"""Run the AI golden-set evals and write a Markdown + JSON report per task.

    python scripts/run_evals.py --task all                       # scripted replay, no network, free
    python scripts/run_evals.py --task copilot --provider anthropic --limit 5            # prints the estimate, refuses
    python scripts/run_evals.py --task copilot --provider anthropic --limit 5 --yes-spend

Reports go to evals/reports/<date>-<task>-<provider>.{md,json}. See docs/evals.md.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Optional

from ai.core.config import get_llm
from ai.evals import SCORERS, load_golden, load_prices, run_eval
from ai.evals.tasks import SCRIPTED, TASKS, nameplate_task

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = ROOT / "packages" / "ai" / "evals"
TASK_NAMES = ("nameplate", "copilot", "lifecycle")
PROVIDERS = ("scripted", "openai", "anthropic")

# Rough per-row token budget for the cost estimate (input, output). Copilot and lifecycle
# include tool round trips; nameplate is one image call.
ROW_TOKENS = {"nameplate": (1500, 100), "copilot": (3000, 300), "lifecycle": (4000, 300)}


def golden_path(task: str) -> Path:
    return GOLDEN_DIR / f"{task}_golden.jsonl"


def row_count(task: str, limit: Optional[int]) -> int:
    n = len(load_golden(golden_path(task)))
    return min(n, limit) if limit else n


def estimate(task: str, rows: int, model: str, prices: Optional[dict] = None) -> Optional[float]:
    """Estimated USD for `rows` rows of `task` on `model`, or None if the model has no price."""
    price = (prices if prices is not None else load_prices()).get(model)
    if price is None:
        return None
    tin, tout = ROW_TOKENS[task]
    return rows * (tin * price.input_per_mtok + tout * price.output_per_mtok) / 1_000_000


def model_for(provider: str, override: Optional[str]) -> str:
    if provider == "scripted":
        return "fake"
    if override:
        # get_llm() takes no model argument: the providers read these env vars
        os.environ["OPENAI_MODEL" if provider == "openai" else "AI_MODEL"] = override
        return override
    if provider == "openai":
        return os.environ.get("OPENAI_MODEL", "")
    return os.environ.get("AI_MODEL") or "claude-sonnet-5-5"


def _scripted_nameplate(golden: Path) -> Any:
    """Nameplate rows carry no script: replay an oracle FakeLLM that returns the expected fields."""
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Usage

    expected = {r.input["image"]: r.expected for r in load_golden(golden)}

    def run(inp: dict) -> Any:
        reply = json.dumps({**expected[inp["image"]], "overall_confidence": 0.9})
        fake = FakeLLM([LLMResponse(text=reply, usage=Usage(1200, 80), model="fake")])
        return nameplate_task(fake, golden)(inp)

    return run


def _task_fn(task: str, llm: Any, golden: Path) -> Any:
    if llm == SCRIPTED and task == "nameplate":
        return _scripted_nameplate(golden)
    return TASKS[task][0](llm, golden)


def _sliced(golden: Path, limit: Optional[int], tmp: Path) -> Path:
    if not limit:
        return golden
    lines = [l for l in golden.read_text(encoding="utf-8").splitlines() if l.strip()][:limit]
    out = tmp / golden.name
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def report_json(rep: Any, provider: str) -> dict:
    acc = rep.per_field_accuracy
    return {
        "task": rep.task, "provider": provider, "model": rep.model, "n": rep.n,
        "per_field_accuracy": acc, "exact_match": rep.exact_match_rate,
        "refusal_correctness": acc.get("refusal"),
        "input_tokens": rep.input_tokens, "output_tokens": rep.output_tokens,
        "total_tokens": rep.total_tokens, "cost_usd": rep.cost_usd,
        "p50_latency_s": rep.p50_latency_s, "p95_latency_s": rep.p95_latency_s,
        "errors": [{"id": r.id, "error": r.error} for r in rep.errors],
        "misses": [{"id": r.id, "fields": r.fields} for r in rep.rows if not r.exact_match and not r.error],
    }


def run_task(task: str, llm: Any, provider: str, model: str, limit: Optional[int], out_dir: Path) -> dict:
    golden = golden_path(task)
    with tempfile.TemporaryDirectory() as tmp:
        sliced = _sliced(golden, limit, Path(tmp))
        rep = run_eval(_task_fn(task, llm, golden), sliced, SCORERS[TASKS[task][1]],
                       task_name=task, model=model)
    stem = out_dir / f"{date.today().isoformat()}-{task}-{provider}"
    md = rep.to_markdown()
    acc = rep.per_field_accuracy
    if "refusal" in acc:
        md += f"\n**Refusal correctness:** {acc['refusal']:.1%}\n"
    stem.with_suffix(".md").write_text(md, encoding="utf-8")
    data = report_json(rep, provider)
    stem.with_suffix(".json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def _positive(v: str) -> int:
    n = int(v)
    if n < 1:
        raise argparse.ArgumentTypeError("--limit must be at least 1")
    return n


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--task", choices=(*TASK_NAMES, "all"), default="all")
    ap.add_argument("--provider", choices=PROVIDERS, default="scripted",
                    help="scripted = replay the golden scripts through FakeLLM (no network, no cost)")
    ap.add_argument("--limit", type=_positive, help="first N rows of each golden set")
    ap.add_argument("--model", help="model id for the real provider (sets OPENAI_MODEL / AI_MODEL)")
    ap.add_argument("--yes-spend", action="store_true", help="allow paid calls to a real provider")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "evals" / "reports")
    args = ap.parse_args(argv)

    tasks = TASK_NAMES if args.task == "all" else (args.task,)
    model = model_for(args.provider, args.model)

    total: Optional[float] = 0.0
    for t in tasks:
        n = row_count(t, args.limit)
        est = 0.0 if args.provider == "scripted" else estimate(t, n, model)
        shown = "unknown price (set AI_PRICE_TABLE)" if est is None else f"${est:.4f}"
        print(f"Estimated cost: {t}: {n} rows on {args.provider}/{model or '?'}: {shown}")
        total = None if (total is None or est is None) else total + est
    print(f"Estimated cost total: {'unknown price' if total is None else f'${total:.4f}'}")

    if args.provider != "scripted" and not args.yes_spend:
        print(f"Refusing to call {args.provider} without --yes-spend.", file=sys.stderr)
        return 2

    llm = SCRIPTED if args.provider == "scripted" else get_llm(args.provider)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for t in tasks:
        d = run_task(t, llm, args.provider, model, args.limit, args.out_dir)
        cost = "n/a" if d["cost_usd"] is None else f"${d['cost_usd']:.4f}"
        print(f"{t}: n={d['n']} exact={d['exact_match']:.1%} errors={len(d['errors'])} cost={cost} "
              f"p95={d['p95_latency_s']:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
