"""E2E (brief 376): raw values read over a live connection go after the company's raw setting, on a real Postgres with
RLS, and nothing that was worked out from them changes.

Values are uploaded through the API on a simulated clock, the daily worker job removes the old ones, and then everything
that reaches back is tried: a late backlog, a rebuild of all that is still held, a gap report, a clock correction, a stop
that began before the line and is still running, a test on one machine nobody opened, a job cut off half way and a
company that fails. Synthetic sample data only.

Needs STORE_TEST_DATABASE_URL (a throwaway database) or a testcontainer; skips otherwise.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from test_zz_one_downtime_number import company, engine, ok  # noqa: F401 - engine is a fixture

NOW = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)
DAYS = 10                                        # the company's raw setting in this test
LINE = NOW - timedelta(days=DAYS)
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "platform:admin"})
STRETCH = str(uuid.UUID(int=376))


def at(hours: float) -> datetime:
    return LINE + timedelta(hours=hours)


@pytest.fixture(scope="module")
def app(engine):
    import api.db
    from api.routes import connections, data_retention, machine_tests, source_clock
    from v3_harness import make_client

    mp = pytest.MonkeyPatch()
    clock = {"now": NOW}
    mp.setattr(api.db, "get_engine", lambda: engine)
    mp.setattr(connections, "_now", lambda: clock["now"])
    mp.setattr(source_clock, "_now", lambda: clock["now"])
    client, who = make_client(connections.router, data_retention.router, machine_tests.router, source_clock.router)
    client.app.dependency_overrides[machine_tests.get_now] = lambda: clock["now"]
    yield client, who, clock
    mp.undo()


def rows(engine, sql, **params):
    with engine.connect() as db:
        return [tuple(r) for r in db.execute(text(sql), params).fetchall()]


def worked_out(engine, cid):
    """Every row built from the connection's values, to the row."""
    return (rows(engine, "select id, machine_id, started_at, ended_at, reason_code, reason_text, planned from "
                         "downtime_event where connection_id = :c order by machine_id, started_at", c=cid),
            rows(engine, "select machine_id, started_at, ended_at, good_count, scrap_count, ideal_cycle_seconds, shift "
                         "from production_run where connection_id = :c order by machine_id, started_at", c=cid))


def held(engine, cid):
    return rows(engine, "select address, ts from connection_signal_all where connection_id = :c order by 1, 2", c=cid)


def data_hours(engine, cid):
    from api.routes.go_live import HELD_TIMES

    return rows(engine, f"select count(distinct date_trunc('hour', s.ts, 'UTC')), min(date_trunc('hour', s.ts, 'UTC')) "
                        f"from {HELD_TIMES} s where s.connection_id = :c", c=cid)[0]


def send(c, clock, cid, items, *, upto=None, **more):
    """One upload as the collector sends it: the values, and since when it has been reading."""
    clock["now"] = upto or max(t for _a, t, _v in items)
    body = {"items": [{"address": a, "ts": t.isoformat(), "value": v} for a, t, v in items],
            "reading": [{"id": STRETCH, "start": at(-48).isoformat(), "until": clock["now"].isoformat()}], **more}
    return ok(c.post(f"/connections/{cid}/collector/signals", json=body))


def sample_values():
    """Filler: two stops before the line, one across it, one after. Capper: stopped ten hours before the line and ever
    since. Both count parts; a value every 10 minutes around the line, every 6 hours after."""
    stops = [(-30, -29), (-5, 3), (20, 21)]
    out, good, m = [], 0, -48 * 60                           # minutes from the line, so no rounding drifts
    while m <= DAYS * 24 * 60:
        h = m / 60
        running = not any(a <= h < b for a, b in stops)
        good += 100 if running else 0
        out += [("Filler.State", at(h), 1 if running else 0), ("Filler.Good", at(h), good),
                ("Capper.Good", at(h), 5 if h >= -10 else 1000 + int(h * 6))]
        m += 10 if m < 24 * 60 else 6 * 60
    out += [("Capper.State", at(-48), 1), ("Capper.State", at(-10), 0)]
    return sorted(out, key=lambda r: (r[1], r[0]))


def build(engine, app, tid, uid, label="Sample PLC", raw_days=DAYS):
    from store import lines, machines, plants, tenant_session
    from store.timeseries import set_retention

    c, _who, clock = app
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, f"Sample plant {uuid.uuid4().hex[:6]}").id, "Sample line")
        filler, capper = (str(machines.create(s, line.id, n).id) for n in ("Filler", "Capper"))
        set_retention(s, raw_days=raw_days)
    cid = ok(c.post("/connections", json={"line_id": str(line.id), "kind": "opcua", "endpoint_label": label}))["id"]
    ok(c.put(f"/connections/{cid}/map", json={"items": [
        {"address": f"{n}.{tag}", "machine_id": mid, "role": role, "params": params}
        for n, mid in (("Filler", filler), ("Capper", capper))
        for tag, role, params in (("State", "run_state", {}), ("Good", "good_count", {"ideal_cycle_seconds": 2}))]}))
    clock["now"] = at(-48)
    ok(c.post(f"/connections/{cid}/status", json={"on": True}))
    return str(line.id), filler, capper, cid


