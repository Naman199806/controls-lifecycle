"""Cockpit morning digest (brief 137, follow-up of brief 123) with a frozen clock. In-memory repo, sinks and cockpit
source: no database, no network, no model.

At the start of the line's first shift of the day the line OWNER gets the cockpit as a short card (subject + text,
no attachments) on the channels of their daily line digest preference (brief 109), with a link back to the cockpit.
"""
from __future__ import annotations

from datetime import time, timedelta, timezone

from rules import today as td
from worker import jobs_cockpit_digest as cd
from worker.schedules import MemorySinks, Tick, run_tick

from schedules_fakes import (DAY, LINE1, LINE2, OTHER, OWNER, TECH, TENANT, Cal, FakeFacts, MemoryRepo, at,
                             recipient, team)

UTC = timezone.utc
SHIFTS = [{"name": "Early", "start": "06:00", "end": "14:00"}, {"name": "Late", "start": "14:00", "end": "22:00"}]


class FakeSource:
    """Two lines with calendars; ``card`` builds the text with the real ``rules.today.digest``."""

    def __init__(self, cals=None, fail=()):
        self.cals = cals if cals is not None else [Cal(LINE1, "Filler line 1", "UTC", SHIFTS, None),
                                                   Cal(LINE2, "Packaging line 2", "UTC", SHIFTS, None)]
        self.built: list = []
        self.fail = set(fail)

    def calendars(self):
        return list(self.cals)

    def card(self, line_id, now, app_url):
        self.built.append(line_id)
        if line_id in self.fail:
            raise RuntimeError("cockpit source down")
        name = "Filler line 1" if line_id == LINE1 else "Packaging line 2"
        items = td.rank_today([td.Candidate(kind="pm_due", ref="pm1", title="Lube the capper", href="/machines/m/pm",
                                            due_on=now.date())], as_of=now.date())
        link = f"{app_url}/lines/{line_id}"
        d = td.digest(line=name, as_of=now.date(), oee=0.71, target=None, items=items,
                      losses=[{"label": "Bottle jam", "minutes": 40, "dollars": 16667}], link=link)
        return cd.CockpitCard(line_id=line_id, line_name=name, subject=d.subject, text=d.text, link=link)


def owners(**over):
    base = {"owner": recipient(OWNER, "engineer", owned=[LINE1]),
            "tech": recipient(TECH, "maintenance", member=[LINE1]),
            "other": recipient(OTHER, "engineer", owned=[LINE2])}
    base.update(over)
    return list(base.values())


class World:
    def __init__(self, recipients=None, source=None, configs=None):
        self.now = at(0)
        self.repo = MemoryRepo(recipients or owners(), configs if configs is not None else team(),
                               clock=lambda: self.now)
        self.source = source or FakeSource()
        self.sinks = MemorySinks()

    def tick(self, when):
        self.now = when
        t = Tick(tenant_id=TENANT, now=when, repo=self.repo, facts=FakeFacts(), sink_factory=self.sinks,
                 app_url="https://app.example")
        return cd.run_digests(t, self.source)

    def digests(self, **kw):
        return [r for r in self.repo.find(**kw) if (r.data or {}).get("variant") == cd.VARIANT]


# ---- timing (pure) ------------------------------------------------------------------------------------------

def test_first_shift_start_of_the_day():
    cal = Cal(LINE1, "Filler line 1", "UTC", SHIFTS, None)
    assert cd.shift_start_due(cal, at(5, 59)) is None
    assert cd.shift_start_due(cal, at(6, 0)) == (at(6), "2026-12-08", "Early")
    assert cd.shift_start_due(cal, at(7, 59)) == (at(6), "2026-12-08", "Early")
    assert cd.shift_start_due(cal, at(8, 0)) is None                       # past the 2 h catch-up window
    assert cd.shift_start_due(cal, at(14, 5)) is None                      # the Late shift is not the owner's morning


def test_night_shift_first_and_local_time_zone():
    night = [{"name": "Night", "start": "22:00", "end": "06:00"}, {"name": "Day", "start": "06:00", "end": "14:00"}]
    cal = Cal(LINE1, "L", "UTC", night, None)
    # the production day's first shift by clock time is Day 06:00 (Night belongs to the day it starts on, 22:00)
    assert cd.shift_start_due(cal, at(6, 30)) == (at(6), "2026-12-08", "Day")
    berlin = Cal(LINE1, "L", "Europe/Berlin", SHIFTS, None)                 # 06:00 Berlin = 05:00 UTC in December
    assert cd.shift_start_due(berlin, at(5, 10)) == (at(5), "2026-12-08", "Early")


def test_bad_calendar_is_skipped():
    assert cd.shift_start_due(Cal(LINE1, "L", "Mars/Base", SHIFTS, None), at(6)) is None
    assert cd.shift_start_due(Cal(LINE1, "L", "UTC", [{"name": "x"}], None), at(6)) is None


