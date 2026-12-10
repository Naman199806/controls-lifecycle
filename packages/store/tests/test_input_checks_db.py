"""Input checks store (brief 153) against a real Postgres with RLS: history, the rows of an import, keep / fix /
exclude decisions, and another tenant sees none of it. Skipped without a database. Data is synthetic."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from parser import WorkOrder
from parser.mes import DowntimeEvent, ProductionRun
from store import input_checks as ics
from store import lines, machines, plants
from store import table_mappings as tmap
from store.errors import StoreInvalidInput, StoreNotFound

UTC = timezone.utc
T0 = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)


def a_line(s, *names, line="Line 3"):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Checks plant {tag}")
    ln = lines.create(s, p.id, f"{line} {tag}")
    return ln, {n: machines.create(s, ln.id, n) for n in names}


def _ev(machine, hours, minutes, row):
    t = T0 + timedelta(hours=hours)
    return DowntimeEvent(t, t + timedelta(minutes=minutes), machine, None, "E-1", "Jam", False, row)


def _stops(s, ln, ms, events):
    return tmap.save_stops(s, ln.id, filename="stops.csv", file_type="csv", column_map={"a": "start"},
                           events=events, skipped=[], data_rows=len(events),
                           machine_ids={n: str(m.id) for n, m in ms.items()})


def test_history_import_rows_and_imports_list(a):
    with a() as s:
        ln, ms = a_line(s, "Filler 1", "Capper 2")
        res = _stops(s, ln, ms, [_ev("Filler 1", i * 6, 30, i + 2) for i in range(5)] + [_ev("Capper 2", 1, 900, 7)])
        hist = ics.stop_history(s, ln.id, T0 - timedelta(days=1), T0 + timedelta(days=5))
        assert len(hist) == 6 and hist[0].started_at >= hist[-1].started_at
        got = ics.import_stops(s, res.import_id)
        assert [r.source_row for r in got] == [2, 3, 4, 5, 6, 7]
        runs = [ProductionRun(T0, T0 + timedelta(hours=1), None, "Line", "Filler 1", 4000, 10, 1.0, 2)]
        cres = tmap.save_counts(s, ln.id, filename="counts.csv", file_type="csv", column_map={}, runs=runs,
                                skipped=[], data_rows=1, machine_ids={"Filler 1": str(ms["Filler 1"].id)})
        [c] = ics.import_counts(s, cres.import_id)
        assert (c.good, c.scrap, c.ideal_cycle_seconds) == (4000, 10, 1.0)
        assert ics.rated_cycles(s, [ms["Filler 1"].id]) == {ms["Filler 1"].id: 1.0}
        page = ics.imports_for_line(s, ln.id, limit=1)
        assert len(page.items) == 1 and page.next_cursor
        rest = ics.imports_for_line(s, ln.id, cursor=page.next_cursor)
        kinds = {(i.detail, i.rows) for i in [*page.items, *rest.items]}
        assert kinds == {("downtime", 6), ("production", 1)}
        assert ics.import_info(s, "mes", res.import_id)[1] == "downtime"


def test_machines_named_finds_another_lines_machine(a):
    with a() as s:
        ln, ms = a_line(s, "Filler 1")
        other, oms = a_line(s, "Labeler 9", line="Line 2")
        got = ics.machines_named(s, ["labeler 9 ", "Nope"])
        assert [m.line_id for m in got["labeler 9"]] == [other.id]
        info = ics.machines(s, [ms["Filler 1"].id, oms["Labeler 9"].id])
        assert info[oms["Labeler 9"].id].line == other.name


def test_decide_keep_fix_exclude_and_undo(a):
    with a() as s:
        ln, ms = a_line(s, "Filler 1")
        res = _stops(s, ln, ms, [_ev("Filler 1", 0, 900, 2), _ev("Filler 1", 24, 20, 3)])
        big, small = ics.import_stops(s, res.import_id)
        d = ics.decide(s, record_kind="stop", record_id=str(big.id), decision="fix", value=90,
                       rules=["stop_too_long"], import_kind="mes", import_id=res.import_id, note="typed 900 for 90")
        assert (d.decision, d.old_value, d.new_value, d.rules, d.line_id) == ("fix", 900, 90, ["stop_too_long"], ln.id)
        row = s.conn.execute(text("select ended_at - started_at as d from downtime_event where id = :i"),
                             {"i": big.id}).one()
        assert row.d == timedelta(minutes=90)
        # changing the decision to keep restores the file's value
        k = ics.decide(s, record_kind="stop", record_id=str(big.id), decision="keep")
        assert k.id == d.id and (k.decision, k.old_value, k.new_value, k.import_id) == ("keep", None, None,
                                                                                         res.import_id)
        row = s.conn.execute(text("select ended_at - started_at as d from downtime_event where id = :i"),
                             {"i": big.id}).one()
        assert row.d == timedelta(minutes=900)
        ics.decide(s, record_kind="stop", record_id=str(small.id), decision="exclude")
        assert ics.excluded(s, ln.id) == [str(small.id)]
        assert ics.excluded_stop_starts(s, ln.id) == [(small.id, small.started_at)]
        assert set(ics.decisions_for(s, "stop", [str(big.id), str(small.id)])) == {str(big.id), str(small.id)}


def test_fix_count_reading_and_work_order(a):
    with a() as s:
        ln, ms = a_line(s, "Filler 1")
        m = ms["Filler 1"]
        runs = [ProductionRun(T0, T0 + timedelta(hours=1), None, "Line", "Filler 1", 4000, 10, 1.0, 2)]
        cres = tmap.save_counts(s, ln.id, filename="c.csv", file_type="csv", column_map={}, runs=runs, skipped=[],
                                data_rows=1, machine_ids={"Filler 1": str(m.id)})
        [c] = ics.import_counts(s, cres.import_id)
        d = ics.decide(s, record_kind="count", record_id=str(c.id), decision="fix", value=400)
        assert (d.old_value, d.new_value) == (4010, 400)
        assert ics.import_counts(s, cres.import_id)[0].good == 390
        pid, iid = uuid.uuid4(), uuid.uuid4()
        s.conn.execute(text("insert into process_parameter (id, tenant_id, machine_id, name, unit) values "
                            "(:p, :t, :m, 'Bowl temp', 'degC')"), {"p": pid, "t": s.tenant_id, "m": m.id})
        s.conn.execute(text("insert into process_import (id, tenant_id, machine_id, filename, layout, "
                            "imported_samples) values (:i, :t, :m, 'temps.csv', 'long', 2)"),
                       {"i": iid, "t": s.tenant_id, "m": m.id})
        for k, v in enumerate((80.0, 8.0)):
            s.conn.execute(text("insert into process_sample (tenant_id, parameter_id, ts, value, import_id, "
                                "source_row) values (:t, :p, :ts, :v, :i, :r)"),
                           {"t": s.tenant_id, "p": pid, "ts": T0 + timedelta(hours=k), "v": v, "i": iid, "r": k + 2})
        rs = ics.import_readings(s, iid)
        assert [r.value for r in rs] == [80.0, 8.0] and rs[0].parameter == "Bowl temp"
        assert ics.parameter_history(s, pid, T0 - timedelta(days=90), T0 + timedelta(days=1))[0][1] == 8.0
        d = ics.decide(s, record_kind="reading", record_id=rs[1].record_id, decision="fix", value=80.0)
        assert d.old_value == 8.0 and ics.import_readings(s, iid)[1].value == 80.0
        assert any(i.kind == "process" for i in ics.imports_for_line(s, ln.id).items)
        wo = WorkOrder(external_id="WO-1", asset_ref="Filler 1", opened_at=T0, closed_at=T0 + timedelta(hours=2),
                       part_ref=None, description="Jam", failure_code="E-1", downtime_minutes=900,
                       type="corrective", source_row=2)
        wres = tmap.save_work_orders(s, ln.id, filename="wo.csv", column_map={}, orders=[wo], skipped=[],
                                     data_rows=1, machine_ids={"Filler 1": str(m.id)})
        [(w, wl)] = ics.import_work_orders(s, wres.import_id)
        assert wl == ln.id and w.downtime_minutes == 900
        ics.decide(s, record_kind="work_order", record_id=str(w.id), decision="fix", value=90)
        assert ics.import_work_orders(s, wres.import_id)[0][0].downtime_minutes == 90


@pytest.mark.parametrize("kw", [{"decision": "maybe"}, {"record_kind": "spare"}, {"decision": "fix"},
                                {"decision": "keep", "value": 3}, {"import_kind": "sap"},
                                {"record_id": "not-a-uuid"}])
def test_bad_decisions(a, kw):
    with a() as s:
        ln, ms = a_line(s, "Filler 1")
        res = _stops(s, ln, ms, [_ev("Filler 1", 0, 30, 2)])
        [st] = ics.import_stops(s, res.import_id)
        base = dict(record_kind="stop", record_id=str(st.id), decision="keep")
        with pytest.raises(StoreInvalidInput):
            ics.decide(s, **{**base, **kw})


def test_negative_stop_fix_is_refused(a):
    with a() as s:
        ln, ms = a_line(s, "Filler 1")
        res = _stops(s, ln, ms, [_ev("Filler 1", 0, 30, 2)])
        [st] = ics.import_stops(s, res.import_id)
        with pytest.raises(StoreInvalidInput):
            ics.decide(s, record_kind="stop", record_id=str(st.id), decision="fix", value=-5)


def test_other_tenant_sees_nothing(a, b):
    with a() as s:
        ln, ms = a_line(s, "Filler 1")
        res = _stops(s, ln, ms, [_ev("Filler 1", 0, 30, 2)])
        [st] = ics.import_stops(s, res.import_id)
        ics.decide(s, record_kind="stop", record_id=str(st.id), decision="exclude")
    with b() as s:
        assert ics.import_stops(s, res.import_id) == []
        assert s.conn.execute(text("select count(*) from input_check_decision")).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            ics.decide(s, record_kind="stop", record_id=str(st.id), decision="keep")
        with pytest.raises(StoreNotFound):
            ics.excluded(s, ln.id)
        with pytest.raises(StoreNotFound):
            ics.import_info(s, "mes", res.import_id)
