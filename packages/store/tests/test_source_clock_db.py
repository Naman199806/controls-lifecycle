"""store.source_clock and the in-place move of stops against a real Postgres with RLS (brief 366). Skipped when no
database is available. Synthetic data only."""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import text

from store import connections as cn
from store import source_clock as sc
from store.errors import StoreInvalidInput, StoreNotFound
from test_connections_db import at, connected


def stop(machine_id, start, minutes=5, code=None):
    return cn.DerivedStop(machine_id, "stopped", at(start), at(start + minutes), code, None, False, [])


def held(s, cid):
    return [(r.id, r.started_at, r.reason_code) for r in s.conn.execute(text(
        "select id, started_at, reason_code from downtime_event where connection_id = :c order by started_at"),
        {"c": cid})]


def test_accept_end_undo_are_audited_and_one_at_a_time(a):
    with a() as s:
        ln, m1, _m2, c = connected(s)
        cn.save_map(s, c.id, [cn.MapIn("State", m1.id, "run_state", {})])
        assert sc.active(s, c.id) is None
        row = sc.accept(s, c.id, 420, at(0))
        assert (row.seconds, row.from_ts, row.until_ts) == (420.0, at(0), None)
        with pytest.raises(StoreInvalidInput, match="undo it first"):
            sc.accept(s, c.id, 60, at(0))
        with pytest.raises(StoreInvalidInput):
            sc.end(s, c.id, at(0) - timedelta(minutes=1))
        assert sc.end(s, c.id, at(30)).until_ts == at(30)
        sc.undo(s, c.id)
        with pytest.raises(StoreNotFound):
            sc.undo(s, c.id)
        for where in ({"line_id": ln.id}, {"machine_id": m1.id}):
            (got,) = sc.clocks(s, **where)
            assert (got.connection_id, got.clock, got.correction, got.machines) == (c.id, None, None,
                                                                                    ((m1.id, "Filler 3"),))
        with pytest.raises(StoreInvalidInput):
            sc.clocks(s)
        actions = [r[0] for r in s.conn.execute(text(
            "select action from audit_log where target_id = :c and action like 'clock%' order by action"),
            {"c": str(c.id)})]
        assert actions == ["clock_correction.accepted", "clock_correction.ended", "clock_correction.undone"]


def test_moving_and_keeping_stops_keeps_their_ids(a):
    with a() as s:
        _ln, m1, _m2, c = connected(s)
        cn.replace_derived(s, c.id, at(0), at(120), [stop(m1.id, 10), stop(m1.id, 17)], [])
        before = held(s, c.id)
        # seven minutes later: the first lands on the time the second is leaving
        assert cn.move_stops(s, c.id, at(0), lambda t: t + timedelta(minutes=7)) == 2
        assert [(i, t) for i, t, _r in held(s, c.id)] == [(before[0][0], at(17)), (before[1][0], at(24))]
        cn.replace_derived(s, c.id, at(0), at(120), [stop(m1.id, 17, code="F1"), stop(m1.id, 40)], [], keep_ids=True)
        after = held(s, c.id)
        assert [(t, r) for _i, t, r in after] == [(at(17), "F1"), (at(40), None)]
        assert after[0][0] == before[0][0]


def test_another_company_sees_and_changes_nothing(a, b):
    with a() as s:
        ln, m1, _m2, c = connected(s)
        sc.accept(s, c.id, 420, at(0))
        ids = (ln.id, m1.id, c.id)
    with b() as s:
        for call in (lambda: sc.clocks(s, line_id=ids[0]), lambda: sc.clocks(s, machine_id=ids[1]),
                     lambda: sc.accept(s, ids[2], 60, at(0)), lambda: sc.undo(s, ids[2]),
                     lambda: sc.end(s, ids[2], at(10))):
            with pytest.raises(StoreNotFound):
                call()
        assert s.conn.execute(text("select count(*) from clock_correction where connection_id = :c"),
                              {"c": ids[2]}).scalar_one() == 0
