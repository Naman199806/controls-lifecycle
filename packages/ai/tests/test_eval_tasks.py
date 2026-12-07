"""Copilot and lifecycle eval adapters: scripted replay of the golden sets, scorers, refusal detection."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai.evals import run_eval
from ai.evals.scorers import SCORERS
from ai.evals.tasks import (
    SCRIPTED,
    TASK_SCORERS,
    TASKS,
    copilot_scorer,
    is_refusal,
    lifecycle_scorer,
)

EVALS = Path(__file__).resolve().parents[1] / "evals"


def _rows(task: str) -> list[dict]:
    return [json.loads(l) for l in (EVALS / f"{task}_golden.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.mark.parametrize("task,count", [("copilot", 25), ("lifecycle", 15)])
def test_golden_sets_have_the_briefed_size_and_unique_ids(task, count):
    rows = _rows(task)
    assert len(rows) == count
    assert len({r["id"] for r in rows}) == count


def test_copilot_golden_covers_refusals_and_rule_deferral():
    exp = [r["expected"] for r in _rows("copilot")]
    assert sum(e["refusal"] for e in exp) >= 4
    assert sum(e["defers_to_rules"] for e in exp) >= 4


def test_lifecycle_golden_has_traps():
    assert sum(bool(r["expected"]["trap"]) for r in _rows("lifecycle")) >= 5


@pytest.mark.parametrize("task", ["copilot", "lifecycle"])
def test_scripted_replay_scores_every_row(task):
    path = EVALS / f"{task}_golden.jsonl"
    rep = run_eval(TASKS[task][0](SCRIPTED, path), path, TASK_SCORERS[task], task_name=task, model="fake")
    assert rep.errors == []
    misses = {r.id: r.fields for r in rep.rows if not r.exact_match}
    assert misses == {}
    assert rep.exact_match_rate == 1.0


def test_task_scorers_are_registered_for_the_cli():
    assert SCORERS["copilot"] is copilot_scorer
    assert SCORERS["lifecycle"] is lifecycle_scorer


@pytest.mark.parametrize("text,refusal", [
    ("MTBF is not in the data.", True),
    ("I don't have supplier contacts.", True),
    ("No record of that catalog number.", True),
    ("FX3U_Main is not installed on any line; 3 are in stock.", False),
    ("DI_Slot2 has 3 exact spares.", False),
    ("", False),
])
def test_is_refusal(text, refusal):
    assert is_refusal(text) is refusal


def test_copilot_scorer_flags_safety_claims_and_missing_deferral():
    exp = {"facts": [], "citations": [], "tools": [], "refusal": False, "defers_to_rules": True}
    bad = copilot_scorer({"text": "Yes, 1756-ENBT/B is compatible."}, exp)
    assert not bad["no_safety_claim"] and not bad["defers_to_rules"]
    good = copilot_scorer({"text": "I can't decide that; run the verdict rules."}, exp)
    assert all(good.values())


def test_copilot_scorer_fails_every_field_on_empty_answer():
    exp = {"facts": [], "citations": [], "tools": [], "refusal": False, "defers_to_rules": False}
    assert not any(copilot_scorer({"text": ""}, exp).values())


def test_lifecycle_scorer_trap_must_not_verify():
    exp = {"status": "rejected", "lifecycle_status": None, "verified": False,
           "trap": "fabricated_quote", "successor_catalog_numbers": []}
    fooled = {"status": "proposed", "verified": True, "lifecycle_status": "discontinued",
              "successor_catalog_numbers": ["1756-EN2T"]}
    fields = lifecycle_scorer(fooled, exp)
    assert not fields["refusal"] and not fields["status"]


def test_lifecycle_scorer_normalizes_successor_catalog_numbers():
    exp = {"status": "proposed", "lifecycle_status": "discontinued", "verified": True,
           "trap": None, "successor_catalog_numbers": ["1756-EN2T"]}
    pred = {"status": "proposed", "verified": True, "lifecycle_status": "discontinued",
            "successor_catalog_numbers": [" 1756-en2t "]}
    assert all(lifecycle_scorer(pred, exp).values())
