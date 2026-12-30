"""E2E (brief 379): the smallest examples of the faults the property test found (tests/property), and "does it add up"
on the KPI check page. Each example is one history sent in one piece and in pieces; both must give the same numbers.

Real Postgres with RLS. SIMULATED plant, synthetic sample values.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from counted_once import (MACHINES, Upload, Value, connect, deliver, difference, expected_parts, floor_hour,
                          new_company, new_line, ok, parts, utc, worked_out)
from test_zz_one_downtime_number import engine  # noqa: F401 - a fixture

START = utc(24, 18)
END = START + timedelta(hours=40)


def at(minutes: float) -> object:
    return START + timedelta(minutes=minutes)


def v(minutes: float, tag: str, value: int) -> Value:
    return Value("Filler", tag, at(minutes), value)


FIRST = [v(0, "State", 1), v(0, "Good", 100)]
LAST = [v(40 * 60, "State", 0), v(40 * 60, "Good", 120)]


@pytest.fixture(scope="module")
def api(engine):
    import api.db
    from api.routes import connections, kpi_check
    from v3_harness import make_client

    mp = pytest.MonkeyPatch()
    clock = {"now": START}
    mp.setattr(api.db, "get_engine", lambda: engine)
    mp.setattr(connections, "_now", lambda: clock["now"])
    client, who = make_client(connections.router, kpi_check.router)
    client.app.dependency_overrides[kpi_check.get_now] = lambda: clock["now"]
    yield client, who, clock
    mp.undo()


def both_ways(engine, api, uploads, *, raw_days: int = 60):
    """The same history in one upload and as given; returns the finished hours built from the pieces."""
    client, who, clock = api
    history = [x for u in uploads for x in u.values]
    got = []
    for pieces in (False, True):
        tid, uid = new_company(engine, client, who, clock, raw_days=raw_days if pieces else 60)
        line_id, ids = new_line(engine, tid, uid)
        p = connect(engine, client, who, clock, tid, uid, line_id, ids, start=START, machines=MACHINES[:1])
        deliver([(p, uploads if pieces else [Upload(tuple(sorted(history, key=lambda x: x.ts)))])], start=START, end=END)
        got.append((worked_out(p, floor_hour(END)), p))
    (whole, _), (built, p) = got
    assert built[0] == whole[0], "stops differ" + difference(built[0], whole[0])
    assert built[1] == whole[1], "production periods differ" + difference(built[1], whole[1])
    assert parts(built[1], "Filler")[0] == expected_parts(history, "Filler", "Good", floor_hour(END))
    return built, p


def test_a_quiet_weekend_is_still_built(engine, api):
    """A stopped machine sends nothing for 39 hours: those hours were never built, so the plant saw them missing."""
    (stops, runs), _p = both_ways(engine, api, [Upload((*FIRST, v(60, "State", 0))), Upload(tuple(LAST))])
    assert [(a, b) for _m, a, b, *_ in stops] == [(at(60), floor_hour(END))]
    covered = sorted((a, b) for _m, a, b, *_ in runs)
    assert covered[0][0] == START and covered[-1][1] == floor_hour(END)
    assert all(x[1] == y[0] for x, y in zip(covered, covered[1:]))


def test_older_values_arriving_after_newer_ones_do_not_cut_a_stop_in_two(engine, api):
    """The plant saw one stop as two, with the hours between them missing."""
    newer = (v(14 * 60, "State", 0), v(16 * 60, "Good", 110))
    older = (*FIRST, v(72, "State", 0))
    (stops, _runs), _p = both_ways(engine, api, [Upload(newer, late=True), Upload(older, late=True), Upload(tuple(LAST))])
    assert [(a, b) for _m, a, b, *_ in stops] == [(at(72), floor_hour(END))]


def test_a_backlog_window_starts_where_the_last_one_got_to(engine, api):
    """A backlog was worked in window by window with hours between them: a stop that ran through those hours ended
    where the first window did."""
    newer = (v(15 * 60, "State", 1), v(30 * 60, "Good", 130))
    first = (*FIRST, v(5 * 60, "State", 0))
    then = (v(24 * 60, "Good", 120),)
    last = (v(40 * 60, "State", 1), v(40 * 60, "Good", 140))
    (stops, _runs), _p = both_ways(engine, api, [Upload(newer), Upload(first, late=True), Upload(then, late=True),
                                                 Upload(last)])
    assert [(a, b) for _m, a, b, *_ in stops] == [(at(5 * 60), at(15 * 60))]


def test_the_daily_job_keeps_what_the_plant_pc_still_holds(engine, api):
    """Newer values arrived first and the job removed raw values before the older ones came: their parts counted for
    nothing."""
    newer = (v(180, "Good", 113), v(240, "Good", 115), *LAST)
    (_stops, runs), _p = both_ways(engine, api, [Upload(newer, late=True), Upload(tuple(FIRST), late=True, job=True)],
                                   raw_days=1)
    assert parts(runs, "Filler")[0] == 20


def test_the_daily_job_keeps_what_the_hours_before_a_waiting_value_need(engine, api):
    """The hours between the last value worked out and the first one waiting are finished only with the waiting one. The
    job had removed the values before it by then: the hour stayed two seconds long and the ones after it were missing."""
    first = (*FIRST, v(59.99, "State", 0))
    waiting = (v(120, "State", 0),)
    then = (v(185, "State", 0), v(1559, "State", 0), v(1560, "State", 0))
    (_stops, runs), _p = both_ways(engine, api, [
        Upload(first), Upload(waiting, after=timedelta(hours=2)), Upload(then, job=True), Upload(tuple(LAST))], raw_days=1)
    covered = sorted((a, b) for _m, a, b, *_ in runs)
    assert covered[0][0] == START and all(x[1] == y[0] for x, y in zip(covered, covered[1:]))


def test_the_job_keeps_the_hour_that_a_value_on_the_hour_closes(engine, api):
    """The plant PC still held a value stamped 20:00 sharp; the job removed up to 20:00 and 19:00 to 20:00 was never
    finished (found by the property test, brief 382)."""
    first = (*FIRST, v(60 - 1 / 60_000_000, "State", 0))
    newer = (v(185, "State", 0), v(26 * 60, "State", 0), *LAST)
    (_stops, runs), _p = both_ways(engine, api, [Upload(first), Upload((v(120, "State", 0),), after=timedelta(hours=2)),
                                                 Upload(newer, job=True)], raw_days=1)
    assert any((a, b) == (at(60), at(120)) for _m, a, b, *_ in runs)


def test_the_job_keeps_the_quiet_hours_before_a_catch_up(engine, api):
    """Nothing was read from 19:00 to 21:05 and a catch-up began there: the job removed up to 21:00 before those hours
    were built (found by the property test, brief 382)."""
    first = (*FIRST, v(60 - 1 / 60_000_000, "State", 0))
    newer = (v(305, "State", 0), v(26 * 60, "State", 0), *LAST)
    (_stops, runs), _p = both_ways(engine, api, [Upload(first), Upload((v(185, "State", 0),), after=timedelta(hours=2)),
                                                 Upload(newer, job=True)], raw_days=1)
    assert {(at(60), at(120)), (at(120), at(180))} <= {(a, b) for _m, a, b, *_ in runs}


def test_does_it_add_up(engine, api):
    client, who, clock = api
    tid, uid = new_company(engine, client, who, clock)
    line_id, ids = new_line(engine, tid, uid)
    p = connect(engine, client, who, clock, tid, uid, line_id, ids, start=START, machines=MACHINES[:1])
    # the night shift of 24 October: 20:00 to 04:00 UTC (22:00 to 06:00 local, one hour longer than usual)
    values = [v(0, "State", 1), v(0, "Good", 980), v(130, "Good", 990), v(180, "Good", 998), v(240, "Good", 4),
              v(300, "Good", 30)]
    deliver([(p, [Upload(tuple(values)), Upload((v(720, "Good", 40),))])], start=START, end=at(720))
    url = f"/lines/{line_id}/kpi-check/adds-up"
    query = {"machine_id": ids["Filler"], "shift_start": at(120).isoformat()}
    before = worked_out(p, floor_hour(END))

    got = ok(client.get(url, params=query))
    assert (got["counter_start"]["value"], got["counter_end"]["value"], got["difference"]) == (980, 30, -950)
    assert (got["status"], got["parts"]) == ("explained", 50)         # 998 -> 4 is a wrap at 999 (brief 382): 6 parts
    assert [(r["kind"], r["before"], r["after"], r["gave"], r["limit"], r["parts"]) for r in got["reasons"]] == [
        ("wrap", 998, 4, 6, 999, 1000)]
    assert got["difference"] + sum(r["parts"] for r in got["reasons"]) == got["parts"]
    assert worked_out(p, floor_hour(END)) == before                       # it never changes a number

    assert client.get(url, params={**query, "shift_start": at(121).isoformat()}).status_code == 422
    empty = ok(client.get(url, params={**query, "machine_id": ids["Capper"]}))
    assert (empty["status"], empty["cannot_say"]) == ("cannot_say", "no_counter")

    new_company(engine, client, who, clock)
    other = new_company(engine, client, who, clock)
    from v3_harness import principal

    who.current = principal(tenant=other[0], user=other[1], scopes=frozenset({"plant:read"}))
    assert client.get(url, params=query).status_code == 404
