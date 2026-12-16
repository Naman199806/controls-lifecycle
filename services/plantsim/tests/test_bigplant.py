"""The big plant's size and determinism, without a database (the rows are checked by tests/perf in CI)."""
from __future__ import annotations

from plantsim.bigplant import STEPS, BigSpec, uid


def test_full_scale_is_the_year_of_brief_220():
    full = BigSpec()
    assert (full.days, full.stops, full.tickets, full.work_orders) == (365, 200_000, 50_000, 5_000)


def test_a_smaller_scale_keeps_five_weeks_for_the_weekly_review():
    small = BigSpec(0.01)
    assert small.days == 42
    assert small.tickets == round(50_000 * 42 / 365)


def test_ids_depend_only_on_seed_kind_and_number():
    assert uid(220, "machine", 7) == uid(220, "machine", 7)
    assert uid(220, "machine", 7) != uid(221, "machine", 7)


def test_every_value_comes_from_the_row_number_not_from_random_or_the_database_clock():
    for label, sql in STEPS:
        lowered = sql.lower()
        assert "random(" not in lowered and "gen_random_uuid" not in lowered and "now()" not in lowered.replace("%(now)s", ""), label
