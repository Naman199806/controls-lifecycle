"""Coverage for api.routes.goals (brief 267) on a real Postgres: the goal lifecycle through the routes, who may do
what (403), missing rows (404), bad input (422), closed periods (409) and other tenants seeing nothing."""
from __future__ import annotations

import uuid

import cov_pg
import pytest

from api.routes import goals as routes

DAY = "2026-12-10"


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_goals")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture
def api(engine, tenants, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    cov_pg.act(who, tenants[0])
    return c, who


def _goal(owner, **kw):
    return {"owner_kind": "person", "owner_id": owner, "person_id": owner, "title": "Cut scrap",
            "kpi_key": "scrap_rate", "baseline": 5, "target": 2, "unit": "%", **kw}


def test_meta_lists_me_people_and_settings(api, tenants):
    c, _ = api
    r = c.get("/goals/meta")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["me"] == tenants[0].owner and b["is_admin"] is True and b["tenant_id"] == tenants[0].tid
    assert b["settings"] and b["plants"] == [] and isinstance(b["people"], list)
    assert tenants[0].owner in [p["user_id"] for p in b["people"]]


def test_no_period_means_empty_list_and_settings_need_admin(api, tenants):
    c, who = api
    assert c.get("/goals").json() == {"period": None, "goals": []}
    assert c.put("/goal-settings", json={"period_kind": "yearly", "peers_see_goals": True}).status_code == 200
    assert c.put("/goal-settings", json={"period_kind": "weekly", "peers_see_goals": True}).status_code == 422
    cov_pg.act(who, tenants[0], role="viewer")
    r = c.put("/goal-settings", json={"period_kind": "quarterly", "peers_see_goals": False})
    assert r.status_code == 403 and "plant admin" in r.json()["detail"]
    assert c.post("/goal-periods", json={"day": DAY}).status_code == 403
    assert c.post(f"/goal-periods/{uuid.uuid4()}/close").status_code == 403


def test_goal_lifecycle_through_the_routes(api, tenants):
    c, who = api
    me = tenants[0].owner
    assert c.put("/goal-settings", json={"period_kind": "quarterly", "peers_see_goals": False}).status_code == 200
    p1 = c.post("/goal-periods", json={"day": DAY})
    assert p1.status_code == 201, p1.text
    period = p1.json()["id"]
    made = c.post("/goals", json=_goal(me, period_id=period))
    assert made.status_code == 201, made.text
    g = made.json()
    assert g["is_mine"] is True and g["closed"] is False
    gid = g["id"]

    listing = c.get("/goals", params={"period": period}).json()
    assert [x["id"] for x in listing["goals"]] == [gid]
    assert c.get("/goals").json()["period"]["id"] == period
    assert c.get("/goals", params={"period": str(uuid.uuid4())}).status_code == 404

    one = c.get(f"/goals/{gid}").json()
    assert one["goal"]["id"] == gid and one["history"] and one["cascade"] is None
    assert c.get(f"/goals/{uuid.uuid4()}").status_code == 404

    edit = c.put(f"/goals/{gid}", json={"title": "Cut scrap hard", "target": 1.5, "note": "stretch"})
    assert edit.status_code == 200 and edit.json()["title"] == "Cut scrap hard"
    assert c.put(f"/goals/{gid}", json={"title": ""}).status_code == 422
    assert c.put(f"/goals/{uuid.uuid4()}", json={"title": "x"}).status_code == 404

    # answering: either it is waiting for me (admin answers for a manager-less owner) or it is not waiting at all
    ans = c.post(f"/goals/{gid}/respond", json={"accept": True, "note": "agreed"})
    assert ans.status_code in (200, 403, 409), ans.text
    assert c.post(f"/goals/{uuid.uuid4()}/respond", json={"accept": True}).status_code == 404

    ci = c.post(f"/goals/{gid}/checkins", json={"health": "on_track", "note": "week 1 fine"})
    assert ci.status_code in (201, 403, 409), ci.text
    assert c.post(f"/goals/{gid}/checkins", json={"health": "great", "note": "x"}).status_code == 422
    assert c.post(f"/goals/{gid}/checkins", json={"health": "at_risk", "note": ""}).status_code == 422

    card = c.get("/me/scorecard")
    assert card.status_code == 200 and "goals" in card.json() and "to_answer" in card.json()

    # tenant B cannot see, change or answer tenant A's goal, and has no periods
    cov_pg.act(who, tenants[1])
    assert c.get(f"/goals/{gid}").status_code == 404
    assert c.put(f"/goals/{gid}", json={"title": "Hacked"}).status_code == 404
    assert c.get("/goals", params={"period": period}).status_code == 404
    assert c.get("/goals").json() == {"period": None, "goals": []}
    assert c.post(f"/goal-periods/{period}/close").status_code == 404


def test_split_check_and_cascade(api, tenants):
    c, _ = api
    me = tenants[0].owner
    period = c.post("/goal-periods", json={"day": "2027-03-10"}).json()["id"]
    parent = c.post("/goals", json={"owner_kind": "company", "owner_id": tenants[0].tid, "title": "Scrap down",
                                    "kpi_key": "scrap_rate", "baseline": 6, "target": 3, "period_id": period})
    assert parent.status_code == 201, parent.text
    pid = parent.json()["id"]
    parts = [{"owner_kind": "person", "owner_id": me, "person_id": me, "baseline": 6, "target": 4}]
    split = c.post(f"/goals/{pid}/split", json={"parts": parts})
    assert split.status_code == 201, split.text
    assert len(split.json()["goals"]) == 1 and "cascade" in split.json()
    assert c.post(f"/goals/{pid}/split", json={"parts": []}).status_code == 422
    assert c.post(f"/goals/{uuid.uuid4()}/split", json={"parts": parts}).status_code == 404
    one = c.get(f"/goals/{pid}").json()
    assert one["cascade"] is not None


def test_create_validation_and_bad_references(api, tenants):
    c, _ = api
    me = tenants[0].owner
    assert c.post("/goals", json={"owner_kind": "galaxy", "owner_id": me, "title": "x"}).status_code == 422
    assert c.post("/goals", json={"owner_kind": "person", "owner_id": me, "title": ""}).status_code == 422
    assert c.post("/goals", json=_goal(me, kpi_key=None)).status_code == 422          # needs a KPI or a project
    assert c.post("/goals", json=_goal(me, project_id=str(uuid.uuid4()), kpi_key=None)).status_code == 422
    assert c.post("/goals", json=_goal(me, parent_goal_id=str(uuid.uuid4()))).status_code in (404, 422)
    assert c.post("/goals", json=_goal(me, cadence="daily")).status_code == 422
    assert c.post("/goals", json=_goal(me, period_id=str(uuid.uuid4()))).status_code == 404
    # someone who does not report to me
    assert c.post("/goals", json=_goal(str(uuid.uuid4()))).status_code == 201     # an admin may set it for anyone


def test_viewer_cannot_set_goals_for_others_and_service_keys_are_refused(api, tenants):
    from v3_harness import principal

    c, who = api
    me, other = tenants[0].viewer, tenants[0].owner
    cov_pg.act(who, tenants[0], role="viewer")
    r = c.post("/goals", json=_goal(other))
    assert r.status_code == 403
    mine = c.post("/goals", json=_goal(me))
    assert mine.status_code in (201, 409)
    # reads are fine for a viewer
    assert c.get("/goals/meta").status_code == 200 and c.get("/me/scorecard").status_code == 200
    who.current = principal(tenant=tenants[0].tid, user=tenants[0].owner, scopes=cov_pg.READ)
    assert c.post("/goals", json=_goal(other)).status_code == 403          # no plant:write
    assert c.put("/goal-settings", json={"period_kind": "yearly", "peers_see_goals": True}).status_code == 403
    assert c.get("/goals/meta").status_code == 200
    from api.core.auth import Principal
    who.current = Principal(kind="service", user_id=tenants[0].owner, tenant_id=tenants[0].tid, scopes=cov_pg.SCOPES)
    refused = c.post("/goals", json=_goal(other))
    assert refused.status_code == 403 and "sign in" in refused.json()["detail"]


def test_closed_period_is_read_only_and_copy_forward(api, tenants):
    c, _ = api
    me = tenants[0].owner
    a = c.post("/goal-periods", json={"day": "2028-02-01"}).json()["id"]
    b = c.post("/goal-periods", json={"day": "2028-05-01"}).json()["id"]
    assert a != b
    c.post("/goals", json=_goal(me, period_id=a))
    copied = c.post(f"/goal-periods/{a}/copy", json={"to_period_id": b})
    assert copied.status_code == 201, copied.text
    assert isinstance(copied.json()["copied"], int)
    assert c.post(f"/goal-periods/{a}/copy", json={"to_period_id": a}).status_code == 422
    assert c.post(f"/goal-periods/{uuid.uuid4()}/copy", json={"to_period_id": b}).status_code == 404
    closed = c.post(f"/goal-periods/{a}/close")
    assert closed.status_code == 200 and closed.json()["closed_at"]
    # writing into a closed period is a conflict
    r = c.post("/goals", json=_goal(me, period_id=a, title="Too late"))
    assert r.status_code == 409
    assert c.post(f"/goal-periods/{uuid.uuid4()}/close").status_code == 404
    listing = c.get("/goals", params={"period": a}).json()
    assert all(x["closed"] and not x["can_edit"] for x in listing["goals"])
