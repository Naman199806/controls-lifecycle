"""Brief 376: removing old live values on a real Postgres with RLS. Synthetic."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from store import connections as cn
from store import lines, machines, plants, service_session
from store import machine_tests
from store.timeseries import apply_live_retention, retention_health

NOW = datetime(2026, 12, 1, 8, 30, tzinfo=timezone.utc)
LINE = datetime(2026, 11, 1, 8, tzinfo=timezone.utc)          # 30 days back, on the hour


def _connection(s):
    tag = uuid.uuid4().hex[:6]
    line = lines.create(s, plants.create(s, f"Sample plant {tag}").id, f"Line {tag}")
    return cn.create(s, line.id, "opcua", "Sample PLC"), machines.create(s, line.id, f"Filler {tag}"), line


def _save(s, c, address, *days_ago):
    cn.save_signals(s, c.id, [cn.SignalIn(address, NOW - timedelta(days=d), 1) for d in days_ago], received_at=NOW)


def _ages(s, c):
    return sorted((NOW - r.ts).days for r in cn.signals_between(s, c.id, NOW - timedelta(days=400), NOW + timedelta(1)))


def test_the_newest_the_one_at_the_line_and_the_newer_ones_stay(a, b, engine, tenants):
    with a() as s:
        c, m, line = _connection(s)
        _save(s, c, "moving", 50, 45, 31, 5)
        _save(s, c, "quiet", 90, 60)
        assert cn.kept_from(s, [c.id]) is None and cn.removed_values(s, line.id) == []
        machine_tests.start(s, c.id, m.id, "Priya Shah", started_at=NOW - timedelta(days=40),
                            ends_at=NOW - timedelta(days=40) + timedelta(hours=1), limits={}, source="unknown")
    seen = []
    done = apply_live_retention(engine, now=NOW, batch=1, settle=lambda t, cid, line_: seen.append((cid, line_)))
    assert done["live_failures"] == 0 and done["deleted_live_values"] >= 3 and (c.id, LINE) in seen
    with a() as s:
        assert _ages(s, c) == [5, 31, 60]
        assert cn.kept_from(s, [c.id]) == LINE and [r.before for r in cn.removed_values(s, line.id)] == [LINE]
        assert cn.get(s, c.id).raw_removed_at == NOW
        assert [r.person_name for r in machine_tests.unkept(s, c.id, LINE)] == ["Priya Shah"]
        assert machine_tests.about_machine(s, m.id, line.id) == (m.name, False)
    with b() as s:
        assert cn.removed_values(s) == [] and cn.kept_from(s, [c.id]) is None
    with service_session(engine) as s:
        assert {r["tenant_id"]: r for r in retention_health(s, now=NOW)}[str(tenants[0].tenant_id)]["live_oldest"] is None


def test_a_known_wrong_clock_is_judged_by_the_real_time(a, engine):
    with a() as s:
        c, _m, _line = _connection(s)
        cn.set_health(s, c.id, {"clock": {"verdict": "behind", "offset_s": 40 * 86400}})
        _save(s, c, "old clock", 65, 62, 41)                     # really 25, 22 and 1 days old
    apply_live_retention(engine, now=NOW)
    with a() as s:
        assert _ages(s, c) == [41, 62, 65] and cn.get(s, c.id).raw_removed_before is None


def test_the_line_never_passes_values_still_waiting_for_the_numbers():
    t = cn.RemovalTarget(uuid.uuid4(), uuid.uuid4(), 30, 0.0, NOW - timedelta(days=35))
    assert cn.removal_line(t, NOW) == LINE - timedelta(days=5)
    assert cn.removal_line(cn.RemovalTarget(t.tenant_id, t.connection_id, 30, 3600.0, None), NOW) \
        == LINE - timedelta(hours=1)


def test_a_source_clock_that_is_off_keeps_the_hour_of_ours_that_is_not_finished():
    """7 minutes behind: what it calls 11:58 is 12:05 here. Our hour from 12:00 is its 11:53 to 12:53."""
    t = lambda off, got: cn.RemovalTarget(uuid.uuid4(), uuid.uuid4(), 30, off, got)  # noqa: E731
    day = LINE.replace(hour=0) - timedelta(days=3)
    line = cn.removal_line(t(420.0, day.replace(hour=12, minute=10)), NOW)
    assert line == day.replace(hour=11, minute=53)
    assert cn.removal_line(t(-420.0, day.replace(hour=12, minute=10)), NOW) == day.replace(hour=12)
    assert cn.removal_line(t(0.0, day.replace(hour=12, minute=10)), NOW) == day.replace(hour=12)


def test_an_outage_longer_than_the_setting_stops_the_line_at_what_was_received(a, engine, tenants):
    """The plant PC still holds what came after its last value: the line waits there, and health is not red for it."""
    from store import catch_up

    with a() as s:
        c, _m, _line = _connection(s)
        _save(s, c, "count", 70, 60, 50)                         # nothing for 50 days, the setting is 30
    apply_live_retention(engine, now=NOW)
    last = (NOW - timedelta(days=50)).replace(minute=0)
    with a() as s:
        assert _ages(s, c) == [50, 60] and cn.kept_from(s, [c.id]) == last
        catch_up.start(s, c.id, from_ts=last + timedelta(hours=1), reconnected_at=NOW)
        _save(s, c, "count", 49, 48, 0)                          # it is back: old values and, beside them, new ones
    apply_live_retention(engine, now=NOW)
    with a() as s:
        # not even up to where the catch-up began: the hour of the last value before it is finished with what is coming
        assert {48, 49, 50} <= set(_ages(s, c)) and cn.kept_from(s, [c.id]) == last
    with service_session(engine) as s:
        assert {r["tenant_id"]: r for r in retention_health(s, now=NOW)}[str(tenants[0].tenant_id)]["live_oldest"] is None
        execute_done = "update connection_catch_up set done_at = now() where connection_id = :c"
        from sqlalchemy import text
        s.conn.execute(text(execute_done), {"c": c.id})
    apply_live_retention(engine, now=NOW)
    with a() as s:
        assert _ages(s, c) == [0, 48]


def test_a_catch_up_that_begins_while_the_job_runs_keeps_its_values(a, engine):
    from store import catch_up

    with a() as s:
        c, _m, _line = _connection(s)
        _save(s, c, "count", 50, 45, 40, 0)

    def settle(_tenant, cid, _line):                             # between the first look and the line being written
        if cid == c.id:
            with a() as s:
                catch_up.start(s, c.id, from_ts=NOW - timedelta(days=48), reconnected_at=NOW)

    apply_live_retention(engine, now=NOW, settle=settle)
    with a() as s:
        assert _ages(s, c) == [0, 40, 45, 50] and cn.get(s, c.id).raw_removed_before is None
