"""Brief 214: the data-quality watch tells the Controls team once per frozen episode (no database, no network)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from uuid import uuid4

from worker import jobs_data_quality as job

NOW = datetime(2026, 3, 10, 14, 0, tzinfo=timezone.utc)
CONN, M1, LINE = uuid4(), uuid4(), uuid4()


def sig(address, role):
    return NS(connection_id=CONN, address=address, machine_id=M1, machine_name="Capper", role=role, params={})


def at(minutes_ago, address, value):
    t = NOW - timedelta(minutes=minutes_ago)
    return NS(connection_id=CONN, address=address, ts=t, value=value, received_at=t)


def inputs(good_value_series):
    samples = [at(240, "S", 1.0)] + [at(m, "G", v) for m, v in good_value_series]
    return NS(line_id=LINE, line_name="Line 2", plant_id=uuid4(), connection_ids=(CONN,),
              signals=[sig("S", "run_state"), sig("G", "good_count")], samples=samples, stops=[],
              drift_seconds=None, truncated=False)


class Store:
    def __init__(self, data):
        self.data, self.told, self.seen = data, [], set()

    def line_inputs(self, s, line_id, start, end):
        return self.data

    def notify_frozen(self, s, **kw):
        new = kw["finding_key"] not in self.seen        # the real one dedupes on the key in the database
        self.seen.add(kw["finding_key"])
        if new:
            self.told.append(kw)
        return new


def frozen_series():
    return [(m, 500.0) for m in range(60, 0, -2)]         # same count every 2 min for an hour, machine running


def healthy_series():
    return [(m, (60 - m) * 10.0) for m in range(60, 0, -2)]


def test_a_frozen_count_during_production_notifies_once_however_often_it_is_checked():
    st = Store(inputs(frozen_series()))
    first = job.scan_line(object(), LINE, NOW, store=st)
    later = job.scan_line(object(), LINE, NOW + timedelta(minutes=1), store=st)
    again = job.scan_line(object(), LINE, NOW + timedelta(minutes=2), store=st)
    assert first == {"frozen": 1, "notified": 1}
    assert later["notified"] == 0 and again["notified"] == 0 and len(st.told) == 1
    t = st.told[0]
    assert t["machine_name"] == "Capper" and t["role_label"] == "good count" and t["line_name"] == "Line 2"


def test_a_healthy_line_says_nothing():
    st = Store(inputs(healthy_series()))
    assert job.scan_line(object(), LINE, NOW, store=st) == {"frozen": 0, "notified": 0}
    assert st.told == []


def test_a_stopped_machine_is_not_a_frozen_alert():
    data = inputs(frozen_series())
    data.samples[0] = at(240, "S", 0.0)                   # the machine is stopped, so a flat count is fine
    st = Store(data)
    assert job.scan_line(object(), LINE, NOW, store=st)["frozen"] == 0


def test_a_failing_line_does_not_stop_the_others(monkeypatch):
    import store as st_mod
    from contextlib import contextmanager

    lines = [(uuid4(), uuid4(), uuid4()), (uuid4(), uuid4(), uuid4())]
    monkeypatch.setattr(st_mod.data_quality, "monitored_lines", lambda ss: lines)

    @contextmanager
    def fake(engine, *a):
        yield object()

    monkeypatch.setattr(st_mod, "service_session", fake)
    monkeypatch.setattr(st_mod, "tenant_session", fake)
    calls = []

    def scan(s, line_id, now):
        calls.append(line_id)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return {"frozen": 1, "notified": 1}

    out = job.scan_all(object(), now=NOW, scan=scan)
    assert out == {"lines": 1, "failed": 1, "frozen": 1, "notified": 1} and len(calls) == 2
