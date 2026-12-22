"""store.timeseries against a real Postgres with RLS (brief 293): partitions, rollups, reads, retention, backfill.

Readings are synthetic. Every number a read returns is compared with the same number computed in Python from the raw rows.
"""
from __future__ import annotations

import math
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import lines, machines, plants
from store import live
from store import process_params as pp
from store import timeseries as ts
from store.errors import StoreInvalidInput


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc).replace(second=0, microsecond=0)


def machine(s):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"TS plant {tag}")
    ln = lines.create(s, p.id, "Line 1")
    return machines.create(s, ln.id, f"Press {tag}")


def parameters(s, m, *names):
    ids = pp._ensure_parameters(s, m.id, [(n, "bar") for n in names])
    return [ids[n] for n in names]


def seed(s, tenant_id, pid, start, minutes, every_s=60):
    """One reading every ``every_s`` seconds for ``minutes`` minutes from ``start``; value depends on the timestamp."""
    ts.ensure_partitions(s, start, start + timedelta(minutes=minutes))
    s.conn.execute(text("""
        insert into tag_reading (tenant_id, parameter_id, ts, value)
        select :t, :p, g, (extract(epoch from g)::bigint % 97) + 0.5
        from generate_series(cast(:a as timestamptz), cast(:b as timestamptz), make_interval(secs => :e)) as g
        on conflict do nothing"""), {"t": tenant_id, "p": pid, "a": start,
                                     "b": start + timedelta(minutes=minutes) - timedelta(seconds=1), "e": every_s})


def raw(s, pid):
    return [(r.ts, r.value) for r in s.conn.execute(
        text("select ts, value from tag_reading where parameter_id = :p order by ts"), {"p": pid})]


def truth(rows_, start, end, step):
    """{bucket: (n, avg, min, max)} from raw rows, in Python."""
    out = defaultdict(list)
    for t, v in rows_:
        if start <= t < end:
            b = {"minute": t.replace(second=0, microsecond=0), "hour": t.replace(minute=0, second=0, microsecond=0),
                 "day": t.replace(hour=0, minute=0, second=0, microsecond=0)}[step]
            out[b].append(v)
    return {b: (len(v), sum(v) / len(v), min(v), max(v)) for b, v in out.items()}


def got(buckets_, pid):
    return {b.ts: (b.n, b.avg, b.min, b.max) for b in buckets_ if b.parameter_id == pid}


def assert_same(a, b):
    assert a.keys() == b.keys()
    for k in a:
        assert a[k][0] == b[k][0] and all(math.isclose(x, y, rel_tol=1e-9) for x, y in zip(a[k][1:], b[k][1:])), k


def where_rows_live(s, pid):
    return {r.part: r.n for r in s.conn.execute(
        text("select tableoid::regclass::text as part, count(*) as n from tag_reading where parameter_id = :p group by 1"),
        {"p": pid})}


# ---- partitions ---------------------------------------------------------------------------------------------------

def test_tag_reading_is_partitioned_and_old_writers_still_work(a, tenants):
    with a() as s:
        kind = s.conn.execute(text("select relkind from pg_class where relname = 'tag_reading'")).scalar_one()
        assert kind == "p"
        m = machine(s)
        t0 = NOW - timedelta(hours=2)
        res = live.save_samples(s, "opcua", m.id, [live.SampleIn("Hold", t0, 1.0), live.SampleIn("Hold", t0, 9.0),
                                                   live.SampleIn("Hold", t0 + timedelta(minutes=1), 2.0)])
        assert (res.accepted, res.duplicates) == (2, 1)
        assert [v for _, v in raw(s, res.parameters["Hold"])] == [1.0, 2.0]        # first value wins


def test_ensure_partitions_is_idempotent_and_bounded(a):
    with a() as s:
        d = NOW + timedelta(days=5)
        first = ts.ensure_partitions(s, d, d + timedelta(days=1))
        assert first >= 0
        assert ts.ensure_partitions(s, d, d + timedelta(days=1)) == 0
        names = ts.list_partitions(s)
        assert names[-1] == "tag_reading_default"
        assert f"tag_reading_p{d:%Y%m%d}" in names
        before = len(names)
        ts.ensure_partitions(s, NOW - timedelta(days=3000), NOW - timedelta(days=2000))      # outside the window: nothing
        assert len(ts.list_partitions(s)) == before


def test_rows_in_the_default_partition_move_into_their_day(a):
    with a() as s:
        m = machine(s)
        day = (NOW + timedelta(days=9)).replace(hour=10, minute=0)
        (pid,) = parameters(s, m, "Late")
        s.conn.execute(text("insert into tag_reading (tenant_id, parameter_id, ts, value) "
                            "select :t, :p, cast(:d as timestamptz) + make_interval(mins => g), g "
                            "from generate_series(0, 4) g"), {"t": s.tenant_id, "p": pid, "d": day})
        assert where_rows_live(s, pid) == {"tag_reading_default": 5}      # nobody created that day yet
        ts.ensure_partitions(s, day, day + timedelta(hours=1))
        assert where_rows_live(s, pid) == {f"tag_reading_p{day:%Y%m%d}": 5}
        assert len(raw(s, pid)) == 5


