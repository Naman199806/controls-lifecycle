"""store.live against a real Postgres with RLS (brief 85). Skipped when no database is available.

Live samples land in process_sample (parameters auto-created by tag name, dedupe on (parameter, ts)),
machine states become downtime_event rows (stopped / faulted open one, running / idle close it), and the
live_source row tracks the tag map, last_seen and the newest state.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import kpis, lines, machines, plants
from store import live
from store import process_params as pp
from store.errors import StoreInvalidInput, StoreNotFound

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def machine(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Live plant {tag}")
    ln = lines.create(s, p.id, "Line 1")
    return machines.create(s, ln.id, f"Filler {tag}")


def smp(tag, minute, value, unit=None):
    return live.SampleIn(tag=tag, ts=T0 + timedelta(minutes=minute), value=value, unit=unit)


def st(state, minute, code=None, text_=None):
    return live.StateEventIn(state=state, ts=T0 + timedelta(minutes=minute), reason_code=code, reason_text=text_)


def test_samples_create_parameters_and_feed_process_tables(a):
    with a() as s:
        m = machine(s)
        res = live.save_samples(s, "opcua", m.id, [
            smp("Hold pressure", 0, 85.0, "bar"), smp("Hold pressure", 1, 85.5, "bar"),
            smp("Barrel temp", 0, 210.0, "degC")])
        assert res.received == 3 and res.accepted == 3 and res.duplicates == 0
        assert set(res.parameters) == {"Hold pressure", "Barrel temp"}
        by = {p.name: p for p in pp.list_parameters(s, m.id).items}
        assert by["Hold pressure"].unit == "bar" and by["Hold pressure"].sample_count == 2
        assert by["Hold pressure"].last_value == 85.5
        assert pp.load_samples(s, by["Hold pressure"].id) == [(T0, 85.0), (T0 + timedelta(minutes=1), 85.5)]
        src = s.conn.execute(text("select distinct source, live_source_id from process_sample "
                                  "where parameter_id = :p"), {"p": by["Barrel temp"].id}).all()
        assert src == [("opcua", res.source_id)]
        source = live.get_source(s, res.source_id)
        assert source.kind == "opcua" and source.machine_id == m.id and source.sample_count == 3
        assert source.tag_map == {"Hold pressure": "bar", "Barrel temp": "degC"}
        assert source.last_seen is not None


def test_samples_dedupe_by_parameter_and_timestamp(a):
    with a() as s:
        m = machine(s)
        live.save_samples(s, "opcua", m.id, [smp("T", 0, 1.0), smp("T", 1, 2.0)])
        res = live.save_samples(s, "opcua", m.id, [smp("T", 1, 99.0), smp("T", 2, 3.0), smp("T", 2, 4.0)])
        assert res.received == 3 and res.accepted == 1 and res.duplicates == 2
        p = pp.list_parameters(s, m.id).items[0]
        assert [v for _, v in pp.load_samples(s, p.id)] == [1.0, 2.0, 3.0]   # first value wins, no overwrite
        assert live.get_source(s, res.source_id).sample_count == 3


def test_samples_reuse_a_parameter_from_a_file_import(a):
    with a() as s:
        m = machine(s)
        live.save_samples(s, "opcua", m.id, [smp("Cycle time", 0, 12.0)])
        live.save_samples(s, "mqtt", m.id, [smp("Cycle time", 1, 12.5, "s")])
        params = pp.list_parameters(s, m.id).items
        assert len(params) == 1 and params[0].unit == "s" and params[0].sample_count == 2
        kinds = {x.kind for x in live.list_sources(s, machine_id=m.id).items}
        assert kinds == {"opcua", "mqtt"}


@pytest.mark.parametrize("bad, field", [
    (live.SampleIn(tag="", ts=T0, value=1.0), "tag"),
    (live.SampleIn(tag="x" * 201, ts=T0, value=1.0), "tag"),
    (live.SampleIn(tag="T", ts=T0, value=float("nan")), "value"),
    (live.SampleIn(tag="T", ts=T0.replace(tzinfo=None), value=1.0), "ts"),
    (live.SampleIn(tag="T", ts=T0, value=1.0, unit="u" * 41), "unit"),
])
def test_samples_are_validated(a, bad, field):
    with a() as s:
        m = machine(s)
        with pytest.raises(StoreInvalidInput) as e:
            live.save_samples(s, "opcua", m.id, [bad])
        assert e.value.details["field"] == field


def test_caps_and_kind(a):
    with a() as s:
        m = machine(s)
        with pytest.raises(StoreInvalidInput):
            live.save_samples(s, "modbus", m.id, [smp("T", 0, 1.0)])
        with pytest.raises(StoreInvalidInput):
            live.save_samples(s, "opcua", m.id, [smp("T", i, 1.0) for i in range(live.MAX_SAMPLES_PER_CALL + 1)])
        with pytest.raises(StoreInvalidInput):
            live.save_events(s, "opcua", m.id, [st("paused", 0)])


def test_retention_cap_applies_to_live_samples(a):
    with a() as s:
        m = machine(s)
        live.save_samples(s, "opcua", m.id, [smp("T", i, float(i)) for i in range(10)], max_samples=4)
        p = pp.list_parameters(s, m.id).items[0]
        assert [v for _, v in pp.load_samples(s, p.id)] == [6.0, 7.0, 8.0, 9.0] and p.sample_count == 4


def test_stop_opens_and_running_closes_a_downtime_event(a):
    with a() as s:
        m = machine(s)
        res = live.save_events(s, "opcua", m.id, [st("running", 0), st("faulted", 10, "F12", "Jam at infeed")])
        assert (res.opened, res.closed, res.ignored) == (1, 0, 0) and res.state == "faulted"
        ev = s.conn.execute(text("select * from downtime_event where machine_id = :m"), {"m": m.id}).one()
        assert ev.is_open and ev.source == "opcua" and ev.live_state == "faulted"
        assert ev.started_at == ev.ended_at == T0 + timedelta(minutes=10)
        assert ev.reason_code == "F12" and ev.reason_text == "Jam at infeed" and ev.line_id == m.line_id
        res = live.save_events(s, "opcua", m.id, [st("running", 25)])
        assert (res.opened, res.closed) == (0, 1) and res.state == "running"
        ev = s.conn.execute(text("select * from downtime_event where machine_id = :m"), {"m": m.id}).one()
        assert not ev.is_open and ev.ended_at == T0 + timedelta(minutes=25)
        # brief 75's KPI reads see the live stop like an imported one
        got = kpis.events_for_line(s, m.line_id, T0, T0 + timedelta(hours=1))
        assert [(e.started_at, e.ended_at, e.reason_code) for e in got] == [
            (T0 + timedelta(minutes=10), T0 + timedelta(minutes=25), "F12")]
        src = live.get_source(s, res.source_id)
        assert src.state == "running" and src.state_since == T0 + timedelta(minutes=25)


def test_state_changes_without_stops_and_resends(a):
    with a() as s:
        m = machine(s)
        batch = [st("stopped", 0), st("stopped", 1), st("faulted", 5, "E7"), st("idle", 9), st("running", 12)]
        res = live.save_events(s, "opcua", m.id, batch)
        # stopped opens; repeated stopped is ignored; faulted closes it and opens another; idle closes it
        assert (res.opened, res.closed, res.ignored) == (2, 2, 1)
        got = s.conn.execute(text("select started_at, ended_at, live_state, is_open from downtime_event "
                                  "where machine_id = :m order by started_at"), {"m": m.id}).all()
        assert got == [(T0, T0 + timedelta(minutes=5), "stopped", False),
                       (T0 + timedelta(minutes=5), T0 + timedelta(minutes=9), "faulted", False)]
        again = live.save_events(s, "opcua", m.id, batch)      # a collector resend after a lost reply
        assert (again.opened, again.closed, again.ignored) == (0, 0, 5)
        assert s.conn.execute(text("select count(*) from downtime_event where machine_id = :m"),
                              {"m": m.id}).scalar_one() == 2


def test_unsorted_batch_is_applied_in_time_order(a):
    with a() as s:
        m = machine(s)
        res = live.save_events(s, "opcua", m.id, [st("running", 8), st("stopped", 2)])
        assert (res.opened, res.closed) == (1, 1) and res.state == "running"


def test_tenant_isolation(a, b):
    with a() as s:
        m = machine(s)
        live.save_samples(s, "opcua", m.id, [smp("T", 0, 1.0)])
        live.save_events(s, "opcua", m.id, [st("stopped", 0)])
        mid = m.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            live.save_samples(s, "opcua", mid, [smp("T", 0, 1.0)])
        with pytest.raises(StoreNotFound):
            live.save_events(s, "opcua", mid, [st("running", 1)])
        assert live.list_sources(s, machine_id=mid).items == []
        assert s.conn.execute(text("select count(*) from live_source")).scalar_one() == 0


def test_rls_policy_on_live_source(engine, tenants):
    with engine.begin() as conn:
        rls = conn.execute(text("select relrowsecurity from pg_class where relname = 'live_source'")).scalar_one()
        pol = conn.execute(text("select count(*) from pg_policies where tablename = 'live_source'")).scalar_one()
    assert rls and pol == 1


def test_live_view_reads_current_state_and_open_downtime(a):
    with a() as s:
        m = machine(s)
        live.save_events(s, "opcua", m.id, [st("running", 0), st("faulted", 10, "F12", "Jam at infeed")])
        states = live.machine_states(s, [m.id])
        cur = states[m.id]
        assert (cur.state, cur.since, cur.reason_code, cur.source) == (
            "faulted", T0 + timedelta(minutes=10), "F12", "opcua")
        (d,) = live.downtime_between(s, [m.id], T0, T0 + timedelta(hours=1))
        assert d.state == "faulted" and d.ended_at is None and d.started_at == T0 + timedelta(minutes=10)
        live.save_events(s, "opcua", m.id, [st("running", 25)])
        (d,) = live.downtime_between(s, [m.id], T0, T0 + timedelta(hours=1))
        assert d.ended_at == T0 + timedelta(minutes=25)
        assert live.downtime_between(s, [m.id], T0 + timedelta(hours=2), T0 + timedelta(hours=3)) == []
        assert live.machine_states(s, []) == {} and live.downtime_between(s, [], T0, T0) == []
