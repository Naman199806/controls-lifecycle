"""Brief 242's pure store helpers: how the parts of a close-with-fix are cleaned and read from a ticket's note."""
from __future__ import annotations

from store.fault_history import clean_parts, split_parts


def test_parts_are_trimmed_deduplicated_and_limited():
    assert clean_parts(["  22-FAN1 ", "22-fan1", "", "Contactor   LC1D09"]) == ["22-FAN1", "Contactor LC1D09"]
    assert len(clean_parts([f"p{i}" for i in range(30)])) == 12
    assert clean_parts(["x" * 200])[0] == "x" * 80


def test_a_tickets_parts_note_becomes_a_list():
    assert split_parts("2x 22-FAN1, contactor LC1D09; fuse\nfuse") == ["2x 22-FAN1", "contactor LC1D09", "fuse"]
    assert split_parts("") == []