def test_a_tenant_cannot_read_partitions_directly(a):
    with a() as s:
        ts.ensure_ahead(s, now=NOW)
        name = f"tag_reading_p{NOW:%Y%m%d}"
    with pytest.raises(DBAPIError):
        with a() as s:
            s.conn.execute(text(f"select count(*) from {name}")).scalar_one()


# ---- rollups and reads --------------------------------------------------------------------------------------------

@pytest.fixture
def three_days(a, tenants):
    """Two tags with one reading a minute for three days up to NOW, rolled up."""
    with a() as s:
        m = machine(s)
        p1, p2 = parameters(s, m, "Pressure", "Temp")
        for p in (p1, p2):
            seed(s, tenants[0].tenant_id, p, NOW - timedelta(days=3), 3 * 24 * 60)
        s.conn.execute(text("delete from ts_rollup_state where tenant_id = :t"), {"t": tenants[0].tenant_id})
        r = ts.refresh_rollups(s, now=NOW)          # a first run for this tenant: rolls up everything
        return m, p1, p2, r


def test_refresh_builds_minute_and_hour_rollups_and_is_idempotent(a, three_days):
    m, p1, p2, r = three_days
    assert r.rolled_through == NOW and r.minute_rows >= 2 * 3 * 24 * 60 and r.hour_rows > 0
    with a() as s:
        n_min = s.conn.execute(text("select count(*) from ts_minute where parameter_id = :p"), {"p": p1}).scalar_one()
        assert n_min == 3 * 24 * 60
        ts.refresh_rollups(s, now=NOW)
        ts.refresh_rollups(s, now=NOW + timedelta(minutes=3))
        assert s.conn.execute(text("select count(*) from ts_minute where parameter_id = :p"),
                              {"p": p1}).scalar_one() == n_min
        assert ts.rolled_through(s) == NOW + timedelta(minutes=3)
        # the bucket in the hour table is the sum of its minutes
        h = s.conn.execute(text("select n, sum_v from ts_hour where parameter_id = :p and bucket = :b"),
                           {"p": p1, "b": (NOW - timedelta(days=1)).replace(minute=0)}).one()
        mm = s.conn.execute(text("select sum(n), sum(sum_v) from ts_minute where parameter_id = :p and bucket >= :b "
                                 "and bucket < :b + interval '1 hour'"),
                            {"p": p1, "b": (NOW - timedelta(days=1)).replace(minute=0)}).one()
        assert h.n == mm[0] == 60 and math.isclose(h.sum_v, mm[1])


@pytest.mark.parametrize("step,span", [("minute", timedelta(hours=3)), ("hour", timedelta(days=2, minutes=17)),
                                       ("day", timedelta(days=3))])
def test_reads_match_the_raw_rows(a, three_days, step, span):
    m, p1, p2, _ = three_days
    with a() as s:
        start, end = NOW - span, NOW
        out = ts.buckets(s, [p1, p2], start, end, step=step, now=NOW)
        floor = {"minute": start, "hour": start.replace(minute=0), "day": start.replace(minute=0)}[step]
        for p in (p1, p2):
            assert_same(got(out, p), truth(raw(s, p), floor, end, step))


def test_reads_do_not_need_raw_older_than_the_last_hour(a, three_days):
    m, p1, p2, _ = three_days
    with a() as s:
        s.conn.execute(text("delete from tag_reading where parameter_id = :p and ts < :t"),
                       {"p": p1, "t": NOW - timedelta(hours=1)})
        out = ts.buckets(s, [p1], NOW - timedelta(days=2), NOW, step="hour", now=NOW)
        full = ts.buckets(s, [p2], NOW - timedelta(days=2), NOW, step="hour", now=NOW)
        assert [(b.ts, b.n) for b in out] == [(b.ts, b.n) for b in full]


def test_reads_stay_right_when_the_worker_is_behind(a, tenants, three_days):
    m, p1, p2, _ = three_days
    with a() as s:
        later = NOW + timedelta(hours=5)
        seed(s, tenants[0].tenant_id, p1, NOW, 5 * 60)                      # five more hours that were never rolled up
        out = ts.buckets(s, [p1], later - timedelta(days=1), later, step="hour", now=later)
        assert_same(got(out, p1), truth(raw(s, p1), (later - timedelta(days=1)).replace(minute=0), later, "hour"))
        ts.refresh_rollups(s, now=later)
        out = ts.buckets(s, [p1], later - timedelta(days=1), later, step="hour", now=later)
        assert_same(got(out, p1), truth(raw(s, p1), (later - timedelta(days=1)).replace(minute=0), later, "hour"))


