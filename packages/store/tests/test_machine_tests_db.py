"""Test on one machine (brief 374): the run and its taps on a real Postgres with RLS. Synthetic."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from store import connections as cn
from store import lines, machines, plants
from store import machine_tests as db
from store.errors import StoreInvalidInput, StoreNotFound

T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _connection(s):
    tag = uuid.uuid4().hex[:6]
    line = lines.create(s, plants.create(s, f"Sample plant {tag}").id, f"Line {tag}")
    return cn.create(s, line.id, "opcua", "Sample PLC"), machines.create(s, line.id, f"Filler {tag}")


def _start(s, c, m, begin=T0):
    return db.start(s, c.id, m.id, "Priya Shah", started_at=begin, ends_at=begin + timedelta(hours=2),
                    limits={"stop_s": 10.0}, source="unknown")


def test_one_run_at_a_time_and_taps_are_appended_once(a):
    with a() as s:
        c, m = _connection(s)
        run = _start(s, c, m)
        with pytest.raises(StoreInvalidInput):
            _start(s, c, m, at(5))
        tap = uuid.uuid4()
        db.add_tap(s, run.id, tap, "stopped", at(10), None)
        db.add_tap(s, run.id, tap, "stopped", at(11), None)             # the same tap sent again
        db.add_tap(s, run.id, uuid.uuid4(), "counter_start", at(12), 40)
        assert [(t.kind, t.at, t.value) for t in db.taps(s, run.id)] == [("stopped", at(10), None),
                                                                        ("counter_start", at(12), 40)]
    with a() as s:                                                       # a new session: the run is still there
        assert db.stop(s, run.id, at(30)).over_at() == at(30)
        assert db.stop(s, run.id, at(60)).stopped_at == at(30)
        second = _start(s, c, m, at(40))
        assert [r.id for r in db.for_connection(s, c.id)] == [second.id, run.id]


def test_the_first_kept_result_stands(a):
    with a() as s:
        c, m = _connection(s)
        run = _start(s, c, m)
        assert run.result is None and run.kept_at is None
        db.keep_result(s, run.id, {"overall": "fail"}, at(200))
        again = db.keep_result(s, run.id, {"overall": "pass"}, at(300))
        assert (again.result, again.kept_at) == ({"overall": "fail"}, at(200))


def test_reads_of_values_and_reading_stretches(a):
    with a() as s:
        c, m = _connection(s)
        cn.save_map(s, c.id, [cn.MapIn("ns=2;s=State", m.id, "run_state")])
        cn.save_signals(s, c.id, [cn.SignalIn("ns=2;s=State", at(1), 1)], received_at=at(2))
        assert db.arrivals(s, c.id, ["ns=2;s=State"], T0, at(60)) == [(at(1), at(2))]
        assert db.reading_stretches(s, c.id, T0, at(60)) is None


def test_another_company_sees_no_run(a, b):
    with a() as s:
        c, m = _connection(s)
        run = _start(s, c, m)
        db.add_tap(s, run.id, uuid.uuid4(), "stopped", at(1), None)
    with b() as s:
        assert db.taps(s, run.id) == []
        for call in (lambda: db.get(s, run.id), lambda: db.stop(s, run.id, at(2)),
                     lambda: db.for_connection(s, c.id), lambda: _start(s, c, m),
                     lambda: db.add_tap(s, run.id, uuid.uuid4(), "running", at(3), None)):
            with pytest.raises(StoreNotFound):
                call()
    with a() as s:
        assert len(db.taps(s, run.id)) == 1
