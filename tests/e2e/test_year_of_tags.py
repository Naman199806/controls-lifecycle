"""Brief 293 end to end on a real Postgres: live readings -> the worker rolls them up -> reads come from rollups ->
a replayed edge buffer adds no duplicates -> the nightly job creates partitions ahead and applies retention.
Synthetic readings. Skipped without a database."""
from __future__ import annotations

import importlib.util
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from store import lines, machines, plants
from store import live
from store import process_params as pp
from store import timeseries as ts
from worker import jobs_timeseries as job

_spec = importlib.util.spec_from_file_location(
    "store_db_fixtures", Path(__file__).resolve().parents[2] / "packages" / "store" / "tests" / "conftest.py")
_fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fx)
a, b = _fx.a, _fx.b


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    yield from _fx.engine.__wrapped__(_fx._psycopg_url(url))


@pytest.fixture(scope="module")
def tenants(engine):
    return _fx.tenants.__wrapped__(engine)


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc).replace(second=0, microsecond=0)


def test_a_year_of_tags_flow(engine, a):
    t0 = NOW - timedelta(hours=6)
    batch = [live.SampleIn("Pressure", t0 + timedelta(minutes=i), float(i % 11), "bar") for i in range(300)]
    with a() as s:
        m = machines.create(s, lines.create(s, plants.create(s, "Sample plant").id, "Line 1").id, "Press 1")
        # 1. live: the first 200 minutes arrive on time (the day's partition is created on the way in)
        res = live.save_samples(s, "opcua", m.id, batch[:200])
        pid = res.parameters["Pressure"]
        p = pp.get_parameter(s, pid)
        assert (res.accepted, p.sample_count, p.last_value) == (200, 200, 1.0) and p.last_ts == batch[199].ts

    # 2. the worker's minute job rolls everything up
    out = job.refresh_all(engine, now=NOW)
    assert out["tenants"] >= 1 and out["failed"] == 0
    with a() as s:
        assert ts.rolled_through(s) == NOW
        got = ts.buckets(s, [pid], t0, NOW, step="hour", now=NOW)
        assert sum(x.n for x in got) == 200
        # 3. the collector comes back after an outage and replays its whole buffer: only the missing 100 are new
        r = ts.backfill_samples(s, "opcua", m.id, batch, now=NOW)
        assert (r.inserted, r.duplicates) == (100, 200)
        again = ts.backfill_samples(s, "opcua", m.id, batch, now=NOW)
        assert (again.inserted, again.duplicates) == (0, 300)
        got = ts.buckets(s, [pid], t0, NOW, step="hour", now=NOW)
        assert sum(x.n for x in got) == 300                               # the late rows are in the rollups too
        st = ts.shift_stats(s, [m.id], t0, t0 + timedelta(hours=4), now=NOW)[0]
        assert st.n == 240 and st.min == 0.0 and st.max == 10.0 and st.unit == "bar"
        # 4. retention is the tenant's to set, and shows in plain words
        ts.set_retention(s, raw_days=14)
        assert ts.trust_summary(s)[0]["kept"] == "14 days"

    # 5. the nightly job creates partitions ahead and applies retention without losing recent readings
    done = job.maintain(engine, now=NOW)
    assert done["partitions_created"] >= 0 and done["dropped_raw_partitions"] >= 0
    with a() as s:
        assert f"tag_reading_p{(NOW + timedelta(days=7)):%Y%m%d}" in ts.list_partitions(s)
        assert s.conn.execute(text("select count(*) from tag_reading where parameter_id = :p"), {"p": pid}).scalar_one() == 300
        ts.set_retention(s)
