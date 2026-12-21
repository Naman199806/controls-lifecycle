"""PM task kinds from CMMS words (found by the from-zero test: "inspect", "clean", "replace" all became "other")."""
import pytest

from api.routes.pm import _task_kind


@pytest.mark.parametrize("raw,want", [
    ("inspection", "inspection"), ("Inspect", "inspection"), ("clean", "cleaning"), ("Replace", "replacement"),
    ("lube", "lubrication"), ("Condition check", "condition_check"), ("calibrate", "calibration"),
    ("rebuild", "overhaul"), ("inspects", "inspection"), ("", "other"), (None, "other"), ("paint", "other"),
])
def test_cmms_kind_words_map_to_task_kinds(raw, want):
    assert _task_kind(raw) == want
