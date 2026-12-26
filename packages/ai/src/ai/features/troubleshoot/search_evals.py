"""Measure the search on the SAMPLE question set (brief 355): right source in the first 3, wrong answers, time.

    python -m ai.features.troubleshoot.search_evals [--set main|field|held-out] [--misses]

``main`` was written with the word list in mind and ``field`` was looked at while tuning, so both flatter the search.
``held-out`` was written by someone who saw only the sample files, and was scored once, at the end.

Scored through the three search tools the assistant and the screen use (manuals, line main, work orders) plus the
fault-code lookup. A question with expected sources is right when one of them is in the first 3 results of its own
tool. "Might be this page" (brief 356) is never counted as an answer: it is reported on its own line. It is a wrong answer when something was returned but none of it was right, or when nothing on file answers the
question and anything at all was returned."""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Optional, Sequence

from ai.features.troubleshoot import search
from ai.features.troubleshoot.search_corpus import context
from ai.features.troubleshoot.search_questions import QUESTIONS
from ai.features.troubleshoot.tools import (
    MachineContext, lookup_fault_code, search_line_main, search_manuals, similar_work_orders,
)

SETS = {"field": "search_questions_field.json", "held-out": "search_questions_held_out.json",
        "held-out-356": "search_questions_held_out_356.json"}
TOP = 3


def load(name: str) -> list[tuple[str, str, str, tuple[str, ...]]]:
    if name == "main":
        return list(QUESTIONS)
    path = Path(__file__).with_name(SETS[name])
    return [(q["id"], q["lang"], q["question"], tuple(q["expect"]))
            for q in json.loads(path.read_text(encoding="utf-8"))]


def results(ctx: MachineContext, question: str) -> list[str]:
    """The first 3 source keys of each tool."""
    got = [f"p:{p['source_id'].split(':')[1]}:{p['page']}"
           for p in search_manuals(ctx, question).get("passages", [])[:TOP]]
    for s in search_line_main(ctx, question).get("sources", [])[:TOP]:
        kind, _, sid = s["source_id"].partition(":")
        got.append(f"{'lm' if kind == 'linemain' else 'dr'}:{sid}")
    got += [f"wo:{w.id}" for w in similar_work_orders(ctx, question, limit=TOP)]
    words = question.split()
    if len(words) == 1 and lookup_fault_code(ctx, question).get("found"):
        got.append(f"f:{words[0].upper()}")
    return got


@dataclass
class Score:
    total: int = 0
    answerable: int = 0
    right: int = 0
    wrong: int = 0                      # questions that got a wrong answer
    refused_right: int = 0              # nothing on file, and nothing returned
    unanswerable: int = 0
    by_lang: dict[str, list[int]] = field(default_factory=dict)    # lang -> [right, answerable]
    ms_per_question: float = 0.0
    misses: list[str] = field(default_factory=list)
    might_right: int = 0                # not answered, and "might be this page" shows a right page
    might_other: int = 0                # answerable, not answered, and only other pages offered
    might_unanswerable: int = 0         # nothing on file, and a page is offered as "might be"


def might_results(ctx: MachineContext, question: str) -> list[str]:
    """What the screen offers apart as "might be this page" when nothing answers."""
    asked = SimpleNamespace(question=question, fault_code=None, refused=False, causes=[], checks=[], fix_steps=[],
                            safety=[])
    return [f"p:{g.document_id}:{g.page}" for g in search.attach_might_be(ctx, asked, search.find(ctx, question))]


def run(questions: Sequence[tuple[str, str, str, tuple[str, ...]]] = QUESTIONS,
        ctx: Optional[MachineContext] = None) -> Score:
    ctx = ctx or context()
    s = Score(total=len(questions))
    started = time.perf_counter()
    for qid, lang, question, expect in questions:
        got = results(ctx, question)
        maybe = might_results(ctx, question)
        if expect and not any(e in got for e in expect):
            s.might_right += any(e in maybe for e in expect)
            s.might_other += bool(maybe) and not any(e in maybe for e in expect)
        elif not expect:
            s.might_unanswerable += bool(maybe)
        if expect:
            s.answerable += 1
            hit = any(e in got for e in expect)
            s.right += hit
            lang_row = s.by_lang.setdefault(lang, [0, 0])
            lang_row[0] += hit
            lang_row[1] += 1
            if not hit:
                s.wrong += bool(got)
                s.misses.append(f"{qid} {question!r} -> {got or 'nothing'}")
        else:
            s.unanswerable += 1
            s.refused_right += not got
            s.wrong += bool(got)
            if got:
                s.misses.append(f"{qid} {question!r} (nothing on file) -> {got}")
    s.ms_per_question = (time.perf_counter() - started) * 1000 / max(1, s.total)
    return s


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--set", choices=("main", *SETS), default="main")
    ap.add_argument("--misses", action="store_true")
    args = ap.parse_args(argv)
    s = run(load(args.set))
    print(f"questions {s.total} ({s.answerable} answerable, {s.unanswerable} not)")
    print(f"right source in first 3: {s.right}/{s.answerable}  "
          + "  ".join(f"{k} {v[0]}/{v[1]}" for k, v in sorted(s.by_lang.items())))
    print(f"wrong answers given: {s.wrong}")
    print(f"correctly refused: {s.refused_right}/{s.unanswerable}")
    print(f"might be this page: right on {s.might_right} not answered, other page on {s.might_other}, "
          f"offered on {s.might_unanswerable} with nothing on file")
    print(f"time per question: {s.ms_per_question:.1f} ms")
    if args.misses:
        print("\n".join(s.misses))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
