"""Brief 379: every part is counted once. SIMULATED plant, synthetic values, real Postgres.

One true history (states, a counter with resets and rolling over, rejects, fault codes) is sent through the API in one
piece, and again in any batches, on time or late, twice, out of order, beside a backlog, with the daily job of brief 376
running between uploads. The finished hours must hold the same stops and the same parts, and the parts must add up to
the counter's difference. The times are drawn where faults live.

``--hypothesis-seed`` fixes the draw (CI on a pull request); COUNTED_ONCE_EXAMPLES sets how many (nightly: more).
Needs STORE_TEST_DATABASE_URL or a testcontainer; skips otherwise.
"""
from __future__ import annotations

import os
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "tests" / "e2e", ROOT / "services" / "api" / "tests", ROOT):
    sys.path.insert(0, str(p))

from counted_once import (MACHINES, Upload, Value, closing, connect, deliver, difference, expected_parts,  # noqa: E402
                          floor_hour, new_company, new_line, parts, unread_rows, utc, worked_out)
from test_zz_one_downtime_number import engine  # noqa: E402,F401 - a fixture

EXAMPLES = int(os.environ.get("COUNTED_ONCE_EXAMPLES", "25"))
US = timedelta(microseconds=1)
START = utc(24, 18)                      # the night summer time ends: 2026-10-25 01:00 UTC
HOURS = 40
END = START + timedelta(hours=HOURS)
#: whole hours (with them the removal line and the clock change), shift changes (06:00, 14:30, 22:00 local) and midnight
HOT = sorted({START + timedelta(hours=h) for h in range(1, HOURS)}
             | {utc(24, 20), utc(24, 22), utc(25, 1), utc(25, 5), utc(25, 13, 30), utc(25, 21), utc(25, 23),
                utc(26, 5)})

times = st.one_of(
    st.tuples(st.sampled_from(HOT), st.sampled_from([-US, timedelta(0), US])).map(lambda x: x[0] + x[1]),
    st.integers(1, HOURS * 60 - 30).map(lambda m: START + timedelta(minutes=m)))


