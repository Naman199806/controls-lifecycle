"""Brief 322: a reading older than the raw retention goes, wherever it sits. All readings are synthetic sample data.

Late readings, a historian backfill and a collector that was offline for weeks all put rows where no day partition
exists (``tag_reading_default``); the longest raw setting is the case that used to keep them for good.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, live, machines, plants, service_session, tenant_session
from store import process_params as pp
from store import timeseries as ts

pytestmark = pytest.mark.usefixtures("tenants")


class Co:
    def __init__(self, engine, tenant_id, user_id):
        self.engine, self.tenant_id, self.user_id = engine, tenant_id, user_id

    def session(self):
        return tenant_session(self.engine, self.tenant_id, self.user_id)


def company(engine, name="Sample Co", raw_days=None) -> Co:
    with engine.begin() as conn:
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"{name} {uid.hex[:6]}"}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    co = Co(engine, tid, uid)
    if raw_days is not None:
        with co.session() as s:
            ts.set_retention(s, raw_days=raw_days)
    return co


def machine_tag(s, name="Pressure"):
    p = plants.create(s, f"Sample plant {uuid.uuid4().hex[:6]}")
    m = machines.create(s, lines.create(s, p.id, "Line 1").id, "Press 1")
    return m, pp._ensure_parameters(s, m.id, [(name, "bar")])[name]


def put(co, pid, when, values, table="tag_reading"):
    with co.session() as s:
        s.conn.execute(text(f"insert into {table} (tenant_id, parameter_id, ts, value) values (:t, :p, :ts, :v)"),
                       [{"t": co.tenant_id, "p": pid, "ts": when + timedelta(seconds=i), "v": float(v)}
                        for i, v in enumerate(values)])


def left(co, pid, table="tag_reading"):
    with co.session() as s:
        return [(r.ts, r.value) for r in s.conn.execute(
            text(f"select ts, value from {table} where parameter_id = :p order by ts"), {"p": pid})]


def rollup(co, table, pid):
    with co.session() as s:
        return s.conn.execute(text(f"select coalesce(sum(n), 0), coalesce(sum(sum_v), 0) from {table} "
                                   "where parameter_id = :p"), {"p": pid}).one()


@pytest.fixture
def now():
    return datetime.now(timezone.utc).replace(second=0, microsecond=0)


def retain(engine, now, **kw):
    return ts.apply_retention(engine, now=now, **kw)


@pytest.mark.parametrize("raw_days", [None, 60])
@pytest.mark.parametrize("age_days", [75, 200])
def test_a_late_reading_with_no_day_partition_is_removed(engine, now, raw_days, age_days):
    co = company(engine, raw_days=raw_days)
    with co.session() as s:
        _, pid = machine_tag(s)
    when = (now - timedelta(days=age_days)).replace(hour=10, minute=15)
    put(co, pid, when, [1, 2, 3])
    with co.session() as s:
        ts.refresh_rollups(s, now=now)          # the rollups are already past these rows: they never saw them
    retain(engine, now)
    assert left(co, pid) == []
    assert rollup(co, "ts_hour", pid) == (3, 6.0)          # built before the raw rows went
    assert rollup(co, "ts_minute", pid) == (3, 6.0)


def test_the_longest_setting_is_not_a_way_to_keep_rows(engine, now):
    longest = company(engine, raw_days=60)
    with longest.session() as s:
        _, pid = machine_tag(s)
    put(longest, pid, now - timedelta(days=90), [5])
    put(longest, pid, now - timedelta(days=60, seconds=30), [6])     # just past the line
    put(longest, pid, now - timedelta(days=59, hours=23), [7])       # just inside it
    retain(engine, now)
    assert [v for _, v in left(longest, pid)] == [7.0]


def test_a_collector_that_was_offline_for_weeks(engine, now):
    co = company(engine, raw_days=14)
    with co.session() as s:
        m, _ = machine_tag(s)
        res = live.save_samples(s, "opcua", m.id, [live.SampleIn("Temp", now - timedelta(days=d), float(d))
                                                   for d in (80, 40, 20, 13, 1)])
        pid = res.parameters["Temp"]
    retain(engine, now)
    assert [v for _, v in left(co, pid)] == [13.0, 1.0]
    assert rollup(co, "ts_hour", pid) == (3, 140.0)


def test_a_backfill_that_ages_out_and_a_replay_never_counts_twice(engine, now):
    co = company(engine, raw_days=30)
    with co.session() as s:
        m, _ = machine_tag(s)
    batch = [live.SampleIn("Flow", now - timedelta(days=20, minutes=i), 1.0) for i in range(50)]
    with co.session() as s:
        pid = ts.backfill_samples(s, "opcua", m.id, batch, now=now).parameters["Flow"]
        ts.refresh_range(s, batch[-1].ts, batch[0].ts + timedelta(minutes=1))
    later = now + timedelta(days=12)
    retain(engine, later, batch=7)
    assert left(co, pid) == [] and rollup(co, "ts_hour", pid) == (50, 50.0)
    put(co, pid, batch[0].ts, [1])                      # the same reading arrives a second time, long expired
    retain(engine, later, batch=7)
    assert left(co, pid) == [] and rollup(co, "ts_hour", pid) == (50, 50.0)
    assert rollup(co, "ts_minute", pid) == (50, 50.0)


def test_batches_are_bounded_and_committed_one_by_one(engine, now):
    co = company(engine)
    with co.session() as s:
        _, pid = machine_tag(s)
    put(co, pid, now - timedelta(days=100), range(25))
    with service_session(engine) as s:
        one = s.conn.execute(text("select ts_expire_raw(:p, :n, 10)"), {"p": pid, "n": now}).scalar_one()
    assert one == 10 and len(left(co, pid)) == 15
    out = retain(engine, now, batch=4)
    assert left(co, pid) == [] and out["deleted_raw_rows"] >= 15
    assert rollup(co, "ts_hour", pid) == (25, 300.0)


def test_imported_history_stays_and_the_old_sample_table_is_cleared(engine, now):
    co = company(engine)
    with co.session() as s:
        m, pid = machine_tag(s)
        imp = s.conn.execute(text("""insert into process_import (id, tenant_id, machine_id, filename, layout)
            values (gen_random_uuid(), :t, :m, 'sample.csv', 'long') returning id"""),
                             {"t": co.tenant_id, "m": m.id}).scalar_one()
        s.conn.execute(text("insert into tag_reading (tenant_id, parameter_id, ts, value, import_id) "
                            "values (:t, :p, :ts, 1, :i)"),
                       {"t": co.tenant_id, "p": pid, "ts": now - timedelta(days=90), "i": imp})
    put(co, pid, now - timedelta(days=45), [2], table="process_sample")     # mirrored into tag_reading
    put(co, pid, now - timedelta(days=1), [3], table="process_sample")
    retain(engine, now)
    assert [v for _, v in left(co, pid)] == [1.0, 3.0]
    assert [v for _, v in left(co, pid, "process_sample")] == [3.0]


def test_health_figures_per_company(engine, now):
    co = company(engine, raw_days=14)
    with co.session() as s:
        _, pid = machine_tag(s)
    put(co, pid, now - timedelta(days=100), [1, 2])
    with service_session(engine) as s:
        row = next(r for r in ts.retention_health(s) if r["tenant_id"] == str(co.tenant_id))
    assert (row["raw_days"], row["default_rows"]) == (14, 2) and row["oldest"] == now - timedelta(days=100)
    retain(engine, now)
    with service_session(engine) as s:
        row = next(r for r in ts.retention_health(s) if r["tenant_id"] == str(co.tenant_id))
    assert (row["oldest"], row["default_rows"]) == (None, 0)