def test_shift_trend_and_week(a, three_days):
    m, p1, p2, _ = three_days
    with a() as s:
        shift_start, shift_end = NOW - timedelta(hours=10), NOW - timedelta(hours=2)
        stats = {x.name: x for x in ts.shift_stats(s, [m.id], shift_start, shift_end, now=NOW)}
        t = truth(raw(s, p1), shift_start, shift_end, "minute")
        n = sum(v[0] for v in t.values())
        assert stats["Pressure"].n == n == 480 and stats["Pressure"].unit == "bar"
        assert math.isclose(stats["Pressure"].avg, sum(v[0] * v[1] for v in t.values()) / n)
        assert stats["Pressure"].min == min(v[2] for v in t.values()) and stats["Pressure"].stddev > 0
        tr = ts.trend(s, [p1], days=2, now=NOW)
        assert_same(got(tr, p1), truth(raw(s, p1), (NOW - timedelta(days=2)).replace(minute=0), NOW, "hour"))
        week = (NOW - timedelta(days=3)).replace(hour=0, minute=0)
        wk = ts.weekly_summary(s, [m.id], week, now=NOW)
        assert {b.parameter_id for b in wk} == {p1, p2}
        assert_same(got(wk, p1), truth(raw(s, p1), week, week + timedelta(days=7), "day"))


def test_read_limits(a):
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            ts.buckets(s, [uuid.uuid4()], NOW - timedelta(days=5), NOW, step="minute")
        with pytest.raises(StoreInvalidInput):
            ts.buckets(s, [uuid.uuid4()], NOW, NOW - timedelta(hours=1), step="hour")
        with pytest.raises(StoreInvalidInput):
            ts.buckets(s, [uuid.uuid4()], NOW - timedelta(hours=1), NOW, step="week")
        assert ts.buckets(s, [], NOW - timedelta(hours=1), NOW) == []


def test_rls_between_tenants(a, b, three_days):
    m, p1, p2, _ = three_days
    with b() as s:
        assert ts.buckets(s, [p1], NOW - timedelta(days=1), NOW, step="hour", now=NOW) == []
        assert s.conn.execute(text("select count(*) from ts_hour where parameter_id = :p"), {"p": p1}).scalar_one() == 0


# ---- retention ----------------------------------------------------------------------------------------------------

def test_retention_settings_and_trust_lines(a):
    with a() as s:
        assert ts.get_retention(s).is_default
        r = ts.set_retention(s, raw_days=14, minute_days=400, hour_days=730)
        assert (r.raw_days, r.minute_days, r.hour_days) == (14, 400, 730)
        assert ts.get_retention(s) == r
        lines_ = ts.trust_summary(s)
        assert lines_[0]["kept"] == "14 days" and lines_[1]["kept"] == "400 days" and lines_[2]["kept"] == "kept for 730 days"
        for bad in ({"raw_days": 0}, {"raw_days": 61}, {"minute_days": 29}, {"hour_days": 100}):
            with pytest.raises(StoreInvalidInput):
                ts.set_retention(s, **bad)
        ts.set_retention(s)                                                 # back to defaults, hourly kept
        assert ts.get_retention(s).hour_days is None and ts.trust_summary(s)[2]["kept"] == "kept"


def test_retention_drops_old_partitions_only_when_rolled_up(a, b, svc, tenants):
    old = NOW - timedelta(days=45)
    with a() as s:
        m = machine(s)
        (p,) = parameters(s, m, "Old")
        seed(s, tenants[0].tenant_id, p, old, 120)
    with b() as s:
        mb = machine(s)
        parameters(s, mb, "OtherTenant")
    name = f"tag_reading_p{old:%Y%m%d}"
    with svc() as s:
        out = ts.apply_retention(s, now=NOW)
        assert out["skipped_partitions"] >= 1 and name in ts.list_partitions(s)       # nothing rolled up yet: kept
    with a() as s:
        ts.refresh_range(s, old, old + timedelta(hours=3))      # rows older than the overlap need an explicit range
        ts.refresh_rollups(s, now=NOW)
    with b() as s:
        ts.refresh_rollups(s, now=NOW)
    with svc() as s:
        out = ts.apply_retention(s, now=NOW)
        assert out["dropped_raw_partitions"] >= 1 and name not in ts.list_partitions(s)
    with a() as s:
        assert raw(s, p) == []
        hours = ts.buckets(s, [p], old.replace(minute=0), old + timedelta(hours=3), step="hour", now=NOW)
        assert sum(x.n for x in hours) == 120                               # the hourly rollup outlives the raw rows


