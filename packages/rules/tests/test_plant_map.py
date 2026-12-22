"""Brief 316: the fixed rules that colour a line on the plant map."""
from __future__ import annotations

from rules.plant_map import line_state, oee_band


def test_a_line_shows_its_worst_machine():
    assert line_state(["running", "faulted", "stopped"]) == "faulted"
    assert line_state(["idle", "stopped", "running"]) == "stopped"
    assert line_state(["idle", "running", "unknown"]) == "running"
    assert line_state(["idle", "unknown"]) == "idle"
    assert line_state(["unknown"]) == "unknown"
    assert line_state([]) == "unknown"


def test_oee_bands():
    assert [oee_band(v) for v in (None, 0.0, 0.599, 0.60, 0.849, 0.85, 1.0)] == [
        "none", "low", "low", "middle", "middle", "high", "high"]
