"""E2E (brief 374): "Test on one machine" from the collector's upload to the verdicts, on a real Postgres with RLS. The
plant is the simulator's (its OPC UA node names, synthetic values on a simulated clock): a good run, one run for each
fault, a stop nobody saw, a cable pull and a run with no stop. Another tenant sees none of it.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise. Run time: seconds.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
STOPS = [(20, 25), (70, 73)]


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def _tenant(engine, name):
    with engine.begin() as conn:
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _counter(minute: float) -> int:
    """One part a second while the machine runs."""
    return int(60 * (minute - sum(max(0.0, min(minute, b) - a) for a, b in STOPS)))


class Plant:
    """What one run's collector sends, on a simulated clock."""

    def __init__(self, *, stopped_value=0, plc_offset_s=0.0, reset_at=None, stops=STOPS, extra=()):
        self.offset = timedelta(seconds=plc_offset_s)
        rows = [(0.01, "State", 1)]
        for a, b in [*stops, *extra]:
            rows += [(a, "State", stopped_value), (b, "State", 1)]
        for i in range(1, 1201):                                   # the counter, every 6 s for two hours
            m = i / 10
            v = _counter(m)
            rows.append((m, "GoodCount", v - _counter(reset_at) if reset_at and m >= reset_at else v))
        self.rows = sorted(rows)

    def send(self, c, clock, cid, upto, *, after=0.0, held_until=None):
        """Upload what happened in (after, upto]; a held batch arrives late, as after an outage."""
        items = [{"address": f"ns=2;s=Filler3.{n}", "ts": (at(m) + self.offset).isoformat(), "value": v}
                 for m, n, v in self.rows if after < m <= upto]
        for i in range(0, len(items), 6):
            batch = items[i:i + 6]
            own = datetime.fromisoformat(batch[-1]["ts"]) - self.offset
            clock["now"] = max(at(held_until) if held_until else own, own) + timedelta(seconds=1)
            r = c.post(f"/connections/{cid}/collector/signals", json={"items": batch})
            assert r.status_code == 200, r.text


