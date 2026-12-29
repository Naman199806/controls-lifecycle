"""E2E (brief 363): a collector that was offline sends what it kept, on the real database.

The same sample values go into one line as they happen and into another after an outage, live lane first and the
backlog behind it: the stops and counts are the same, row for row. While it catches up the line says how far it has got
and the machine's state is "not known yet". A stop that ended during the outage alerts nobody, one after it does, and
another company sees none of it.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). Synthetic data, no network, no LLM.
"""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from test_zz_one_downtime_number import company, engine, ok  # noqa: F401 - engine is a fixture

START = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)      # a Saturday: the link goes down here
BACK = START + timedelta(hours=8)                               # ... and comes back here
END = BACK + timedelta(seconds=40)                      # the first upload after it
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write"})


LAST = 8 * 360 + 3


def values():
    """Eight hours of one machine: a part count every 10 s, a fault every 47 minutes, a fast analog value beside it."""
    out = [("State", START, 1), ("Good", START, 0), ("Reject", START, 0)]
    for n in range(1, LAST + 1):
        ts = START + timedelta(seconds=10 * n)
        out += [("Good", ts, n * 4), ("Speed", ts, 400 + n % 17)]
        if n % 60 == 0:
            out.append(("Reject", ts, n // 60))
        m, rest = divmod(n, 6)
        if rest == 0 and m % 47 == 0:
            out += [("Fault", ts, "F12"), ("State", ts, 3)]
        if rest == 0 and m % 47 == 9:
            out += [("Fault", ts, ""), ("State", ts, 1)]
    return out


@pytest.fixture(scope="module")
def app(engine):
    import api.db
    from api.routes import catch_up, connections, live, stop_reasons
    from v3_harness import make_client

    now = [END]
    mp = pytest.MonkeyPatch()
    mp.setattr(api.db, "get_engine", lambda: engine)
    for route in (connections, catch_up, live):
        mp.setattr(route, "_now", lambda: now[0])
    client, who = make_client(connections.router, catch_up.router, live.router, stop_reasons.router)
    yield client, who, now
    mp.undo()


def build(engine, c, tid, uid, name):
    """One line with one machine, its connection mapped and on. Returns (line id, connection id)."""
    from store import lines, machines, plants, tenant_session

    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, f"Sample plant {name}").id, f"Sample line {name}")
        mid = str(machines.create(s, line.id, "Filler").id)
    cid = ok(c.post("/connections", json={"line_id": str(line.id), "kind": "opcua", "endpoint_label": name}))["id"]
    roles = {"State": ("run_state", {}), "Good": ("good_count", {"ideal_cycle_seconds": 2}),
             "Reject": ("reject_count", {}), "Fault": ("fault_code", {}), "Speed": ("speed", {})}
    ok(c.put(f"/connections/{cid}/map", json={"items": [
        {"address": a, "machine_id": mid, "role": r, "params": p} for a, (r, p) in roles.items()]}))
    ok(c.post(f"/connections/{cid}/status", json={"on": True}))
    ok(c.put(f"/connections/{cid}/automation", json={"open_incident_on_fault": True}))
    return str(line.id), cid


def post(c, cid, items, *, late=False, waiting=0, oldest=START):
    body = {"items": [{"address": a, "ts": t.isoformat(), "value": v} for a, t, v in items], "late": late}
    if waiting:
        body["edge"] = {"buffer_depth": waiting, "oldest_buffered_ts": oldest.isoformat()}
    return ok(c.post(f"/connections/{cid}/collector/signals", json=body))


def derived(engine, cid):
    with engine.connect() as db:
        stops = db.execute(text("select started_at, ended_at, live_state, reason_code, planned from downtime_event "
                                "where connection_id = :c order by 1"), {"c": cid}).fetchall()
        runs = db.execute(text("select started_at, ended_at, good_count, scrap_count, shift from production_run "
                               "where connection_id = :c order by 1"), {"c": cid}).fetchall()
    return [tuple(r) for r in stops], [tuple(r) for r in runs]


