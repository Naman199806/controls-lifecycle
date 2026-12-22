"""Brief 322 end to end on a real Postgres: a collector back after weeks delivers old readings -> health goes red ->
the nightly job removes them, keeping their hourly figures -> health is green. Synthetic sample readings.
Skipped without a database."""
from __future__ import annotations

import importlib.util
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from api.core import tenant_health as th
from store import lines, live, machines, plants, service_session
from worker import jobs_timeseries as job

_spec = importlib.util.spec_from_file_location(
    "store_db_fixtures", Path(__file__).resolve().parents[2] / "packages" / "store" / "tests" / "conftest.py")
_fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fx)
a = _fx.a

QUIET = {"requests": 0, "errors": 0, "error_rate": 0.0, "slowest": []}


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    yield from _fx.engine.__wrapped__(_fx._psycopg_url(url))


@pytest.fixture(scope="module")
def tenants(engine):
    return _fx.tenants.__wrapped__(engine)


def health(engine, tenant_id, now):
    with service_session(engine) as s:
        row = next(r for r in th.load_rows(s) if r["tenant"]["id"] == str(tenant_id))
    return th.tenant_health(row["tenant"], [], None, False, QUIET, 0, now, retention=row["retention"])


def test_old_readings_really_go(engine, a, tenants):
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    tid = tenants[0].tenant_id
    with a() as s:
        m = machines.create(s, lines.create(s, plants.create(s, "Sample plant").id, "Line 1").id, "Press 1")
        res = live.save_samples(s, "opcua", m.id, [live.SampleIn("Pressure", now - timedelta(days=d), 1.0, "bar")
                                                   for d in (90, 89, 2)])
        pid = res.parameters["Pressure"]

    before = health(engine, tid, now)
    assert before["status"] == "bad" and before["retention"]["default_rows"] == 2
    assert before["parts"]["retention"]["line"].startswith("Retention is behind: oldest raw reading is 90 days old")

    done = job.maintain(engine, now=now)

    assert done["deleted_raw_rows"] >= 2 and done["failures"] == 0
    after = health(engine, tid, now)
    assert after["parts"]["retention"]["status"] == "ok" and after["retention"]["default_rows"] == 0
    with a() as s:
        assert s.conn.execute(text("select count(*) from tag_reading where parameter_id = :p"), {"p": pid}).scalar_one() == 1
        assert s.conn.execute(text("select sum(n) from ts_hour where parameter_id = :p"), {"p": pid}).scalar_one() >= 2
