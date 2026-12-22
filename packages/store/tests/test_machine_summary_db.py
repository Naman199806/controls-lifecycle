"""The reads behind the machine card (brief 309), on a real Postgres with RLS. Synthetic sample data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import StoreNotFound, incidents, job_notes, lines, machine_summary as summary, machines, plants


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


@pytest.fixture
def machine(a):
    with a() as s:
        plant = plants.create(s, f"Card plant {uuid.uuid4().hex[:6]}")
        line = lines.create(s, plant.id, "Sample line")
        m = machines.create(s, line.id, "Sample press", criticality=2, oem="Sample OEM", model="P-1")
    return m.id, line.id, plant.id


def _run(a, sql, **params):
    with a() as s:
        s.conn.execute(text(sql), {"t": s.tenant_id, **params})


def test_identity_prefers_the_machine_record_and_is_tenant_scoped(a, b, machine):
    mid, _, plant_id = machine
    with a() as s:
        before = summary.identity(s, mid)
    assert (before.make, before.model, before.from_cmms, before.plant_id) == ("Sample OEM", "P-1", False, plant_id)
    _run(a, "insert into machine_record (machine_id, tenant_id, vendor, serial_number, updated_at) "
            "values (:m, :t, 'Typed vendor', 'S-1', now())", m=mid)
    with a() as s:
        after = summary.identity(s, mid)
    assert (after.make, after.model, after.serial_number) == ("Typed vendor", "P-1", "S-1")
    with b() as s:
        for read in (summary.identity, summary.line_role):
            with pytest.raises(StoreNotFound):
                read(s, mid)
    with a() as s:
        assert summary.line_role(s, mid) is None


def test_the_newest_fix_a_person_confirmed_wins(a, machine):
    mid, line_id, _ = machine
    with a() as s:
        assert summary.confirmed_fix(s, mid, "E-9") is None
        i = incidents.create(s, incidents.IncidentIn(title="Jam", machine_id=mid, fault_code="E-9",
                                                     started_at=NOW - timedelta(days=2)))
    _run(a, "update incident set status = 'resolved', resolved_at = now() - interval '1 day', "
            "fix_text = 'Cleared the jam' where id = :i", i=i.id)
    with a() as s:
        assert summary.confirmed_fix(s, mid, "e-9").source == "incident"
    _run(a, "insert into problem_report (id, tenant_id, incident_id, machine_id, fault_code, kind, status, title, "
            "root_cause, permanent_fixes, approved_at) values (gen_random_uuid(), :t, :i, :m, 'E-9', '3d', 'approved', "
            "'Jam', 'Worn guide', '[\"Replaced the guide\"]', now() - interval '1 hour')", i=i.id, m=mid)
    with a() as s:
        fix = summary.confirmed_fix(s, mid, "E-9")
    assert (fix.source, fix.text) == ("problem_report", "Replaced the guide")
    with a() as s:
        draft = job_notes.save_draft(s, i.id, draft_text="Reseated the sensor.", body={}, origin="rules")
        job_notes.confirm(s, draft.id, confirmed_by_name="Sample tech")
    with a() as s:
        fix = summary.confirmed_fix(s, mid, "E-9")
    assert (fix.source, fix.text) == ("job_note", "Reseated the sensor.")


def test_alarms_pair_raised_with_cleared(a, machine):
    mid = machine[0]
    for n, (key, kind, ago) in enumerate([("A", "raised", 60), ("A", "cleared", 50), ("A", "raised", 10),
                                          ("B", "raised", 5), ("B", "acked", 4), ("C", "raised", 20000)]):
        _run(a, "insert into alarm_event (id, tenant_id, machine_id, event_id, source, alarm_key, kind, ts) "
                "values (gen_random_uuid(), :t, :m, :e, 'csv', :k, :kind, :ts)",
             m=mid, e=f"sample-event-{n}", k=key, kind=kind, ts=NOW - timedelta(minutes=ago))
    with a() as s:
        got = summary.alarms(s, mid, NOW)
    assert [(x.key, x.cleared_at is None) for x in got] == [("B", True), ("A", True), ("A", False)]


def test_every_read_is_empty_for_an_untouched_machine(a, machine):
    mid, _, plant_id = machine
    with a() as s:
        assert summary.state(s, mid) is None
        assert summary.signals(s, mid) == summary.modules(s, mid) == summary.parameters(s, mid) == []
        assert summary.open_stop(s, mid) is None and summary.next_pm(s, mid) is None
        assert summary.last_fix(s, mid) is None
        assert summary.open_work_orders(s, mid) == (0, []) and summary.fault_codes(s, mid, None) == (0, [])
        assert summary.critical_spares(s, mid, plant_id) == summary.record_documents(s, mid) == []
        assert summary.robot_documents(s, mid) == []
        assert summary.runs(s, mid, NOW - timedelta(days=1), NOW) == []
        assert summary.stops(s, mid, NOW - timedelta(days=1), NOW) == []


def test_live_stop_work_and_stock_reads(a, machine):
    mid, line_id, plant_id = machine
    _run(a, "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, source, "
            "live_state, is_open) values (:t, :l, :m, 'open', now() - interval '5 minutes', "
            "now() - interval '5 minutes', 'opcua', 'faulted', true)", l=line_id, m=mid)
    _run(a, "insert into production_run (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
            "good_count, ideal_cycle_seconds) values (:t, :l, :m, 'r', now() - interval '2 hours', "
            "now() - interval '1 hour', 100, 2.0)", l=line_id, m=mid)
    for n, done in enumerate((None, NOW - timedelta(days=3))):
        _run(a, "insert into pm_task (id, tenant_id, machine_id, title, interval_days, source, last_done_at) values "
                "(gen_random_uuid(), :t, :m, :n, 7, 'person', :d)", m=mid, n=f"Task {n}", d=done)
    _run(a, "insert into work_order (tenant_id, machine_id, description, wo_type, closed_at) "
            "values (:t, :m, 'Swapped belt', 'corrective', now())", m=mid)
    _run(a, "insert into machine_part (id, tenant_id, machine_id, raw_catalog_number, catalog_number, critical) "
            "values (gen_random_uuid(), :t, :m, 'BELT-1', 'BELT-1', true)", m=mid)
    with a() as s:
        stop = summary.open_stop(s, mid)
        assert stop.state == "faulted" and stop.ended_at is None
        assert [x.ended_at for x in summary.stops(s, mid, NOW - timedelta(days=1), NOW)] == [None]
        assert summary.runs(s, mid, NOW - timedelta(days=1), NOW)[0].good == 100
        assert summary.next_pm(s, mid).title == "Task 0"                  # never done comes first
        fix = summary.last_fix(s, mid)
        assert (fix.source, fix.text) == ("work_order", "Swapped belt")
        spare = summary.critical_spares(s, mid, plant_id)[0]
        assert spare.on_hand is None and spare.installed == 1             # no storeroom row: not zero, unknown