def test_a_backlog_gives_the_same_rows_and_says_so_meanwhile(engine, app):
    c, who, now = app
    from store import alerts, service_session, tenant_session
    from v3_harness import principal

    tid, uid = company(engine, "Catch up")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    usual_line, usual = build(engine, c, tid, uid, "usual")
    after_line, after = build(engine, c, tid, uid, "after")
    all_values = sorted(values(), key=lambda v: v[1])

    for i in range(0, len(all_values), 500):                      # as it happens
        chunk = all_values[i:i + 500]
        now[0] = chunk[-1][1] + timedelta(seconds=1)
        post(c, usual, chunk)
    now[0] = END
    post(c, usual, all_values[-1:])

    old = [v for v in all_values if v[1] < BACK]
    new = [v for v in all_values if v[1] >= BACK]
    post(c, after, new, waiting=len(old) + len(new))              # the live lane goes first
    mine = ok(c.get(f"/lines/{after_line}/catch-up"))
    assert mine["catching_up"] and datetime.fromisoformat(mine["values_up_to"]) == START and mine["seconds_left"] is None
    tile = ok(c.get(f"/lines/{after_line}/live"))["machines"][0]
    assert (tile["state"], tile["state_label"], tile["not_known"]) == ("unknown", "Not known yet", True)

    for n, i in enumerate(range(0, len(old), 500)):
        now[0] = END + timedelta(seconds=10 * n)
        post(c, after, old[i:i + 500], late=True, waiting=len(old) - i, oldest=old[i][1])
        if n == 6:
            part = ok(c.get(f"/lines/{after_line}/catch-up"))
            assert part["catching_up"] and part["seconds_left"] > 0 and datetime.fromisoformat(part["values_up_to"]) > START
    assert ok(c.get(f"/lines/{after_line}/catch-up")) == {"catching_up": False, "values_up_to": None,
                                                           "seconds_left": None}
    again = post(c, after, old[:500], late=True)
    assert (again["accepted"], again["duplicates"]) == (0, 500)

    now[0] = END                                                  # one more value on each, at the same moment
    for cid in (usual, after):
        post(c, cid, [("Good", END - timedelta(seconds=1), LAST * 4)])
    want, got = derived(engine, usual), derived(engine, after)
    assert got == want and len(got[0]) >= 9 and sum(r[2] for r in got[1]) == LAST * 4
    assert ok(c.get(f"/lines/{after_line}/live"))["machines"][0]["not_known"] is False

    # incidents opened for faults of the outage carry their real start, and say when they ended
    with engine.connect() as db:
        said = db.execute(text("select i.started_at from incident i join incident_event e on e.incident_id = i.id "
                               "join line l on l.id = i.line_id where l.id = :l and e.kind = 'note' order by 1"),
                          {"l": after_line}).fetchall()
    assert said and all(r.started_at < BACK for r in said)

    # a stop that ended while the server could not be reached alerts nobody; the same stop on the usual line does
    with engine.begin() as db:
        for line in (usual_line, after_line):
            db.execute(text("insert into line_steward (id, tenant_id, line_id, user_id, role, display_name) "
                            "values (gen_random_uuid(), :t, :l, :u, 'owner', 'Sample Lead')"), {"t": tid, "l": line, "u": uid})
    with service_session(engine) as s:
        facts = alerts.evaluation_inputs(s, tid, END).facts
    down = {str(f.line_id): [] for f in facts}
    for f in facts:
        if f.kind == "line_down":
            down.setdefault(str(f.line_id), []).append(f.occurred_at)
    assert any(t < BACK for t in down[usual_line])
    assert all(t >= BACK - timedelta(hours=1) for t in down.get(after_line, []))

    other, other_user = company(engine, "Someone else")
    with tenant_session(engine, other, other_user) as s:
        assert s.conn.execute(text("select count(*) from connection_catch_up")).scalar_one() == 0
    who.current = principal(tenant=other, user=other_user, scopes=SCOPES)
    assert c.get(f"/lines/{after_line}/catch-up").status_code == 404


def test_a_quiet_stopped_machine_is_one_stop_and_a_stop_at_every_hour_stays_whole(engine, app):
    """A stopped machine may send nothing for hours (only heartbeats come); and a line may be stopped at every full
    hour for longer than five hours. Both used to be cut into pieces, the first losing hours of downtime."""
    c, who, now = app
    from v3_harness import principal

    tid, uid = company(engine, "Quiet stops")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    _line, cid = build(engine, c, tid, uid, "quiet")

    def until(t):
        while now[0] < t:
            now[0] = min(now[0] + timedelta(minutes=4), t)
            ok(c.post(f"/connections/{cid}/collector/health", json={"status": "up", "buffered": 0}))

    first = START + timedelta(minutes=50)
    changes = [(START, 1), (first, 3), (first + timedelta(hours=3), 1)]
    want = [(first, first + timedelta(hours=3))]
    for h in range(5, 13):                                          # stopped over every full hour, eight in a row
        a, b = START + timedelta(hours=h, minutes=-10), START + timedelta(hours=h, minutes=10)
        changes += [(a, 3), (b, 1)]
        want.append((a, b))
    now[0] = START
    for n, (ts, state) in enumerate(changes):
        until(ts + timedelta(seconds=1))
        post(c, cid, [("State", ts, state), ("Good", ts, n)])
    stops, runs = derived(engine, cid)
    assert [(a, b) for a, b, *_rest in stops] == want
    assert [a for a, *_rest in runs] == [START + timedelta(hours=h) for h in range(13)]
    assert all(b == a + timedelta(hours=1) for a, b, *_rest in runs[:-1])


