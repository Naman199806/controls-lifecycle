"""Brief 329: when a file's line or machine name differs from ours, which one do we ask about? Pure rules."""
from __future__ import annotations

import pytest

from store import known_names as kn

LINES = [("l1", "Juice line 1"), ("l2", "Juice line 2"), ("l3", "Juice line 3")]
MACHINES = [("f", "Filler"), ("c", "Capper"), ("p", "Palletizer robot"), ("k", "Case packer robot")]


@pytest.mark.parametrize("name", ["Line 3", "LINE3", "line-03", "JUICE LINE 3"])
def test_the_spellings_of_one_line_share_a_candidate(name):
    assert kn.candidate(name, LINES) == "l3"


def test_a_different_number_is_never_the_same_line():
    assert kn.candidate("Line 4", LINES) is None


def test_a_bare_generic_word_is_not_a_candidate():
    assert kn.candidate("Line", LINES) is None
    assert kn.candidate("Machine", MACHINES) is None


@pytest.mark.parametrize(("name", "want"), [
    ("Rotary filler 40 valve", "f"), ("Capper 12 head", "c"), ("Palletizer robot M-410iC", "p"),
    ("Case packer robot IRB 460", "k")])
def test_a_register_description_names_the_machine_inside_it(name, want):
    assert kn.candidate(name, MACHINES) == want


def test_a_name_with_no_overlap_has_no_candidate():
    assert kn.candidate("Infeed conveyor", MACHINES) is None


def test_two_equally_good_candidates_are_left_to_the_person():
    assert kn.candidate("Line 3", [("a", "Juice line 3"), ("b", "Water line 3")]) is None


def test_exact_means_only_case_and_spaces_differ():
    assert kn.is_exact(" juice LINE 3 ", "Juice line 3")
    assert not kn.is_exact("LINE 3", "Line3")
