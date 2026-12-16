"""Brief 220: the stops the weekly review leaves out cannot change any figure of the report."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from store.weekly_review import _stops_that_count

HISTORY = datetime(2026, 3, 1, tzinfo=timezone.utc)


def _stop(days: int, machine: str = "m1", code: str | None = "F1", text: str | None = None):
    return SimpleNamespace(ended_at=HISTORY + timedelta(days=days), machine_id=machine, reason_code=code,
                           reason_text=text)


def test_recent_stops_are_all_kept_and_old_ones_only_for_a_fixs_machine_and_fault():
    fixes = [{"machine_id": "m1", "fault": " f1 "}]
    recent = _stop(1, machine="m2", code="F9")
    old_match, old_by_text = _stop(-10), _stop(-10, code=None, text="F1")
    old_other_machine, old_other_fault = _stop(-10, machine="m2"), _stop(-10, code="F2")
    got = _stops_that_count([old_match, old_by_text, old_other_machine, old_other_fault, recent], fixes, HISTORY)
    assert got == [old_match, old_by_text, recent]


def test_without_fixes_only_the_recent_stops_remain():
    assert _stops_that_count([_stop(-1), _stop(2)], [], HISTORY) == [_stop(2)]
