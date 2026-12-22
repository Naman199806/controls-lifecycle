"""Brief 322 property: after retention runs, nothing older than the company's setting is left and nothing newer is lost.

Random reading times, raw settings and run times; synthetic sample data. The database is shared between examples, so
every company made so far is checked against its own expectations after each run.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from store import timeseries as ts

from test_retention_every_row_db import company, left, machine_tag, put, rollup

AGE = st.one_of(st.integers(0, 90 * 24 * 60), st.integers(0, 400).map(lambda d: d * 24 * 60),
                st.sampled_from([1, 7, 30, 60]).flatmap(           # right on the line, both sides
                    lambda d: st.integers(-3, 3).map(lambda m: d * 24 * 60 + m)))
COMPANIES = st.lists(st.tuples(st.integers(1, 60), st.lists(AGE, min_size=1, max_size=8, unique=True),
                               st.booleans()), min_size=1, max_size=3)


@settings(max_examples=25, deadline=None, database=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(companies=COMPANIES, run_after=st.integers(0, 70 * 24 * 60), batch=st.integers(1, 5))
def test_nothing_older_is_left_and_nothing_newer_is_lost(engine, companies, run_after, batch):
    wrote_at = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    made = []
    for raw_days, ages, with_partitions in companies:
        co = company(engine, raw_days=raw_days)
        with co.session() as s:
            _, pid = machine_tag(s)
        stamps = [wrote_at - timedelta(minutes=a) for a in ages]
        if with_partitions:                    # some days get a partition (where allowed), the rest use the default
            with co.session() as s:
                for t in stamps:
                    ts.ensure_partitions(s, t, t)
        for t in stamps:
            put(co, pid, t, [1.0])
        made.append((co, pid, raw_days, stamps))
    now = wrote_at + timedelta(minutes=run_after)

    out = ts.apply_retention(engine, now=now, batch=batch)

    assert out["failures"] == 0
    for co, pid, raw_days, stamps in made:
        cut = now - timedelta(days=raw_days)
        assert [t for t, _ in left(co, pid)] == sorted(t for t in stamps if t >= cut)
        gone = [t for t in stamps if t < cut and t >= now - timedelta(days=395)]
        if gone:
            assert rollup(co, "ts_hour", pid)[0] >= len(gone)         # counted before it went
