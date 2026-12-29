"""Brief 372: what the measurement runs make of their numbers (pure)."""
from __future__ import annotations

import json

from catch_up_numbers import differences, history_table, main, phase_table

ROWS = {"stops": [["Machine00", 600.0, 1200.0, "faulted", "F01", None, False]],
        "periods": [["Machine00", 0.0, 3600.0, 3599, 359, None, 0.8]]}


def test_rows_that_differ_are_named_and_a_row_held_twice_is_not_the_same():
    assert differences(ROWS, json.loads(json.dumps(ROWS))) == []
    moved = {**ROWS, "stops": [["Machine00", 600.0, 1201.0, "faulted", "F01", None, False]]}
    assert differences(ROWS, moved)[0].startswith("stops: 1 only before, 1 only after")
    assert differences(ROWS, {**ROWS, "periods": ROWS["periods"] * 2})[0].startswith("periods")


def test_backlog_and_live_uploads_are_counted_apart():
    entries = [{"late": True, "rebuilt": True, "total_server": 2.0, "rules": 1.0},
               {"late": True, "rebuilt": False, "total_server": 1.0}, {"late": False, "total_server": 0.5}]
    table = phase_table(entries)
    assert "| backlog | 2 |" in table and "| backlog, that worked out an hour or more | 1 |" in table
    assert "| live | 1 |" in table


def test_the_comparison_fails_on_a_different_row_and_on_no_rows(tmp_path, capsys):
    for name, rows in (("old", ROWS), ("new", ROWS), ("empty", {"stops": [], "periods": []})):
        (tmp_path / name).mkdir()
        (tmp_path / name / "week.json").write_text(json.dumps({"days": 1, "machines": 60, "hours": 0.1}))
        (tmp_path / name / "rows.json").write_text(json.dumps(rows))
    assert main(["compare", str(tmp_path / "old"), str(tmp_path / "new")]) == 0
    assert main(["compare", str(tmp_path / "old"), str(tmp_path / "empty")]) == 1
    assert main(["compare", str(tmp_path / "empty"), str(tmp_path / "empty")]) == 1


def test_the_same_code_on_both_sides_is_not_a_comparison(tmp_path, capsys):
    for name, code in (("old", "a.py"), ("new", "a.py")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "week.json").write_text(json.dumps({"days": 1, "machines": 60, "code": code}))
        (tmp_path / name / "rows.json").write_text(json.dumps(ROWS))
    assert main(["compare", str(tmp_path / "old"), str(tmp_path / "new")]) == 1
    assert "same code" in capsys.readouterr().out


def test_the_weekly_runs_are_listed_oldest_first():
    table = history_table([{"day": "2027-01-09", "hours": 2.2}, {"day": "2027-01-02", "hours": 2.1}])
    assert table.index("2027-01-02") < table.index("2027-01-09")


def test_what_was_read_last_is_sent_before_the_leftovers_are_counted():
    from catch_up_week import drain

    class Buffer:
        def __init__(self, n): self.n = n
        def count(self): return self.n

    class Up:
        def __init__(self, error=None): self.error = error
        def flush(self, buffer):
            if not self.error:
                buffer.n = max(0, buffer.n - 30)
            return type("R", (), {"error": self.error})()

    assert drain([(Up(), Buffer(60)), (Up(), Buffer(0))], wait_s=0) == 0
    assert drain([(Up("HTTP 500"), Buffer(30))], tries=3, wait_s=0) == 30      # really stuck values still fail the run
