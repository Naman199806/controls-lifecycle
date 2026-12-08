"""Machine-state rule table: raw OPC UA values -> running / stopped / faulted / idle, deterministically."""
from __future__ import annotations

import pytest

from collector.opcua.states import DEFAULT_RULE, StateRule


def test_configured_codes():
    rule = StateRule(running=(1,), stopped=(0,), faulted=(3, 4), idle=(2,))
    assert [rule.classify(v) for v in (1, 0, 3, 4, 2, 9)] == ["running", "stopped", "faulted", "faulted", "idle", None]
    assert rule.classify(3.0) == "faulted"          # a Double carrying an integer code
    assert rule.classify("3") == "faulted"          # a String carrying it


def test_string_states_ignore_case_and_space():
    rule = StateRule(running=("RUN", "Producing"), stopped=("STOP",), faulted=("Fault",), idle=("Starved",))
    assert rule.classify(" producing ") == "running" and rule.classify("fault") == "faulted"
    assert rule.classify("Blocked") is None


@pytest.mark.parametrize("value, state", [
    (True, "running"), (False, "stopped"), ("Running", "running"), ("stopped", "stopped"), ("FAULTED", "faulted"),
    ("idle", "idle"), (None, None), (7, None),
])
def test_default_rule(value, state):
    assert DEFAULT_RULE.classify(value) == state


def test_bool_is_not_confused_with_codes():
    rule = StateRule(running=(1,), stopped=(0,))
    assert rule.classify(True) is None and rule.classify(False) is None


def test_overlap_is_rejected():
    with pytest.raises(ValueError, match="more than one"):
        StateRule(running=(1,), stopped=(1,))