def fill(app, cid):
    c, _who, clock = app
    values = sample_values()
    start = at(-48)
    while start <= NOW:
        step = timedelta(hours=6)
        batch = [v for v in values if start <= v[1] < start + step]
        if batch:
            send(c, clock, cid, batch)
        start += step


def test_old_live_values_go_and_nothing_worked_out_changes(engine, app, monkeypatch):
    from api.core import tenant_health
    from store import connections as cn
    from store import service_session, tenant_session
    from store.timeseries import apply_live_retention, retention_health
    from v3_harness import principal
    from worker.jobs_timeseries import maintain

    c, who, clock = app
    tid, uid = company(engine, "Live retention")
    other, other_uid = company(engine, "Keeps sixty days")
    who.current = principal(tenant=other, user=other_uid, scopes=SCOPES)
    *_, other_cid = build(engine, app, other, other_uid, raw_days=60)
    fill(app, other_cid)

    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    line, filler, capper, cid = build(engine, app, tid, uid)
    fill(app, cid)
    # a test on one machine that nobody opened
    clock["now"] = at(-20)
    run = ok(c.post(f"/connections/{cid}/machine-tests",
                    json={"machine_id": filler, "person_name": "Priya Shah", "minutes": 60}))["run"]["id"]

    # everything from the line on, worked out in one go from all the values, before any of them goes
    send(c, clock, cid, [("Filler.State", at(-0.25), 0)], upto=NOW)
    before, other_before = worked_out(engine, cid), held(engine, other_cid)
    hours = data_hours(engine, cid)
    everything = held(engine, cid)
    capper_stop = [r for r in before[0] if str(r[1]) == capper]
    assert [r[2] for r in capper_stop] == [at(-10)] and len(before[1]) > 100

    with service_session(engine) as s:
        behind = {r["tenant_id"]: r for r in retention_health(s, now=NOW)}
    part = tenant_health.retention_part(behind[tid], NOW)
    assert part.status == "bad" and "oldest live value is 12 days old" in part.line
    assert behind[other]["live_oldest"] is None

    # -- the job is cut off half way; the next run finishes it
    real, calls = cn.remove_batch, []

    def dies(*args, **kw):
        calls.append(1)
        if len(calls) > 2:
            raise RuntimeError("the worker was stopped")
        return real(*args, **kw)

    monkeypatch.setattr(cn, "remove_batch", dies)
    cut = apply_live_retention(engine, now=NOW, batch=50)
    assert cut["live_failures"] >= 1 and 0 < cut["deleted_live_values"] <= 100
    assert worked_out(engine, cid) == before and len(held(engine, cid)) < len(everything)
    monkeypatch.setattr(cn, "remove_batch", real)

    done = maintain(engine, now=NOW)
    assert done["live_failures"] == 0 and done["deleted_live_values"] > 0

    # -- what is left: per address its newest value, the one in force at the line, and everything newer
    left = held(engine, cid)
    for address in ("Filler.State", "Filler.Good", "Capper.State", "Capper.Good"):
        mine = [t for a, t in everything if a == address]
        anchor = max(t for t in mine if t < LINE)
        assert [t for a, t in left if a == address] == [t for t in mine if t >= anchor]
    assert held(engine, other_cid) == other_before
    assert worked_out(engine, cid) == before
    assert data_hours(engine, cid) == hours
    assert maintain(engine, now=NOW)["deleted_live_values"] == 0
    with service_session(engine) as s:
        assert {r["tenant_id"]: r for r in retention_health(s, now=NOW)}[tid]["live_oldest"] is None

    # -- the run nobody opened was judged while its values were there
    kept = rows(engine, "select result is not null, result->>'overall' from machine_test where id = :i", i=run)[0]
    assert kept[0] and kept[1] in ("pass", "fail", "cannot_say")
    clock["now"] = NOW
    assert ok(c.get(f"/machine-tests/{run}"))["kept_at"]

    removed = ok(c.get(f"/settings/data-retention/removed?line_id={line}"))
    assert removed["raw_days"] == DAYS and [r["connection_id"] for r in removed["items"]] == [cid]
    assert datetime.fromisoformat(removed["items"][0]["removed_before"]) == LINE

    # -- a late backlog wholly behind the line changes nothing and says so
    out = send(c, clock, cid, [("Filler.State", at(-33), 0), ("Filler.Good", at(-33), 1)], upto=NOW)
    assert datetime.fromisoformat(out["rebuilt"]["kept_from"]) == LINE and out["rebuilt"]["stops"] == 0
    assert worked_out(engine, cid) == before

    # -- one that reaches across it works everything still held out again, to the same rows
    out = send(c, clock, cid, [("Filler.State", at(-0.2), 0), ("Filler.State", at(3), 1)], upto=NOW)
    assert datetime.fromisoformat(out["rebuilt"]["kept_from"]) == LINE
    assert worked_out(engine, cid) == before

    # -- a gap reported from before the line
    ok(c.post(f"/connections/{cid}/collector/gaps", json={"items": [
        {"start": at(-31).isoformat(), "end": at(-30).isoformat(), "reason": "the link dropped"}]}))
    assert worked_out(engine, cid) == before

    # -- a clock correction from before the line moves nothing that began before it
    def behind(got):               # what ended before the line, and the start of every stop that began before it
        return ([r for r in got[0] if r[3] <= LINE], [r[:3] for r in got[0] if r[2] < LINE],
                [r for r in got[1] if r[1] < LINE])

    old = behind(before)
    assert len(old[1]) > len(old[0]) > 0                   # one stop runs across the line
    ok(c.post(f"/connections/{cid}/clock-correction", json={"seconds": 420, "from": (NOW - timedelta(days=13)).isoformat()}))
    assert behind(worked_out(engine, cid)) == old
    ok(c.post(f"/connections/{cid}/clock-correction/end", json={"at": NOW.isoformat()}))

    # -- the capper runs again: the stop that began before the line keeps its start
    send(c, clock, cid, [("Capper.State", NOW + timedelta(minutes=30), 1),
                         ("Capper.Good", NOW + timedelta(minutes=30), 6)])
    now_stops = [r for r in worked_out(engine, cid)[0] if str(r[1]) == capper]
    assert [(r[0], r[2]) for r in now_stops] == [(capper_stop[0][0], at(-10))]
    assert now_stops[0][3] == NOW + timedelta(minutes=30)

    # -- another company sees none of it
    who.current = principal(tenant=other, user=other_uid, scopes=SCOPES)
    assert ok(c.get("/settings/data-retention/removed"))["items"] == []
    with tenant_session(engine, other, other_uid) as s:
        assert s.conn.execute(text("select count(*) from connection_data_hour")).scalar_one() == 0


