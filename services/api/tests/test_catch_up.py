"""Brief 363: a collector that was offline sends what it kept. In-memory store; the real one is in
tests/e2e/test_zz_catch_up.py."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from api import catch_up as cu
from api.routes import connections as routes
from store.catch_up import CatchUp
from test_connections_routes import env, iso, wizard_to_mapped, _derived  # noqa: F401 - env is a fixture
from v3_harness import principal

START = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)      # a Saturday: the link goes down
BACK = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def at(hours: float) -> datetime:
    return START + timedelta(hours=hours)


def day(hours: int = 12):
    """A count a minute and a fault every 47 minutes, over `hours` hours from the start of the outage."""
    out = [("ns=2;s=Filler3.State", at(0), 1), ("ns=2;s=Filler3.Good", at(0), 0), ("ns=2;s=Filler3.Reject", at(0), 0)]
    for m in range(1, hours * 60):
        ts = at(m / 60)
        out.append(("ns=2;s=Filler3.Good", ts, m * 20))
        if m % 47 == 0:
            out += [("ns=2;s=Filler3.Fault", ts, "F12"), ("ns=2;s=Filler3.State", ts, 3)]
        if m % 47 == 9:
            out += [("ns=2;s=Filler3.Fault", ts, ""), ("ns=2;s=Filler3.State", ts, 1)]
    return out


def post(c, cid, items, *, late, waiting=None, depth=None):
    edge = None if depth is None else {"buffer_depth": depth, "oldest_buffered_ts": iso(waiting or START)}
    r = c.post(f"/connections/{cid}/collector/signals",
               json={"items": [{"address": a, "ts": iso(t), "value": v} for a, t, v in items], "late": late,
                     "edge": edge})
    assert r.status_code == 200, r.text
    return r.json()


def on(c, ids):
    cid = wizard_to_mapped(c, ids)
    assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    return cid


@pytest.fixture
def clock(monkeypatch):
    now = [BACK]
    monkeypatch.setattr(routes, "_now", lambda: now[0])
    return now


def backlog(c, cid, items, size=40, *, start=0):
    """Oldest first, as the collector sends it; `depth` is what is still waiting before each batch."""
    out = []
    for i in range(start, len(items), size):
        out.append(post(c, cid, items[i:i + size], late=True, depth=len(items) - i, waiting=items[i][1]))
    return out


def test_the_backlog_is_worked_out_once_an_hour_and_ends_with_the_same_stops_and_counts(env, clock):
    c, _who, conns, kpis, _inc, ids = env
    values = day()
    usual, after = on(c, ids), on(c, ids)
    clock[0] = at(12)
    for i in range(0, len(values), 40):                           # no outage: live, a little at a time
        post(c, usual, values[i:i + 40], late=False)
    clock[0] = BACK
    said = backlog(c, after, values)
    rebuilt = [s for s in said if s["rebuilt"]]
    assert 10 <= len(rebuilt) <= 14 < len(said), (len(rebuilt), len(said))    # one for each hour of the plant
    got, want = _derived(kpis, after), _derived(kpis, usual)
    # The rows up to the end of the data are the same; only the last open period differs by how far "now" is.
    cut = at(11)
    assert [e for e in got[0] if e[1] <= cut] == [e for e in want[0] if e[1] <= cut] and got[0]
    assert [r for r in got[1] if r[1] <= cut] == [r for r in want[1] if r[1] <= cut]
    assert sum(r[2] for r in got[1]) == sum(r[2] for r in want[1]) == values[-1][2]
    row = conns.catch_up.rows[0]
    assert row.done_at == BACK and row.pending_from is None and row.upto == values[-1][1]


def test_while_it_catches_up_the_line_says_how_far_and_the_machine_is_not_known_yet(env, clock):
    c, _who, conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    values = day()
    row = lambda: conns.catch_up.rows[0]                                       # noqa: E731
    for i in range(0, 200, 40):
        clock[0] = BACK + timedelta(seconds=i / 4)
        post(c, cid, values[i:i + 40], late=True, depth=len(values) - i)
    now = clock[0]
    s = cu.line_summary([row()], now)
    assert s.catching_up and s.upto == row().upto and s.upto < values[200][1]
    assert s.seconds_left and s.seconds_left > 0
    assert conns.catch_up.not_known(principal(), [ids["filler"]]) == {ids["filler"]}
    # its state read since the link came back: known again, backlog or not
    post(c, cid, [("ns=2;s=Filler3.State", clock[0], 1)], late=False, depth=len(values))
    assert conns.catch_up.not_known(principal(), [ids["filler"]]) == set()


def test_no_measured_rate_means_no_time_left(env, clock):
    c, _who, conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    post(c, cid, day()[:40], late=True, depth=10_000)
    s = cu.line_summary(conns.catch_up.rows, BACK)
    assert s.catching_up and s.seconds_left is None
    assert s.upto == START                                        # nothing worked out yet: only up to the outage


def test_a_rate_measured_long_ago_is_not_used():
    row = CatchUp(id=uuid4(), connection_id=uuid4(), from_ts=START, reconnected_at=BACK, last_at=BACK, batches=9,
                  first_at=BACK - timedelta(seconds=100), first_pos=START, last_pos=at(10))
    assert cu.seconds_left(row, BACK) == 100 * (66 - 10) // 10
    assert cu.seconds_left(row, BACK + timedelta(minutes=11)) is None
    assert cu.seconds_left(replace(row, batches=2), BACK) is None
    assert cu.seconds_left(replace(row, last_pos=START), BACK) is None
    assert cu.line_summary([], BACK) == cu.LineCatchUp(False)


def test_a_normal_restart_with_an_old_value_in_it_is_not_a_catch_up(env, clock):
    c, _who, conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    post(c, cid, [("ns=2;s=Filler3.State", START, 1), ("ns=2;s=Filler3.Good", BACK, 5)], late=True, depth=2,
         waiting=START)
    assert conns.catch_up.rows == []


def test_a_heartbeat_works_out_what_is_waiting_when_no_more_comes(env, clock):
    c, _who, conns, kpis, _inc, ids = env
    cid = on(c, ids)
    values = day(2)[:30]                                          # half an hour: no hour completed yet
    post(c, cid, values, late=True, depth=10_000)
    assert _derived(kpis, cid)[1] == []
    clock[0] = BACK + timedelta(minutes=3)
    r = c.post(f"/connections/{cid}/collector/health", json={"status": "up", "buffered": 9_000})
    assert r.status_code == 200 and _derived(kpis, cid)[1]
    assert conns.catch_up.rows[0].done_at is None
    clock[0] = BACK + timedelta(minutes=4)
    c.post(f"/connections/{cid}/collector/health", json={"status": "up", "buffered": 0})
    assert conns.catch_up.rows[0].done_at == clock[0]


def test_a_fault_that_ended_during_the_outage_is_recorded_with_its_real_times(env, clock):
    c, _who, _conns, _kpis, incidents, ids = env
    cid = on(c, ids)
    assert c.put(f"/connections/{cid}/automation", json={"open_incident_on_fault": True}).status_code == 200
    backlog(c, cid, day(3), size=500)
    assert [i.started_at for i in incidents.opened] == [at(47 / 60), at(94 / 60), at(141 / 60)]
    assert len(incidents.notes) == 3 and "ended at" in incidents.notes[0][1]


def test_backlog_uploads_take_turns_between_companies():
    async def run():
        order = []

        async def one(tenant, n):
            async with cu.backlog_turn(tenant):
                order.append(f"{tenant}{n}")
                await asyncio.sleep(0.001)

        # a has four connections waiting before b's first upload arrives
        await asyncio.gather(*[one("a", n) for n in range(4)], *[one("b", n) for n in range(2)])
        return order

    assert asyncio.run(run()) == ["a0", "b0", "a1", "b1", "a2", "a3"]


def test_another_company_cannot_read_a_lines_catch_up(env, clock, monkeypatch):
    from api.routes import catch_up as route
    from v3_harness import TENANT_B, USER_B, make_client

    c, _who, _conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    post(c, cid, day()[:40], late=True, depth=10_000)
    client, who = make_client(route.router)
    monkeypatch.setattr(route, "_now", lambda: BACK)
    mine = client.get(f"/lines/{ids['line']}/catch-up")
    assert mine.status_code == 200 and mine.json() == {"catching_up": True, "values_up_to": iso(START),
                                                       "seconds_left": None}, mine.text
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get(f"/lines/{ids['line']}/catch-up").status_code == 404


def test_uploads_have_their_own_allowance_under_the_rate_limit():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.rate_limit import RateLimitMiddleware

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, per_minute=2)
    app.post("/connections/c/collector/signals")(lambda: {})
    app.get("/other")(lambda: {})
    client = TestClient(app)
    key = {"X-API-Key": "-".join(("sample", "collector"))}
    assert [client.post("/connections/c/collector/signals", headers=key).status_code for _ in range(21)] == [200] * 20 + [429]
    assert [client.get("/other", headers=key).status_code for _ in range(3)] == [200, 200, 429]


def test_two_hours_of_newer_values_sent_first_do_not_stretch_a_rebuild_over_the_outage(env, clock):
    c, _who, conns, kpis, _inc, ids = env
    values = day()
    usual, after = on(c, ids), on(c, ids)
    clock[0] = at(12)
    for i in range(0, len(values), 40):
        post(c, usual, values[i:i + 40], late=False)
    old, newer = [v for v in values if v[1] < at(10)], [v for v in values if v[1] >= at(10)]
    spans = []
    for i in range(0, len(newer), 40):                             # an installed collector's live lane, oldest first
        spans.append(post(c, after, newer[i:i + 40], late=True, depth=len(values) - i)["rebuilt"])
    for i in range(0, len(old), 40):
        spans.append(post(c, after, old[i:i + 40], late=True, depth=len(old) - i, waiting=old[i][1])["rebuilt"])
    took = [datetime.fromisoformat(s["end"]) - datetime.fromisoformat(s["start"]) for s in spans if s]
    assert max(took[:-1]) <= timedelta(hours=4), max(took[:-1])
    cut = at(11)
    got, want = _derived(kpis, after), _derived(kpis, usual)
    assert [e for e in got[0] if e[1] <= cut] == [e for e in want[0] if e[1] <= cut]
    assert [r for r in got[1] if r[1] <= cut] == [r for r in want[1] if r[1] <= cut]
    assert conns.catch_up.rows[0].ahead_from == at(10)


def test_batches_that_overlap_by_a_moment_do_not_work_out_the_whole_outage_each_time(env, clock):
    """Two batches of one backlog nearly always overlap by a fraction of a second. Each of them then worked out
    everything up to now: a week took 3.7 hours in place of two."""
    c, _who, _conns, _kpis, _inc, ids = env
    values, cid = day(), on(c, ids)
    clock[0] = at(24 * 7)
    post(c, cid, [(values[0][0], clock[0], values[0][2])], late=False, waiting=at(0), depth=len(values))
    spans = []
    for i in range(0, len(values), 40):
        batch = list(values[i:i + 40])
        if i:
            batch[0] = (batch[0][0], values[i - 1][1] - timedelta(milliseconds=150), batch[0][2])
        spans.append(post(c, cid, batch, late=True, depth=len(values) - i, waiting=batch[0][1])["rebuilt"])
    took = [datetime.fromisoformat(x["end"]) - datetime.fromisoformat(x["start"]) for x in spans if x]
    assert len(took) > 3 and max(took[:-1]) <= timedelta(hours=5), took


# ---- a stop running where the window opens -----------------------------------------------------------------------

STATE, FAULT, GOOD = (f"ns=2;s=Filler3.{x}" for x in ("State", "Fault", "Good"))


def stopped_at_every_hour(hours: int):
    """Stopped from ten to the hour until ten past, every hour: the code comes two seconds after the state."""
    out = [(STATE, at(0), 1), (GOOD, at(0), 0)]
    for h in range(1, hours + 1):
        out += [(STATE, at(h) - timedelta(minutes=10), 3), (FAULT, at(h) - timedelta(minutes=10, seconds=-2), f"F{h}"),
                (GOOD, at(h), h * 100), (STATE, at(h) + timedelta(minutes=10), 1), (FAULT, at(h) + timedelta(minutes=11), "")]
    return sorted(out, key=lambda x: x[1])


def stops_held(kpis, cid):
    return sorted((e.started_at, e.ended_at, e.reason_code) for e in kpis.events if e.source_file == f"conn:{cid}")


@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("size", [1, 3, 7])
def test_a_stop_over_every_hour_is_never_cut_in_two(env, clock, late, size):
    """Before 363's fix the window moved back over at most five such stops, then cut the sixth in two."""
    c, _who, _conns, kpis, _inc, ids = env
    cid, hours = on(c, ids), 14
    values = stopped_at_every_hour(hours)
    want = [(at(h) - timedelta(minutes=10), at(h) + timedelta(minutes=10), f"F{h}") for h in range(1, hours + 1)]
    if late:
        backlog(c, cid, values, size)
    else:
        clock[0] = values[0][1]
        for i in range(0, len(values), size):
            heartbeats(c, cid, clock, values[min(i + size, len(values)) - 1][1] + timedelta(seconds=1))
            post(c, cid, values[i:i + size], late=False)
    assert stops_held(kpis, cid) == want


