"""Test on one machine (brief 374): the routes without a database, so the assembly is covered in the API suite. The real
flow on Postgres is tests/e2e/test_machine_test.py. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import store
from rules.machine_test import source_of_run
from store.errors import StoreInvalidInput

from api.routes import machine_tests as mr
from cov267_api_helpers import WRITE, client_for, install_session

LID, MID, CID = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _conn(label="Line 1 PLC", address="ns=4;s=Line.State", kind="opcua", collector="up"):
    return N(id=CID, line_id=LID, line_name="Line 1", kind=kind, endpoint_label=label,
             browse=[{"address": address, "name": "Line/State"}], health={"collector": collector} if collector else {})


def test_a_simulator_never_reads_as_a_real_machine():
    assert mr.what_it_is(_conn(), sample=False) == "real"
    for sim in (_conn(address="ns=2;s=Filler3.State"), _conn(address="SynthPlant/Line1Edge/Filler/Status/State"),
                _conn(label="Line 1 (simulated)")):
        assert mr.what_it_is(sim, sample=False) == "simulator"
    assert mr.what_it_is(_conn(), sample=True) == "simulator"
    for unsure in (_conn(collector=None), _conn(kind="sql"), N(**{**vars(_conn()), "browse": []})):
        assert mr.what_it_is(unsure, sample=False) == "unknown"
    assert source_of_run("simulator", "real") == "simulator" and source_of_run("unknown", "real") == "unknown"


def _setup(monkeypatch, *, value_seen=True, state_mapped=True):
    install_session(monkeypatch)
    clock = {"now": T0}
    runs: dict = {}
    taps: list = []

    def start(s, cid, mid, name, *, started_at, ends_at, limits, source):
        if runs:
            raise StoreInvalidInput("a test is already running on this connection; stop it first", details={})
        run = N(id=uuid.uuid4(), connection_id=cid, machine_id=mid, person_name=name, started_at=started_at,
                ends_at=ends_at, stopped_at=None, limits=limits, source=source,
                result=None, kept_at=None)
        run.over_at = lambda: min(run.ends_at, run.stopped_at) if run.stopped_at else run.ends_at
        runs[run.id] = run
        return run

    def stop(s, tid, when):
        runs[tid].stopped_at = when
        return runs[tid]

    values = [(at(0), 1), (at(10), 0), (at(12), 1)]
    rows = [N(address="S", machine_id=MID, role="run_state", params={"running": ["1"], "stopped": ["0"]}),
            N(address="G", machine_id=MID, role="good_count", params={})] if state_mapped else []
    raw = [N(address="S", ts=ts, value=v) for ts, v in values]
    raw += [N(address="G", ts=at(m), value=m * 10 if m < 10 else (m - 2) * 10) for m in (0, 5, 10, 12, 20, 30, 40)]
    raw.append(N(address="G", ts=at(41), value="n/a"))
    monkeypatch.setattr(store, "connections", N(
        get=lambda s, i: _conn(), get_map=lambda s, i: rows, last_signal_at=lambda s, i: at(0) if value_seen else None,
        gaps_between=lambda s, i, a, b: [], last_before=lambda s, i, t, a: [],
        signals_between=lambda s, i, a, b, addresses=None: sorted(
            (r for r in raw if a <= r.ts < b and r.address in addresses), key=lambda r: r.ts)), raising=False)
    monkeypatch.setattr(store, "machine_tests", N(
        start=start, stop=stop, get=lambda s, i: runs[i], for_connection=lambda s, c: list(runs.values()),
        taps=lambda s, i: list(taps), add_tap=lambda s, i, tid, k, when, v: taps.append(N(kind=k, at=when, value=v)),
        arrivals=lambda s, c, a, x, y: [(r.ts, r.ts + timedelta(seconds=1)) for r in raw if r.ts < y],
        reading_stretches=lambda s, c, a, b: [(a, b)]), raising=False)
    monkeypatch.setattr(store, "source_clock", N(active=lambda s, i: None), raising=False)
    monkeypatch.setattr(store, "source_identity", N(get=lambda s, i: None), raising=False)
    monkeypatch.setattr(store, "line_setup", N(get_setup=lambda s, i: N(sample=False)), raising=False)
    monkeypatch.setattr(mr, "_machines", lambda s, i: {MID: "Filler"})
    c, _ = client_for(mr.router, scopes=WRITE)
    c.app.dependency_overrides[mr.get_now] = lambda: clock["now"]
    return c, clock


def _start(c, **more):
    return c.post(f"/connections/{CID}/machine-tests",
                  json={"machine_id": str(MID), "person_name": "Priya Shah", **more})


def test_a_run_from_start_to_stop(monkeypatch):
    c, clock = _setup(monkeypatch)
    r = _start(c)
    assert r.status_code == 201, r.text
    body = r.json()
    tid = body["run"]["id"]
    assert body["run"]["running"] and body["run"]["limits"]["minutes"] == 120 and body["run"]["source"] == "real"
    assert body["overall"] == "cannot_say"

    def tap(minute, kind, value=None, ago=0):
        clock["now"] = at(minute)
        got = c.post(f"/machine-tests/{tid}/taps",
                     json={"id": str(uuid.uuid4()), "kind": kind, "value": value, "ago_s": ago})
        assert got.status_code == 200, got.text

    tap(1, "counter_start", 10)
    tap(10, "stopped")
    tap(12, "running")
    tap(40, "counter_end", 380)
    clock["now"] = at(45)
    body = c.post(f"/machine-tests/{tid}/stop").json()
    assert not body["run"]["running"] and body["overall"] == "pass", body["lines"]
    assert body["stops"][0]["ok"] and [t["kind"] for t in body["taps"]][0] == "counter_start"
    clock["now"] = at(50)
    late = c.post(f"/machine-tests/{tid}/taps", json={"id": str(uuid.uuid4()), "kind": "stopped"})
    assert late.status_code == 422
    assert c.get(f"/machine-tests/{tid}").json()["overall"] == "pass"
    assert c.get(f"/connections/{CID}/machine-tests").json()["items"][0]["machine_name"] == "Filler"


def test_what_is_refused(monkeypatch):
    c, _ = _setup(monkeypatch, value_seen=False)
    assert _start(c).status_code == 422                    # no value yet
    assert _start(c, minutes=20).status_code == 422        # thirty minutes at least
    assert c.post(f"/machine-tests/{uuid.uuid4()}/taps",
                  json={"id": str(uuid.uuid4()), "kind": "counter_start"}).status_code == 422
    c, _ = _setup(monkeypatch, state_mapped=False)
    assert _start(c).status_code == 422