def test_one_company_failing_does_not_stop_another(engine, app):
    from store.timeseries import apply_live_retention
    from v3_harness import principal

    c, who, clock = app
    cids = []
    for name in ("Fails", "Goes on"):
        tid, uid = company(engine, name)
        who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
        *_, cid = build(engine, app, tid, uid)
        send(c, clock, cid, [("Filler.State", at(h), 1) for h in (-40, -30, -20)] + [("Filler.Good", NOW, 1)])
        cids.append((tid, cid))

    def settle(tenant_id, connection_id, line):
        if str(tenant_id) == cids[0][0]:
            raise RuntimeError("this company's test could not be judged")

    done = apply_live_retention(engine, now=NOW, settle=settle)
    assert done["live_failures"] == 1
    assert len(held(engine, cids[0][1])) == 4 and len(held(engine, cids[1][1])) == 2
    assert rows(engine, "select raw_removed_before from connection where id = :c", c=cids[0][1]) == [(None,)]


def test_an_outage_longer_than_the_setting_is_counted_in_full(engine, app):
    """Three days without a link, values kept for one day, the daily job running all along: once the plant PC has sent
    what it held, the numbers are those of a company that keeps everything."""
    from v3_harness import principal
    from worker.jobs_timeseries import maintain

    c, who, clock = app
    good, values = 0, []
    for m in range(0, 5 * 24 * 60, 10):                          # five days; two stops inside the outage
        h = m / 60
        running = not (30 <= h < 32.5 or 70 <= h < 71)
        good += 10 if running else 0
        values += [("Filler.State", at(h), 1 if running else 0), ("Filler.Good", at(h), good)]
    lost, back = at(26), at(98)
    before, waiting = [v for v in values if v[1] < lost], [v for v in values if lost <= v[1] < back]
    numbers = []
    for days in (1, 60):
        tid, uid = company(engine, f"Outage, {days} days kept")
        who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
        *_, cid = build(engine, app, tid, uid, label=f"Sample PLC {days}", raw_days=days)
        for i in range(0, len(before), 72):
            send(c, clock, cid, before[i:i + 72])
        for h in (30, 50, 74, 97):
            maintain(engine, now=at(h))
        for i in range(0, len(waiting), 72):
            part = waiting[i:i + 72]
            send(c, clock, cid, part, upto=back + timedelta(seconds=i), late=True,
                 edge={"buffer_depth": len(waiting) - i, "oldest_buffered_ts": part[0][1].isoformat()})
            maintain(engine, now=clock["now"])                   # and once between every two uploads
        rest = [v for v in values if v[1] >= back]
        for i in range(0, len(rest), 72):
            send(c, clock, cid, rest[i:i + 72])
        maintain(engine, now=at(5 * 24))
        got = worked_out(engine, cid)
        numbers.append(([r[2:] for r in got[0]], [r[1:] for r in got[1]]))
        if days == 1:
            assert min(ts for _a, ts in held(engine, cid)) >= at(4 * 24 - 1)      # and afterwards the old ones are gone
    assert numbers[0] == numbers[1]
    assert [(a, b) for a, b, *_ in numbers[0][0]] == [(at(30), at(32.5)), (at(70), at(71))]
    # every part of the finished hours, also those counted by a value read exactly on the hour
    counter = {t: v for a, t, v in values if a == "Filler.Good"}
    assert sum(r[2] for r in numbers[0][1] if r[1] <= at(119)) == counter[at(119)] - counter[at(0)]
