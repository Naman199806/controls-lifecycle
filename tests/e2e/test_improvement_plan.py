"""E2E (brief 165): improvement plan on brick-plant-shaped files -> scored against the after log -> next moves.

Synthetic files with the public dataset's columns (tests/public_proof/improvement_fixtures.py) go through the script
as it runs on the real downloads: the plan from the before log only (rules.improvement_plan, on top of
rules.repeat_faults, rules.kpi.pareto + rules.today.top_losses and rules.suggestions), the score against the after
log, the two traps (a relabelled stop name, notes operators stopped writing), and the plan on the after log. Then
AI translation with FakeLLM: display only, every rule output unchanged. No network, no database.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "public_proof"))

import improvement_fixtures as fx  # noqa: E402

from scripts.public_proof import improvement as im  # noqa: E402


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    return im.build(fx.write(tmp_path_factory.mktemp("hc")))


def by_key(rows):
    return {r["key"]: r for r in rows}


def test_plan_from_the_before_log_names_specific_problems(result):
    plan = result["plan"]
    assert [p["label_english"] for p in plan] == ["broken bricks", "slipping transfer car exit line 5 6",
                                                  "wire failure", "bent rack"]
    first = plan[0]
    assert first["location"] == "HACKING STATION" and first["stops"] == 10
    assert (first["minutes_per_day"], first["recoverable_per_day"]) == (5.0, 4.5)
    assert first["evidence"][0] == "DowntimeDataset.csv line 2" and first["evidence_total"] == 10
    assert first["notes"] == [{"note": fx.BRICKS, "stops": 10}]
    assert first["pareto_rank"] == 1 and first["suggestion"].startswith("Open a problem report")
    assert all("SILO" not in p["key"] for p in plan)                       # one stop is not a problem
    assert "repeat" in result["rules"]["recoverable"]


def test_score_catches_both_traps_and_never_counts_them_as_improvements(result):
    s = by_key(result["score"])
    bricks = s["HACKING STATION · spasm toyvl"]
    assert bricks["measured_by"] == "stop category" and bricks["naive_after_per_day"] == 0.0
    assert (bricks["before_per_day"], bricks["after_per_day"], bricks["verdict"]) == (5.0, 3.0, "overestimated")

    wire = s["CUTTER · wir failu"]
    assert wire["relabelled_after_stops"] == 3 and wire["naive_after_per_day"] == 0.0
    assert (wire["before_per_day"], wire["after_per_day"], wire["verdict"]) == (1.5, 1.8, "still open")

    assert s["DRYER · patin metaf exod gram"]["verdict"] == "close"
    assert s["HYDRAULIC ELEVATOR (UNLOADING) · strav telar"]["verdict"] == "still open"

    traps = result["traps"]
    assert traps["note_taking"]["thinned"][0]["stop"] == "MANUAL BRICK HANDLING"
    assert [(r["location"], r["after_stop"]) for r in traps["relabels"]] == [("CUTTER", "WIRE FAILURE")]
    caught = {(c["key"], c["trap"]) for c in traps["caught_in_plan"]}
    assert caught == {("HACKING STATION · spasm toyvl", "notes thinned"), ("CUTTER · wir failu", "relabelled")}

    summary = result["summary"]
    assert summary["verdicts"] == {"close": 1, "overestimated": 1, "still open": 2}
    assert summary["before_minutes_per_day"] == 9.0 and summary["after_minutes_per_day"] == 6.8


def test_next_moves_come_from_the_after_log(result):
    nxt = result["next_moves"]["items"]
    assert nxt and all(e.startswith("DowntimeDataset_afterLSS.csv") for p in nxt for e in p["evidence"])
    assert nxt[0]["key"] == "HACKING STATION · manua brick handl" and nxt[0]["basis"] == "stop_name"


def test_two_runs_give_the_same_file(result, tmp_path):
    again = im.build(fx.write(tmp_path / "hc"))
    assert im.dumps(again) == im.dumps(result)


def test_ai_translation_is_display_only(result):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse

    notes = sorted({n["note"] for p in [*result["plan"], *result["next_moves"]["items"]] for n in p["notes"]})
    english = {fx.BRICKS: "Broken bricks", fx.SLIP: "Exit transfer car slipping, line 5-6",
               fx.BENT: "Bent rack", "WIRE FAILURE": "Wire failure"}
    replies = [LLMResponse(text=json.dumps({"translations": [{"id": f"N{i}", "text": english.get(n, n)}
                                                             for i, n in enumerate(notes, start=1)]}))]
    labelled = {p["key"] for p in [*result["plan"], *result["next_moves"]["items"]] if p["notes"]}
    replies += [LLMResponse(text=json.dumps({"label": "Broken bricks at the hacking station, 10 minutes a day"}))]
    replies += [LLMResponse(text=json.dumps({"label": "A problem"})) for _ in range(len(labelled) - 1)]
    before = copy.deepcopy(result)
    out = im.add_translations(copy.deepcopy(result), FakeLLM(replies))
    ai = out.pop("display_ai")
    assert out == before                                                   # nothing the rules wrote has moved
    assert ai["translations"][fx.SLIP] == "Exit transfer car slipping, line 5-6"
    assert "display only" in ai["label"]
    assert list(ai["problem_names"].values()).count(None) == 1             # the one that set minutes was dropped
