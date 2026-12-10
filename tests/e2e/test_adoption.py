"""E2E (brief 148): are the techs on a pilot line using Racklore when it stops?

Plant and line through the plants API -> two weeks of synthetic history on the line: stops from the plant's stop log,
uses on every channel (app troubleshooting, an answer confirmed, a fix logged from the floor tablet, a voice question
on a phone, Slack questions that failed) and the line list -> the team view: stops handled with Racklore, by shift and
channel, median minutes to first use, and nudges that each say what to try and cite their records -> the techs start
using it on the night shift and the "no use" nudge goes away -> the line owner opens the coaching view (by name, never
ranked); a plain member is refused it -> the weekly check-in (brief 147) counts "handled with Racklore" through the same
rules function and gets the same number. Runs on in-memory store stand-ins (services/api/tests) and the real
rules.adoption. No network, no LLM.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
NOW = datetime(2027, 1, 18, 0, 0, tzinfo=timezone.utc)


def ago(days: int, hh: int, mm: int = 0) -> datetime:
    return (NOW - timedelta(days=days)).replace(hour=hh, minute=mm)


@pytest.fixture
def env(monkeypatch):
    import store

    from adoption_fake import FakeAdoption
    from api.routes import adoption, plants
    from v3_harness import TENANT_A, USER_A, install_fake_store, make_client, principal

    install_fake_store(monkeypatch)
    fake = FakeAdoption()
    monkeypatch.setattr(store, "adoption", fake, raising=False)
    c, who = make_client(plants.router, adoption.router)
    c.app.dependency_overrides[adoption.get_adoption_now] = lambda: NOW
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    pid = c.post("/plants", json={"name": "Synthetic Bottling Co"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Bottling line 3"}).json()["id"]
    return c, who, fake.line(TENANT_A, lid), lid, USER_A


def test_adoption_from_stop_to_coaching_and_the_check_in(env):
    from adoption_fake import member, stop, use

    from rules import adoption as rules_adoption

    c, who, line, lid, owner = env
    line.calendar_tz, line.calendar_shifts = "UTC", [{"name": "Day", "start": "06:00", "end": "18:00"},
                                                     {"name": "Night", "start": "18:00", "end": "06:00"}]
    line.members += [member("u-ana", "Ana Tech", "maintenance", ago(30, 8)),
                     member("u-bob", "Bob Tech", "maintenance", ago(30, 8)),
                     member("u-cy", "Cy Op", "operator", ago(30, 8))]
    line.coaches.add(owner)
    # Day shift: techs use it. Night shift: three stops, nobody opens Racklore. Slack is installed but not mapped.
    line.stops += [stop(1, ago(10, 9), "filler"), stop(2, ago(9, 10), "capper"), stop(3, ago(8, 11), "filler"),
                   stop(4, ago(7, 22), "filler"), stop(5, ago(6, 23), "capper"), stop(6, ago(5, 21), "filler")]
    line.uses += [use("t1", ago(10, 9, 3), machine="filler"), use("r1", ago(10, 9, 9), kind="answer_rated", machine="filler"),
                  use("v1", ago(9, 10, 5), user="u-bob", channel="phone", machine="capper"),
                  use("f1", ago(9, 10, 30), user="u-bob", channel="floor", kind="fix_logged", machine="capper"),
                  use("t2", ago(8, 11, 1), machine=None),
                  use("s1", ago(6, 23, 2), user=None, channel="chat", machine="capper", ok=False),
                  use("s2", ago(5, 21, 4), user=None, channel="chat", machine="filler", ok=False)]

    team = c.get(f"/lines/{lid}/adoption").json()
    assert team["view"] == "team" and team["people"] is None
    assert (team["handled"]["stops"], team["handled"]["handled"]) == (6, 3)
    assert team["median_minutes"] == 3.0                                 # 3, 5 and 1 minutes
    assert [(x["key"], x["handled"]) for x in team["by_shift"]] == [("Day", 3), ("Night", 0)]
    nudges = {n["rule"]: n for n in team["nudges"]}
    assert nudges["shift_no_use"]["refs"] == ["downtime:4", "downtime:5", "downtime:6"]
    assert [t["key"] for t in nudges["shift_no_use"]["try_this"]] == ["show_qr", "add_chat_channel", "walkthrough"]
    assert nudges["channel_failing"]["refs"] == ["chat:s1", "chat:s2"]
    assert "1 person" in nudges["never_used"]["title"] and "Cy" not in nudges["never_used"]["title"]

    # The night shift starts using it (QR code at the line): the streak is broken, the nudge goes away.
    line.stops.append(stop(7, ago(3, 22), "filler"))
    line.uses.append(use("q1", ago(3, 22, 2), user="u-ana", channel="floor", machine="filler"))
    team = c.get(f"/lines/{lid}/adoption").json()
    assert "shift_no_use" not in {n["rule"] for n in team["nudges"]}
    assert team["handled"]["handled"] == 4

    # The line owner coaches; names in alphabetical order, never a rank.
    coach = c.get(f"/lines/{lid}/adoption", params={"view": "coaching"}).json()
    assert [p["display_name"] for p in coach["people"]] == ["Ana Tech", "Bob Tech", "Cy Op"]
    assert [n["title"] for n in coach["nudges"] if n["rule"] == "never_used"] == ["Cy Op has not used Racklore yet"]
    line.coaches.clear()
    assert c.get(f"/lines/{lid}/adoption", params={"view": "coaching"}).status_code == 403

    # Brief 147's weekly check-in counts "handled with Racklore" with the same function: same number.
    week_start = NOW - timedelta(days=7)
    week_stops = [rules_adoption.StopIn(id=s.id, started_at=s.started_at, ended_at=s.ended_at, machine_id=s.machine_id)
                  for s in line.stops if s.started_at >= week_start]
    week_uses = [rules_adoption.UseIn(id=u.id, at=u.at, kind=u.kind, channel=u.channel, user_key=u.user_id,
                                      machine_id=u.machine_id, ok=u.ok) for u in line.uses]
    check_in = rules_adoption.handled_with_racklore(week_stops, week_uses)
    page = c.get(f"/lines/{lid}/adoption", params={"days": 7}).json()
    assert (check_in.stops, check_in.handled) == (page["handled"]["stops"], page["handled"]["handled"]) == (4, 1)
