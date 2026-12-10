"""Weekly pilot check-in routes (brief 147): admin only, the live-pilot list with its status, one page per pilot
week, and the plain text to paste. In-memory record reader; no database, no network, no LLM."""
from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from api.routes import pilot_week as routes
from pilot_week_fake import FakePilotWeeks, at, crit, daily_stops, some_answers
from v3_harness import make_client, principal

START = date(2027, 1, 4)
TODAY = date(2027, 1, 15)          # pilot day 12, week 2
ADMIN = principal(scopes=frozenset({"admin"}))
PLANT_USER = principal(scopes=frozenset({"plant:read", "plant:write", "review:write", "ai:use"}))


@pytest.fixture
def env(monkeypatch):
    fake = FakePilotWeeks()
    monkeypatch.setattr(routes, "_source", lambda: fake)
    monkeypatch.setattr(routes, "admin_session", fake.session)
    monkeypatch.setattr(routes, "impact_for", lambda *a, **k: None)   # rules.impact covered by its own tests
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_pilot_week_today] = lambda: TODAY
    who.current = ADMIN
    return c, who, fake


def on_track(fake: FakePilotWeeks, **kw):
    return fake.add(plant="Plant North", line="Filler line 3", start=START,
                    criteria=[crit("mttr_repeat_faults", 20, (at(START, 5), 9.0), (at(START, 11), 15.0))],
                    stops=daily_stops(START, 8, 12),
                    answers=some_answers(START, 3, 4, "right") + some_answers(START, 10, 4, "right", prefix="b"), **kw)


def stalled(fake: FakePilotWeeks, **kw):
    return fake.add(plant="Plant South", line="Bottling line 1", start=START,
                    criteria=[crit("mttr_repeat_faults", 20), crit("line_live_hours", 8)], **kw)


def test_only_platform_admins(env):
    c, who, fake = env
    p = on_track(fake)
    who.current = PLANT_USER
    for path in ("/admin/pilots", f"/admin/pilots/{p.plan_id}", f"/admin/pilots/{p.plan_id}/text"):
        assert c.get(path).status_code == 403, path


def test_list_shows_every_live_pilot_with_its_week_and_status(env):
    c, _, fake = env
    a, b = on_track(fake), stalled(fake)
    r = c.get("/admin/pilots")
    assert r.status_code == 200, r.text
    items = {i["plan_id"]: i for i in r.json()["items"]}
    assert items[str(a.plan_id)]["status"] == "green" and items[str(a.plan_id)]["week"] == 2
    assert items[str(a.plan_id)]["weeks_total"] == 5 and items[str(a.plan_id)]["pilot_day"] == 12
    sb = items[str(b.plan_id)]
    assert sb["status"] == "red" and sb["to_raise"] == 3 and sb["plant"] == "Plant South"
    assert sb["status_reason"].startswith("Off track:")


def test_list_is_cursor_paged(env):
    c, _, fake = env
    ids = sorted((on_track(fake).plan_id for _ in range(3)))
    first = c.get("/admin/pilots", params={"limit": 2}).json()
    assert [i["plan_id"] for i in first["items"]] == [str(x) for x in ids[:2]] and first["next_cursor"] == str(ids[1])
    rest = c.get("/admin/pilots", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert [i["plan_id"] for i in rest["items"]] == [str(ids[2])] and rest["next_cursor"] is None
    assert c.get("/admin/pilots", params={"cursor": "nope"}).status_code == 422


def test_one_page_for_this_week(env):
    c, _, fake = env
    p = stalled(fake, stops=daily_stops(START, 8, 9, ai=0),
                answers=some_answers(START, 9, 2, "wrong") + some_answers(START, 10, 1, "right", prefix="ok"))
    r = c.get(f"/admin/pilots/{p.plan_id}")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["week"] == 2 and j["window"] == {"week": 2, "start": "2027-01-11", "end": "2027-01-17"}
    assert j["is_current"] and j["as_of"] == "2027-01-15"
    assert [x["state"] for x in j["criteria"]] == ["off_track", "off_track"]
    assert j["stops"]["logged"] == 2 and j["stops"]["handled_with_racklore"] == 1   # an answer on M1 during day 9
    assert (j["answers"]["rejected"], j["answers"]["confirmed"]) == (2, 1)
    assert j["impact"] is None and j["status"] == "red"
    assert [g["message"] for g in j["gaps"]] == ["No stop log since Tuesday 12 Jan (3 days)."]
    assert len(j["to_raise"]) == 3 and all(f["ref"] for f in j["flags"])
    assert {f["rule"] for f in j["flags"]} == {"criterion_off_track", "data_gap", "rejected_answers"}


def test_an_earlier_week_and_a_week_outside_the_pilot(env):
    c, _, fake = env
    p = on_track(fake)
    w1 = c.get(f"/admin/pilots/{p.plan_id}", params={"week": 1}).json()
    assert w1["week"] == 1 and not w1["is_current"] and w1["as_of"] == "2027-01-10"
    assert c.get(f"/admin/pilots/{p.plan_id}", params={"week": 6}).status_code == 422


def test_unknown_pilot_is_404(env):
    c, *_ = env
    assert c.get(f"/admin/pilots/{uuid4()}").status_code == 404


def test_plain_text_to_paste(env):
    c, _, fake = env
    p = on_track(fake)
    r = c.get(f"/admin/pilots/{p.plan_id}/text")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    t = r.text
    assert t.startswith("Plant North - Filler line 3: pilot week 2 of 5")
    assert "status GREEN" in t and "To raise on the call:" in t and "5 logged, 5 handled with Racklore" in t


def test_impact_from_rules_impact_when_installed():
    """With brief 140's rule installed, the page carries its numbers and comparability notes; until then, None."""
    try:
        from rules import impact  # noqa: F401
    except ImportError:
        assert routes.impact_for(START, TODAY, []) is None
        return
    im = routes.impact_for(START, TODAY, daily_stops(START, 1, 12))
    assert im is not None and im.status == "too_few_stops" and im.headline
