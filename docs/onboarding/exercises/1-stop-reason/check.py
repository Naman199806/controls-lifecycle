import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import load  # noqa: E402

m = load(__file__)


def test_changeover_is_a_reason():
    assert m.reason_text("S05") == "Changeover"


def test_changeover_is_planned_so_it_does_not_count_against_availability():
    row = next(r for r in m.STOP_REASONS if r[0] == "S05")
    assert row[2] == "planned" and row[3] is True


def test_codes_stay_unique_and_groups_valid():
    codes = [r[0] for r in m.STOP_REASONS]
    assert len(codes) == len(set(codes))
    assert all(r[2] in m.GROUPS for r in m.STOP_REASONS)


def test_a_reason_in_the_planned_group_is_always_marked_planned():
    assert all((r[2] == "planned") == r[3] for r in m.STOP_REASONS)
