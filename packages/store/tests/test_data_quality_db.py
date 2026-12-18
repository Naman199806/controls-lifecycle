"""store.data_quality against a real Postgres with RLS (brief 214). Skipped when no database is available."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import connections as cn
from store import data_quality as dq
from store import lines, machines, plants
from store.errors import StoreNotFound

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _forget_notifications(engine):
    """The session database is shared: leave no events or teams behind for the notification tests."""
    yield
    with engine.begin() as conn:
        conn.execute(text("delete from notification_event where dedupe_key like 'dq:%'"))
        conn.execute(text("delete from routing_rule where team_id in (select id from team where name = 'Controls')"))
        conn.execute(text("delete from team where name = 'Controls'"))      # members go with it


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def live_line(s, status="on"):
    p = plants.create(s, f"DQ plant {uuid.uuid4().hex[:6]}")
    ln = lines.create(s, p.id, "Line 1")
    m = machines.create(s, ln.id, "Filler 3")
    c = cn.create(s, ln.id, "opcua", "Line 1 PLC")
    cn.save_map(s, c.id, [cn.MapIn("ns=2;s=State", m.id, "run_state"),
                          cn.MapIn("ns=2;s=Good", m.id, "good_count", {"ideal_cycle_seconds": 2.0, "max": 1_000_000})])
    if status:
        cn.set_status(s, c.id, status)
    return p, ln, m, c


def controls_team(s, plant_id, *user_ids):
    tid = uuid.uuid4()
    s.conn.execute(text("insert into team (id, tenant_id, plant_id, name) values (:i, :t, :p, 'Controls')"),
                   {"i": tid, "t": s.tenant_id, "p": plant_id})
    for u in user_ids:
        s.conn.execute(text("insert into team_member (team_id, tenant_id, user_id, user_name) values (:i, :t, :u, 'Ravi')"),
                       {"i": tid, "t": s.tenant_id, "u": u})
    return tid


def test_line_inputs_reads_signals_with_arrival_time_and_bad_readings(a):
    with a() as s:
        _p, ln, m, c = live_line(s)
        cn.save_signals(s, c.id, [cn.SignalIn("ns=2;s=State", at(0), 1), cn.SignalIn("ns=2;s=Good", at(0), 10),
                                  cn.SignalIn("ns=2;s=Good", at(2), None), cn.SignalIn("ns=2;s=Good", at(4), 30)],
                        received_at=at(5))
        cn.set_health(s, c.id, {"collector": "up", "clock_drift_seconds": -200.0})
        got = dq.line_inputs(s, ln.id, at(-10), at(60))
        assert got.connection_ids == (c.id,) and got.line_name == "Line 1" and not got.truncated
        assert {(x.address, x.role, x.machine_name) for x in got.signals} == {
            ("ns=2;s=State", "run_state", "Filler 3"), ("ns=2;s=Good", "good_count", "Filler 3")}
        good = [x for x in got.samples if x.address == "ns=2;s=Good"]
        assert [x.value for x in good] == [10.0, None, 30.0] and good[0].received_at == at(5)
        assert got.drift_seconds == -200.0
        assert len(got.samples) == 4
        assert next(x for x in got.signals if x.role == "good_count").params["max"] == 1_000_000


def test_a_connection_that_is_not_on_is_not_monitored(a):
    with a() as s:
        _p, ln, _m, _c = live_line(s, status=None)
        got = dq.line_inputs(s, ln.id, at(-10), at(60))
        assert got.connection_ids == () and got.signals == () and got.samples == ()


def test_window_bounds_the_samples(a):
    with a() as s:
        _p, ln, _m, c = live_line(s)
        cn.save_signals(s, c.id, [cn.SignalIn("ns=2;s=Good", at(i), i) for i in (0, 10, 20)], received_at=at(21))
        got = dq.line_inputs(s, ln.id, at(5), at(15))
        assert [x.value for x in got.samples] == [10.0]


def test_unknown_line_is_not_found_and_other_tenants_cannot_see_it(a, b):
    with a() as s:
        _p, ln, _m, _c = live_line(s)
    with b() as s:
        with pytest.raises(StoreNotFound):
            dq.line_inputs(s, ln.id, at(0), at(10))
    with a() as s:
        with pytest.raises(StoreNotFound):
            dq.line_inputs(s, uuid.uuid4(), at(0), at(10))


def test_notify_frozen_tells_the_controls_team_once_per_episode(a, tenants):
    me = tenants[0].user_id
    with a() as s:
        p, ln, _m, c = live_line(s)
        controls_team(s, p.id, me)
        kw = dict(line_id=ln.id, line_name="Line 1", plant_id=p.id, connection_id=c.id, machine_name="Filler 3",
                  role_label="good count", since=at(30))
        key = "frozen:ns=2;s=Good:20261201T063000Z"
        assert dq.notify_frozen(s, finding_key=key, **kw) is True
        assert dq.notify_frozen(s, finding_key=key, **kw) is False            # the next check, a minute later
        assert dq.notify_frozen(s, finding_key="frozen:ns=2;s=Good:20261201T093000Z", **kw) is True   # a new freeze
        ev = s.conn.execute(text("select event_type, title, link, audience, team_id from notification_event "
                                 "where tenant_id = :t and dedupe_key like 'dq:frozen:%' order by created_at"),
                            {"t": s.tenant_id}).all()
        assert len(ev) == 2 and ev[0].event_type == "data_quality" and ev[0].link == f"/lines/{ln.id}/data-health"
        assert list(ev[0].audience) == [me] and ev[0].team_id is not None
        assert "Frozen during production" in ev[0].title and "Filler 3" in ev[0].title


def test_no_controls_team_means_nobody_to_tell(a):
    with a() as s:
        p, ln, _m, c = live_line(s)
        assert dq.controls_team(s, p.id) == (None, ())
        assert dq.notify_frozen(s, line_id=ln.id, line_name="Line 1", plant_id=p.id, connection_id=c.id,
                                finding_key="frozen:x:20261201T063000Z", machine_name=None, role_label="speed",
                                since=at(0)) is False


def test_monitored_lines_lists_lines_with_a_connection_on(a, svc):
    with a() as s:
        _p, on_line, _m, _c = live_line(s)
        _p2, off_line, _m2, _c2 = live_line(s, status=None)
    with svc() as ss:
        got = {line for _t, line, _admin in dq.monitored_lines(ss)}
    assert on_line.id in got and off_line.id not in got
