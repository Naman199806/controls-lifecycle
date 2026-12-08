"""Process-parameter repository against a real Postgres with RLS. Skipped when no database is available."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from parser.process import ParameterSeries, ProcessImport, RejectedCell, Sample, SpecLimit
from store import lines, machines, plants
from store import process_params as pp
from store.errors import StoreInvalidCursor, StoreInvalidInput, StoreNotFound

T0 = datetime(2026, 11, 2, 8, 0, tzinfo=timezone.utc)


def machine(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Process plant {tag}")
    ln = lines.create(s, p.id, "Line 4")
    return machines.create(s, ln.id, f"Press {tag}")


def result(values_by_name, start=0, units=None, rejected=()):
    params = {}
    for name, values in values_by_name.items():
        params[name] = ParameterSeries(
            name=name, unit=(units or {}).get(name), column=name,
            samples=[Sample(T0 + timedelta(minutes=start + i), float(v), i + 2) for i, v in enumerate(values)])
    return ProcessImport(layout="wide", headers=["ts", *values_by_name], timestamp_column="ts",
                         parameters=params, rejected=list(rejected), total_rows=max(map(len, values_by_name.values())))


def test_import_creates_parameters_samples_and_provenance(a):
    with a() as s:
        m = machine(s)
        rec = pp.save_import(s, m.id, "historian.csv",
                             result({"Barrel temp": [210, 211, 212], "Hold pressure": [85, 86]},
                                    units={"Barrel temp": "degC"},
                                    rejected=[RejectedCell(5, "Barrel temp", "not a number")]))
        assert rec.imported_samples == 5 and rec.rejected_rows == 1 and rec.layout == "wide"
        assert rec.parameters == ["Barrel temp", "Hold pressure"]
        got = pp.get_import(s, rec.id)
        assert got.rejected == [{"row": 5, "column": "Barrel temp", "reason": "not a number"}]
        page = pp.list_parameters(s, m.id)
        by = {p.name: p for p in page.items}
        temp = by["Barrel temp"]
        assert temp.unit == "degC" and temp.sample_count == 3 and temp.last_value == 212
        assert temp.first_ts == T0 and temp.last_ts == T0 + timedelta(minutes=2)
        assert temp.status == "insufficient_data"
        assert pp.load_samples(s, temp.id) == [(T0 + timedelta(minutes=i), 210.0 + i) for i in range(3)]


def test_reimport_overlapping_export_updates_instead_of_duplicating(a):
    with a() as s:
        m = machine(s)
        pp.save_import(s, m.id, "a.csv", result({"T": [1, 2, 3]}))
        rec = pp.save_import(s, m.id, "b.csv", result({"T": [20, 30, 40]}, start=1), )
        p = pp.list_parameters(s, m.id).items[0]
        assert p.sample_count == 4
        assert [v for _, v in pp.load_samples(s, p.id)] == [1, 20, 30, 40]
        src = s.conn.execute(text("select count(*) from process_sample where import_id = :i"),
                             {"i": rec.id}).scalar_one()
        assert src == 3


def test_retention_cap_keeps_newest(a):
    with a() as s:
        m = machine(s)
        pp.save_import(s, m.id, "a.csv", result({"T": list(range(10))}), max_samples=6)
        p = pp.list_parameters(s, m.id).items[0]
        assert p.sample_count == 6 and p.first_ts == T0 + timedelta(minutes=4)
        pp.save_import(s, m.id, "b.csv", result({"T": [100, 101]}, start=10), max_samples=6)
        p = pp.get_parameter(s, p.id)
        assert p.sample_count == 6 and p.last_value == 101 and p.first_ts == T0 + timedelta(minutes=6)


def test_load_samples_window_and_limit(a):
    with a() as s:
        m = machine(s)
        pp.save_import(s, m.id, "a.csv", result({"T": list(range(10))}))
        pid = pp.list_parameters(s, m.id).items[0].id
        assert [v for _, v in pp.load_samples(s, pid, limit=3)] == [7, 8, 9]
        win = pp.load_samples(s, pid, start=T0 + timedelta(minutes=2), end=T0 + timedelta(minutes=4))
        assert [v for _, v in win] == [2, 3, 4]


def test_specs_manual_and_csv(a):
    with a() as s:
        m = machine(s)
        pp.save_import(s, m.id, "a.csv", result({"Barrel temp": [1]}))
        pid = pp.list_parameters(s, m.id).items[0].id
        p = pp.set_spec(s, pid, lsl=205, usl=215, target=210, unit="degC")
        assert (p.lsl, p.usl, p.target, p.unit, p.spec_source) == (205, 215, 210, "degC", "manual")
        assert p.spec_updated_at is not None
        with pytest.raises(StoreInvalidInput):
            pp.set_spec(s, pid, lsl=3, usl=1)
        with pytest.raises(StoreInvalidInput):
            pp.set_spec(s, pid, lsl=1, usl=3, target=9)
        cleared = pp.set_spec(s, pid, lsl=None, usl=None)
        assert cleared.lsl is None and cleared.spec_source is None
        applied = pp.apply_specs(s, m.id, [
            SpecLimit("Barrel temp", "degC", 210, 205, 215, 2),
            SpecLimit("Cycle time", "s", None, None, 34, 3),
        ])
        assert [(x.name, x.spec_source, x.spec_note) for x in applied] == [
            ("Barrel temp", "csv", "spec file row 2"), ("Cycle time", "csv", "spec file row 3")]
        assert len(pp.list_parameters(s, m.id).items) == 2      # spec first, data later


def test_baseline(a):
    with a() as s:
        m = machine(s)
        pp.save_import(s, m.id, "a.csv", result({"T": [1]}))
        pid = pp.list_parameters(s, m.id).items[0].id
        p = pp.set_baseline(s, pid, T0, T0 + timedelta(hours=1))
        assert p.baseline_start == T0
        with pytest.raises(StoreInvalidInput):
            pp.set_baseline(s, pid, T0, T0)
        with pytest.raises(StoreInvalidInput):
            pp.set_baseline(s, pid, T0, None)
        assert pp.set_baseline(s, pid, None, None).baseline_start is None


def test_evaluation_and_events_paging(a):
    with a() as s:
        m = machine(s)
        pp.save_import(s, m.id, "a.csv", result({"T": [1, 2], "P": [1]}))
        by = {x.name: x for x in pp.list_parameters(s, m.id).items}
        t, p2 = by["T"], by["P"]
        ev = [pp.EventIn(kind="spc_rule", rule_id="nelson_1", title="Point beyond a control limit",
                         start_ts=T0 + timedelta(minutes=i), end_ts=T0 + timedelta(minutes=i), sample_count=1,
                         citation="Nelson (1984), test 1", direction="high") for i in range(5)]
        saved = pp.save_evaluation(s, t.id, pp.EvaluationIn(status="drifting", flag_count=5, cpk=0.8, center=1.5,
                                                            ucl=2.5, lcl=0.5, events=ev))
        assert saved.status == "drifting" and saved.event_count == 5 and saved.cpk == 0.8
        pp.save_evaluation(s, p2.id, pp.EvaluationIn(status="out_of_spec", flag_count=0, events=[pp.EventIn(
            kind="out_of_spec", rule_id="above_usl", title="Above USL", start_ts=T0 + timedelta(minutes=9),
            end_ts=T0 + timedelta(minutes=10), sample_count=2, citation="Spec limit USL 3 (manual)",
            peak=4.0, limit_value=3.0)]))
        got, cursor = [], None
        while True:
            page = pp.list_events(s, m.id, cursor=cursor, limit=2)
            got += page.items
            cursor = page.next_cursor
            if not cursor:
                break
        assert [e.rule_id for e in got][:1] == ["above_usl"] and len(got) == 6
        assert [e.start_ts for e in got] == sorted((e.start_ts for e in got), reverse=True)
        assert got[0].parameter_name == "P" and got[0].peak == 4.0
        only = pp.list_events(s, m.id, parameter_id=t.id).items
        assert len(only) == 5 and all(e.parameter_id == t.id for e in only)
        # re-evaluation replaces the events
        pp.save_evaluation(s, t.id, pp.EvaluationIn(status="in_control", flag_count=0))
        assert pp.list_events(s, m.id, parameter_id=t.id).items == []
        with pytest.raises(StoreInvalidCursor):
            pp.list_events(s, m.id, cursor="garbage")
        with pytest.raises(StoreInvalidInput):
            pp.save_evaluation(s, t.id, pp.EvaluationIn(status="great", flag_count=0))
        with pytest.raises(StoreInvalidInput):
            pp.save_evaluation(s, t.id, pp.EvaluationIn(status="drifting", flag_count=1, events=[
                pp.EventIn(kind="spc_rule", rule_id="nelson_1", title="x", start_ts=T0, end_ts=T0,
                           sample_count=1, citation=" ")]))


def test_parameter_paging(a):
    with a() as s:
        m = machine(s)
        pp.save_import(s, m.id, "a.csv", result({f"P{i}": [i] for i in range(5)}))
        names, cursor = [], None
        while True:
            page = pp.list_parameters(s, m.id, cursor=cursor, limit=2)
            names += [p.name for p in page.items]
            cursor = page.next_cursor
            if not cursor:
                break
        assert sorted(names) == [f"P{i}" for i in range(5)]


def test_rls_isolates_tenants(a, b):
    with a() as s:
        m = machine(s)
        rec = pp.save_import(s, m.id, "a.csv", result({"T": [1, 2]}))
        pid = rec.parameter_ids[0]
        pp.save_evaluation(s, pid, pp.EvaluationIn(status="drifting", flag_count=1, events=[pp.EventIn(
            kind="spc_rule", rule_id="nelson_1", title="x", start_ts=T0, end_ts=T0, sample_count=1,
            citation="Nelson (1984), test 1")]))
    with b() as s:
        for table in ("process_parameter", "process_sample", "process_import", "process_event"):
            assert s.conn.execute(text(f"select count(*) from {table} where tenant_id <> :t"),
                                  {"t": s.tenant_id}).scalar_one() == 0, table
        with pytest.raises(StoreNotFound):
            pp.get_parameter(s, pid)
        with pytest.raises(StoreNotFound):
            pp.get_import(s, rec.id)
        with pytest.raises(StoreNotFound):
            pp.save_import(s, m.id, "x.csv", result({"T": [1]}))
        with pytest.raises(StoreNotFound):
            pp.set_spec(s, pid, lsl=0, usl=1)
        assert pp.load_samples(s, pid) == []
        assert pp.list_events(s, m.id).items == []
        with pytest.raises(Exception):
            s.conn.execute(text("insert into process_sample (tenant_id, parameter_id, ts, value) "
                                "values (:t, :p, now(), 1)"), {"t": s.tenant_id, "p": pid})


def test_db_refuses_bad_values(a):
    with a() as s:
        m = machine(s)
        rec = pp.save_import(s, m.id, "a.csv", result({"T": [1]}))
        pid = rec.parameter_ids[0]
        with pytest.raises(Exception):
            with s.conn.begin_nested():
                s.conn.execute(text("insert into process_sample (tenant_id, parameter_id, ts, value) "
                                    "values (:t, :p, now(), 'NaN')"), {"t": s.tenant_id, "p": pid})
        with pytest.raises(Exception):
            with s.conn.begin_nested():
                s.conn.execute(text("update process_parameter set lsl = 5, usl = 1 where id = :p"), {"p": pid})