def test_one_machine_runs(engine, monkeypatch):
    from v3_harness import make_client, principal

    import store
    from api.routes import connections, machine_tests, machines, plants

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    clock = {"now": T0}
    monkeypatch.setattr(connections, "_now", lambda: clock["now"])
    c, who = make_client(plants.router, machines.router, connections.router, machine_tests.router)
    c.app.dependency_overrides[machine_tests.get_now] = lambda: clock["now"]
    tid, uid = _tenant(engine, "Sample tenant A")
    who.current = principal(tenant=tid, user=uid)
    pid = c.post("/plants", json={"name": "Test plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]

    def run(plant: Plant, *, seen=STOPS, counter=(None, None), cable=False, lose=False):
        mid = c.post(f"/lines/{lid}/machines", json={"name": f"Filler {uuid.uuid4().hex[:6]}"}).json()["id"]
        cid = c.post("/connections", json={"line_id": lid, "kind": "opcua", "endpoint_label": "Bench PLC"}).json()["id"]
        r = c.put(f"/connections/{cid}/map", json={"items": [
            {"address": "ns=2;s=Filler3.State", "machine_id": mid, "role": "run_state",
             "params": {"running": ["1"], "stopped": ["0"]}},
            {"address": "ns=2;s=Filler3.GoodCount", "machine_id": mid, "role": "good_count", "params": {"ideal_cycle_seconds": 1}}]})
        assert r.status_code == 200, r.text
        clock["now"] = T0
        start = {"machine_id": mid, "person_name": "Priya Shah"}
        assert c.post(f"/connections/{cid}/machine-tests", json=start).status_code == 422   # nothing has arrived
        r = c.post(f"/connections/{cid}/collector/browse", json={"ok": True, "items": [
            {"address": f"ns=2;s=Filler3.{n}", "name": f"Filler3/{n}"} for n in ("State", "GoodCount")]})
        assert r.status_code == 200, r.text
        plant.send(c, clock, cid, 0.1)
        clock["now"] = at(0.2)
        got = c.post(f"/connections/{cid}/machine-tests", json=start)
        assert got.status_code == 201, got.text
        run_id = got.json()["run"]["id"]
        if lose:                                        # the cable at the PLC: those values are gone, and reported so
            plant.send(c, clock, cid, 40, after=0.2)
            plant.send(c, clock, cid, 120, after=45)
            r = c.post(f"/connections/{cid}/collector/gaps", json={"items": [
                {"start": at(40).isoformat(), "end": at(45).isoformat(), "reason": "the link dropped",
                 "addresses": ["ns=2;s=Filler3.State", "ns=2;s=Filler3.GoodCount"]}]})
            assert r.status_code == 200, r.text
        elif cable:                                     # the cable to us: the collector holds them and sends later
            plant.send(c, clock, cid, 40, after=0.2)
            plant.send(c, clock, cid, 45, after=40, held_until=45.2)
            plant.send(c, clock, cid, 120, after=45)
        else:
            plant.send(c, clock, cid, 120, after=0.2)
        with store.tenant_session(engine, tid, uid) as s:        # the collector's own record of when it was reading
            s.conn.execute(text("insert into connection_reading (tenant_id, connection_id, stretch_id, started_at, "
                                "until_at) values (:t, :c, :i, :a, :b)"),
                           {"t": tid, "c": cid, "i": uuid.uuid4(), "a": at(0), "b": at(120)})

        def tap(minute, kind, value=None):
            clock["now"] = at(minute)
            r = c.post(f"/machine-tests/{run_id}/taps", json={"id": str(uuid.uuid4()), "kind": kind, "value": value})
            assert r.status_code == 200, r.text

        first, last = counter
        tap(1, "counter_start", _counter(1) if first is None else first)
        for a, b in seen:
            tap(a + 0.05, "stopped")
            tap(b + 0.05, "running")
        if cable or lose:
            tap(40, "cable_out")
            tap(45, "cable_in")
        tap(110, "counter_end", _counter(110) if last is None else last)
        clock["now"] = at(121)                                    # past the end: a closed laptop changes nothing
        out = c.get(f"/machine-tests/{run_id}").json()
        assert not out["run"]["running"] and out["run"]["source"] == "simulator"
        return out, {x["key"]: x for x in out["lines"]}, run_id, cid

    good, lines, run_id, cid = run(Plant())
    assert good["overall"] == "pass", good["lines"]
    assert lines["outage"]["verdict"] == "not_tried" and lines["parts"]["theirs"] == lines["parts"]["ours"]

    # -- once settled, the result is kept: raw values cleaned up later, or a changed map, cannot rewrite an old test
    assert good["kept_at"] is None
    clock["now"] = at(120.2 + 61)
    kept = c.get(f"/machine-tests/{run_id}").json()
    assert kept["kept_at"] and (kept["lines"], kept["stops"]) == (good["lines"], good["stops"])
    with engine.begin() as conn:
        conn.execute(text("delete from connection_signal where connection_id = :c"), {"c": cid})
        conn.execute(text("delete from connection_series where connection_id = :c"), {"c": cid})
    assert c.put(f"/connections/{cid}/map", json={"items": []}).status_code == 200
    clock["now"] = at(60 * 24 * 90)
    assert c.get(f"/machine-tests/{run_id}").json() == kept
    r = c.post(f"/machine-tests/{run_id}/taps", json={"id": str(uuid.uuid4()), "kind": "stopped", "ago_s": 3600})
    assert r.status_code == 422

    _, lines, *_ = run(Plant(stopped_value=7))
    assert lines["stops_seen"]["cause"] == "state_value"
    _, lines, *_ = run(Plant(stops=[], extra=[(40, 48)]))
    assert lines["stops_seen"]["cause"] == "wrong_machine"
    _, lines, *_ = run(Plant(plc_offset_s=-90))
    assert lines["stops_seen"]["cause"] == "slow_clock" and lines["clock"]["verdict"] == "fail"
    _, lines, *_ = run(Plant(reset_at=60), counter=(None, _counter(110) - _counter(60)))
    assert lines["parts"]["cause"] == "counter_reset"
    out, lines, *_ = run(Plant(extra=[(90, 92)]))
    assert lines["stops_unseen"]["verdict"] == "fail" and out["overall"] == "fail"
    out, lines, *_ = run(Plant(), cable=True)
    assert (lines["outage"]["verdict"], lines["outage"]["ours"]) == ("pass", 0.0), out["lines"]
    assert out["overall"] == "pass", out["lines"]
    _, lines, *_ = run(Plant(), lose=True)
    assert lines["outage"]["cause"] == "lost_values"
    out, lines, *_ = run(Plant(stops=[]), seen=[], counter=(60, 6600))
    assert lines["stops_seen"]["verdict"] == lines["stops_unseen"]["verdict"] == "cannot_say"
    assert out["overall"] != "pass"

    # -- another company sees nothing and can add nothing
    other, other_user = _tenant(engine, "Sample tenant B")
    who.current = principal(tenant=other, user=other_user)
    assert c.get(f"/machine-tests/{run_id}").status_code == 404
    assert c.get(f"/connections/{cid}/machine-tests").status_code == 404
    assert c.post(f"/machine-tests/{run_id}/stop").status_code == 404
    assert c.post(f"/machine-tests/{run_id}/taps", json={"id": str(uuid.uuid4()), "kind": "stopped"}).status_code == 404
    with store.tenant_session(engine, other, other_user) as s:
        for table in ("machine_test", "machine_test_tap"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
