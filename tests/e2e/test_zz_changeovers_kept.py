"""E2E (brief 380): what was found in the values stays when the values go. On a real Postgres with RLS: the pages of a
line are read, the daily job removes the raw values, the pages are read again and are the same, apart from the raw
detail, which says it was removed. Then what may still change a stored changeover is tried: the hourly job, a late
upload, new settings, a reason given later, a corrected clock. Synthetic sample data only.

Needs STORE_TEST_DATABASE_URL (a throwaway database) or a testcontainer; skips otherwise.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from test_zz_one_downtime_number import company, engine, ok  # noqa: F401 - engine is a fixture

NOW = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)
DAYS = 2                                          # the company's raw setting
LINE = NOW - timedelta(days=DAYS)
CHANGES = ((-100, "330 ml"), (-70, "1 L"), (-20, "330 ml"), (-6, "1 L"))     # hours before NOW, the new product
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "platform:admin"})


def at(hours: float) -> datetime:
    return NOW + timedelta(hours=hours)


@pytest.fixture(scope="module")
def app(engine):
    import api.db
    from api.routes import changeovers, connections, data_retention, kpis, source_clock
    from v3_harness import make_client

    mp = pytest.MonkeyPatch()
    clock = {"now": NOW}
    mp.setattr(api.db, "get_engine", lambda: engine)
    for module in (changeovers, connections, source_clock):
        mp.setattr(module, "_now", lambda: clock["now"])
    client, who = make_client(changeovers.router, connections.router, data_retention.router, kpis.router,
                              source_clock.router)
    yield client, who, clock
    mp.undo()


def rows(engine, sql, **params):
    with engine.connect() as db:
        return [tuple(r) for r in db.execute(text(sql), params).fetchall()]


def send(c, clock, cid, items, *, upto=NOW):
    clock["now"] = upto
    for i in range(0, len(items), 4000):
        part = [{"address": a, "ts": t.isoformat(), "value": v} for a, t, v in items[i:i + 4000]]
        ok(c.post(f"/connections/{cid}/collector/signals", json={"items": part}))


def sample_values():
    """A counter once a minute at 100 parts a minute, standing 30 minutes at each product change."""
    out, good = [("Filler.Recipe", at(-120), "1 L"), ("Filler.State", at(-120), 1)], 0
    for m in range(-120 * 60, 1):
        standing = any(h * 60 < m <= h * 60 + 30 for h, _p in CHANGES)
        good += 0 if standing else 100
        out.append(("Filler.Good", at(m / 60), good))
    for h, product in CHANGES:
        out += [("Filler.Recipe", at(h), product), ("Filler.State", at(h), 0), ("Filler.State", at(h + 0.5), 1)]
    return sorted(out, key=lambda r: (r[1], r[0]))


def build(engine, app, tid, uid):
    from store import lines, machines, plants, tenant_session
    from store.timeseries import set_retention

    c, _who, clock = app
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, f"Sample plant {uuid.uuid4().hex[:6]}").id, "Sample line")
        filler = str(machines.create(s, line.id, "Filler").id)
        set_retention(s, raw_days=DAYS)
    clock["now"] = at(-121)
    cid = ok(c.post("/connections", json={"line_id": str(line.id), "kind": "opcua", "endpoint_label": "Sample PLC"}))["id"]
    ok(c.put(f"/connections/{cid}/map", json={"items": [
        {"address": "Filler.State", "machine_id": filler, "role": "run_state", "params": {}},
        {"address": "Filler.Good", "machine_id": filler, "role": "good_count", "params": {"ideal_cycle_seconds": 0.6}}]}))
    ok(c.post(f"/connections/{cid}/status", json={"on": True}))
    ok(c.put(f"/lines/{line.id}/changeovers/settings", json=setting(cid)))
    send(c, clock, cid, sample_values())
    return str(line.id), filler, cid


def setting(cid, **more):
    return {"connection_id": cid, "product_address": "Filler.Recipe", "count_address": "Filler.Good",
            "ideal_rate_per_min": 100, **more}


def read_pages(c, clock, line):
    """The pages of a line that reach back: its changeovers and its KPIs."""
    clock["now"] = NOW
    log = ok(c.get(f"/lines/{line}/changeovers"))
    kpis = ok(c.get(f"/lines/{line}/kpis", params={"days": 7, "end": NOW.isoformat()}))
    return log, kpis


def without_raw_detail(log):
    return {**log, "log": [{**e, "raw_removed": None} for e in log["log"]]}


def timed(log):
    return [(e["start"], e["minutes"], e["from_product"], e["to_product"], e["status"]) for e in reversed(log["log"])]


def expected(minutes=30.0, hours=CHANGES):
    before = {-100: "1 L", -70: "330 ml", -20: "1 L", -6: "330 ml"}
    return [(at(h), minutes, before[h], p, "done") for h, p in hours]


def plain(got):
    return [(datetime.fromisoformat(a), b, c_, d, e) for a, b, c_, d, e in got]


def stored(engine, line):
    return rows(engine, "select started_at, ended_at, from_product, to_product, rule, came_from from changeover_found "
                        "where line_id = :l order by started_at", l=line)


def test_the_pages_are_the_same_after_the_values_are_removed(engine, app):
    """Nothing but the daily job runs: it stores what the values it removes still show."""
    from v3_harness import principal
    from worker.jobs_timeseries import maintain

    c, who, clock = app
    tid, uid = company(engine, "Changeovers kept")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    line, _filler, cid = build(engine, app, tid, uid)

    before = read_pages(c, clock, line)
    assert plain(timed(before[0])) == expected() and not any(e["raw_removed"] for e in before[0]["log"])
    first = before[0]["log"][-1]
    assert first["values"] and first["rule"].startswith("Starts at the last good part")
    run = str(uuid.uuid4())
    op = {"run_id": run, "line_id": line, "at": at(-100).isoformat()}
    ok(c.post("/changeovers/sync", json={"items": [
        {**op, "client_id": str(uuid.uuid4()), "op": "start"},
        {**op, "client_id": str(uuid.uuid4()), "op": "details", "crew": "Crew A", "notes": "guide bolt seized"}]}))
    before = read_pages(c, clock, line)

    assert maintain(engine, now=NOW)["deleted_live_values"] > 0
    assert rows(engine, "select count(*) from connection_signal_all where connection_id = :c and ts < :t",
                c=cid, t=at(-72))[0][0] <= 3

    after = read_pages(c, clock, line)
    assert after[1] == before[1]
    assert without_raw_detail(after[0]) == without_raw_detail(before[0])
    assert [e["raw_removed"] for e in reversed(after[0]["log"])] == [True, True, False, False]
    assert after[0]["log"][-1]["notes"] == "guide bolt seized"
    assert ok(c.get(f"/settings/data-retention/removed?line_id={line}"))["items"]


def test_the_hourly_job_stores_and_later_changes_reach_only_what_is_held(engine, app):
    from store import tenant_session
    from v3_harness import principal
    from worker.jobs_timeseries import maintain, store_changeovers

    c, who, clock = app
    tid, uid = company(engine, "Changeovers hourly")
    other, other_uid = company(engine, "Another company")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    line, filler, cid = build(engine, app, tid, uid)
    live = read_pages(c, clock, line)

    # -- the first run works the history out, a day at a time; running it again changes nothing
    done = store_changeovers(engine, now=NOW)
    assert done["failed"] == 0 and done["left"] == 0 and done["steps"] >= 5
    once = [r for r in stored(engine, line)]
    assert [r[0] for r in once] == [at(h) for h, _p in CHANGES]
    assert read_pages(c, clock, line)[0] == live[0]
    store_changeovers(engine, now=NOW)
    assert stored(engine, line) == once

    # -- a late upload moves "complete up to" back; the page still shows the same, and the job stores it again
    send(c, clock, cid, [("Filler.State", at(-21), 1)])
    upto = rows(engine, "select upto from changeover_found_state where line_id = :l", l=line)[0][0]
    assert upto == at(-22)                # a value exactly on the hour belongs to the hour before
    assert timed(read_pages(c, clock, line)[0]) == timed(live[0])
    store_changeovers(engine, now=NOW)
    assert stored(engine, line) == once

    maintain(engine, now=NOW)
    old = stored(engine, line)[:2]

    # -- a late value from before the line, and one across it
    send(c, clock, cid, [("Filler.State", at(-80), 1), ("Filler.State", at(-47), 1)])
    store_changeovers(engine, now=NOW)
    assert stored(engine, line)[:2] == old and len(stored(engine, line)) == 4

    # -- new settings reach what is held, never what is gone
    ok(c.put(f"/lines/{line}/changeovers/settings", json=setting(cid, sustain_minutes=10)))
    shown = read_pages(c, clock, line)[0]
    assert [e["rule"].endswith("held for 10 minutes.") for e in reversed(shown["log"])] == [False, False, True, True]
    store_changeovers(engine, now=NOW)
    assert stored(engine, line)[:2] == old and len(stored(engine, line)) == 4

    # -- a reason given later to a stop shows without waiting for the job
    with engine.begin() as db:
        db.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                        "reason_text, source) values (:i, :t, :l, :m, :k, :s, :e, 'Format changeover', 'file')"),
                   {"i": uuid.uuid4(), "t": tid, "l": line, "m": filler, "k": f"sample-{line}", "s": at(-4), "e": at(-3.5)})
    assert [e["start"] for e in reversed(read_pages(c, clock, line)[0]["log"])][-1].startswith(at(-4).date().isoformat())
    assert len(read_pages(c, clock, line)[0]["log"]) == 5
    store_changeovers(engine, now=NOW)
    assert len(stored(engine, line)) == 5 and stored(engine, line)[:2] == old

    # -- a corrected clock moves what is held, not what is gone
    ok(c.post(f"/connections/{cid}/clock-correction", json={"seconds": 420, "from": at(-40).isoformat()}))
    shown = read_pages(c, clock, line)[0]
    starts = [datetime.fromisoformat(e["start"]) for e in reversed(shown["log"])]
    assert starts[:2] == [at(-100), at(-70)] and at(-20) + timedelta(minutes=7) in starts and at(-20) not in starts
    store_changeovers(engine, now=NOW)
    assert stored(engine, line)[:2] == old
    assert at(-20) + timedelta(minutes=7) in [r[0] for r in stored(engine, line)]

    # -- another company sees none of it
    with tenant_session(engine, other, other_uid) as s:
        for table in ("changeover_found", "changeover_found_state"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
    who.current = principal(tenant=other, user=other_uid, scopes=SCOPES)
    assert c.get(f"/lines/{line}/changeovers").status_code == 404
