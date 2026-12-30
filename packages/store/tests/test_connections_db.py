"""store.connections against a real Postgres with RLS (brief 113). Skipped when no database is available.

A connection belongs to one line; its signal map names machines of that line; raw signals are kept for
traceability and preview; rows built from them land in downtime_event / production_run, where brief 75's
KPI reads pick them up with no file import.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import connections as cn
from store import kpis, lines, machines, plants
from store.errors import StoreInvalidInput, StoreNotFound

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def line_with(s, *names):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Conn plant {tag}")
    ln = lines.create(s, p.id, "Line 1")
    return ln, [machines.create(s, ln.id, n) for n in names]


def connected(s, kind="opcua"):
    ln, (m1, m2) = line_with(s, "Filler 3", "Capper")
    c = cn.create(s, ln.id, kind, "Line 1 PLC (KepServer)")
    return ln, m1, m2, c


# ---- connection --------------------------------------------------------------------------------

def test_create_get_list(a):
    with a() as s:
        ln, m1, _m2, c = connected(s)
        assert (c.kind, c.status, c.line_id, c.endpoint_label) == ("opcua", "draft", ln.id, "Line 1 PLC (KepServer)")
        assert c.automation == {"open_incident_on_fault": False}
        assert cn.get(s, c.id).id == c.id
        page = cn.list_connections(s, line_id=ln.id)
        assert [x.id for x in page.items] == [c.id]
        assert [e.kind for e in cn.list_events(s, c.id)] == ["created"]


@pytest.mark.parametrize("label", ["opc.tcp://admin:secret@10.0.0.5:4840", "server=sql1;Password=hunter2",
                                   "pi token: abc123", "   "])
def test_endpoint_label_never_holds_secrets(a, label):
    with a() as s:
        ln, _ = line_with(s, "Filler")
        with pytest.raises(StoreInvalidInput):
            cn.create(s, ln.id, "opcua", label)


def test_unknown_kind_and_foreign_line(a, b):
    with a() as s:
        ln, _ = line_with(s, "Filler")
        with pytest.raises(StoreInvalidInput):
            cn.create(s, ln.id, "modbus-write", "x")
        lid = ln.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            cn.create(s, lid, "opcua", "B's attempt")


def test_rls_hides_everything_from_another_tenant(a, b):
    with a() as s:
        _ln, m1, _m2, c = connected(s)
        cn.save_map(s, c.id, [cn.MapIn("ns=2;s=State", m1.id, "run_state", {})])
        cn.save_signals(s, c.id, [cn.SignalIn("ns=2;s=State", at(0), 1)], received_at=at(0))
        cid = c.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            cn.get(s, cid)
        assert cn.list_connections(s).items == []
        for table in ("connection", "signal_map", "connection_event", "connection_signal"):
            assert s.conn.execute(text(f"select count(*) from {table} where connection_id = :c" if table != "connection"
                                       else "select count(*) from connection where id = :c"),
                                  {"c": cid}).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            cn.save_signals(s, cid, [cn.SignalIn("x", at(0), 1)], received_at=at(0))


# ---- test, browse, map -------------------------------------------------------------------------------

def test_browse_result_marks_the_connection_tested(a):
    with a() as s:
        _ln, _m1, _m2, c = connected(s)
        got = cn.save_browse(s, c.id, [{"address": "ns=2;s=Filler3.State", "name": "State"}], ok=True)
        assert got.status == "tested" and got.browse == [{"address": "ns=2;s=Filler3.State", "name": "State"}]
        bad = cn.save_browse(s, c.id, [], ok=False, error="BadUserAccessDenied")
        assert bad.status == "tested"                                     # a later failure is logged, not a reset
        kinds = [e.kind for e in cn.list_events(s, c.id)]
        assert kinds[:2] == ["test_failed", "tested"]


def test_map_names_machines_of_the_line_only(a):
    with a() as s:
        _ln, m1, m2, c = connected(s)
        rows = cn.save_map(s, c.id, [
            cn.MapIn("Filler3.State", m1.id, "run_state", {"running": [1], "stopped": [0]}),
            cn.MapIn("Filler3.Good", m1.id, "good_count", {"ideal_cycle_seconds": 2.0}),
            cn.MapIn("Capper.State", m2.id, "run_state", {})])
        assert [(r.address, r.role, r.machine_name) for r in rows] == [
            ("Capper.State", "run_state", "Capper"), ("Filler3.Good", "good_count", "Filler 3"),
            ("Filler3.State", "run_state", "Filler 3")]
        assert cn.get(s, c.id).status == "mapped" and cn.get(s, c.id).mapped == 3
        # replace, not append
        assert len(cn.save_map(s, c.id, [cn.MapIn("Filler3.State", m1.id, "run_state", {})])) == 1
        other_ln, (stranger,) = line_with(s, "Other machine")
        with pytest.raises(StoreInvalidInput, match="line"):
            cn.save_map(s, c.id, [cn.MapIn("X", stranger.id, "run_state", {})])
        with pytest.raises(StoreInvalidInput):
            cn.save_map(s, c.id, [cn.MapIn("X", m1.id, "temperature", {})])
        with pytest.raises(StoreInvalidInput, match="once"):
            cn.save_map(s, c.id, [cn.MapIn("X", m1.id, "run_state", {}), cn.MapIn("Y", m1.id, "run_state", {})])
        with pytest.raises(StoreInvalidInput, match="ideal"):
            cn.save_map(s, c.id, [cn.MapIn("G", m1.id, "good_count", {})])


def test_status_and_automation(a):
    with a() as s:
        _ln, _m1, _m2, c = connected(s)
        assert cn.set_status(s, c.id, "on").status == "on"
        assert cn.set_status(s, c.id, "off").status == "off"
        with pytest.raises(StoreInvalidInput):
            cn.set_status(s, c.id, "exploded")
        assert cn.set_automation(s, c.id, open_incident_on_fault=True).automation == {"open_incident_on_fault": True}
        cn.set_health(s, c.id, {"status": "down"}, event="down")
        assert cn.get(s, c.id).health == {"status": "down"}
        assert [e.kind for e in cn.list_events(s, c.id)][:4] == ["down", "automation", "off", "on"]


# ---- signals ------------------------------------------------------------------------------------

def test_signals_are_kept_deduped_and_update_last_seen(a):
    with a() as s:
        _ln, m1, _m2, c = connected(s)
        cn.save_map(s, c.id, [cn.MapIn("State", m1.id, "run_state", {}), cn.MapIn("Fault", m1.id, "fault_code", {})])
        res = cn.save_signals(s, c.id, [cn.SignalIn("State", at(0), 1), cn.SignalIn("State", at(0), 1),
                                        cn.SignalIn("Fault", at(1), "F12"), cn.SignalIn("Temp", at(1), 21.5)],
                              received_at=at(2))
        assert (res.received, res.accepted, res.duplicates, res.unmapped) == (4, 3, 1, 1)
        assert (res.first_ts, res.last_ts) == (at(0), at(1))
        again = cn.save_signals(s, c.id, [cn.SignalIn("State", at(0), 1)], received_at=at(3))
        assert again.accepted == 0 and again.duplicates == 1
        got = cn.signals_between(s, c.id, at(0), at(5))
        assert [(g.address, g.ts, g.value) for g in got] == [("State", at(0), 1.0), ("Fault", at(1), "F12"),
                                                            ("Temp", at(1), 21.5)]
        by = {r.address: r for r in cn.get_map(s, c.id)}
        assert by["Fault"].last_value == "F12" and by["Fault"].last_seen == at(1)
        assert cn.get(s, c.id).last_seen == at(1)
        assert [(g.address, g.ts) for g in cn.last_before(s, c.id, at(1), ["State", "Fault"])] == [("State", at(0))]
        assert cn.timestamps_since(s, c.id, at(0)) == {"State": [at(0)], "Fault": [at(1)], "Temp": [at(1)]}


def test_bad_signal_values(a):
    with a() as s:
        _ln, _m1, _m2, c = connected(s)
        with pytest.raises(StoreInvalidInput):
            cn.save_signals(s, c.id, [cn.SignalIn("A", datetime(2026, 12, 1, 6), 1)], received_at=at(0))  # naive
        with pytest.raises(StoreInvalidInput):
            cn.save_signals(s, c.id, [cn.SignalIn("", at(0), 1)], received_at=at(0))


# ---- derived rows -> KPI tables ------------------------------------------------------------------

def test_derived_rows_feed_the_kpi_reads_and_replace_cleanly(a):
    with a() as s:
        ln, m1, _m2, c = connected(s)
        stop = cn.DerivedStop(machine_id=m1.id, state="faulted", start=at(30), end=at(40), reason_code="F12",
                              reason_text="Jam", planned=False, trace=["State@06:30", "Fault@06:29:59"])
        run = cn.DerivedRun(machine_id=m1.id, shift="Early", start=at(0), end=at(60), good=700, reject=10,
                            ideal_cycle_seconds=2.0, trace=["Good@06:00", "Good@07:00"])
        new = cn.replace_derived(s, c.id, at(0), at(60), [stop], [run])
        assert [n.reason_code for n in new] == ["F12"]
        assert cn.any_signal_between(s, c.id, at(0), at(90)) is False
        cn.save_signals(s, c.id, [cn.SignalIn("State", at(5), 1)], received_at=at(6))
        assert cn.any_signal_between(s, c.id, at(5), at(6)) and not cn.any_signal_between(s, c.id, at(0), at(5))
        evs = kpis.events_for_line(s, ln.id, at(0), at(60))
        runs = kpis.runs_for_line(s, ln.id, at(0), at(60))
        assert [(e.machine_id, e.reason_code, e.planned, e.started_at, e.ended_at) for e in evs] == [
            (m1.id, "F12", False, at(30), at(40))]
        assert [(r.machine_id, r.good, r.scrap, r.shift, r.ideal_cycle_seconds) for r in runs] == [
            (m1.id, 700, 10, "Early", 2.0)]
        src = s.conn.execute(text("select source, connection_id, trace from downtime_event where id = :i"),
                             {"i": evs[0].id}).one()
        assert src.source == "connection" and src.connection_id == c.id and src.trace == stop.trace
        # the same window again: rows replaced, nothing new to announce
        assert cn.replace_derived(s, c.id, at(0), at(60), [stop], [run]) == []
        assert len(kpis.events_for_line(s, ln.id, at(0), at(60))) == 1
        assert len(kpis.runs_for_line(s, ln.id, at(0), at(60))) == 1
        cn.save_map(s, c.id, [cn.MapIn("State", m1.id, "run_state", {})])
        # a stop running where a rebuild opens is replaced from its own start: once, and not as news
        assert cn.newest_stops(s, c.id, at(35)) == {m1.id: (at(30), at(40))} == cn.newest_stops(s, c.id, at(59))
        assert cn.newest_stops(s, c.id, at(30)) == {}
        assert cn.periods_until(s, c.id, at(90)) == at(60) and cn.periods_until(s, c.id, at(0)) is None
        assert cn.periods_until(s, c.id, at(60 * 40)) == at(60)                 # quiet over a weekend (brief 379)
        assert cn.periods_until(s, c.id, at(60 * 24 * 40)) is None              # too long ago to say nothing changed
        assert cn.periods_until(s, c.id, at(60 * 14), back=timedelta(hours=13)) is None
        assert cn.stops_crossing(s, c.id, at(35)) == {m1.id: at(40)} and cn.stops_crossing(s, c.id, at(40)) == {}
        longer = replace(stop, end=at(50))
        assert cn.replace_derived(s, c.id, at(35), at(60), [longer], [], {m1.id: at(30)}) == []
        assert [(e.started_at, e.ended_at) for e in kpis.events_for_line(s, ln.id, at(0), at(60))] == [(at(30), at(50))]
        assert cn.replace_derived(s, c.id, at(35), at(60), [], [], {m1.id: at(30)}) == []      # it was no stop after all
        assert kpis.events_for_line(s, ln.id, at(0), at(60)) == []


def test_runs_without_an_ideal_cycle_are_not_written(a):
    with a() as s:
        ln, m1, _m2, c = connected(s)
        run = cn.DerivedRun(machine_id=m1.id, shift=None, start=at(0), end=at(60), good=5, reject=0,
                            ideal_cycle_seconds=None, trace=[])
        cn.replace_derived(s, c.id, at(0), at(60), [], [run])
        assert kpis.runs_for_line(s, ln.id, at(0), at(60)) == []


def test_the_state_of_a_connected_machine_reaches_the_live_view(a):
    """Brief 345: what the map reads (store.live.machine_states), for any connection kind."""
    from store import live

    with a() as s:
        _ln, m1, m2, c = connected(s, kind="plc")
        ids = [m1.id, m2.id]
        cn.set_live_states(s, c.id, [cn.LiveStateIn(ids[0], "faulted", at(5), "F12", "Jam")])
        cn.set_live_states(s, c.id, [cn.LiveStateIn(ids[0], "faulted", at(60), "F12", "Jam", clipped=True)])   # from the hour
        got = live.machine_states(s, ids)[ids[0]]
        assert (got.state, got.since, got.reason_code) == ("faulted", at(5), "F12")
        cn.set_live_states(s, c.id, [cn.LiveStateIn(ids[0], "faulted", at(90), "F12", "Jam")])     # a second, later stop
        assert live.machine_states(s, ids)[ids[0]].since == at(90)
        cn.touch_live(s, c.id)
        assert not {x.machine_id for x in live.list_sources(s).items} & set(ids)        # not a tag source


def test_how_old_values_are_when_they_arrive(a):
    with a() as s:
        c = connected(s)[3]
        for i in range(9):
            cn.save_signals(s, c.id, [cn.SignalIn("n", at(i), i)], received_at=at(i + 7))
        assert cn.source_lag(s, c.id, at(0)) is None                  # too few uploads to say
        cn.save_signals(s, c.id, [cn.SignalIn("n", at(9), 9)], received_at=at(16))
        assert cn.source_lag(s, c.id, at(0)) == pytest.approx((at(7) - at(0)).total_seconds())
        cn.save_signals(s, c.id, [cn.SignalIn("n", at(10), 10)], received_at=at(10))
        assert cn.source_lag(s, c.id, at(0)) == 0                     # one fresh value disproves it


def test_a_connection_that_is_down_says_since_when_it_is_not_read(a):
    with a() as s:
        ln, _m1, _m2, c = connected(s)
        cn.save_signals(s, c.id, [cn.SignalIn("n", at(0), 1), cn.SignalIn("n", at(5), 2)], received_at=at(5))
        cn.set_status(s, c.id, "on")
        cn.set_health(s, c.id, {"status": "up"})
        assert cn.unread_now(s, ln.id) == []
        cn.set_health(s, c.id, {"status": "down"})
        assert cn.unread_now(s, ln.id) == [("Line 1 PLC (KepServer)", at(5))]
        assert cn.last_signal_at(s, c.id) == at(5)


# ---- more raw values than one page (brief 358) ---------------------------------------------------

def test_a_read_above_one_page_leaves_nothing_out(a):
    with a() as s:
        _ln, m1, _m2, c = connected(s)
        cn.save_map(s, c.id, [cn.MapIn("State", m1.id, "run_state", {})])
        s.conn.execute(text("""insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num)
                               select gen_random_uuid(), :t, :c, x.a, :t0 + make_interval(secs => n), n
                               from generate_series(1, :n) n, (values ('State'), ('Count')) x(a)"""),
                       {"t": s.tenant_id, "c": c.id, "t0": T0, "n": cn.MAX_SIGNALS_READ // 2 + 50})
        got = cn.signals_between(s, c.id, T0, at(100_000))
        assert len(got) == cn.MAX_SIGNALS_READ + 100 and len({(g.address, g.ts) for g in got}) == len(got)
        assert got[-1].ts == T0 + timedelta(seconds=cn.MAX_SIGNALS_READ // 2 + 50)        # the newest is there
        assert got == sorted(got, key=lambda g: (g.ts, g.address))
        only = cn.signals_between(s, c.id, T0, at(100_000), addresses=["Count"])
        assert len(only) == cn.MAX_SIGNALS_READ // 2 + 50


# ---- approving in groups (brief 365) -------------------------------------------------------------

def test_approve_adds_rows_undo_takes_back_one_machine_or_the_whole_approval(a, b):
    group = uuid.uuid4()
    with a() as s:
        _ln, m1, m2, c = connected(s)
        cn.save_map(s, c.id, [cn.MapIn("speed", m1.id, "speed", {})])
        new = cn.approve_signals(s, c.id, group, [cn.MapIn("s1", m1.id, "run_state"), cn.MapIn("s2", m2.id, "run_state")])
        assert {(r.address, r.approval_id, r.confirmed_by) for r in new} == {("s1", group, s.user_id),
                                                                             ("s2", group, s.user_id)}
        with pytest.raises(StoreInvalidInput):                                  # already approved
            cn.approve_signals(s, c.id, uuid.uuid4(), [cn.MapIn("s9", m1.id, "run_state")])
        assert [r.address for r in cn.remove_approved(s, c.id, group, m1.id)] == ["s1"]
        cn.save_map(s, c.id, [cn.MapIn(r.address, r.machine_id, r.role) for r in cn.get_map(s, c.id)])
        assert {r.address: r.approval_id for r in cn.get_map(s, c.id)} == {"s2": group, "speed": None}
        assert [r.address for r in cn.remove_approved(s, c.id, group)] == ["s2"]
        assert [r.address for r in cn.get_map(s, c.id)] == ["speed"] and cn.get(s, c.id).status == "mapped"
        cid, mid = c.id, m1.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            cn.approve_signals(s, cid, uuid.uuid4(), [cn.MapIn("x", mid, "speed")])
        with pytest.raises(StoreNotFound):
            cn.latest_values(s, cid, ["s1"])
        with pytest.raises(StoreNotFound):
            cn.read_candidates(s, cid, at(5))


def test_latest_values_say_when_the_value_began_and_when_reading_began(a):
    with a() as s:
        _ln, _m1, _m2, c = connected(s)
        cn.read_candidates(s, c.id, at(30))
        assert cn.get(s, c.id).candidates_until == at(30)
        for minute, value in ((0, 4), (1, 7), (2, 7), (3, 7)):
            cn.save_signals(s, c.id, [cn.SignalIn("count", at(minute), value)], received_at=at(minute))
        cn.save_signals(s, c.id, [cn.SignalIn("code", at(1), "F12")], received_at=at(1))
        got = cn.latest_values(s, c.id, ["count", "code", "never"])
        assert set(got) == {"count", "code"}
        count = got["count"]
        assert (count.value, count.watched_since, count.changed_at, count.read_at) == ("7", at(0), at(1), at(3))
        assert got["code"].value == "F12" and got["code"].changed_at == at(1)


# ---- when the source was being read (brief 368) ---------------------------------------------------

def test_reading_stretches_only_grow_stay_with_their_tenant_and_date_a_source_that_is_down(a, b):
    key = uuid.uuid4()
    with a() as s:
        ln, _m1, _m2, c = connected(s)
        assert cn.reading_until(s, c.id) is None and cn.save_reading(s, c.id, [cn.Reading(key, at(0), at(3))]) == {}
        held = cn.save_reading(s, c.id, [cn.Reading(key, at(0), at(9), "stopped")])
        assert held[key] == cn.Reading(key, at(0), at(3), None)
        cn.save_reading(s, c.id, [cn.Reading(key, at(0), at(3))])           # an older copy changes nothing
        assert cn.reading_upto(s, c.id, at(1)) == [cn.Reading(key, at(0), at(9), "stopped")]
        assert cn.reading_upto(s, c.id, at(-1)) == [] and cn.reading_until(s, c.id) == at(9)
        cn.save_signals(s, c.id, [cn.SignalIn("n", at(1), 1)], received_at=at(1))
        cn.set_status(s, c.id, "on")
        cn.set_health(s, c.id, {"status": "down"})
        assert cn.unread_now(s, ln.id) == [("Line 1 PLC (KepServer)", at(9))]     # read until then, not until a value
        assert cn.line_unread(s, ln.id, at(0), at(20))[-1][0] == at(9)
    with b() as s:
        assert s.conn.execute(text("select count(*) from connection_reading")).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            cn.save_reading(s, c.id, [cn.Reading(uuid.uuid4(), at(0), at(1))])
