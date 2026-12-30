"""E2E (brief 381): live values uploaded through the API are kept in narrow rows, values written before are moved in
steps while uploads go on, and the stops, counts and reads stay the same to the row; companies stay apart.
Synthetic sample data only.

Needs STORE_TEST_DATABASE_URL (a throwaway database) or a testcontainer; skips otherwise.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from test_zz_one_downtime_number import company, engine, ok  # noqa: F401 - engine is a fixture

T0 = datetime(2026, 11, 10, 6, 0, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "platform:admin"})


@pytest.fixture(scope="module")
def app(engine):
    import api.db
    from api.routes import connections
    from v3_harness import make_client

    mp = pytest.MonkeyPatch()
    clock = {"now": T0}
    mp.setattr(api.db, "get_engine", lambda: engine)
    mp.setattr(connections, "_now", lambda: clock["now"])
    client, who = make_client(connections.router)
    yield client, who, clock
    mp.undo()


def rows(engine, sql, **params):
    with engine.connect() as db:
        return [tuple(r) for r in db.execute(text(sql), params).fetchall()]


def stored(engine, cid):
    old = rows(engine, "select count(*) from connection_signal where connection_id = :c", c=cid)[0][0]
    new = rows(engine, "select count(*) from connection_value v join connection_series s on s.id = v.series_id "
                       "where s.connection_id = :c", c=cid)[0][0]
    return old, new


def worked_out(engine, cid):
    return (rows(engine, "select started_at, ended_at, reason_code from downtime_event where "
                         "connection_id = :c order by 1, 2", c=cid),
            rows(engine, "select started_at, ended_at, good_count, scrap_count from production_run "
                         "where connection_id = :c order by 1, 2", c=cid))


def switch(engine, on):
    with engine.begin() as db:
        db.execute(text("update connection_value_store set writes_new = :v"), {"v": on})


def send(c, clock, cid, first, last):
    """Minutes first..last: the machine stops for ten minutes of every forty."""
    items = []
    for m in range(first, last):
        t = (T0 + timedelta(minutes=m)).isoformat()
        items += [{"address": "State", "ts": t, "value": 0 if m % 40 >= 30 else 1},
                  {"address": "Count", "ts": t, "value": m * 10}]
    clock["now"] = T0 + timedelta(minutes=last)
    return ok(c.post(f"/connections/{cid}/collector/signals", json={"items": items}))


def test_old_and_new_rows_give_the_same_numbers_before_during_and_after_the_move(engine, app):
    from store.live_values_move import move_values
    from v3_harness import principal

    c, who, clock = app
    acme, other = company(engine, "Narrow values sample"), company(engine, "Other sample")
    who.current = principal(tenant=acme[0], user=acme[1], scopes=SCOPES)
    from store import lines, machines, plants, tenant_session

    def connection(label):                       # a line and a machine of its own: one source for each
        with tenant_session(engine, acme[0], acme[1]) as s:
            line = lines.create(s, plants.create(s, label).id, "Sample line")
            machine = machines.create(s, line.id, "Sample filler")
        cid = ok(c.post("/connections", json={"line_id": str(line.id), "kind": "opcua", "endpoint_label": label}))["id"]
        ok(c.put(f"/connections/{cid}/map", json={"items": [
            {"address": "State", "machine_id": str(machine.id), "role": "run_state", "params": {}},
            {"address": "Count", "machine_id": str(machine.id), "role": "good_count",
             "params": {"ideal_cycle_seconds": 5}}]}))
        ok(c.post(f"/connections/{cid}/status", json={"on": True}))
        return cid

    # the same upload into a server that has not started the move (old rows) and one that has (new rows)
    switch(engine, False)
    before = connection("Sample PLC before")
    send(c, clock, before, 0, 180)
    assert stored(engine, before) == (360, 0)
    switch(engine, True)
    after = connection("Sample PLC after")
    send(c, clock, after, 0, 180)
    assert stored(engine, after) == (0, 360)
    numbers = worked_out(engine, before)
    assert numbers[0] and numbers[1] and worked_out(engine, after) == numbers

    def preview(cid):                                        # each connection has a machine of its own
        return re.sub(r'"machine_id": "[^"]+"', "", json.dumps(c.get(f"/connections/{cid}/preview").json(), sort_keys=True))

    assert preview(before) == preview(after)

    # moved in steps: stopped half way, the collector goes on sending and repeats what it sent, then finished
    ticks = iter(range(100))
    half = move_values(engine, batch=50, max_seconds=4, clock=lambda: next(ticks))
    assert half["connections_left"] == 1 and all(stored(engine, before))
    assert worked_out(engine, before) == numbers
    again = send(c, clock, before, 170, 200)
    assert (again["accepted"], again["duplicates"]) == (40, 20)
    send(c, clock, after, 170, 200)
    assert move_values(engine, batch=50)["connections_left"] == 0
    assert stored(engine, before) == stored(engine, after) == (0, 400)
    assert worked_out(engine, before) == worked_out(engine, after)

    who.current = principal(tenant=other[0], user=other[1], scopes=SCOPES)
    assert c.get(f"/connections/{before}/preview").status_code == 404
