"""Brief 367: the fixed rules over the plant PC's facts. Synthetic sample values only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rules import plant_pc as pc

GB = 1024**3
TZ = timezone(timedelta(hours=-6))
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=TZ)


def facts(**kw):
    base = dict(disk_free_bytes=80 * GB, disk_shrink_bytes_per_day=0.0, starts=(), service_start="delayed",
                restart_pending=False, utc_offset_min=-360)
    base.update(kw)
    return pc.PcFacts(**base)


def one(**kw):
    (p,) = pc.evaluate(facts(**kw), NOW)
    return p


def night_starts(why="power", n=4):
    return tuple(pc.Start(datetime(2026, 12, 20 - i, 2, 5 * i % 20, tzinfo=TZ), why) for i in range(n))


def test_a_healthy_pc_raises_nothing():
    assert pc.evaluate(facts(), NOW) == []


def test_a_disk_that_fills_slowly_says_how_many_days():
    p = one(disk_free_bytes=10 * GB, disk_shrink_bytes_per_day=2 * GB)
    assert (p.kind, p.code, p.urgent) == ("disk", "disk_filling", False)
    assert pc.message(p) == "Disk full in about 5 days at this rate (10.0 GB free)."


def test_a_suddenly_full_disk_is_urgent_whatever_the_rate():
    p = one(disk_free_bytes=GB // 2, disk_shrink_bytes_per_day=None)
    assert (p.code, p.urgent) == ("disk_full", True)


def test_a_day_or_less_at_this_rate_is_urgent():
    assert one(disk_free_bytes=3 * GB, disk_shrink_bytes_per_day=4 * GB).urgent


def test_low_disk_without_a_rate():
    assert one(disk_free_bytes=4 * GB).code == "disk_low"


def test_an_open_disk_problem_needs_room_to_clear():
    just_over = facts(disk_free_bytes=int(5.5 * GB))
    assert pc.evaluate(just_over, NOW) == []
    assert [p.code for p in pc.evaluate(just_over, NOW, open_kinds={"disk"})] == ["disk_low"]
    assert pc.evaluate(facts(disk_free_bytes=7 * GB), NOW, open_kinds={"disk"}) == []


def test_four_unclean_restarts_near_two_name_the_time_and_the_measured_cause():
    p = one(starts=night_starts())
    assert (p.code, p.values["count"], p.values["near"], p.values["power"]) == ("restarts", 4, "2:00", 4)
    assert pc.message(p) == ("Restarted 4 times this week, always near 2:00. "
                             "The PC went off without shutting down 4 times.")


def test_restarts_at_different_times_name_no_time():
    starts = tuple(pc.Start(NOW - timedelta(days=i, hours=5 * i), "crash") for i in range(1, 4))
    assert one(starts=starts).values["near"] is None


def test_a_clean_nightly_restart_and_updates_are_not_a_problem():
    assert pc.evaluate(facts(starts=night_starts("restart", 7)), NOW) == []
    assert pc.evaluate(facts(starts=night_starts("update", 7)), NOW) == []


def test_old_starts_fall_out_of_the_week():
    old = tuple(pc.Start(NOW - timedelta(days=8 + i), "power") for i in range(4))
    assert pc.evaluate(facts(starts=old), NOW) == []


def test_a_crash_loop_is_urgent():
    starts = tuple(pc.Start(NOW - timedelta(minutes=2 * i), "crash") for i in range(4))
    p = one(starts=starts)
    assert (p.kind, p.code, p.urgent, p.values["count"]) == ("restarts", "crash_loop", True, 4)


def test_a_service_that_will_not_start():
    for setting, code in (("manual", "service_manual"), ("disabled", "service_disabled"),
                          ("not_installed", "service_missing")):
        assert one(service_start=setting).code == code
    assert pc.message(one(service_start="not_installed")).startswith("Will not start after a restart")
    assert "A restart is waiting" in pc.message(one(service_start="manual", restart_pending=True))
    assert pc.evaluate(facts(service_start="automatic"), NOW) == []


def test_every_code_has_three_steps():
    assert set(pc.STEPS) == set(pc.CODES)
    assert all(len(s) == 3 for s in pc.STEPS.values())


def test_what_was_not_measured_is_unknown_never_fine():
    f = pc.PcFacts()
    assert pc.unknown_kinds(f) == {"disk", "restarts", "service"}
    assert not pc.measured(f)
    assert pc.measured(facts())


def test_night_holds_everything_that_is_not_urgent():
    night = datetime(2026, 12, 20, 2, 0, tzinfo=TZ).astimezone(timezone.utc)
    assert not pc.may_notify(False, night, -360)
    assert pc.may_notify(True, night, -360)
    assert pc.may_notify(False, NOW, -360)


# ---- tracking: one notice per problem -------------------------------------------------------------------------------

def step(open_, at, **kw):
    return pc.track(open_, facts(**kw), at)


def test_one_notice_per_problem_cleared_by_itself():
    a = step({}, NOW, disk_free_bytes=4 * GB)
    assert [p.code for p in a.tell] == ["disk_low"] and a.cleared == []
    b = step(a.open, NOW + timedelta(minutes=1), disk_free_bytes=4 * GB)
    assert b.tell == [] and b.open["disk"]["opened_at"] == a.open["disk"]["opened_at"]
    c = step(b.open, NOW + timedelta(minutes=2))
    assert c.open == {} and [p.kind for p in c.cleared] == ["disk"]


def test_getting_urgent_is_told_once_more_and_at_night():
    a = step({}, NOW, disk_free_bytes=4 * GB)
    night = NOW + timedelta(hours=14)
    b = step(a.open, night, disk_free_bytes=GB // 2)
    assert [p.urgent for p in b.tell] == [True]
    assert step(b.open, night + timedelta(minutes=1), disk_free_bytes=GB // 2).tell == []


def test_a_problem_found_at_night_waits_for_morning():
    night = datetime(2026, 12, 20, 23, 0, tzinfo=TZ)
    a = step({}, night, disk_free_bytes=4 * GB)
    assert a.tell == [] and "disk" in a.open
    b = step(a.open, night + timedelta(hours=8), disk_free_bytes=4 * GB)
    assert [p.code for p in b.tell] == ["disk_low"]


def test_a_problem_that_ends_before_anyone_was_told_clears_silently():
    night = datetime(2026, 12, 20, 23, 0, tzinfo=TZ)
    a = step({}, night, disk_free_bytes=4 * GB)
    assert step(a.open, night + timedelta(minutes=1)).cleared == []


def test_a_fact_that_stops_arriving_does_not_clear_its_problem():
    a = step({}, NOW, service_start="manual")
    b = pc.track(a.open, facts(service_start=None), NOW + timedelta(minutes=1))
    assert b.cleared == [] and b.open["service"]["code"] == "service_manual"
