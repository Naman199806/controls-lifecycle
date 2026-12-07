"""Run a task over a JSONL golden set and report accuracy, tokens, cost and latency.

Golden rows are `{"id": ..., "input": ..., "expected": ...}`. `id` defaults to the row number;
when `input` is missing, the row minus `id`/`expected` is the input (so legacy rows like
`{"image": "x.png", "expected": {...}}` work unchanged).

A task function takes one input and returns either the prediction, or `(prediction, usage)`
where usage is an `ai.core.llm.Usage` or `LLMResponse`. A task that raises scores zero on every field
for that row; the run continues.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from ai.core.llm import LLMResponse, Usage

from .cost import Price, estimate_cost, load_prices
from .scorers import Scorer


@dataclass
class GoldenRow:
    id: str
    input: Any
    expected: Any


@dataclass
class RowResult:
    id: str
    expected: Any
    predicted: Any
    fields: dict[str, bool]
    latency_s: float
    usage: Usage
    cost_usd: Optional[float]
    error: Optional[str] = None

    @property
    def exact_match(self) -> bool:
        return self.error is None and bool(self.fields) and all(self.fields.values())


@dataclass
class EvalReport:
    task: str
    golden_path: str
    model: str
    rows: list[RowResult] = field(default_factory=list)

    @property
    def n(self) -> int:
        return len(self.rows)

    @property
    def per_field_accuracy(self) -> dict[str, float]:
        totals: dict[str, list[int]] = {}
        for r in self.rows:
            for k, ok in r.fields.items():
                t = totals.setdefault(k, [0, 0])
                t[0] += int(ok)
                t[1] += 1
        return {k: c / n for k, (c, n) in totals.items()}

    @property
    def exact_match_rate(self) -> float:
        return sum(r.exact_match for r in self.rows) / self.n if self.rows else 0.0

    @property
    def input_tokens(self) -> int:
        return sum(r.usage.input_tokens for r in self.rows)

    @property
    def output_tokens(self) -> int:
        return sum(r.usage.output_tokens for r in self.rows)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def cost_usd(self) -> Optional[float]:
        """Total cost, or None if any row with tokens used a model missing from the price table."""
        costs = [r.cost_usd for r in self.rows if r.usage.input_tokens or r.usage.output_tokens]
        if any(c is None for c in costs):
            return None
        return sum(costs)  # type: ignore[arg-type]

    @property
    def errors(self) -> list[RowResult]:
        return [r for r in self.rows if r.error]

    def latency_percentile(self, pct: float) -> float:
        return percentile([r.latency_s for r in self.rows], pct)

    @property
    def p50_latency_s(self) -> float:
        return self.latency_percentile(50)

    @property
    def p95_latency_s(self) -> float:
        return self.latency_percentile(95)

    def to_markdown(self) -> str:
        cost = "n/a (model not in price table)" if self.cost_usd is None else f"${self.cost_usd:.4f}"
        lines = [
            f"# Eval report: {self.task}",
            "",
            f"- Golden set: `{self.golden_path}` ({self.n} rows)",
            f"- Model: `{self.model or 'unknown'}`",
            f"- Exact-match rate: {self.exact_match_rate:.1%}",
            f"- Tokens: {self.total_tokens} ({self.input_tokens} in / {self.output_tokens} out)",
            f"- Estimated cost: {cost}",
            f"- Latency: p50 {self.p50_latency_s:.3f}s, p95 {self.p95_latency_s:.3f}s",
            f"- Errors: {len(self.errors)}",
            "",
            "## Per-field accuracy",
            "",
            "| Field | Accuracy |",
            "|---|---|",
            *[f"| {k} | {v:.1%} |" for k, v in sorted(self.per_field_accuracy.items())],
            "",
            "## Misses",
            "",
        ]
        misses = [r for r in self.rows if not r.exact_match]
        if not misses:
            lines.append("None.")
        else:
            lines += ["| Row | Wrong fields | Error |", "|---|---|---|"]
            for r in misses:
                wrong = ", ".join(k for k, ok in r.fields.items() if not ok)
                err = (r.error or "").replace("|", "\\|").replace("\n", " ")
                lines.append(f"| {r.id} | {wrong} | {err} |")
        return "\n".join(lines) + "\n"

    def write_markdown(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_markdown(), encoding="utf-8")
        return p


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile; 0.0 for an empty list."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def load_golden(path: str | Path) -> list[GoldenRow]:
    rows: list[GoldenRow] = []
    for lineno, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        raw = json.loads(line)
        if not isinstance(raw, dict) or "expected" not in raw:
            raise ValueError(f"{path}:{lineno}: golden row needs an 'expected' key")
        inp = raw["input"] if "input" in raw else {k: v for k, v in raw.items()
                                                   if k not in ("id", "expected")}
        rows.append(GoldenRow(id=str(raw.get("id", f"row-{lineno}")), input=inp,
                              expected=raw["expected"]))
    return rows


def _split(result: Any) -> tuple[Any, Usage, str]:
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], (Usage, LLMResponse)):
        pred, u = result
        if isinstance(u, LLMResponse):
            return pred, u.usage, u.model
        return pred, u, ""
    return result, Usage(), ""


def run_eval(
    task_fn: Callable[[Any], Any],
    golden_path: str | Path,
    scorer: Scorer,
    *,
    task_name: str = "",
    model: str = "",
    prices: Optional[dict[str, Price]] = None,
    report_path: Optional[str | Path] = None,
    clock: Callable[[], float] = time.perf_counter,
) -> EvalReport:
    """Run `task_fn` on every golden row, score it, and optionally write a markdown report."""
    prices = prices if prices is not None else load_prices()
    report = EvalReport(task=task_name or getattr(task_fn, "__name__", "task"),
                        golden_path=str(golden_path), model=model)
    for row in load_golden(golden_path):
        start = clock()
        try:
            pred, usage, row_model = _split(task_fn(row.input))
            error = None
        except Exception as exc:  # noqa: BLE001 - a failing row must not stop the run
            pred, usage, row_model, error = None, Usage(), "", f"{type(exc).__name__}: {exc}"
        latency = clock() - start
        if error is None:
            fields = scorer(pred, row.expected)
        else:
            fields = {k: False for k in scorer({}, row.expected)}
        row_model = row_model or model
        if row_model and not report.model:
            report.model = row_model
        cost = estimate_cost(usage, row_model, prices) if row_model else None
        report.rows.append(RowResult(id=row.id, expected=row.expected, predicted=pred,
                                     fields=fields, latency_s=latency, usage=usage,
                                     cost_usd=cost, error=error))
    if report_path:
        report.write_markdown(report_path)
    return report
