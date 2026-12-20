"""A compressed year of tags (brief 293): 500 tags on 50 machines, 90 days, synthetic and labelled as sample data.

Real life is one reading per tag per second (500 tags x 90 days = 3.9 billion raw rows). The seed keeps the shape and
compresses the volume:

* raw readings: the last 30 days (the retention window), one per tag per 5 minutes, in real day partitions;
* minute rollups: built from that raw by the real ``refresh_rollups`` (so the budget measures the real code);
* hour rollups for days 31 to 90: inserted directly (their raw rows are past retention, as in a real plant).

Set-based SQL as the database owner, like ``tests/perf/fixture.py``. ``seed`` is idempotent (finds the tenant by name).
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

TENANT_NAME = "Perf timeseries (synthetic sample)"
MACHINES = 50
TAGS_PER_MACHINE = 10                    # 500 tags
DAYS = int(os.environ.get("PERF_TS_DAYS", "90"))
RAW_DAYS = min(30, DAYS)
RAW_EVERY_S = 300


@dataclass
class TsFixture:
    tenant_id: str
    user_id: str
    machine_ids: list[str] = field(default_factory=list)
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc).replace(second=0, microsecond=0))
    refresh_seconds: float = 0.0


def seed(engine) -> TsFixture:
    from store import tenant_session, timeseries as ts
    import time

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    with engine.begin() as conn:
        tid = conn.execute(text("select id from tenant where name = :n"), {"n": TENANT_NAME}).scalar()
        if tid is not None:
            uid = conn.execute(text("select user_id from tenant_member where tenant_id = :t"), {"t": tid}).scalar_one()
            ms = [str(r[0]) for r in conn.execute(text("select id from machine where tenant_id = :t order by name"),
                                                  {"t": tid})]
            return TsFixture(str(tid), str(uid), ms, now)
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": TENANT_NAME}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
        p = {"t": tid}
        conn.execute(text("insert into plant (tenant_id, name) values (:t, 'Sample plant')"), p)
        conn.execute(text("insert into line (tenant_id, plant_id, name) "
                          "select :t, (select id from plant where tenant_id = :t), 'Sample line ' || g "
                          "from generate_series(1, 5) g"), p)
        conn.execute(text("""
            with l as (select id, row_number() over (order by name) - 1 as k from line where tenant_id = :t)
            insert into machine (tenant_id, line_id, name)
            select :t, l.id, 'S' || lpad(g::text, 3, '0') from generate_series(0, :n - 1) g join l on l.k = g % 5"""),
                     {**p, "n": MACHINES})
        conn.execute(text("""
            insert into process_parameter (id, tenant_id, machine_id, name, unit)
            select gen_random_uuid(), :t, m.id, 'Tag ' || k, 'bar' from machine m, generate_series(1, :k) k
            where m.tenant_id = :t"""), {**p, "k": TAGS_PER_MACHINE})
        ms = [str(r[0]) for r in conn.execute(text("select id from machine where tenant_id = :t order by name"), p)]

    # day partitions for the raw window, ahead of the data (as the worker does)
    with engine.begin() as conn:
        conn.execute(text("select ts_ensure_partitions(:a, :b)"), {"a": now - timedelta(days=RAW_DAYS), "b": now})
        conn.execute(text("""
            insert into process_sample (tenant_id, parameter_id, ts, value)
            select :t, pp.id, g, 50 + 20 * sin(extract(epoch from g) / 3600.0 + k.n) + (extract(epoch from g)::bigint % 7)
            from (select id, row_number() over (order by id) as n from process_parameter where tenant_id = :t) k
            join process_parameter pp on pp.id = k.id
            cross join generate_series(cast(:a as timestamptz), cast(:b as timestamptz), make_interval(secs => :e)) g"""),
                     {"t": tid, "a": now - timedelta(days=RAW_DAYS), "b": now - timedelta(seconds=1), "e": RAW_EVERY_S})
        conn.execute(text("analyze process_sample"))

    # the real rollup code over the raw window (as the worker's first run for a tenant)
    t0 = time.monotonic()
    with tenant_session(engine, tid, uid) as s:
        ts.refresh_rollups(s, now=now)
    refresh = time.monotonic() - t0

    # hour rollups for the days past raw retention
    if DAYS > RAW_DAYS:
        with engine.begin() as conn:
            conn.execute(text("""
                insert into ts_hour (tenant_id, parameter_id, bucket, n, sum_v, sum_sq, min_v, max_v)
                select :t, pp.id, h, 12, 12 * 50.0, 12 * 2600.0, 35, 70
                from process_parameter pp
                cross join generate_series(cast(:a as timestamptz), cast(:b as timestamptz), interval '1 hour') h
                where pp.tenant_id = :t"""),
                         {"t": tid, "a": (now - timedelta(days=DAYS)).replace(minute=0),
                          "b": (now - timedelta(days=RAW_DAYS)).replace(minute=0) - timedelta(hours=1)})
            conn.execute(text("analyze ts_hour"))
            conn.execute(text("analyze ts_minute"))
    return TsFixture(str(tid), str(uid), ms, now, refresh)
