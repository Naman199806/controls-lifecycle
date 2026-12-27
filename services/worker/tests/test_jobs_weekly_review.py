"""Weekly review snapshot job (brief 212) with a frozen clock. In-memory repo, sinks and review source: no database, no
network, no model. The snapshot SQL and its RLS are covered by tests/e2e/test_weekly_review.py."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from rules import weekly_review as wr
from worker import jobs_weekly_review as job
from worker.schedules import MemorySinks, Tick

from schedules_fakes import LINE1, LINE2, MANAGER, OTHER, OWNER, TECH, TENANT, FakeFacts, MemoryRepo, at, recipient, team

UTC = timezone.utc


@dataclass(frozen=True)
class L:
    id: object
    name: str
    tz: str


def report(line: L, week: wr.Week, **over):
    from datetime import timedelta as td

    from rules import kpi

    p = [kpi.Period(line_id="x", machine_id=None, shift="A", start=week.start + td(days=d, hours=1), end=week.start + td(days=d, hours=9),
                    good=900, scrap=100, ideal_cycle_seconds=20.0, ref="mes.csv row 1") for d in range(5)]
    s = [kpi.Stop(line_id="x", machine_id="m", start=week.start + td(hours=3), end=week.start + td(hours=3, minutes=40), planned=False,
                  reason_code="JAM", reason_text=None, ref="stops.csv row 2")]
    base = dict(line_id=str(line.id), line_name=line.name, week=week, periods=p, stops=s, fixes=[], teams=[], projects=[],
                book_changes=[], sample=False, generated_at=at(12))
    return wr.build(**{**base, **over})


class Source:
    def __init__(self, lines):
        self._lines = lines
        self.saved: dict = {}
        self.frozen_calls = 0
        self.fail: set = set()

    def lines(self):
        return list(self._lines)

    def has_snapshot(self, line, week):
        return (line.id, week.monday) in self.saved

    def freeze(self, line, week, now):
        self.frozen_calls += 1
        if line.id in self.fail:
            raise RuntimeError("store down")
        rep = report(line, week)
        self.saved[(line.id, week.monday)] = rep
        return rep


MON = date(2026, 12, 14)                     # Monday; the week to freeze is 2026-12-07 (W50)


ON = {"plant_weekly": (True, ["email"], "weekly mon 07:00")}        # the weekly digest is opt-in for engineers


def world(lines=None, recipients=None, configs=None):
    src = Source(lines or [L(LINE1, "Filler line 1", "UTC"), L(LINE2, "Packaging line 2", "America/Chicago")])
    for ln in src.lines():                                              # last week's review was frozen a week ago
        src.saved[(ln.id, date(2026, 11, 30))] = {}
    repo = MemoryRepo(recipients or [recipient(OWNER, "engineer", owned=[LINE1], prefs=ON), recipient(TECH, "maintenance", member=[LINE1], prefs=ON),
                                     recipient(OTHER, "engineer", owned=[LINE2], prefs=ON), recipient(MANAGER, "manager")],
                      configs if configs is not None else team(), clock=lambda: at(6, 0, MON))
    sinks = MemorySinks()

    def tick(when):
        t = Tick(tenant_id=TENANT, now=when, repo=repo, facts=FakeFacts(), sink_factory=sinks, app_url="https://app.example")
        return job.run_snapshots(t, src)

    return src, repo, sinks, tick


def test_nothing_before_monday_0600_plant_time():
    src, _, _, tick = world()
    # Monday 05:59 UTC: line 1 (UTC) is not due; Chicago line 2 is still on Sunday night
    assert tick(at(5, 59, MON)) == {}
    assert set(src.saved) == {(LINE1, date(2026, 11, 30)), (LINE2, date(2026, 11, 30))}


def test_each_line_freezes_at_its_own_plant_time():
    src, _, _, tick = world()
    assert tick(at(6, 0, MON))["snapshots"] == 1                          # UTC line at 06:00 UTC; Chicago is 00:00 Monday
    assert (LINE1, date(2026, 12, 7)) in src.saved and (LINE2, date(2026, 12, 7)) not in src.saved
    assert tick(at(12, 0, MON))["snapshots"] == 1                         # Chicago 06:00 = 12:00 UTC
    assert (LINE2, date(2026, 12, 7)) in src.saved


def test_repeated_runs_freeze_once_and_a_late_worker_catches_up():
    src, _, _, tick = world()
    assert tick(at(12, 0, MON))["snapshots"] == 2
    calls = src.frozen_calls
    assert tick(at(12, 5, MON)) == {} and tick(at(9, 0, MON + timedelta(days=2))) == {} and src.frozen_calls == calls
    src2, _, _, tick2 = world()
    assert tick2(at(9, 0, MON + timedelta(days=3)))["snapshots"] == 2     # worker was down on Monday: the next run freezes both


def test_a_failing_line_is_counted_and_the_others_still_freeze():
    src, _, _, tick = world()
    src.fail = {LINE1}
    stats = tick(at(12, 0, MON))
    assert stats["snapshot_errors"] == 1 and stats["snapshots"] == 1
    assert (LINE2, date(2026, 12, 7)) in src.saved


def test_owner_gets_the_digest_by_email_with_the_figures_and_a_link():
    _, repo, sinks, tick = world()
    stats = tick(at(12, 0, MON))
    assert stats["digests"] == 2
    mine = [r for r in repo.rows if r.user_id == OWNER and r.channel == "email"]
    assert len(mine) == 1 and mine[0].kind == "plant_weekly" and mine[0].data["variant"] == "weekly_review"
    assert mine[0].subject.startswith("Weekly line review 2026-W50: Filler line 1, OEE ")
    assert f"https://app.example/lines/{LINE1}/review?week=2026-12-07" in mine[0].body
    assert "Downtime: 40 min in 1 stops, from the stop log" in mine[0].body and "1. JAM: 40 min" in mine[0].body
    assert "aaaa@example.com" in [m.to for m in sinks.by_channel["email"].sent]
    assert not [r for r in repo.rows if r.user_id in (TECH, MANAGER)]          # only the line's owners


def test_no_email_when_the_channel_is_off():
    _, repo, _, tick = world(configs={})
    stats = tick(at(12, 0, MON))
    assert stats["snapshots"] == 2 and stats.get("digests", 0) == 0 and repo.rows == []


def test_owner_with_the_weekly_digest_off_gets_nothing():
    off = recipient(OWNER, "manager", owned=[LINE1], prefs={"plant_weekly": (False, ["email"], "weekly mon 08:00")})
    _, repo, _, tick = world(recipients=[off])
    tick(at(12, 0, MON))
    assert repo.rows == []


def test_quiet_hours_hold_the_email_and_a_repeat_sends_once():
    quiet = recipient(OWNER, "engineer", owned=[LINE1], prefs=ON, quiet=(time_of(5), time_of(9)), tz="UTC")
    _, repo, sinks, tick = world(recipients=[quiet])
    tick(at(6, 0, MON))
    held = [r for r in repo.rows if r.channel == "email"]
    assert len(held) == 1 and held[0].status == "held" and held[0].data["held_reason"] == "quiet" and not sinks.by_channel["email"].sent


def time_of(h):
    from datetime import time

    return time(h, 0)


def test_digest_text_flags_a_week_that_is_not_trusted_and_sample_data():
    line = L(LINE1, "Filler line 1", "UTC")
    week = wr.week_for_monday(date(2026, 12, 7), "UTC")
    subject, body = job.digest_text(report(line, week, sample=True), "https://app.example/")
    assert "(sample data)" in subject and "NOT YET TRUSTED: Sample data" in body
    assert body.rstrip().endswith(f"/lines/{LINE1}/review?week=2026-12-07")