def test_shorter_tenant_setting_deletes_its_own_rows_only(a, b, svc, tenants):
    start = NOW - timedelta(days=12)
    with a() as s:
        (pa,) = parameters(s, machine(s), "Short")
        seed(s, tenants[0].tenant_id, pa, start, 60)
        ts.set_retention(s, raw_days=7)
        ts.refresh_rollups(s, now=NOW)
    with b() as s:
        (pb,) = parameters(s, machine(s), "Long")
        seed(s, tenants[1].tenant_id, pb, start, 60)
        ts.refresh_rollups(s, now=NOW)
    with svc() as s:
        out = ts.apply_retention(s, now=NOW)
        assert out["deleted_raw_rows"] >= 60
    with a() as s:
        assert raw(s, pa) == []
    with b() as s:
        assert len(raw(s, pb)) == 60
    with a() as s:
        ts.set_retention(s)


def test_imported_history_survives_retention(a, svc, tenants):
    old = (NOW - timedelta(days=50)).replace(hour=12)          # both rows in one day, at any time of day
    with a() as s:
        m = machine(s)
        (p,) = parameters(s, m, "Imported")
        ts.ensure_partitions(s, old, old)
        imp = s.conn.execute(text("""insert into process_import (id, tenant_id, machine_id, filename, layout)
            values (gen_random_uuid(), :t, :m, 'h.csv', 'long') returning id"""),
                             {"t": tenants[0].tenant_id, "m": m.id}).scalar_one()
        s.conn.execute(text("insert into tag_reading (tenant_id, parameter_id, ts, value, import_id) "
                            "values (:t, :p, :ts, 1, :i)"), {"t": tenants[0].tenant_id, "p": p, "ts": old, "i": imp})
        s.conn.execute(text("insert into tag_reading (tenant_id, parameter_id, ts, value) "
                            "values (:t, :p, :ts, 2)"), {"t": tenants[0].tenant_id, "p": p,
                                                         "ts": old + timedelta(minutes=1)})
        ts.refresh_rollups(s, now=NOW)
    with svc() as s:
        out = ts.apply_retention(s, now=NOW)
        assert out["emptied_import_partitions"] >= 1
    with a() as s:
        assert [v for _, v in raw(s, p)] == [1.0]


# ---- backfill -----------------------------------------------------------------------------------------------------

def test_backfill_writes_to_the_right_day_without_duplicates(a, tenants):
    with a() as s:
        m = machine(s)
        t0 = (NOW - timedelta(days=2)).replace(hour=23, minute=50)           # crosses midnight
        batch = [live.SampleIn("Edge", t0 + timedelta(minutes=i), float(i % 7)) for i in range(40)]
        live.save_samples(s, "opcua", m.id, batch[:10])                        # the first ten were delivered live
        ts.refresh_rollups(s, now=NOW)                                        # rollups are already past the gap
        r1 = ts.backfill_samples(s, "opcua", m.id, batch + batch[:5], now=NOW)
        assert (r1.received, r1.inserted, r1.duplicates, r1.expired) == (45, 30, 15, 0)
        r2 = ts.backfill_samples(s, "opcua", m.id, batch, now=NOW)            # a replay of the whole buffer
        assert (r2.inserted, r2.duplicates) == (0, 40)
        pid = pp._ensure_parameters(s, m.id, [("Edge", None)])["Edge"]
        days = where_rows_live(s, pid)
        assert set(days) == {f"tag_reading_p{t0:%Y%m%d}", f"tag_reading_p{(t0 + timedelta(days=1)):%Y%m%d}"}
        assert sum(days.values()) == 40
        assert s.conn.execute(text("select count(*) filter (where late), count(*) filter (where not late) "
                                   "from tag_reading where parameter_id = :p"), {"p": pid}).one() == (30, 10)
        out = ts.buckets(s, [pid], t0.replace(minute=0), t0 + timedelta(hours=2), step="hour", now=NOW)
        assert_same(got(out, pid), truth(raw(s, pid), t0.replace(minute=0), t0 + timedelta(hours=2), "hour"))
        assert sum(b.n for b in out) == 40                                   # the late rows are in the rollup


def test_backfill_older_than_raw_retention_is_expired_not_stored(a):
    with a() as s:
        m = machine(s)
        ancient = NOW - timedelta(days=40)
        r = ts.backfill_samples(s, "mqtt", m.id, [live.SampleIn("Gone", ancient, 1.0),
                                                  live.SampleIn("Gone", NOW - timedelta(hours=1), 2.0)], now=NOW)
        assert (r.inserted, r.expired) == (1, 1)
        with pytest.raises(StoreInvalidInput):
            ts.backfill_samples(s, "carrier-pigeon", m.id, [], now=NOW)
        assert ts.backfill_samples(s, "mqtt", m.id, [], now=NOW).inserted == 0
