"""Saved table mappings and imports from any table (brief 145) against a real Postgres with RLS.
Skipped without a database. Data is synthetic."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from parser.mes import DowntimeEvent, ProductionRun
from parser import WorkOrder
from store import kpis, lines, machines, plants
from store import table_mappings as tmap
from store.errors import StoreInvalidInput, StoreNotFound

UTC = timezone.utc
SIG = "0123456789abcdef0123456789abcdef"


def a_line(s, *names):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Table plant {tag}")
    ln = lines.create(s, p.id, f"Line 3 {tag}")
    return ln, [machines.create(s, ln.id, f"{n}") for n in names]


def test_source_key():
    assert tmap.source_key("Line 3 stops.xlsx") == tmap.source_key("LINE_3 STOPS.XLSX") == "line3stopsxlsx"
    assert tmap.source_key("Paradas línea") == "paradaslinea"


def test_save_find_replace_list_delete(a):
    with a() as s:
        ln, _ = a_line(s, "Filler 1")
        assert tmap.for_source(s, ln.id, "Stops sheet") is None
        m = tmap.save(s, ln.id, source_name="Stops sheet", target="stops", signature=SIG,
                      headers=["Machine", "Start", "End", "Who"],
                      mapping={"Machine": "machine", "Start": "start", "End": "end", "Who": "notes"},
                      options={"locale": "es-MX", "sheet": "Line 3"})
        assert (m.target, m.mapping["Who"], m.options["locale"], m.confirmed_by is not None) == (
            "stops", "notes", "es-MX", True)
        got = tmap.for_source(s, ln.id, "STOPS_SHEET")
        assert got is not None and got.id == m.id
        again = tmap.save(s, ln.id, source_name="stops sheet", target="stops", signature="f" * 32,
                          headers=["Machine", "Start", "Duration"],
                          mapping={"Machine": "machine", "Start": "start", "Duration": "duration"})
        assert again.id == m.id and again.signature == "f" * 32           # one row per source, replaced
        tmap.mark_used(s, m.id, {"imported": 5, "skipped": 2})
        used = tmap.get(s, m.id)
        assert used.use_count == 1 and used.last_summary == {"imported": 5, "skipped": 2}
        assert [x.id for x in tmap.list_for_line(s, ln.id).items] == [m.id]
        tmap.delete(s, m.id)
        with pytest.raises(StoreNotFound):
            tmap.get(s, m.id)


@pytest.mark.parametrize("kw", [{"source_name": " ! "}, {"target": "spares"}, {"signature": "xyz"},
                                {"mapping": {"Nope": "start"}}, {"headers": []}])
def test_bad_inputs(a, kw):
    base = dict(source_name="S", target="stops", signature=SIG, headers=["Start"], mapping={"Start": "start"})
    with a() as s:
        ln, _ = a_line(s)
        with pytest.raises(StoreInvalidInput):
            tmap.save(s, ln.id, **{**base, **kw})


def test_line_context(a):
    with a() as s:
        ln, ms = a_line(s, "Filler 1", "Capper 2")
        ctx = tmap.line_context(s, ln.id)
        assert ctx.line == ln.name and sorted(n for _, n in ctx.machines) == ["Capper 2", "Filler 1"]
        assert ctx.default_locale in ("en", "es")


def _ev(machine, line, start, minutes, row, code="E-102", text_="Bowl low level"):
    t0 = datetime(2026, 11, 2, 6, 0, tzinfo=UTC) + timedelta(hours=start)
    return DowntimeEvent(t0, t0 + timedelta(minutes=minutes), machine, line, code, text_, False, row)


def test_stops_go_to_downtime_events_and_resolved_incidents_once(a):
    with a() as s:
        ln, (filler, capper) = a_line(s, "Filler 1", "Capper 2")
        evs = [_ev("Filler 1", ln.name, 0, 30, 2), _ev("Capper 2", ln.name, 3, 90, 3, "J17", "Cap chute jam"),
               _ev("CASEPACKER_04", ln.name, 5, 45, 4, "G08", "Glue gun")]
        inc = [tmap.StopIncident(evs[1], "Cap chute jam", "Cleared chute, adjusted guide rail")]
        other, (other_filler, _) = a_line(s, "Filler 1", "Capper 2")         # same names on another line
        ids = {"Filler 1": str(filler.id), "Capper 2": str(capper.id), "Ghost": str(other_filler.id)}
        r = tmap.save_stops(s, ln.id, filename="stops.csv", file_type="csv", column_map={}, events=evs,
                            skipped=[(6, "no end time and no duration")], data_rows=4, incidents=inc, machine_ids=ids)
        assert (r.kind, r.imported, r.matched, r.incidents_created) == ("downtime", 3, 2, 1)
        got = kpis.events_for_line(s, ln.id, datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 3, tzinfo=UTC))
        by = {e.machine_ref: e for e in got}
        assert by["Filler 1"].machine_id == filler.id and by["CASEPACKER_04"].machine_id is None
        assert by["CASEPACKER_04"].line_id == ln.id                       # kept on the line, for review
        assert by["Capper 2"].source_file == "stops.csv" and by["Capper 2"].source_row == 3
        imp = kpis.get_import(s, r.import_id)
        assert imp.rejected == [{"row": 6, "reason": "no end time and no duration"}] and imp.total_rows == 4
        assert [u["machine_ref"] for u in imp.unmatched] == ["CASEPACKER_04"]
        assert tmap._machine_ids(s, ln.id, {"Ghost": str(other_filler.id)}) == {}      # never another line's machine
        i = s.conn.execute(text("select title, status, fix_text, fault_code, machine_id from incident "
                           "where downtime_event_id = :d"), {"d": by["Capper 2"].id}).one()
        assert (i.title, i.status, i.fix_text, i.fault_code, i.machine_id) == (
            "Cap chute jam", "resolved", "Cleared chute, adjusted guide rail", "J17", capper.id)
        # next week's export with the same stops: updated, not duplicated; no second incident
        r2 = tmap.save_stops(s, ln.id, filename="stops.csv", file_type="csv", column_map={}, events=evs,
                             skipped=[], data_rows=3, incidents=inc, machine_ids=ids)
        assert r2.incidents_created == 0
        again = kpis.events_for_line(s, ln.id, datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 3, tzinfo=UTC))
        assert len(again) == 3


def test_counts_and_work_orders(a):
    with a() as s:
        ln, (filler,) = a_line(s, "Filler 1")
        t0 = datetime(2026, 11, 2, 6, tzinfo=UTC)
        run = ProductionRun(t0, t0 + timedelta(hours=8), "A", ln.name, "Filler 1", 41250, 310, 0.6, 4)
        r = tmap.save_counts(s, ln.id, filename="mes.csv", file_type="csv", column_map={}, runs=[run],
                             skipped=[(7, "a totals or subtotal row")], data_rows=1,
                             machine_ids={"Filler 1": str(filler.id)})
        assert (r.kind, r.imported, r.matched) == ("production", 1, 1)
        got = kpis.runs_for_line(s, ln.id, t0 - timedelta(days=1), t0 + timedelta(days=1))
        assert [(x.good, x.scrap, x.machine_id) for x in got] == [(41250, 310, filler.id)]
        wo = WorkOrder(external_id=f"T-{uuid.uuid4().hex[:10].upper()}", opened_at=t0, closed_at=t0 + timedelta(hours=1),
                       asset_ref="Filler 1", part_ref=None, description="jam", failure_code="E-102",
                       downtime_minutes=45, type="corrective", source_row=2)
        w = tmap.save_work_orders(s, ln.id, filename="wo.csv", column_map={}, orders=[wo], skipped=[],
                                  data_rows=1, machine_ids={"Filler 1": str(filler.id)})
        assert (w.kind, w.imported, w.matched) == ("work_orders", 1, 1)


def test_mappings_are_tenant_isolated(a, b):
    with a() as s:
        ln, _ = a_line(s, "Filler 1")
        m = tmap.save(s, ln.id, source_name="Secret", target="stops", signature=SIG, headers=["Start"],
                      mapping={"Start": "start"})
    with b() as s:
        with pytest.raises(StoreNotFound):
            tmap.get(s, m.id)
        with pytest.raises(StoreNotFound):
            tmap.save(s, ln.id, source_name="X", target="stops", signature=SIG, headers=["Start"],
                      mapping={"Start": "start"})
        assert s.conn.execute(text("select count(*) from table_mapping")).scalar_one() == 0