@st.composite
def histories(draw, machines=MACHINES):
    """The history as read, and the parts truly made by each machine up to each counter reading."""
    out, truth = {}, {}
    moments = draw(st.lists(times, min_size=2, max_size=14))
    for m in machines:
        good, reject, made = draw(st.one_of(st.integers(0, 990), st.integers(940, 999))), 0, 0
        last = START
        out[(m, "Good", START)] = good
        truth[(m, START)] = 0
        out[(m, "State", START)] = 1
        for t in sorted(draw(st.lists(st.one_of(times, st.sampled_from(moments)), min_size=1, max_size=12))):
            what = draw(st.sampled_from(["state", "state", "count", "count", "count", "reset", "reject", "code"]))
            if what == "state":
                out[(m, "State", t)] = draw(st.sampled_from([0, 1, 1, 2, 3]))
            elif what in ("count", "reset") and (m, "Good", t) not in out:
                if what == "reset" and good < 800:             # by hand; near the limit no reading could tell
                    good = draw(st.integers(0, 5))
                    d = good
                else:                                          # 2 s a part: what the machine can have made since
                    d = draw(st.integers(0, min(40, int((t - last).total_seconds() // 2))))
                    good = (good + d) % 1000                   # rolls over at 999
                made, last = made + d, t
                truth[(m, t)] = made
                if draw(st.integers(0, 5)):                    # now and then the reading is lost on the way
                    out[(m, "Good", t)] = good
            elif what == "reject":
                reject += draw(st.integers(0, 5))
                out[(m, "Reject", t)] = reject
            else:
                out[(m, "Code", t)] = draw(st.sampled_from([0, 7, 9]))
    return sorted((Value(m, tag, t, v) for (m, tag, t), v in out.items()), key=lambda v: (v.ts, v.address)), truth


@st.composite
def deliveries(draw, history):
    """The history cut into uploads: any batches, in any order, some twice, late or not, the job in between."""
    n = draw(st.integers(1, min(8, len(history))))
    cuts = sorted(draw(st.lists(st.integers(1, max(len(history) - 1, 1)), min_size=n - 1, max_size=n - 1,
                                unique=True))) if len(history) > 1 else []
    batches = [history[a:b] for a, b in zip([0, *cuts], [*cuts, len(history)])]
    how = draw(st.sampled_from(["in order", "any order", "beside the backlog"]))
    if how == "any order":
        batches = draw(st.permutations(batches))
    elif how == "beside the backlog" and len(batches) > 1:      # newest first goes live, the rest follows oldest first
        k = draw(st.integers(1, len(batches) - 1))
        batches = [*batches[k:], *batches[:k]]
    for i in draw(st.lists(st.integers(0, len(batches) - 1), max_size=3)):        # sent a second time
        batches.insert(draw(st.integers(i + 1, len(batches))), batches[i])
    job = draw(st.booleans())
    after = st.sampled_from([timedelta(seconds=2), timedelta(minutes=3), timedelta(hours=2), timedelta(hours=30)])
    return [Upload(tuple(b), after=draw(after), late=draw(st.booleans()), job=job and draw(st.booleans()),
                   heartbeat=draw(st.booleans())) for b in batches], job


@pytest.fixture(scope="module")
def api(engine):
    import api.db
    from api.routes import connections, data_retention, source_clock
    from v3_harness import make_client

    mp = pytest.MonkeyPatch()
    clock = {"now": START}
    mp.setattr(api.db, "get_engine", lambda: engine)
    mp.setattr(connections, "_now", lambda: clock["now"])
    mp.setattr(source_clock, "_now", lambda: clock["now"])
    client, who = make_client(connections.router, data_retention.router, source_clock.router)
    yield client, who, clock
    mp.undo()


EXPORT_STOPS = (("Filler", utc(25, 0, 10), utc(25, 0, 50)), ("Capper", utc(26, 4), utc(26, 4, 30)))


def export_too(engine, tid, line_id, ids) -> None:
    """The plant's own export of part of the same time (brief 373)."""
    with engine.begin() as db:
        for i, (m, a, b) in enumerate(EXPORT_STOPS):
            db.execute(text(
                "insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                "source) values (gen_random_uuid(), :t, :l, :m, :k, :a, :b, 'file')"),
                {"t": tid, "l": line_id, "m": ids[m], "k": f"export:{line_id}:{i}", "a": a, "b": b})
        db.execute(text(
            "insert into production_run (id, tenant_id, line_id, natural_key, started_at, ended_at, good_count, "
            "ideal_cycle_seconds) values (gen_random_uuid(), :t, :l, :k, :a, :b, 500, 30)"),
            {"t": tid, "l": line_id, "k": f"export:{line_id}", "a": utc(24, 8), "b": utc(24, 16)})


def counted(engine, line_id, cutoff) -> tuple:
    """What the line's numbers read, one source for each stretch of time."""
    with engine.connect() as db:
        good = db.execute(text("select coalesce(sum(good_count), 0) from production_counted where line_id = :l "
                               "and ended_at <= :x"), {"l": line_id, "x": cutoff}).scalar_one()
        down = db.execute(text("select coalesce(sum(extract(epoch from least(ended_at, :x) - started_at)), 0) from "
                               "downtime_counted where line_id = :l and started_at < :x"),
                          {"l": line_id, "x": cutoff}).scalar_one()
    return int(good), round(float(down), 3)


def forget(engine) -> None:
    with engine.begin() as db:                     # the job walks every connection there is
        db.execute(text("truncate connection cascade"))


def told_of(uploads, gaps) -> list:
    """Each stretch is told with the first upload that holds a value read after it, as a collector back again does."""
    left, out = list(gaps), []
    for u in uploads:
        newest = max((v.ts for v in u.values), default=START)
        now_ = tuple(g for g in left if g[1] <= newest)
        left = [g for g in left if g not in now_]
        out.append(replace(u, gaps=now_))
    return out


def check(engine, api, data, *, offset=timedelta(0), split=False, export=False, unread=False):
    client, who, clock = api
    history, truth = data.draw(histories(), label="history")
    groups = [(m,) for m in MACHINES] if split else [MACHINES]
    told = data.draw(st.booleans(), label="collector says when it was reading")
    calendar = data.draw(st.booleans(), label="shift calendar")
    end = END + data.draw(st.sampled_from([timedelta(0), timedelta(minutes=30)]), label="last reading")
    cutoff = floor_hour(end - US)
    last = closing(history, end)
    gaps = []
    if unread:
        for a, long in data.draw(st.lists(st.tuples(times, st.integers(1, 200)), min_size=1, max_size=3), label="not read"):
            b = min(a + timedelta(minutes=long), end - timedelta(minutes=1))
            if b > a and all(b < x or a > y for x, y in gaps):
                gaps.append((a, b))
        gaps.sort()

    def read(values):                                    # nothing inside a stretch was ever read
        return [v for v in values if not any(a < v.ts < b for a, b in gaps)]

    history, last = read(history), list(last)
    plans = []
    job = False
    for group in groups:
        mine = [v for v in history if v.machine in group]
        uploads, with_job = data.draw(deliveries(mine), label=f"uploads of {group}")
        job = job or with_job
        plans.append((group, mine, told_of([*uploads, Upload(tuple(v for v in last if v.machine in group))], gaps)))
    try:
        results = []
        for pieces in (False, True):
            tid, uid = new_company(engine, client, who, clock, raw_days=1 if pieces and job else 60)
            line_id, ids = new_line(engine, tid, uid, calendar=calendar)
            if export:
                export_too(engine, tid, line_id, ids)
            sent = []
            for group, mine, uploads in plans:
                p = connect(engine, client, who, clock, tid, uid, line_id, ids, start=START, machines=group,
                            offset=offset, told=told)
                one = [Upload(tuple([*mine, *[v for v in last if v.machine in group]]), gaps=tuple(gaps))]
                sent.append((p, uploads if pieces else one))
            deliver(sent, start=START, end=end)
            results.append(([worked_out(p, cutoff) for p, _u in sent], counted(engine, line_id, cutoff),
                            [unread_rows(p, cutoff) for p, _u in sent]))
        (whole, whole_line, whole_unread), (pieces_, pieces_line, pieces_unread) = results
        for a, b in zip(whole_unread, pieces_unread):
            assert b == a, "parts not read differ" + difference(b, a)
        for (group, mine, _u), a, b, missed in zip(plans, whole, pieces_, pieces_unread):
            assert b[0] == a[0], "stops differ" + difference(b[0], a[0])
            assert b[1] == a[1], "production periods differ" + difference(b[1], a[1])
            everything = [*mine, *[v for v in last if v.machine in group]]
            for m in group:
                not_read = tuple(sum(r[4] for r in missed if r[0] == m and r[1] == role) for role in ("good", "reject"))
                assert tuple(x + y for x, y in zip(parts(b[1], m), not_read)) == (
                    expected_parts(everything, m, "Good", cutoff),
                    expected_parts(everything, m, "Reject", cutoff)), f"parts of {m} in hours plus not read"
                made = max((truth[(m, v.ts)] for v in mine if v.machine == m and v.tag == "Good" and v.ts <= cutoff),
                           default=0)
                assert parts(b[1], m)[0] + not_read[0] <= made, f"more parts than {m} made"
        assert pieces_line == whole_line, "what the line's numbers read differs"
    finally:
        forget(engine)


def run(examples: int):
    # derandomize: on a CI server hypothesis otherwise ignores --hypothesis-seed and tries the same examples every night
    return settings(max_examples=examples, deadline=None, derandomize=False, database=None, print_blob=True,
                    report_multiple_bugs=False, phases=[Phase.explicit, Phase.generate, *([] if os.environ.get("COUNTED_ONCE_NO_SHRINK") else
                                                              [Phase.shrink])],
                    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large,
                                           HealthCheck.function_scoped_fixture])


@run(EXAMPLES * 2)
@given(data=st.data())
def test_any_delivery_gives_the_same_stops_and_parts(engine, api, data):
    check(engine, api, data)


@run(EXAMPLES)
@given(data=st.data())
def test_with_a_corrected_clock(engine, api, data):
    seconds = data.draw(st.sampled_from([420, -420, 3600, -5400, 61]), label="the source clock is behind by")
    check(engine, api, data, offset=timedelta(seconds=seconds))


@run(EXAMPLES)
@given(data=st.data())
def test_two_connections_on_one_line(engine, api, data):
    check(engine, api, data, split=True)


@run(EXAMPLES)
@given(data=st.data())
def test_a_line_that_also_has_an_export(engine, api, data):
    check(engine, api, data, export=True)


@run(EXAMPLES * 2)
@given(data=st.data())
def test_with_stretches_nothing_was_read(engine, api, data):
    check(engine, api, data, unread=True)


class Fixed:
    """The draws of one example that once failed, by label."""

    def __init__(self, **draws):
        self.draws = draws

    def draw(self, _strategy, label):
        return self.draws[label.split(" of ")[0].replace(" ", "_")]


def test_each_counter_is_read_again_in_its_own_time(engine, api):
    """Found Dec 31, 2026: rejects were read again 3 hours after the gap, the good parts 19 hours after it. The hours were
    worked out to the first of the two only, and the part made in the gap was in no number."""
    on, stopped = 1, 0
    gap = utc(24, 18, 59)
    history = [Value(m, tag, utc(24, 18), v) for m in ("Capper", "Filler") for tag, v in (("Good", 0), ("State", on))]
    history += [Value("Capper", "State", gap, stopped), Value("Filler", "State", gap, stopped),
                Value("Filler", "Reject", utc(24, 21, 59), 0), Value("Filler", "Good", utc(25, 13, 59), 1),
                Value("Filler", "State", utc(26, 8, 59), stopped)]
    truth = {("Filler", utc(24, 18)): 0, ("Filler", utc(25, 13, 59)): 1, ("Capper", utc(24, 18)): 0}
    check(engine, api, Fixed(
        history=(history, truth), collector_says_when_it_was_reading=False, shift_calendar=False,
        last_reading=timedelta(0), not_read=[(gap, 1)],
        uploads=([Upload(tuple(history), after=timedelta(hours=2))], False)), unread=True)


def test_a_stop_across_a_gap_keeps_the_reason_it_began_with(engine, api):
    """Found Dec 31, 2026: the fault code came an hour after the stop, too late to be its reason. When the next upload
    came, the half of the stop after the gap took it all the same."""
    gap = utc(24, 19) - US
    history = [Value(m, tag, utc(24, 18), v) for m in ("Capper", "Filler") for tag, v in (("Good", 0), ("State", 1))]
    history += [Value("Capper", "State", utc(24, 18, 1), 0), Value("Capper", "Code", gap, 7), Value("Capper", "State", gap, 0),
                Value("Filler", "State", gap, 0), Value("Filler", "State", utc(24, 20) - US, 0)]
    check(engine, api, Fixed(
        history=(history, {(m, utc(24, 18)): 0 for m in ("Capper", "Filler")}), collector_says_when_it_was_reading=False,
        shift_calendar=False, last_reading=timedelta(0), not_read=[(gap, 1)],
        uploads=([Upload(tuple(history), after=timedelta(seconds=2))], False)), unread=True)


def test_a_stop_whose_values_were_removed_does_not_run_on_through_a_gap(engine, api):
    """Found Dec 31, 2026: both machines stood before, during and after three hours nothing was read. The values were
    removed before the next upload, and the stop from before the gap was carried on straight through it."""
    history = [Value(m, tag, utc(24, 18), v) for m in ("Capper", "Filler") for tag, v in (("Good", 0), ("State", 1))]
    history += [Value("Capper", "State", utc(24, 18, 1), 0), Value("Filler", "State", utc(24, 18, 1), 0),
                Value("Capper", "State", utc(24, 19) - US, 0), Value("Capper", "State", utc(24, 22), 0)]
    later = Value("Capper", "State", utc(25, 19), 0)
    check(engine, api, Fixed(
        history=([*history, later], {(m, utc(24, 18)): 0 for m in ("Capper", "Filler")}),
        collector_says_when_it_was_reading=False, shift_calendar=False, last_reading=timedelta(0),
        not_read=[(utc(24, 19), 180)],
        uploads=([Upload(tuple(history), after=timedelta(seconds=2)),
                  Upload((later,), after=timedelta(seconds=2), job=True)], True)), unread=True)


def test_an_hour_the_source_split_over_two_keeps_all_its_values(engine, api):
    """Found Dec 31, 2026: the source's clock was 7 minutes behind, so an hour of ours holds the end of one of its hours
    and the start of the next. The daily removal went by the source's hours, took values of our unfinished hour, and
    that hour stayed cut off at the last upload."""
    history = [Value(m, tag, utc(24, 18), v) for m in ("Capper", "Filler") for tag, v in (("Good", 0), ("State", 1))]
    history += [Value("Capper", "State", utc(24, 18, 1), 0), Value("Capper", "State", utc(24, 19) - US, 0),
                Value("Capper", "State", utc(24, 19, 54), 0)]
    later = [Value("Capper", "State", utc(24, 20), 0), Value("Capper", "State", utc(24, 23, 37), 1),
             Value("Capper", "State", utc(26, 2), 0), Value("Filler", "State", utc(26, 2), 0)]
    check(engine, api, Fixed(
        history=([*history, *later], {(m, utc(24, 18)): 0 for m in ("Capper", "Filler")}),
        collector_says_when_it_was_reading=False, shift_calendar=False, last_reading=timedelta(0),
        uploads=([Upload(tuple(history), after=timedelta(seconds=2)),
                  Upload(tuple(later), after=timedelta(seconds=2), job=True)], True)), offset=timedelta(seconds=420))


def test_a_count_read_on_the_hour_a_rework_ends_at_is_kept(engine, api):
    """Found Dec 31, 2026: after a gap was reported the hours were worked out again up to 20:00, and the part counted at
    20:00 sharp, which belongs to the hour that ends there, was lost."""
    gap = utc(24, 19) - US
    history = [Value(m, tag, utc(24, 18), v) for m in ("Capper", "Filler") for tag, v in (("Good", 0), ("State", 1))]
    history += [Value("Capper", "State", utc(24, 18, 1), 0), Value("Capper", "State", gap, 0), Value("Filler", "State", gap, 0),
                Value("Capper", "Good", utc(25, 18), 2), Value("Capper", "Good", utc(25, 20), 3),
                Value("Capper", "State", utc(26, 4) - US, 0), Value("Capper", "State", utc(26, 9, 18), 0)]
    truth = {("Filler", utc(24, 18)): 0, ("Capper", utc(24, 18)): 0, ("Capper", utc(25, 18)): 2, ("Capper", utc(25, 20)): 3}
    check(engine, api, Fixed(
        history=(history, truth), collector_says_when_it_was_reading=False, shift_calendar=False,
        last_reading=timedelta(0), not_read=[(gap, 1)],
        uploads=([Upload(tuple(history), after=timedelta(hours=2))], False)), unread=True)
