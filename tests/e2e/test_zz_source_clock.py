"""E2E (brief 366): a source whose clock is behind, on the real database.

The collector reports the difference it measured; the machine's card, the line and data health say so; a person accepts
a correction and the stored stop moves without losing what a person put on it or changing a stored value; a late upload
keeps it; undo puts it back; another company sees and changes nothing.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). Synthetic data, no network, no LLM.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from test_zz_one_downtime_number import company, engine, ok  # noqa: F401 - engine is a fixture

NOW = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)
BEHIND = timedelta(minutes=7)
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write"})


@pytest.fixture(scope="module")
def app(engine):
    import api.db
    from api.routes import connections, data_quality, source_clock
    from v3_harness import make_client

    mp = pytest.MonkeyPatch()
    mp.setattr(api.db, "get_engine", lambda: engine)
    for route in (connections, source_clock, data_quality):
        if hasattr(route, "_now"):
            mp.setattr(route, "_now", lambda: NOW)
    client, who = make_client(connections.router, source_clock.router, data_quality.router)
    yield client, who
    mp.undo()


def build(engine, c, tid, uid):
    from store import lines, machines, plants, tenant_session

    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, "Sample plant").id, "Sample line")
        mid = str(machines.create(s, line.id, "Filler").id)
    cid = ok(c.post("/connections", json={"line_id": str(line.id), "kind": "opcua", "endpoint_label": "Sample PLC"}))["id"]
    ok(c.put(f"/connections/{cid}/map", json={"items": [
        {"address": "State", "machine_id": mid, "role": "run_state", "params": {}},
        {"address": "Good", "machine_id": mid, "role": "good_count", "params": {"ideal_cycle_seconds": 2}}]}))
    ok(c.post(f"/connections/{cid}/status", json={"on": True}))
    return str(line.id), mid, cid


def send(c, cid, items):
    return ok(c.post(f"/connections/{cid}/collector/signals",
                     json={"items": [{"address": a, "ts": t.isoformat(), "value": v} for a, t, v in items]}))


def rows(engine, sql, cid):
    with engine.connect() as db:
        return [tuple(r) for r in db.execute(text(sql), {"c": cid}).fetchall()]


def stops(engine, cid):
    return rows(engine, "select id, started_at from downtime_event where connection_id = :c order by 2", cid)


def test_a_clock_behind_is_said_corrected_and_undone(engine, app):
    c, who = app
    from v3_harness import principal

    tid, uid = company(engine, "Source clock")
    other, other_uid = company(engine, "Next door")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    line, mid, cid = build(engine, c, tid, uid)

    def stamped(minutes_ago):                                   # as the source writes it: seven minutes behind
        return NOW - timedelta(minutes=minutes_ago) - BEHIND

    send(c, cid, [("State", stamped(120), 1), ("State", stamped(60), 2), ("State", stamped(50), 1),
                  *[("Good", stamped(120 - m), m * 10) for m in range(121)]])
    ok(c.post(f"/connections/{cid}/collector/health", json={
        "status": "up", "sent_at": NOW.isoformat(),
        "source_clock": {"method": "subscription", "values": 500, "buckets": 40, "span_s": 600, "low_s": 420,
                         "typical_s": 421}}))

    for query in ({"line_id": line}, {"machine_id": mid}):
        (said,) = ok(c.get("/clocks", params=query))["items"]
        assert (said["verdict"], said["offset_s"], said["correction"]) == ("behind", 420, None)
    health = ok(c.get(f"/lines/{line}/data-quality"))
    assert "behind by about 7 min" in str(health)

    before = stops(engine, cid)
    assert [t for _i, t in before] == [stamped(60)]
    raw = rows(engine, "select address, ts, value_num from connection_signal_all where connection_id = :c order by 1, 2", cid)

    fixed = ok(c.post(f"/connections/{cid}/clock-correction",
                      json={"seconds": 420, "from": (NOW - timedelta(hours=3)).isoformat()}))
    assert fixed["residual_s"] == 0
    assert stops(engine, cid) == [(before[0][0], NOW - timedelta(minutes=60))]         # the same row, moved
    send(c, cid, [("State", stamped(90), 2), ("State", stamped(85), 1)])               # a late upload keeps it
    now_stops = stops(engine, cid)
    assert [t for _i, t in now_stops] == [NOW - timedelta(minutes=90), NOW - timedelta(minutes=60)]
    assert raw == [r for r in rows(engine, "select address, ts, value_num from connection_signal_all where connection_id = :c "
                                           "order by 1, 2", cid) if not (r[0] == "State" and r[1] in (stamped(90), stamped(85)))]

    who.current = principal(tenant=other, user=other_uid, scopes=SCOPES)
    assert c.get("/clocks", params={"line_id": line}).status_code == 404
    assert c.delete(f"/connections/{cid}/clock-correction").status_code == 404

    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    assert ok(c.delete(f"/connections/{cid}/clock-correction"))["correction"] is None
    assert [t for _i, t in stops(engine, cid)] == [stamped(90), stamped(60)]
    audit = [r[0] for r in rows(engine, "select action from audit_log where tenant_id = "
                                        "(select tenant_id from connection where id = :c) and action like 'clock%' "
                                        "order by 1", cid)]
    assert audit == ["clock_correction.accepted", "clock_correction.undone"]
