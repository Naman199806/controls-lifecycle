"""rules.pm_audit (brief 156): four fixed PM-audit rules per machine, each with the records behind it.

Synthetic PM and stop histories only.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules import pm_audit as pa
from rules.reliability import FailureRecord

AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)


def task(id_="t1", title="Inspect gripper vacuum cups", interval=14, codes=("E-101",), **kw):
    return pa.PmAuditTask(id=id_, title=title, interval_days=interval, fault_codes=list(codes), **kw)


def done(day, ref=None, description="Inspect gripper vacuum cups", **kw):
    at = AS_OF - timedelta(days=day)
    return pa.PmAuditDone(ref=ref or f"WO-{day}", at=at, description=description, **kw)


def stop(day, code="E-101", ref=None):
    return FailureRecord(at=AS_OF - timedelta(days=day), fault_code=code, source="incident",
                         ref=ref or f"INC-{day}", label="Gripper drops cartons", repair_minutes=40)


def audit(tasks, dones=(), stops=(), pages=(), name="Palletizing robot"):
    return pa.audit_machine(pa.PmAuditMachineInput(machine_id="m1", machine_name=name, tasks=list(tasks),
                                            done=list(dones), stops=list(stops), manual_pages=list(pages)),
                            as_of=AS_OF)


def kinds(m):
    return sorted(f.kind for f in m.flags)


# ---- matching -----------------------------------------------------------------------------------

def test_work_order_matches_task_by_title_or_cmms_description_key():
    t = task(title="Inspect  gripper vacuum CUPS")
    assert pa.task_matches(t, done(1))
    assert not pa.task_matches(t, done(1, description="Grease turntable"))
    key = pa.description_key("Grease turntable bearing")
    t2 = task(id_="t2", title="Grease bearing", external_id=pa.cmms_external_id(key))
    assert pa.task_matches(t2, done(1, description="grease turntable   bearing"))
    assert pa.task_matches(task(id_="t3", title="x"), done(1, description="other", task_id="t3"))


# ---- PMA-1 completion -----------------------------------------------------------------------------

def test_completion_below_80_percent_in_90_days_is_flagged_with_each_task():
    # 14-day PM: 6 due in 90 days; 4 done -> 67 %
    m = audit([task(codes=())], [done(d) for d in (5, 19, 33, 47)] + [done(120)])
    assert kinds(m) == ["low_completion"]
    f = m.flags[0]
    assert f.rule_id == "PMA-1" and m.completion_pct == pytest.approx(4 / 6)
    assert "4 of 6" in f.why and "67%" in f.why
    assert [(c.due, c.done) for c in m.completion] == [(6, 4)]
    assert all(e.kind == "pm_done" for e in f.evidence if e.ref.startswith("WO-"))
    assert "WO-120" not in {e.ref for e in f.evidence}     # outside the 90 days


def test_completion_at_80_percent_or_more_is_not_flagged_and_extra_work_orders_do_not_over_count():
    m = audit([task(codes=())], [done(d) for d in (1, 2, 3, 15, 29, 43, 57)])     # 7 done, 6 due -> 100 %
    assert m.completion_pct == 1.0 and "low_completion" not in kinds(m)
    m2 = audit([task(codes=())], [done(d) for d in (5, 19, 33, 47, 61)])           # 5 / 6 = 83 %
    assert "low_completion" not in kinds(m2)


def test_machine_without_any_pm_work_order_has_no_completion_figure():
    m = audit([task(codes=())])
    assert m.completion_pct is None and m.flags == [] and [c.due for c in m.completion] == [6]


def test_tasks_longer_than_the_window_or_without_days_are_not_counted():
    m = audit([task(interval=180, codes=()), task(id_="t2", title="Grease", interval=None, codes=(),
                                                  interval_hours=500)])
    assert m.completion_pct is None and m.completion == [] and m.flags == []


# ---- PMA-2 failure despite PM ------------------------------------------------------------------------

def test_stop_within_7_days_after_pm_for_a_covered_fault_is_flagged_with_both_records():
    m = audit([task()], [done(d) for d in (2, 16, 30, 44, 58, 72, 86)], [stop(27, ref="INC-A"), stop(40, code="E-999")])
    f = [x for x in m.flags if x.kind == "failure_despite_pm"]
    assert len(f) == 1 and f[0].rule_id == "PMA-2"
    refs = {e.ref for e in f[0].evidence}
    assert {"WO-30", "INC-A"} <= refs and "INC-40" not in refs
    assert "E-101" in f[0].why and "3 days" in f[0].why


def test_stop_after_8_days_or_for_an_uncovered_fault_or_before_the_pm_is_not_flagged():
    m = audit([task()], [done(30)], [stop(22), stop(29, code="E-200"), stop(31)])
    assert "failure_despite_pm" not in kinds(m)


def test_fault_codes_match_case_and_space_insensitively_and_a_task_without_codes_covers_nothing():
    assert "failure_despite_pm" in kinds(audit([task(codes=(" e-101 ",))], [done(30)], [stop(28)]))
    assert "failure_despite_pm" not in kinds(audit([task(codes=())], [done(30)], [stop(28)]))


# ---- PMA-3 never finds anything ------------------------------------------------------------------------

def test_six_pms_in_a_row_with_no_finding_and_no_part_suggest_stretching():
    m = audit([task(interval=30, codes=())], [done(d) for d in (5, 35, 65, 95, 125, 155)])
    f = [x for x in m.flags if x.kind == "never_finds"]
    assert len(f) == 1 and f[0].rule_id == "PMA-3"
    assert f[0].proposed_interval_days == 45 and "45 days" in f[0].suggested_change
    assert len([e for e in f[0].evidence if e.kind == "pm_done"]) == 6


def test_a_recent_finding_or_part_breaks_the_streak():
    base = [done(d) for d in (35, 65, 95, 125, 155, 185)]
    assert "never_finds" not in kinds(audit([task(interval=30, codes=())], base + [done(5, part_ref="VC-40")]))
    assert "never_finds" not in kinds(audit([task(interval=30, codes=())], base + [done(5, failure_code="WEAR")]))
    assert "never_finds" in kinds(audit([task(interval=30, codes=())], base[:5] + [done(5)] + [done(400, part_ref="x")]))
    assert "never_finds" not in kinds(audit([task(interval=30, codes=())], [done(d) for d in (5, 35, 65, 95, 125)]))


def test_stretch_is_capped_at_the_manual_interval():
    pages = [pa.PmAuditManualPage(document_id="doc1", page=12, text="Maintenance\nInspect gripper vacuum cups every 6 weeks")]
    m = audit([task(interval=30, codes=())], [done(d) for d in (5, 35, 65, 95, 125, 155)], pages=pages)
    f = next(x for x in m.flags if x.kind == "never_finds")
    assert f.proposed_interval_days == 42 and "p. 12" in f.suggested_change
    at_oem = audit([task(interval=42, codes=())], [done(d) for d in (5, 47, 89, 131, 173, 215)], pages=pages)
    f2 = next(x for x in at_oem.flags if x.kind == "never_finds")
    assert f2.proposed_interval_days is None and f2.suggested_change.startswith("Keep the interval")


# ---- PMA-4 OEM interval ------------------------------------------------------------------------------

def test_manual_intervals_are_read_from_page_lines():
    page = pa.PmAuditManualPage(document_id="d", page=7, text="\n".join([
        "Maintenance intervals",
        "Inspect toothed belt tension every 3 months",
        "Grease the turntable bearing every 1000 h",
        "Clean film rollers weekly",
        "500-hour service: replace gearbox oil",
        "Safety: never reach into the turntable",
    ]))
    got = pa.extract_oem_intervals([page])
    assert [(i.quote[:12], i.days, i.hours) for i in got] == [
        ("Inspect toot", 90.0, None), ("Grease the t", None, 1000.0), ("Clean film r", 7.0, None),
        ("500-hour ser", None, 500.0)]
    assert all(i.page == 7 and i.document_id == "d" for i in got)


def test_interval_longer_than_manual_is_flagged_and_cites_the_page():
    pages = [pa.PmAuditManualPage(document_id="doc1", page=7, text="Inspect toothed belt tension every 3 months")]
    m = audit([task(id_="b", title="Inspect belt tension", interval=180, codes=())], pages=pages)
    f = [x for x in m.flags if x.kind == "longer_than_oem"]
    assert len(f) == 1 and f[0].rule_id == "PMA-4" and f[0].proposed_interval_days == 90
    ev = next(e for e in f[0].evidence if e.kind == "manual_page")
    assert (ev.document_id, ev.page, ev.quote) == ("doc1", 7, "Inspect toothed belt tension every 3 months")
    assert m.oem_checks[0].status == "longer_than_oem"


def test_manual_without_an_interval_says_oem_interval_not_found_and_never_flags():
    pages = [pa.PmAuditManualPage(document_id="doc1", page=3, text="Belt tension: see figure 4. Torque 12 Nm.")]
    m = audit([task(id_="b", title="Inspect belt tension", interval=180, codes=())], pages=pages)
    assert "longer_than_oem" not in kinds(m)
    assert m.oem_checks[0].status == "not_found" and m.oem_checks[0].message == "OEM interval not found"
    m2 = audit([task(id_="b", title="Inspect belt tension", interval=180, codes=())])
    assert m2.oem_checks[0].status == "not_found"


def test_interval_within_manual_and_unrelated_lines_and_other_units():
    pages = [pa.PmAuditManualPage(document_id="d", page=2, text="Inspect toothed belt tension every 3 months\n"
                                                         "Grease the turntable bearing every 1000 h")]
    m = audit([task(id_="b", title="Inspect belt", interval=60, codes=()),
               task(id_="g", title="Grease bearing", interval=30, codes=()),
               task(id_="c", title="Clean photo eyes", interval=7, codes=())], pages=pages)
    st = {c.task_id: c.status for c in m.oem_checks}
    assert st == {"b": "within_oem", "g": "different_unit", "c": "not_found"}
    assert m.flags == []
    hrs = audit([task(id_="g", title="Grease bearing", interval=None, interval_hours=2000, codes=())], pages=pages)
    assert [f.kind for f in hrs.flags] == ["longer_than_oem"]


# ---- machine + line -------------------------------------------------------------------------------

def test_machine_suggested_change_follows_rule_priority_and_status():
    pages = [pa.PmAuditManualPage(document_id="d", page=7, text="Inspect gripper vacuum cups every 7 days")]
    m = audit([task(interval=14)], [done(30)], [stop(28)], pages=pages)
    assert kinds(m) == ["failure_despite_pm", "longer_than_oem", "low_completion"]
    assert m.status == "flagged" and m.suggested_change == m.flags[0].suggested_change
    assert m.flags[0].kind == "failure_despite_pm"
    assert audit([]).status == "no_pm"
    assert audit([task(interval=180, codes=())]).status == "ok"


def test_line_audit_numbers_flags_counts_and_sorts_flagged_machines_first():
    ok = pa.PmAuditMachineInput(machine_id="a", machine_name="Case erector", tasks=[task(interval=180, codes=())])
    bad = pa.PmAuditMachineInput(machine_id="b", machine_name="Wrapper", tasks=[task()], done=[done(30)], stops=[stop(28)])
    line = pa.audit_line([ok, bad], as_of=AS_OF)
    assert [m.machine_name for m in line.machines] == ["Wrapper", "Case erector"]
    ids = [f.id for m in line.machines for f in m.flags]
    assert ids == [f"F{i}" for i in range(1, len(ids) + 1)]
    assert line.counts["failure_despite_pm"] == 1 and line.counts["machines_flagged"] == 1
    assert line.policy_version == pa.POLICY_VERSION and set(line.rules) == {"PMA-1", "PMA-2", "PMA-3", "PMA-4"}


def test_suggestions_adapter_for_the_inbox_cites_records_and_dedupes():
    bad = pa.PmAuditMachineInput(machine_id="b", machine_name="Wrapper", tasks=[task()], done=[done(30)], stops=[stop(28)])
    line = pa.audit_line([bad], as_of=AS_OF)
    sug = pa.to_suggestions(line, line_id="L1")
    assert {s.kind for s in sug} == {"pm_audit"}
    keys = [s.dedupe_key for s in sug]
    assert len(keys) == len(set(keys))
    first = next(s for s in sug if s.rule_id == "PMA-2")
    assert first.line_id == "L1" and "INC-28" in first.cites and first.action
    assert first.href == "/machines/b/pm?view=audit"


def test_inputs_are_validated():
    with pytest.raises(ValueError):
        pa.PmAuditTask(id="x", title="", interval_days=1)
    with pytest.raises(ValueError):
        pa.PmAuditManualPage(document_id="d", page=0, text="x")
