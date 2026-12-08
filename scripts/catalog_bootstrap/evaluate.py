"""Precision/recall of lifecycle status + successor extraction on a synthetic labelled set,
overall and per equipment category (taxonomy part category).

    python -m scripts.catalog_bootstrap.evaluate          # scripted FakeLLM replies (free, offline)
    python -m scripts.catalog_bootstrap.evaluate --live   # the configured model reads the same fake pages

Pages are never fetched: a dict-backed fetcher serves each case's synthetic page. A prediction
counts only when research_lifecycle verified it (that is what reaches the review queue as
"verified"); everything else is a miss, never a hit.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from ai.core.fake import FakeLLM
from ai.core.llm import LLMClient, LLMResponse
from ai.features.lifecycle_research import FetchedPage, research_lifecycle
from parser import normalize_catalog_number

from scripts.catalog_bootstrap.seeds import SEED_DIR

EVAL_FILE = SEED_DIR / "eval" / "lifecycle_eval.json"


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    vendor: str
    catalog_number: str
    url: str
    page: str
    label_status: Optional[str]
    label_successors: tuple[str, ...]
    fake_reply: Optional[dict]
    note: str = ""
    category: str = ""


def load_cases(path: Path = EVAL_FILE) -> list[EvalCase]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [EvalCase(c["id"], c["vendor"], c["catalog_number"], c["url"], c["page"],
                     c["label"]["status"],
                     tuple(normalize_catalog_number(s)[0] for s in c["label"]["successors"]),
                     c.get("fake_reply"), c.get("note", ""), c.get("category", ""))
            for c in raw["cases"]]


@dataclass
class Score:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    def add_status(self, predicted: Optional[str], label: Optional[str]) -> None:
        if predicted is not None and predicted == label:
            self.tp += 1
            return
        if predicted is not None:
            self.fp += 1
        if label is not None:
            self.fn += 1

    def add_sets(self, predicted: set[str], label: set[str]) -> None:
        self.tp += len(predicted & label)
        self.fp += len(predicted - label)
        self.fn += len(label - predicted)


@dataclass
class Row:
    case_id: str
    category: str
    label_status: Optional[str]
    predicted_status: Optional[str]
    predicted_successors: list[str]
    reasons: list[str]
    correct: bool


@dataclass
class Report:
    rows: list[Row] = field(default_factory=list)
    status: Score = field(default_factory=Score)
    successors: Score = field(default_factory=Score)
    by_category: dict[str, Score] = field(default_factory=dict)  # status score per category

    def text(self) -> str:
        out = [f"{'case':<5} {'category':<11} {'label':<14} {'predicted':<14} ok  successors"]
        for r in self.rows:
            out.append(f"{r.case_id:<5} {r.category or '-':<11} {str(r.label_status):<14} "
                       f"{str(r.predicted_status):<14} {'y' if r.correct else 'n':<3} "
                       f"{', '.join(r.predicted_successors) or '-'}")
        for name, s in (("status", self.status), ("successors", self.successors)):
            out.append(f"{name}: precision {s.precision:.2f} recall {s.recall:.2f} "
                       f"(tp {s.tp}, fp {s.fp}, fn {s.fn})")
        out.append("status by category:")
        for cat, s in sorted(self.by_category.items()):
            out.append(f"  {cat:<11} precision {s.precision:.2f} recall {s.recall:.2f} "
                       f"(tp {s.tp}, fp {s.fp}, fn {s.fn})")
        return "\n".join(out)


class _Pages:
    def __init__(self, url: str, text: str):
        self.url, self.text = url, text

    def fetch(self, url: str) -> FetchedPage:
        now = datetime.now(timezone.utc)
        return FetchedPage(url, 200, self.text, now) if url == self.url else FetchedPage(url, 404, "", now)


def scripted_llm(case: EvalCase) -> LLMClient:
    return FakeLLM([LLMResponse(text=json.dumps(case.fake_reply), model="fake")])


def run_eval(cases: list[EvalCase], llm_for: Callable[[EvalCase], LLMClient]) -> Report:
    report = Report()
    for case in cases:
        p = research_lifecycle(llm_for(case), _Pages(case.url, case.page), case.catalog_number,
                               case.vendor, [case.url])
        status = p.lifecycle_status if p.verified else None
        succ = sorted(set(p.successor_catalog_numbers)) if p.verified else []
        report.status.add_status(status, case.label_status)
        report.by_category.setdefault(case.category or "uncategorized", Score()).add_status(
            status, case.label_status)
        report.successors.add_sets(set(succ), set(case.label_successors))
        report.rows.append(Row(case.case_id, case.category, case.label_status, status, succ, list(p.reasons),
                               status == case.label_status and set(succ) == set(case.label_successors)))
    return report


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.catalog_bootstrap.evaluate", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true",
                    help="ask the configured model (AI_PROVIDER, costs money) instead of scripted replies")
    ap.add_argument("--cases", type=Path, default=EVAL_FILE)
    args = ap.parse_args(argv)
    cases = load_cases(args.cases)
    if args.live:
        from ai.core.config import get_llm

        client = get_llm()
        report = run_eval(cases, lambda case: client)
    else:
        report = run_eval(cases, scripted_llm)
    print(report.text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