def test_an_upload_works_out_its_own_hour_however_many_stops_came_before(env, clock):
    c, _who, _conns, _kpis, _inc, ids = env
    cid = on(c, ids)
    values = stopped_at_every_hour(9)
    clock[0] = values[0][1]
    for v in values[:-3]:
        heartbeats(c, cid, clock, v[1] + timedelta(seconds=1))
        got = post(c, cid, [v], late=False)
        if got["rebuilt"]:
            # at most the hour before too, when it was not finished yet
            back = v[1].replace(minute=0, second=0) - datetime.fromisoformat(got["rebuilt"]["start"])
            assert back <= timedelta(hours=1), (v, got["rebuilt"])


def test_any_states_in_any_batches_end_as_one_upload_would(env, clock):
    import random

    c, _who, _conns, kpis, _inc, ids = env
    rnd = random.Random(363)
    for _ in range(12):
        whole, parts = on(c, ids), on(c, ids)
        t, values = at(0), [(STATE, at(0), 1), (GOOD, at(0), 0)]
        for n in range(rnd.randint(5, 40)):
            t += timedelta(seconds=rnd.choice([1, 4, 30, 600, 1800, 3600, 9000]))
            values.append((STATE, t, rnd.choice([1, 2, 3])))
            if rnd.random() < 0.6:
                t += timedelta(seconds=rnd.choice([1, 4, 6]))
                values.append((FAULT, t, rnd.choice(["", "F1", "F2"])))
            values.append((GOOD, t, n * 10))
        clock[0] = t + timedelta(seconds=1)
        post(c, whole, values, late=False)
        i, clock[0] = 0, at(0)
        while i < len(values):
            n = rnd.randint(1, 9)
            heartbeats(c, parts, clock, values[min(i + n, len(values)) - 1][1] + timedelta(seconds=1))
            post(c, parts, values[i:i + n], late=False)
            i += n
        assert stops_held(kpis, parts) == stops_held(kpis, whole)


