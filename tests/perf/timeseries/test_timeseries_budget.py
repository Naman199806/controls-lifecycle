"""Budget for a year of tags (brief 293): p95 under 300 ms for shift OEE, a 30-day trend and the weekly review on a
compressed 90-day seed of 500 tags (see ``seed.py``). Runs in the perf-load job; skipped without PERF_DATABASE_URL.

Measured in process (store -> Postgres with RLS), 3 warm-up calls then 30 timed calls each, as in tests/perf/bigperf.
Results go to tests/perf/out/timeseries.json (git-ignored) and the job summary table.
"""
from __future__ import annotations

import json
import os
import re
import statistics
import time
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import text

from store import tenant_session
from store import timeseries as ts
from tests.perf import gate
from tests.perf.timeseries.seed import DAYS, MACHINES, TAGS_PER_MACHINE, seed

P95_MS = 300
TOLERANCE = 1.0 if os.environ.get("CI") else 1.2     # a laptop is slower than CI hardware (as brief 220)
OUT = Path(__file__).resolve().parents[1] / "out"


@pytest.fixture(scope="module")
def fx(engine):
    return seed(engine)


def p95(samples: list[float]) -> float:
    return sorted(samples)[max(0, int(len(samples) * 0.95) - 1)]


def measure(engine, fx, call, n=30):
    with tenant_session(engine, fx.tenant_id, fx.user_id) as s:
        for _ in range(3):
            call(s)
        times = []
        for _ in range(n):
            t0 = time.perf_counter()
            call(s)
            times.append((time.perf_counter() - t0) * 1000)
    return {"p50": statistics.median(times), "p95": p95(times)}


def test_seed_is_the_size_the_brief_asks_for(engine, fx):
    with engine.connect() as c:
        tags = c.execute(text("select count(*) from process_parameter where tenant_id = :t"), {"t": fx.tenant_id}).scalar_one()
        parts = c.execute(text("select count(*) from pg_inherits where inhparent = 'tag_reading'::regclass")).scalar_one()
        days = c.execute(text("select count(distinct date_trunc('day', bucket)) from ts_hour where tenant_id = :t"),
                         {"t": fx.tenant_id}).scalar_one()
    assert tags == MACHINES * TAGS_PER_MACHINE == 500
    assert parts >= 30 and days >= DAYS - 1


def test_reads_stay_under_budget(engine, fx):
    line = [UUID(m) for m in fx.machine_ids[:10]]
    now = fx.now
    with tenant_session(engine, fx.tenant_id, fx.user_id) as s:
        tags = ts.parameter_ids_of(s, line)
        assert len(tags) == 10 * TAGS_PER_MACHINE
        shift = ts.shift_stats(s, line, now - timedelta(hours=9), now - timedelta(hours=1), now=now)
        trend = ts.trend(s, tags[:10], days=30, now=now)
        week = ts.weekly_summary(s, line, (now - timedelta(days=7)).replace(hour=0, minute=0), now=now)
    assert len(shift) == len(tags) and all(x.n > 0 for x in shift)
    assert len(trend) >= 10 * 24 * 29 and len(week) >= len(tags) * 7

    calls = {
        "shift OEE inputs (8 h, 100 tags)": lambda s: ts.shift_stats(
            s, line, now - timedelta(hours=9), now - timedelta(hours=1), now=now),
        "30-day trend (10 tags, hourly)": lambda s: ts.trend(s, tags[:10], days=30, now=now),
        "weekly review (100 tags, daily)": lambda s: ts.weekly_summary(
            s, line, (now - timedelta(days=7)).replace(hour=0, minute=0), now=now),
        "shift, last hour included": lambda s: ts.shift_stats(s, line, now - timedelta(hours=8), now, now=now),
    }
    results, judged = {}, []
    for name, call in calls.items():
        runs = [measure(engine, fx, call) for _ in range(gate.RUNS)]
        results[name] = {k: statistics.median(r[k] for r in runs) for k in ("p50", "p95")}
        judged.append(gate.settle(name, results[name]["p95"], P95_MS * TOLERANCE, again=lambda call=call:
                                  gate.median_of(lambda: measure(engine, fx, call)["p95"])))
    OUT.mkdir(exist_ok=True)
    (OUT / "timeseries.json").write_text(json.dumps({"days": DAYS, "tags": 500, "refresh_seconds": fx.refresh_seconds,
                                                     "results": results}, indent=2), encoding="utf-8")
    rows = ["| Read (sample data, compressed seed) | p50 ms | p95 ms |", "|---|---|---|"]
    rows += [f"| {k} | {v['p50']:.0f} | {v['p95']:.0f} |" for k, v in results.items()]
    (OUT / "timeseries.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    print("\n".join(rows))
    slow = [str(j) for j in judged if not j.ok]
    assert not slow, f"p95 over {P95_MS} ms: {slow}"


@pytest.mark.parametrize("hour_ends, days_read", [("now", (1, 2)), ("12:30", (1,)), ("00:30", (2,))],
                         ids=["last-hour", "inside-one-day", "across-midnight"])
def test_raw_is_only_touched_for_the_last_hour(engine, fx, hour_ends, days_read):
    """EXPLAIN: an hour of tag_reading reads that hour's day partitions only: one, or two when it spans midnight UTC
    (as "the last hour" does between 00:00 and 01:00)."""
    end = fx.now
    if hour_ends != "now":
        hour, minute = map(int, hour_ends.split(":"))
        end = (fx.now - timedelta(days=1)).replace(hour=hour, minute=minute)      # yesterday: fully seeded
    with tenant_session(engine, fx.tenant_id, fx.user_id) as s:
        tags = ts.parameter_ids_of(s, [UUID(fx.machine_ids[0])])
        window = {"ids": tags, "cut": end - timedelta(hours=1), "end": end}
        plan = "\n".join(r[0] for r in s.conn.execute(text("""
            explain (costs off) select 1 from tag_reading
            where parameter_id = any(cast(:ids as uuid[])) and ts >= :cut and ts < :end"""), window))
        assert len(set(re.findall(r"\bon (tag_reading_p\d{8})", plan))) in days_read, plan
        n = s.conn.execute(text("select count(*) from tag_reading where parameter_id = any(cast(:ids as uuid[])) "
                                "and ts >= :cut and ts < :end"), window).scalar_one()
        assert 0 < n <= 12 * len(tags)                                                # an hour of 5-minute readings