def test_what_people_put_on_a_stop_survives_the_next_uploads(engine, app):
    """An upload works out its hour again. The stop must stay the same record: the reason an operator gave hangs
    on its id, and was gone a second later when the stop was deleted and made again. Nor is it a new fault each time."""
    c, who, now = app
    from v3_harness import principal

    tid, uid = company(engine, "Reasons stay")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    _line, cid = build(engine, c, tid, uid, "reasons")

    def held():
        with engine.connect() as k:
            return k.execute(text(
                "select d.id, d.started_at, d.ended_at, r.reason_label from downtime_event d "
                "left join stop_reason r on r.stop_id = d.id "
                "where d.connection_id = :c order by d.started_at"), {"c": cid}).all()

    down = START + timedelta(minutes=57)
    now[0] = down + timedelta(seconds=1)
    post(c, cid, [("State", START, 1), ("Good", START, 0), ("Fault", down, "F12"), ("State", down, 3)])
    [stop] = held()
    [said] = ok(c.post("/stop-reasons/sync", json={"items": [
        {"client_id": str(uuid.uuid4()), "stop_id": str(stop.id), "reason_id": "jam_infeed"}]}))["results"]
    [given] = held()
    assert given.reason_label, (said, given)
    for minutes in (1, 2, 4, 30, 70):                                   # in the same hour, and in the next ones
        until = down + timedelta(minutes=minutes, seconds=1)
        while now[0] < until:                                           # the plant PC is heard all the time
            now[0] = min(now[0] + timedelta(minutes=2), until)
            ok(c.post(f"/connections/{cid}/collector/health", json={"status": "up", "buffered": 0}))
        post(c, cid, [("Good", down + timedelta(minutes=minutes), 0)])
        [after] = held()
        assert (after.id, after.started_at, after.reason_label) == (given.id, down, given.reason_label), minutes
        assert after.ended_at == now[0]
    with engine.connect() as k:
        assert k.execute(text("select count(*) from incident where tenant_id = :t"), {"t": tid}).scalar() == 1


def test_a_live_and_a_backlog_upload_of_one_connection_at_the_same_moment(engine, app):
    """Brief 372: the collector now sends what it reads beside a backlog batch that is still out, so two uploads of one
    connection can be in the database at once. The rows are the same, and neither loses what the other noted."""
    c, who, now = app
    from v3_harness import principal

    tid, uid = company(engine, "Both at once")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    _line, usual = build(engine, c, tid, uid, "one-at-a-time")
    _line, both = build(engine, c, tid, uid, "both")
    all_values = sorted(values(), key=lambda v: v[1])
    old = [v for v in all_values if v[1] < BACK]
    new = [v for v in all_values if v[1] >= BACK]

    for i in range(0, len(all_values), 500):
        chunk = all_values[i:i + 500]
        now[0] = chunk[-1][1] + timedelta(seconds=1)
        post(c, usual, chunk)

    now[0] = END
    post(c, both, new[:5], waiting=len(old) + len(new))
    later = [new[i:i + 2] for i in range(5, len(new), 2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i in range(0, len(old), 500):
            late = pool.submit(post, c, both, old[i:i + 500], late=True, waiting=len(old) - i + len(new),
                               oldest=old[i][1])
            live = [pool.submit(post, c, both, later.pop(0), waiting=len(old) - i + len(new), oldest=old[i][1])] if later else []
            for f in [late, *live]:
                assert f.result(timeout=60)["duplicates"] == 0
    for chunk in later:
        post(c, both, chunk)

    for cid in (usual, both):
        post(c, cid, [("Good", END - timedelta(seconds=1), LAST * 4)])
    want, got = derived(engine, usual), derived(engine, both)
    assert got == want and sum(r[2] for r in got[1]) == LAST * 4


def test_how_late_a_source_is_needs_the_newest_value_only_when_it_came_on_time(engine):
    """Brief 372: the question is asked for every rebuild; it reads all of them only when the newest one came late."""
    from store import connections as st, lines, plants, tenant_session

    tid, uid = company(engine, "Late source")
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, "Sample plant late").id, "Sample line late")
        cid = st.create(s, line.id, "opcua", "sample").id
    for n in range(12):                                            # twelve uploads, each value an hour old
        with tenant_session(engine, tid, uid) as s:
            at = START + timedelta(seconds=n)
            st.save_signals(s, cid, [st.SignalIn("State", at, 1)], received_at=at + timedelta(hours=1))
    with tenant_session(engine, tid, uid) as s:
        assert st.source_lag(s, cid, START) == st.source_lag(s, cid, START, 60.0) == 3600.0
        assert st.source_lag(s, cid, START, 3600.0) is None
        assert st.source_lag(s, cid, START + timedelta(hours=1), 60.0) is None       # nothing since then
        st.save_signals(s, cid, [st.SignalIn("State", START + timedelta(minutes=5), 1)],
                        received_at=START + timedelta(minutes=5, seconds=2))           # the newest came at once
    with tenant_session(engine, tid, uid) as s:
        assert st.source_lag(s, cid, START) == 2.0 and st.source_lag(s, cid, START, 60.0) is None