def heartbeats(c, cid, clock, until):
    while clock[0] < until:
        clock[0] = min(clock[0] + timedelta(minutes=4), until)
        assert c.post(f"/connections/{cid}/collector/health", json={"status": "up", "buffered": 0}).status_code == 200


def test_a_stopped_line_that_sends_nothing_for_hours_is_one_long_stop(env, clock):
    """A stopped machine often sends nothing until it runs again. This was held as one second and fifty minutes."""
    c, _who, conns, kpis, _inc, ids = env
    cid = on(c, ids)
    stopped = at(0) + timedelta(minutes=50)
    for a, ts, v in ((GOOD, stopped, 1), (STATE, stopped, 3), (STATE, stopped + timedelta(hours=3), 1)):
        heartbeats(c, cid, clock, ts) if v != 1 or a == STATE else None
        clock[0] = ts + timedelta(seconds=1)
        post(c, cid, [(a, ts, v)], late=False)
    assert stops_held(kpis, cid) == [(stopped, stopped + timedelta(hours=3), None)]
    end = stopped + timedelta(hours=3, seconds=1)
    hours = sorted((r.started_at, r.ended_at) for r in kpis.runs if r.source_file == f"conn:{cid}")
    assert hours == [(stopped, at(1)), (at(1), at(2)), (at(2), at(3)), (at(3), end)]


