"""Bulk rules (brief 261): diff, preview plan, copy planners, paste reading. Pure, no database."""
import pytest

from store import bulk_rules as B


def rows(*ids, **fields):
    return [{"id": i, "label": f"Task {i}", **fields} for i in ids]


def test_diff_lists_only_what_differs():
    assert B.diff_fields({"a": 1, "b": 2}, {"a": 1, "b": 3}) == [{"field": "b", "before": 2, "after": 3}]
    assert B.diff_fields({"a": 1}, {"a": 1}) == []


def test_check_changes_validates_and_rejects_unknown_fields():
    assert B.check_changes("machine", {"criticality": 4}) == {"criticality": 4}
    assert B.check_changes("pm_task", {"interval_days": 30, "owner": ("u1", " Maria ")}) == {"interval_days": 30, "owner": ["u1", "Maria"]}
    assert B.check_changes("pm_task", {"owner": None}) == {"owner": None}
    for entity, bad in [("machine", {"criticality": 6}), ("machine", {"criticality": 0}), ("machine", {"criticality": True}),
                        ("machine", {"criticality": None}), ("machine", {"name": "x"}), ("machine", {}),
                        ("pm_task", {"interval_days": 4000}), ("pm_task", {"interval_hours": 0}), ("pm_task", {"owner": ("u", " ")}),
                        ("ticket", {"x": 1})]:
        with pytest.raises(B.BulkInvalid):
            B.check_changes(entity, bad)


def test_plan_edit_marks_changed_already_and_locked():
    r = [{"id": "1", "label": "A", "criticality": 2}, {"id": "2", "label": "B", "criticality": 4},
         {"id": "3", "label": "C", "criticality": 1, "locked": "Retired tasks are not edited."}]
    plans = B.plan_edit("machine", r, {"criticality": 4})
    assert [p.changed for p in plans] == [True, False, False]
    assert plans[0].before == {"criticality": 2} and plans[0].after == {"criticality": 4}
    assert plans[2].skipped == "Retired tasks are not edited." and plans[2].changes == []
    assert B.summarise(plans) == {"will_change": 1, "already": 1, "skipped": 1}


def test_a_blocked_field_is_left_out_for_every_row():
    r = [{"id": "1", "label": "A", "interval_days": 7, "owner": None}]
    [p] = B.plan_edit("pm_task", r, {"interval_days": 30, "owner": ["u", "Maria"]}, blocked={"owner": "no"})
    assert p.after == {"interval_days": 30, "owner": None}
    assert [c["field"] for c in p.changes] == ["interval_days"]


def test_changed_since():
    assert not B.changed_since(["criticality"], {"criticality": 4}, {"criticality": 4, "name": "x"})
    assert B.changed_since(["criticality"], {"criticality": 4}, {"criticality": 5})


PM = lambda i, m, t, d=30, k="inspection": {"id": i, "machine_name": m, "machine_id": f"m-{m}", "title": t, "kind": k,
                                            "interval_days": d, "interval_hours": None}


def test_pm_copy_new_same_differs_blocked():
    src = [PM("1", "Capper", "Lubricate"), PM("2", "Capper", "Check belt", 7), PM("3", "Filler", "Clean nozzle"), PM("4", "Labeler", "Calibrate")]
    dst = [PM("9", "capper", "lubricate"), PM("8", "Capper", "Check belt", 14)]
    items = B.plan_pm_copy(src, dst, {"capper": "mc", "filler": "mf"})
    assert {i.key: i.status for i in items} == {"1": "same", "2": "differs", "3": "new", "4": "blocked"}
    differs = next(i for i in items if i.key == "2")
    assert differs.changes == [{"field": "interval_days", "before": 14, "after": 7}] and differs.payload["task_id"] == "8"
    assert next(i for i in items if i.key == "4").why == "The other line has no machine called Labeler."
    assert [i.key for i in B.pick(items, None)] == ["2", "3"]
    assert [i.key for i in B.pick(items, ["3", "4", "1"])] == ["3"]          # blocked and same are never copied
    assert B.copy_summary(items) == {"new": 1, "differs": 1, "same": 1, "blocked": 1}