# ---- delivery -----------------------------------------------------------------------------------------------

def test_owner_gets_the_card_at_shift_start_with_a_link_back():
    w = World()
    assert w.tick(at(5, 50)) == {}                                          # before the shift: nothing
    stats = w.tick(at(6, 5))
    mine = w.digests(user_id=OWNER)
    assert {r.channel for r in mine} == {"in_app", "email"}                 # engineer default line_daily channels
    email = next(r for r in mine if r.channel == "email")
    assert email.subject.startswith("Filler line 1: OEE 71.0%") and "1 thing to do today" in email.subject
    assert "Lube the capper" in email.body and f"https://app.example/lines/{LINE1}" in email.body
    assert email.kind == cd.DELIVERY_KIND and email.data["line_id"] == str(LINE1) and email.data["period"] == "2026-12-08"
    assert email.data["link"] == f"https://app.example/lines/{LINE1}"
    assert sorted(m.to for m in w.sinks.by_channel["email"].sent) == ["aaaa@example.com", "eeee@example.com"]
    assert stats["cockpit_digests"] == 2                                     # owner of line 1, owner of line 2


def test_only_owners_not_members():
    w = World()
    w.tick(at(6, 5))
    assert w.digests(user_id=TECH) == []
    assert {r.data["line_id"] for r in w.digests(user_id=OTHER)} == {str(LINE2)}


def test_once_per_day_even_when_ticks_repeat():
    w = World()
    w.tick(at(6, 5))
    w.tick(at(6, 10))
    w.tick(at(7, 30))
    assert len(w.digests(user_id=OWNER, channel="email")) == 1
    w.tick(at(6, 5) + timedelta(days=1))
    assert len(w.digests(user_id=OWNER, channel="email")) == 2


def test_card_is_built_once_per_line_per_tick():
    two = recipient(OWNER, "engineer", owned=[LINE1])
    co = recipient(OTHER, "engineer", owned=[LINE1])
    w = World(recipients=[two, co])
    w.tick(at(6, 5))
    assert w.source.built == [LINE1]
    assert len(w.digests(channel="email")) == 2


def test_preference_off_or_teams_channel():
    off = recipient(OWNER, "engineer", owned=[LINE1], prefs={"line_daily": (False, ("email",), "daily 18:00")})
    w = World(recipients=[off])
    w.tick(at(6, 5))
    assert w.digests() == []
    teams = recipient(OWNER, "engineer", owned=[LINE1], prefs={"line_daily": (True, ("teams",), "daily 18:00")})
    w = World(recipients=[teams])
    w.tick(at(6, 5))
    (row,) = w.digests()
    assert row.channel == "teams" and row.user_id is None
    (msg,) = w.sinks.by_channel["teams"].sent
    assert msg.subject.startswith("Filler line 1") and "/lines/" in msg.text


def test_quiet_hours_hold_email_until_flushed_by_the_schedules():
    q = recipient(OWNER, "engineer", owned=[LINE1], quiet=(time(5), time(7)))
    w = World(recipients=[q])
    w.tick(at(6, 5))
    (held,) = w.digests(channel="email")
    assert held.status == "held"
    # brief 109's regular tick sends held reports once quiet hours are over
    run_tick(Tick(tenant_id=TENANT, now=at(7, 5), repo=w.repo, facts=FakeFacts(), sink_factory=w.sinks,
                  app_url="https://app.example"))
    assert w.digests(channel="email")[0].status == "sent"


def test_a_failing_line_never_blocks_the_others():
    w = World(source=FakeSource(fail={LINE1}))
    stats = w.tick(at(6, 5))
    assert w.digests(user_id=OWNER) == [] and w.digests(user_id=OTHER)
    assert stats["cockpit_digest_errors"] == 1


def test_no_calendar_no_digest():
    w = World(source=FakeSource(cals=[]))
    assert w.tick(at(6, 5)) == {}
    assert w.digests() == []


def test_failed_email_is_recorded_not_raised():
    w = World(configs={})                                                   # no channels configured
    w.tick(at(6, 5))
    email = w.digests(user_id=OWNER, channel="email")[0]
    assert email.status == "failed" and "not configured" in (email.error or "")
    assert w.digests(user_id=OWNER, channel="in_app")[0].status == "sent"


def test_card_text_is_short_with_no_attachments():
    w = World()
    w.tick(at(6, 5))
    email = w.digests(user_id=OWNER, channel="email")[0]
    assert len(email.body.splitlines()) <= 20 and len(email.body) < 2000
    assert "attachment" not in email.data


def test_job_kind_name():
    assert cd.KIND == "send_cockpit_digest"
