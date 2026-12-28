"""The reads and appends behind "our number next to theirs" (brief 369) on a real Postgres with RLS. Synthetic."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from store import connections as cn
from store import kpi_check as db
from store import kpis, lines, machines, pilot, plants
from store.errors import StoreNotFound

T0 = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _line(s):
    tag = uuid.uuid4().hex[:6]
    plant = plants.create(s, f"Sample plant {tag}")
    line = lines.create(s, plant.id, f"Line {tag}")
    return line, machines.create(s, line.id, f"Filler {tag}")


def test_each_side_reads_only_its_own_rows(a):
    with a() as s:
        line, m = _line(s)
        c = cn.create(s, line.id, "opcua", "Sample PLC")
        cn.replace_derived(s, c.id, at(0), at(480), [cn.DerivedStop(machine_id=m.id, state="stopped", start=at(60),
                                                                    end=at(90), reason_code=None,
                                                                    reason_text=None, planned=False, trace=[])],
                           [cn.DerivedRun(machine_id=m.id, shift="A", start=at(0), end=at(60), good=100, reject=2,
                                          ideal_cycle_seconds=30, trace=[])])
        kpis.import_file(s, (f"Line,Machine,Start,End,Reason\n{line.name},{m.name},{at(120).isoformat()},"
                             f"{at(130).isoformat()},Jam\n").encode(), "stops.csv")
        kpis.import_file(s, ("Line,Shift,Shift start,Shift end,Good,Scrap,Ideal cycle time (s)\n"
                             f"{line.name},A,{at(0).isoformat()},{at(480).isoformat()},790,20,30\n").encode(),
                         "counts.csv")
        live, theirs = db.live_counts(s, line.id, at(0), at(480)), db.export_counts(s, line.id, at(0), at(480))
        assert [(r.good, r.scrap, r.source_file) for r in live] == [(100, 2, None)]
        assert [(r.good, r.source_file, r.machine_id) for r in theirs] == [(790, "counts.csv", None)]
        assert [(e.started_at, e.source_file) for e in db.live_stops(s, line.id, at(0), at(480))] == [(at(60), None)]
        assert [(e.started_at, e.source_file) for e in db.export_stops(s, line.id, at(0), at(480))] == [
            (at(120), "stops.csv")]


def test_typed_terms_and_notes_are_appended_and_the_newest_counts(a):
    with a() as s:
        line, _ = _line(s)
        db.add_typed(s, line.id, at(0), {"good": 10}, "Priya Shah")
        db.add_typed(s, line.id, at(0), {"good": 12}, "Sam Ortiz")
        assert [(t.typed["good"], t.typed_by) for t in db.typed_between(s, line.id, at(0), at(1))] == [(12, "Sam Ortiz")]
        p = pilot.create_pilot(s, line.id, start_date=date(2026, 12, 1), cost_per_hour=1, cost_source="sample")
        db.add_terms(s, line.id, "limits", {"good": 5}, "Sam Ortiz", p.id)
        db.add_terms(s, line.id, "limits", {"good": 9}, "Sam Ortiz", p.id)
        assert [t.body["good"] for t in db.terms(s, line.id, "limits")] == [9, 5]
        assert db.terms(s, line.id, "method") == []
        db.add_note(s, line.id, shift_start=at(0), metric="good", stance="right", reason="Counted twice",
                    noted_by="Priya Shah")
        assert [(n.metric, n.noted_by) for n in db.notes_between(s, line.id, at(0), at(1))] == [("good", "Priya Shah")]


def test_another_tenant_sees_nothing(a, b):
    with a() as s:
        line, _ = _line(s)
        db.add_typed(s, line.id, at(0), {"good": 1}, "Priya Shah")
    with b() as s:
        for call in (lambda: db.live_counts(s, line.id, at(0), at(1)), lambda: db.typed_between(s, line.id, at(0), at(1)),
                     lambda: db.terms(s, line.id, "limits"), lambda: db.notes_between(s, line.id, at(0), at(1)),
                     lambda: db.add_typed(s, line.id, at(0), {"good": 2}, "x")):
            with pytest.raises(StoreNotFound):
                call()
