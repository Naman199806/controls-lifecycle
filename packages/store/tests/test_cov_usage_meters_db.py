"""Coverage for store.usage_meters: settings, signals, meters, readings, plans, the PM ticket and its close."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, machines, plants, tickets
from store import usage_meters as um
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.walkdowns import uuid7


def _tag():
    return uuid.uuid4().hex[:6]


@pytest.fixture
def env(a, tenants):
    me = (tenants[0].user_id, "Admin")
    with a() as s:
        p = plants.create(s, f"UM {_tag()}")
        ln = lines.create(s, p.id, "L1")
        m = machines.create(s, ln.id, "Press")
    return p, ln, m, me


def _connect(s, ln, m, role="run_state", address="PLC.Run", status="on"):
    cid = uuid7()
    s.conn.execute(text("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status) "
                        "values (:i, :t, :l, 'opcua', 'PLC', :st)"), {"i": cid, "t": s.tenant_id, "l": ln.id, "st": status})
    s.conn.execute(text("insert into signal_map (id, tenant_id, connection_id, address, machine_id, role, params) "
                        "values (:i, :t, :c, :a, :m, :r, '{\"k\": 1}')"),
                   {"i": uuid7(), "t": s.tenant_id, "c": cid, "a": address, "m": m.id, "r": role})
    return cid


def test_warn_pct(a, b, env):
    p, ln, m, me = env
    with a() as s:
        assert um.warn_pct(s, p.id) == 90
        assert um.set_warn_pct(s, p.id, 75) == 75 and um.warn_pct(s, p.id) == 75
        um.set_warn_pct(s, p.id, 80)
        for bad in (0, 101):
            with pytest.raises(StoreInvalidInput):
                um.set_warn_pct(s, p.id, bad)
        with pytest.raises(StoreNotFound):
            um.set_warn_pct(s, uuid.uuid4(), 50)
    with b() as s:
        assert um.warn_pct(s, p.id) == 90
        with pytest.raises(StoreNotFound):
            um.set_warn_pct(s, p.id, 50)


def test_machine_signals_samples(a, b, env):
    p, ln, m, me = env
    with a() as s:
        got = um.machine(s, m.id)
        assert (got.name, got.plant_id) == ("Press", p.id)
        with pytest.raises(StoreNotFound):
            um.machine(s, uuid.uuid4())
        assert um.signals(s, m.id) == []
        cid = _connect(s, ln, m)
        _connect(s, ln, m, role="good_count", address="PLC.Good")
        _connect(s, ln, m, role="speed", address="PLC.Spd", status="off")           # off connections are left out
        sigs = um.signals(s, m.id)
        assert {x.role for x in sigs} == {"run_state", "good_count"} and sigs[0].params == {"k": 1}
        assert um.has_signal(sigs, "run_hours") and um.has_signal(sigs, "parts") and um.has_signal(sigs, "cycles") and not um.has_signal([], "cycles")
        assert um.signal_for(sigs, "parts", "run_state") is None
        sig = um.signal_for(sigs, "run_hours", "run_state")
        t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
        for i, (h, v) in enumerate([(-2, 1.0), (1, 0.0), (2, None)]):
            s.conn.execute(text("insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num, value_text) "
                                "values (:i, :t, :c, :a, :ts, :n, :x)"),
                           {"i": uuid7(), "t": s.tenant_id, "c": cid, "a": sig.address, "ts": t0 + timedelta(hours=h),
                            "n": v, "x": "RUN" if v is None else None})
        raw = um.samples(s, sig, t0, t0 + timedelta(days=1))
        assert [r.value for r in raw] == [1.0, 0.0, "RUN"]            # one before the start, then the window
    with b() as s:
        assert um.signals(s, m.id) == []
        assert um.samples(s, sig, t0, t0 + timedelta(days=1)) == []


def test_meters_usage_manual_readings(a, b, env):
    p, ln, m, me = env
    d0 = date(2026, 12, 1)
    with a() as s:
        assert um.meters(s, []) == []
        with pytest.raises(StoreInvalidInput):
            um.ensure_meter(s, m.id, "furlongs")
        mt = um.ensure_meter(s, m.id, "cycles")
        same = um.ensure_meter(s, m.id, "cycles")
        assert same.id == mt.id and mt.per_cycle >= 1
        mt2 = um.ensure_meter(s, m.id, "run_hours")
        assert [x.kind for x in um.meters(s, [m.id])] == ["cycles", "run_hours"]
        um.replace_signal_usage(s, mt.id, d0, d0 + timedelta(days=2), {d0: 5.0, d0 + timedelta(days=1): -3.0, d0 + timedelta(days=9): 1.0})
        um.replace_signal_usage(s, mt.id, d0, d0 + timedelta(days=2), {d0: 6.0})              # replaces, not adds
        assert um.usage(s, [mt.id], d0)[mt.id] == {d0: 6.0}
        assert um.meters(s, [m.id])[0].computed_to == d0 + timedelta(days=2)
        bumped = um.ensure_meter(s, m.id, "cycles", per_cycle=4)                              # new per_cycle resets computed_to
        assert bumped.per_cycle == 4 and bumped.computed_to is None
        um.set_check(s, mt.id, "x" * 600)
        assert len(um.meters(s, [m.id])[0].check_reason) == 500
        um.set_check(s, mt.id, None)
        assert um.last_manual(s, mt2.id) is None
        um.add_manual(s, mt2.id, d0 + timedelta(days=2), 120.0, {d0 + timedelta(days=1): 4.0, d0 + timedelta(days=2): 6.0}, me)
        um.add_manual(s, mt2.id, d0 + timedelta(days=2), 130.0, {d0 + timedelta(days=2): 9.0}, me)   # same day: kept first
        assert um.last_manual(s, mt2.id) == (d0 + timedelta(days=2), 120.0)
        assert len(um.manual_readings(s, mt2.id)) == 1 and um.manual_readings(s, mt2.id, limit=0) == []
        assert um.usage(s, [], d0) == {}
        assert um.meter_spans(s, []) == {}
        spans = um.meter_spans(s, [mt.id, mt2.id])
        assert spans[mt2.id] == (d0 + timedelta(days=1), 10.0)
    with b() as s:
        assert um.meters(s, [m.id]) == [] and um.usage(s, [mt.id], d0) == {mt.id: {}} and um.meter_spans(s, [mt.id]) == {}


def test_plans_ticket_and_close(engine, tenants, a, b, svc, env):
    p, ln, m, me = env
    last = date.today() - timedelta(days=10)
    with a() as s:
        for kw in ({"title": " "}, {"title": "x" * 161}, {"every": {}}):
            args = {"title": "Grease", "every": {"days": 30}, **kw}
            with pytest.raises(StoreInvalidInput):
                um.create_plan(s, m.id, last_done=last, offsets={}, by=me, **args)
        with pytest.raises(StoreNotFound):
            um.create_plan(s, uuid.uuid4(), title="G", every={"days": 5}, last_done=last, offsets={}, by=me)
        plan = um.create_plan(s, m.id, title="Grease", every={"days": 30, "cycles": 1000}, last_done=last,
                              offsets={"cycles": 50.0}, by=me)
        assert plan.machine_name == "Press" and plan.base_cycles == 50.0 and plan.status == "active"
        assert [x.id for x in um.list_plans(s, plant_id=p.id, machine_id=m.id).items] == [plan.id]
        assert um.get_plan(s, plan.id, lock=True).id == plan.id
        with pytest.raises(StoreNotFound):
            um.get_plan(s, uuid.uuid4())
        mt = um.ensure_meter(s, m.id, "cycles")
        um.add_manual(s, mt.id, date.today(), 500.0, {date.today(): 500.0}, me)
        out = um.open_ticket(s, plan.id, by=me, why="Due by days")
        assert out is not None
        assert um.open_ticket(s, plan.id, by=me, why="again") is None              # one PM ticket at a time
        tk = um.get_plan(s, plan.id)
        assert tk.ticket_id is not None
        closed = tickets.set_status(s, tk.ticket_id, me, "done")
        assert closed["status"] == "done"
        after = um.get_plan(s, plan.id)
        assert after.ticket_id is None and after.base_on == date.today() and after.base_cycles == 500.0
        svcs = um.services(s, plan.id)
        assert len(svcs) == 1 and svcs[0].outcome == "fixed" and svcs[0].used["days"] == 10
        assert um.services(s, plan.id, limit=0) == []
        # duplicate close: the plan waits on the original
        um.open_ticket(s, plan.id, by=me, why="again")
        dup_t = um.get_plan(s, plan.id).ticket_id
        orig = tickets.create(s, p.id, title="orig", by=me, owner=me)
        tickets.set_status(s, dup_t, me, "done", close_reason="duplicate", duplicate_of=orig["id"])
        assert um.get_plan(s, plan.id).ticket_id == orig["id"]
        assert um.ticket_closed(s, uuid.uuid4(), me, outcome="fixed") == 0
        # retire
        r = um.retire_plan(s, plan.id)
        assert r.status == "retired" and um.list_plans(s, plant_id=p.id).items == []
        with pytest.raises(StoreInvalidTransition):
            um.open_ticket(s, plan.id, by=me, why="late")
        # plan limit
        for i in range(um.MAX_MACHINE_PLANS):
            um.create_plan(s, m.id, title=f"P{i}", every={"parts": 5}, last_done=last, offsets={}, by=me)
        with pytest.raises(StoreInvalidInput):
            um.create_plan(s, m.id, title="one more", every={"parts": 5}, last_done=last, offsets={}, by=me)
    with b() as s:
        for call in (lambda: um.get_plan(s, plan.id), lambda: um.retire_plan(s, plan.id),
                     lambda: um.create_plan(s, m.id, title="x", every={"days": 1}, last_done=last, offsets={}, by=me),
                     lambda: um.open_ticket(s, plan.id, by=me, why="x")):
            with pytest.raises(StoreNotFound):
                call()
        assert um.list_plans(s).items == []
    with svc() as ss:
        assert len(um.targets(ss, limit=0)) == 1                      # a limit below 1 still returns one
        got = um.targets(ss)
        assert (tenants[0].tenant_id, m.id, tenants[0].user_id) in got
