"""Machine-name matching (brief 118): free text to the line's machines, with a score; aliases reused."""
from __future__ import annotations

import pytest

from parser.messy import (
    AUTO_SCORE, MachineRef, match_machine_names, name_score, normalise_machine_name, review_list,
)

LINE = [MachineRef("m-r4", "Robot 4"), MachineRef("m-r5", "Robot 5"), MachineRef("m-f1", "Filler 1"),
        MachineRef("m-c2", "Conveyor 2")]


@pytest.mark.parametrize("raw", ["Rbt 4", "ROBOT-04", "robot four", "Robot #4", "rbt4", " robot   4 "])
def test_robot_four_in_every_spelling(raw):
    assert normalise_machine_name(raw) == "robot 4"


@pytest.mark.parametrize("raw,norm", [("FILLER-01", "filler 1"), ("Fillr #1", "filler 1"),
                                      ("Conveyr 2", "conveyor 2"), ("Conv 2 infeed", "conveyor 2 infeed"),
                                      ("The No. 2 Palletiser", "2 palletizer")])
def test_normalise(raw, norm):
    assert normalise_machine_name(raw) == norm


def test_scores():
    assert name_score("robot 4", "robot 4") == 1.0
    assert name_score("robot 4", "robot 5") == 0.0              # never the wrong number
    assert name_score("conveyor 2 infeed", "conveyor 2") == pytest.approx(0.704, abs=1e-3)
    assert name_score("capper", "conveyor 2") <= 0.6            # only one side has a number


def test_the_csv_fixture_names_hand_checked():
    names = ["Rbt 4", "ROBOT-04", "robot four", "Robot 4", "RBT5", "Filler 1", "FILLER-01", "Fillr #1",
             "Conveyr 2", "Conv 2 infeed", "Ghost Wrapper"]
    rows = {"Conv 2 infeed": 1, "Ghost Wrapper": 2}
    minutes = {"Conv 2 infeed": 0, "Ghost Wrapper": 30}
    got = {m.raw: m for m in match_machine_names(names, LINE, rows=rows, impact_minutes=minutes)}
    auto = {raw: (m.machine, m.score) for raw, m in got.items() if m.status == "auto"}
    assert auto == {"Rbt 4": ("Robot 4", 1.0), "ROBOT-04": ("Robot 4", 1.0), "robot four": ("Robot 4", 1.0),
                    "Robot 4": ("Robot 4", 1.0), "RBT5": ("Robot 5", 1.0), "Filler 1": ("Filler 1", 1.0),
                    "FILLER-01": ("Filler 1", 1.0), "Fillr #1": ("Filler 1", 1.0), "Conveyr 2": ("Conveyor 2", 1.0)}
    infeed = got["Conv 2 infeed"]
    assert infeed.status == "review" and infeed.machine_id is None
    assert [(c.machine, c.score) for c in infeed.candidates] == [("Conveyor 2", 0.704)]
    ghost = got["Ghost Wrapper"]
    assert ghost.status == "none" and ghost.candidates == () and ghost.score < 0.5
    # one short list, biggest impact first
    assert [m.raw for m in review_list(got.values())] == ["Ghost Wrapper", "Conv 2 infeed"]


def test_confirmed_alias_wins_and_is_reused():
    aliases = {normalise_machine_name("Conv 2 infeed"): "m-c2"}
    got = {m.raw: m for m in match_machine_names(["Conv 2 infeed", "conv #2 infeed"], LINE, aliases=aliases)}
    assert all(m.status == "alias" and m.machine == "Conveyor 2" and m.score == 1.0 for m in got.values())
    # an alias to a machine not on this line is ignored
    got = match_machine_names(["Conv 2 infeed"], LINE, aliases={"conveyor 2 infeed": "elsewhere"})
    assert got[0].status == "review"


def test_tie_goes_to_review_and_order_never_matters():
    twins = [MachineRef("a", "Press 1"), MachineRef("b", "PRESS-01")]
    m = match_machine_names(["press 1"], twins)[0]
    assert m.status == "review" and m.score >= AUTO_SCORE and len(m.candidates) == 2
    names = ["Rbt 4", "Ghost Wrapper", "Conv 2 infeed"]
    assert match_machine_names(names, LINE) == match_machine_names(reversed(names), list(reversed(LINE)))
