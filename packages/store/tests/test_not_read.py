"""Brief 358: the one read of what was not read. Pure parts, with a stand-in for the database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

from store.not_read import line_not_read, merge_not_read, not_read_sentence

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def source(gaps=(), down=(), machines=("Filler", "Capper")):
    return N(line_gaps=lambda s, line, a, b: [N(start=x, end=y, reason=r) for x, y, r in gaps],
             unread_now=lambda s, line: list(down), unread_machines=lambda s, line, a, b: list(machines))


def test_nothing_missing_is_nothing():
    assert line_not_read(None, "l", at(0), at(60), source=source()) is None
    assert line_not_read(None, "l", at(0), at(60), source=source(gaps=[(at(70), at(80), "later")])) is None
    assert merge_not_read(None, None) is None and not_read_sentence(None, "this shift") is None


def test_gaps_are_cut_to_the_window_joined_and_name_the_machines():
    got = line_not_read(None, "l", at(0), at(60), source=source(
        gaps=[(at(-30), at(10), "dropped link"), (at(5), at(20), "buffer full"), (at(40), at(90), "buffer full")]))
    assert got == {"gaps": [{"start": at(0).isoformat(), "end": at(20).isoformat(), "reason": "dropped link"},
                            {"start": at(40).isoformat(), "end": at(60).isoformat(), "reason": "buffer full"}],
                   "machines": ["Capper", "Filler"]}
    assert not_read_sentence(got, "this shift") == ("Part of this shift was not read: 40 min (Capper, Filler). "
                                                    "The numbers are from the rest.")


def test_a_source_that_is_down_now_counts_from_its_last_value():
    got = line_not_read(None, "l", at(0), at(120), source=source(down=[("PLC 1", at(30))], machines=["Filler"]))
    assert got["gaps"] == [{"start": at(30).isoformat(), "end": at(120).isoformat(),
                            "reason": "PLC 1 cannot be read since its last value"}]
    assert "1 h 30 min (Filler)" in not_read_sentence(got, "the week")


def test_what_was_kept_at_signing_stays_and_later_news_is_added():
    kept = line_not_read(None, "l", at(0), at(60), source=source(gaps=[(at(0), at(10), "a")], machines=["Filler"]))
    later = line_not_read(None, "l", at(0), at(60), source=source(gaps=[(at(30), at(40), "b")], machines=["Capper"]))
    assert merge_not_read(kept, None) == kept
    both = merge_not_read(kept, later)
    assert [g["reason"] for g in both["gaps"]] == ["a", "b"] and both["machines"] == ["Capper", "Filler"]