def test_hours_the_plant_pc_was_off_are_not_called_a_stop(env, clock):
    c, _who, _conns, kpis, _inc, ids = env
    cid = on(c, ids)
    stopped, back = at(0) + timedelta(minutes=50), at(3) + timedelta(minutes=50)
    clock[0] = stopped
    heartbeats(c, cid, clock, stopped + timedelta(minutes=1))
    post(c, cid, [(GOOD, stopped, 1), (STATE, stopped, 3)], late=False)
    clock[0] = back + timedelta(seconds=1)                                     # no heartbeat in between
    post(c, cid, [(STATE, back, 1)], late=False)
    assert stops_held(kpis, cid)[0] == (stopped, stopped + timedelta(minutes=1), None)
    assert not [r for r in kpis.runs if r.source_file == f"conn:{cid}" and at(1) <= r.started_at < at(3)]


def test_a_source_with_a_slow_clock_does_not_run_ahead_after_a_full_hour(env, clock):
    """Its values are 7 minutes old when they come. Just after its hour changed that must still be known."""
    c, _who, _conns, kpis, _inc, ids = env
    cid, slow = on(c, ids), timedelta(minutes=7)
    for n in range(40):                                                         # a value every 10 s, over a full hour
        ts = at(1) - timedelta(minutes=5) + timedelta(seconds=10 * n)
        clock[0] = ts + slow
        post(c, cid, [(GOOD, ts, n), (STATE, ts, 1)], late=False)
        if n >= 10:
            upto = max(r.ended_at for r in kpis.runs if r.source_file == f"conn:{cid}")
            assert upto - ts <= timedelta(seconds=2), (n, ts, upto)
