"""E2E (brief 147): the founder prepares the weekly call with each pilot plant from one page.

Two live pilots -> /admin/pilots lists both with their week and a red / amber / green status -> the founder opens the
stalled one: its criteria are off track, the stop log went quiet on a named day, rejected answers point at the answer
-> "things to raise" are at most three, each with the record behind it -> the plain text to paste says the same ->
a plant user cannot see any of it. The week moves on as the clock does: the same pilot one week later is read for
that week. Runs on an in-memory record reader (services/api/tests). No network, no LLM, nothing sent.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

START = date(2027, 1, 4)


@pytest.fixture
def env(monkeypatch):
    from api.routes import pilot_week
    from pilot_week_fake import FakePilotWeeks
    from v3_harness import make_client, principal

    fake = FakePilotWeeks()
    monkeypatch.setattr(pilot_week, "_source", lambda: fake)
    monkeypatch.setattr(pilot_week, "admin_session", fake.session)
    clock = {"today": date(2027, 1, 15)}
    c, who = make_client(pilot_week.router)
    c.app.dependency_overrides[pilot_week.get_pilot_week_today] = lambda: clock["today"]
    who.current = principal(scopes=frozenset({"admin"}))
    return c, who, fake, clock, principal


def test_weekly_call_prep(env):
    from pilot_week_fake import at, crit, daily_stops, some_answers

    c, who, fake, clock, principal = env
    good = fake.add(plant="Plant North", line="Filler line 3", start=START,
                    criteria=[crit("mttr_repeat_faults", 20, (at(START, 5), 9.0), (at(START, 11), 15.0),
                                    (at(START, 17), 18.0)),
                              crit("line_live_hours", 8, (at(START, 2), 6.0))],
                    stops=daily_stops(START, 1, 30),
                    answers=[a for d in range(1, 31) for a in some_answers(START, d, 2, "right", prefix=f"g{d}")])
    bad = fake.add(plant="Plant South", line="Bottling line 1", start=START,
                   criteria=[crit("mttr_repeat_faults", 20, (at(START, 4), 10.0), (at(START, 10), 8.0)),
                             crit("stop_hours_avoided", 4)],
                   stops=daily_stops(START, 1, 9, ai=0),
                   answers=some_answers(START, 3, 6, "right") + some_answers(START, 9, 2, "wrong", prefix="w"))

    listed = {i["plan_id"]: i for i in c.get("/admin/pilots").json()["items"]}
    assert listed[str(good.plan_id)]["status"] == "green" and listed[str(bad.plan_id)]["status"] == "red"
    assert all(i["week"] == 2 for i in listed.values())

    page = c.get(f"/admin/pilots/{bad.plan_id}").json()
    assert [x["state"] for x in page["criteria"]] == ["off_track", "off_track"]
    assert page["criteria"][0]["previous"] == 10.0 and page["criteria"][0]["value"] == 8.0
    assert "No stop log since Tuesday 12 Jan (3 days)." in [g["message"] for g in page["gaps"]]
    raise_ = page["to_raise"]
    assert len(raise_) == 3 and [f["rule"] for f in raise_[:2]] == ["criterion_off_track", "criterion_off_track"]
    assert all(f["ref"].split(":")[0] in {"criterion", "incident", "answer", "line", "plan"} for f in page["flags"])
    rejected = [f for f in page["flags"] if f["rule"] == "rejected_answers"][0]
    assert rejected["ref"] == "answer:w-9-1"

    text = c.get(f"/admin/pilots/{bad.plan_id}/text").text
    assert "Plant South - Bottling line 1: pilot week 2 of 5" in text and "status RED" in text
    for f in raise_:
        assert f["message"] in text

    clock["today"] = date(2027, 1, 22)
    later = c.get(f"/admin/pilots/{good.plan_id}").json()
    assert later["week"] == 3 and later["status"] == "green" and later["stops"]["logged"] == 5   # days 15 to 19 so far

    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    assert c.get("/admin/pilots").status_code == 403
    assert c.get(f"/admin/pilots/{bad.plan_id}/text").status_code == 403
