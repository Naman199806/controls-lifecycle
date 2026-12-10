"""Adoption routes (brief 148) on an in-memory store.adoption stand-in. The signals and nudges are the real
rules.adoption. Synthetic stop and usage histories only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

NOW = datetime(2027, 1, 11, 0, 0, tzinfo=timezone.utc)      # Monday; the default window is the 30 days before


def at(days_ago: float, hh: int = 8, mm: int = 0) -> datetime:
    d = NOW - timedelta(days=days_ago)
    return d.replace(hour=hh, minute=mm)


@pytest.fixture
def env(monkeypatch):
    import store

    from adoption_fake import FakeAdoption
    from api.routes import adoption as routes
    from v3_harness import TENANT_A, USER_A, install_fake_store, make_client, principal

    install_fake_store(monkeypatch)
    fake = FakeAdoption()
    monkeypatch.setattr(store, "adoption", fake, raising=False)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_adoption_now] = lambda: NOW
    who.current = principal(scopes=frozenset({"plant:read"}))
    line_id = str(uuid4())
    return c, who, fake, fake.line(TENANT_A, line_id), line_id, USER_A


def seeded(line, user_a):
    from adoption_fake import member, stop, use
    line.calendar_tz = "UTC"
    line.calendar_shifts = [{"name": "Day", "start": "06:00", "end": "18:00"},
                            {"name": "Night", "start": "18:00", "end": "06:00"}]
    line.stops += [stop(1, at(6)), stop(2, at(5)), stop(3, at(4)),                # Day: one handled, then ...
                   stop(4, at(3, 20)), stop(5, at(2, 20)), stop(6, at(1, 20))]     # Night: three in a row, no use
    line.uses += [use("a1", at(6, 8, 4)), use("p1", at(6, 8, 6), user="u-bob", channel="phone"),
                  use("r1", at(6, 8, 9), kind="answer_rated"),
                  use("f1", at(5, 8, 12), user="u-bob", channel="floor", kind="fix_logged"),
                  use("c1", at(4, 9), user=None, channel="chat", ok=False),
                  use("c2", at(4, 10), user=None, channel="chat", ok=False)]
    line.members += [member("u-ana", "Ana Tech", "maintenance", at(40)), member("u-bob", "Bob Tech", "maintenance", at(40)),
                     member("u-cy", "Cy Op", "operator", at(40))]
    line.chat_channel = True
    line.coaches.add(user_a)


def test_team_view_by_default(env):
    c, _, _, line, lid, user_a = env
    seeded(line, user_a)
    r = c.get(f"/lines/{lid}/adoption")
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["view"], b["coaching_available"], b["people"]) == ("team", True, None)
    assert b["handled"]["stops"] == 6 and b["handled"]["handled"] == 2 and b["handled"]["share"] == 0.333
    assert b["median_minutes"] == 8.0                                   # 4 and 12 minutes
    assert [(x["key"], x["stops"], x["handled"]) for x in b["by_shift"]] == [("Day", 3, 2), ("Night", 3, 0)]
    ch = {x["channel"]: x for x in b["by_channel"]}
    assert (ch["app"]["uses"], ch["phone"]["uses"], ch["floor"]["uses"], ch["chat"]["failures"]) == (2, 1, 1, 2)
    assert {x["kind"]: x["uses"] for x in b["kinds"]} == {"troubleshoot": 2, "answer_rated": 1, "fix_logged": 1}
    roles = {x["role"]: x for x in b["by_role"]}
    assert (roles["maintenance"]["members"], roles["maintenance"]["active"], roles["operator"]["active"]) == (2, 2, 0)
    rules = {n["rule"]: n for n in b["nudges"]}
    assert rules["shift_no_use"]["refs"] == ["downtime:4", "downtime:5", "downtime:6"]
    assert "Night" in rules["shift_no_use"]["title"]
    assert rules["channel_failing"]["refs"] == ["chat:c1", "chat:c2"]
    assert rules["never_used"]["audience"] == "team" and "Cy" not in rules["never_used"]["title"]
    assert all(n["source"].startswith("Adoption rules") and n["try_this"] for n in b["nudges"])
    assert b["has_shift_calendar"] is True and b["has_chat_channel"] is True
    assert "u-ana" not in r.text                                         # no person ids in the team view


def test_coaching_view_for_a_coach_lists_people_by_name(env):
    c, _, _, line, lid, user_a = env
    seeded(line, user_a)
    b = c.get(f"/lines/{lid}/adoption", params={"view": "coaching"}).json()
    assert b["view"] == "coaching"
    assert [(p["display_name"], p["uses"], p["stops_helped"]) for p in b["people"]] == [
        ("Ana Tech", 2, 1), ("Bob Tech", 2, 2), ("Cy Op", 0, 0)]
    named = [n for n in b["nudges"] if n["rule"] == "never_used"]
    assert [n["title"] for n in named] == ["Cy Op has not used Racklore yet"] and named[0]["audience"] == "coach"
    assert "user_key" not in b["people"][0] and "rank" not in b["people"][0]


def test_coaching_view_is_refused_for_anyone_else(env):
    c, who, _, line, lid, user_a = env
    seeded(line, user_a)
    line.coaches.clear()
    r = c.get(f"/lines/{lid}/adoption", params={"view": "coaching"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
    b = c.get(f"/lines/{lid}/adoption").json()
    assert b["coaching_available"] is False and b["people"] is None


def test_days_window_is_bounded(env):
    c, _, _, line, lid, user_a = env
    seeded(line, user_a)
    b = c.get(f"/lines/{lid}/adoption", params={"days": 5}).json()
    assert b["days"] == 5 and b["handled"]["stops"] == 5                 # the stops started in the last 5 days
    assert c.get(f"/lines/{lid}/adoption", params={"days": 0}).status_code == 422
    assert c.get(f"/lines/{lid}/adoption", params={"days": 93}).status_code == 422


def test_an_empty_line_gives_zeros_and_no_nudges(env):
    c, _, _, _, lid, _ = env
    b = c.get(f"/lines/{lid}/adoption").json()
    assert b["handled"] == {"stops": 0, "handled": 0, "share": None, "handled_ids": [], "unhandled_ids": []}
    assert b["median_minutes"] is None and b["nudges"] == [] and b["has_shift_calendar"] is False


def test_another_tenants_line_is_not_found(env):
    c, who, _, line, lid, user_a = env
    seeded(line, user_a)
    from v3_harness import TENANT_B, USER_B, principal
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=frozenset({"plant:read"}))
    assert c.get(f"/lines/{lid}/adoption").status_code == 404


def test_a_broken_calendar_falls_back_to_no_shift(env):
    c, _, _, line, lid, user_a = env
    seeded(line, user_a)
    line.calendar_shifts = [{"name": "Day", "start": "6am", "end": "18:00"}]
    b = c.get(f"/lines/{lid}/adoption").json()
    assert b["has_shift_calendar"] is False and [x["key"] for x in b["by_shift"]] == ["No shift"]