def test_checkpoint_copy_and_apply():
    src = [{"id": "a", "cells": {"check": "Air pressure", "machine": "Capper", "type": "reading", "min": "5", "max": "7"}},
           {"id": "b", "cells": {"check": "Guard closed", "machine": "Capper", "type": "ok"}},
           {"id": "c", "cells": {"check": "", "machine": "x"}}]
    dst = [{"id": "z", "cells": {"check": "air pressure", "machine": "capper", "type": "reading", "min": "4", "max": "7"}}]
    items = B.plan_checkpoint_copy(src, dst)
    assert [(i.label, i.status) for i in items] == [("Capper: Air pressure", "differs"), ("Capper: Guard closed", "new")]
    assert items[0].changes == [{"field": "min", "before": "4", "after": "5"}]
    out = B.apply_checkpoint_copy(dst, B.pick(items, None))
    assert len(out) == 2 and out[0]["id"] == "z" and out[0]["cells"]["min"] == "5" and "id" not in out[1]


def test_map_copy():
    src = [{"id": "1", "code": "E-101", "code_key": "e101", "reason_id": "jam", "machine_id": "m1", "machine_name": "Capper"},
           {"id": "2", "code": "E-9", "code_key": "e9", "reason_id": "x", "machine_id": "m2", "machine_name": "Gone"}]
    dst = [{"id": "d", "code": "E-101", "code_key": "e101", "reason_id": "other", "machine_id": "n1"}]
    items = B.plan_map_copy(src, dst, {"capper": "n1"})
    assert [(i.status) for i in items] == ["differs", "blocked"]
    assert items[0].changes == [{"field": "reason_id", "before": "other", "after": "jam"}]


def test_read_paste_tabs_and_commas_and_limits():
    h, r = B.read_paste("Machine\tTask\tDays\nCapper\tLubricate\t30\n\nFiller\tClean\t7\n")
    assert h == ["Machine", "Task", "Days"] and r == [["Capper", "Lubricate", "30"], ["Filler", "Clean", "7"]]
    h, r = B.read_paste('Part,Qty\n"6ES7, 1",4\n')
    assert r == [["6ES7, 1", "4"]]
    for bad in ["", "   ", "Only,headers", "a\tb\n" + "1\t2\n" * (B.MAX_PASTE_ROWS + 1)]:
        with pytest.raises(B.BulkInvalid):
            B.read_paste(bad)
    with pytest.raises(B.BulkInvalid):
        B.read_paste("a\tb\n" + "x" * B.MAX_PASTE_CHARS)


def test_guess_mapping_never_guesses_unknown_columns_or_duplicates():
    m = B.guess_mapping("pm", ["Equipment", "PM Task", "Days", "Interval (days)", "Notes"])
    assert m == {"Equipment": "machine", "PM Task": "title", "Days": "interval_days", "Interval (days)": "", "Notes": ""}
    assert B.mapping_problems("pm", ["Equipment", "PM Task"], {"Equipment": "machine", "PM Task": "title"}) == []
    probs = B.mapping_problems("pm", ["A", "B"], {"A": "machine", "B": "machine"})
    assert any("fed by both" in p for p in probs) and any("title" in p for p in probs)
    assert B.mapping_problems("spares", ["A"], {"A": "colour"})[0].startswith('"colour"')


def test_mapped_rows_and_whole_number():
    out = B.mapped_rows("pm", ["M", "T", "X"], [["Capper", "Lube", "skip"], ["Filler", "", ""]], {"M": "machine", "T": "title"})
    assert out == [{"row": 1, "machine": "Capper", "title": "Lube"}, {"row": 2, "machine": "Filler"}]
    assert B.whole_number("1,200", "Qty", 0, 10**6) == 1200 and B.whole_number("30.0", "Days", 1, 3650) == 30 and B.whole_number(" ", "x", 0, 1) is None
    for bad in ["abc", "1.5", "99999"]:
        with pytest.raises(ValueError):
            B.whole_number(bad, "Days", 1, 3650)
