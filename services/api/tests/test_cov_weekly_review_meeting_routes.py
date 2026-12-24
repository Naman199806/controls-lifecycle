"""Coverage for api.routes.weekly_review_meeting (brief 267) on a real Postgres: open, attend, start, add items,
actions that become tickets, carried actions, summary, send once, close. 403 owner-only and missing permission,
404 unknown meeting, 409 not closed, 422 bad input and another tenant sees nothing."""
from __future__ import annotations

import uuid

import cov_pg
import pytest

from api.routes import weekly_review_meeting as routes


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_wrm")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture(scope="module")
def sites(engine, tenants):
    return {"a": cov_pg.plant_line(engine, tenants[0], "Review plant", "Review line"),
            "b": cov_pg.plant_line(engine, tenants[1], "Other plant", "Other line")}


@pytest.fixture
def api(engine, tenants, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    cov_pg.act(who, tenants[0])
    return c, who


def _open(c, sites, **kw):
    r = c.post("/review-meetings", json={"scope_kind": "line", "scope_ref": sites["a"][1], "author_name": "Dana", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_open_is_idempotent_and_find_returns_it(api, sites):
    c, _ = api
    m = _open(c, sites, week="2026-11-04")
    assert m["created"] is True and m["is_owner"] is True and m["status"] != "closed"
    assert m["week_start"] == "2026-11-02" and m["items"] is not None and isinstance(m["quiet"], list)
    again = _open(c, sites, week="2026-11-06")
    assert again["id"] == m["id"] and again["created"] is False
    got = c.get(f"/review-meetings/{m['id']}")
    assert got.status_code == 200 and got.json()["id"] == m["id"]
    found = c.get("/review-meetings", params={"scope_kind": "line", "scope_ref": sites["a"][1], "week": "2026-11-03"})
    assert found.status_code == 200 and found.json()["id"] == m["id"]
    none = c.get("/review-meetings", params={"scope_kind": "line", "scope_ref": sites["a"][1], "week": "2020-01-01"})
    assert none.status_code == 404


def test_open_other_scopes_and_unknown_scope(api, sites):
    c, _ = api
    plant = c.post("/review-meetings", json={"scope_kind": "plant", "scope_ref": sites["a"][0], "week": "2026-11-04",
                                             "plant_id": sites["a"][0]})
    assert plant.status_code == 200, plant.text
    dept = c.post("/review-meetings", json={"scope_kind": "department", "scope_ref": "quality", "week": "2026-11-04",
                                            "plant_id": sites["a"][0]})
    assert dept.status_code in (200, 404, 422), dept.text
    assert c.post("/review-meetings", json={"scope_kind": "line", "scope_ref": str(uuid.uuid4())}).status_code == 404
    assert c.post("/review-meetings", json={"scope_kind": "galaxy", "scope_ref": "x"}).status_code == 422
    assert c.post("/review-meetings", json={"scope_kind": "line", "scope_ref": ""}).status_code == 422


def test_full_meeting_flow(api, sites, tenants):
    c, who = api
    owner = tenants[0].owner
    m = _open(c, sites, week="2026-10-07")
    mid = m["id"]
    att = c.put(f"/review-meetings/{mid}/attendance", json={"people": [{"id": owner, "name": "Dana"}, {"name": "Guest"}]})
    assert att.status_code == 200 and len(att.json()["attendees"]) == 2
    assert c.put(f"/review-meetings/{mid}/attendance", json={"people": [{"name": ""}]}).status_code == 422
    started = c.post(f"/review-meetings/{mid}/start")
    assert started.status_code == 200 and started.json()["started_at"]

    item = c.post(f"/review-meetings/{mid}/items", json={"title": "Safety moment", "planned_seconds": 60})
    assert item.status_code == 200, item.text
    iid = item.json()["id"]
    assert item.json()["added_by_owner"] is True
    assert c.post(f"/review-meetings/{mid}/items", json={"title": "", "planned_seconds": 60}).status_code == 422
    second = c.post(f"/review-meetings/{mid}/items", json={"title": "Second"}).json()["id"]
    ordered = c.put(f"/review-meetings/{mid}/order", json={"item_ids": [second, iid]})
    assert ordered.status_code == 200, ordered.text
    assert [i["id"] for i in ordered.json()][:2] == [second, iid]
    patched = c.patch(f"/review-meetings/{mid}/items/{iid}", json={"notes": "all good", "spent_seconds": 45, "title": "Safety"})
    assert patched.status_code == 200 and patched.json()["notes"] == "all good" and patched.json()["title"] == "Safety"
    assert c.patch(f"/review-meetings/{mid}/items/{iid}", json={"spent_seconds": -1}).status_code == 422
    assert c.patch(f"/review-meetings/{mid}/items/{uuid.uuid4()}", json={"notes": "x"}).status_code == 404

    decision = c.post(f"/review-meetings/{mid}/actions", json={"kind": "decision", "text": "Run line 2 on nights", "item_id": iid})
    assert decision.status_code == 200, decision.text
    assert decision.json()["kind"] == "decision" and decision.json()["ticket_id"] is None
    action = c.post(f"/review-meetings/{mid}/actions", json={
        "kind": "action", "text": "Replace the guard switch", "item_id": iid, "owner": {"id": owner, "name": "Dana"},
        "due_on": "2099-01-15", "author_name": "Dana"})
    assert action.status_code == 200, action.text
    assert action.json()["ticket_id"] and action.json()["owner_name"] == "Dana"
    aid = action.json()["id"]
    # rule failures answer 422 with the meeting's own code
    no_owner = c.post(f"/review-meetings/{mid}/actions", json={"kind": "action", "text": "Do a thing"})
    assert no_owner.status_code == 422 and no_owner.headers["x-error-code"] == "REVIEW_ACTION_OWNER_REQUIRED"
    empty = c.post(f"/review-meetings/{mid}/actions", json={"kind": "decision", "text": "  "})
    assert empty.status_code == 422
    assert c.post(f"/review-meetings/{uuid.uuid4()}/actions", json={"kind": "decision", "text": "x"}).status_code == 404

    # closing a carried item: bad outcome, missing reason, unknown action
    assert c.post(f"/review-meetings/{mid}/carried/{aid}", json={"outcome": "late", "reason": ""}).status_code == 422
    assert c.post(f"/review-meetings/{mid}/carried/{aid}", json={"outcome": "maybe"}).status_code == 422
    done = c.post(f"/review-meetings/{mid}/carried/{aid}", json={"outcome": "done"})
    assert done.status_code == 200 and done.json()["outcome"] == "done"
    assert c.post(f"/review-meetings/{mid}/carried/{uuid.uuid4()}", json={"outcome": "done"}).status_code == 404

    # summary: not final, cannot be sent before close
    summ = c.get(f"/review-meetings/{mid}/summary")
    assert summ.status_code == 200 and summ.json()["final"] is False and summ.json()["text"]
    early = c.post(f"/review-meetings/{mid}/summary/send")
    assert early.status_code == 409 and early.headers["x-error-code"] == "REVIEW_MEETING_NOT_CLOSED"

    closed = c.post(f"/review-meetings/{mid}/close")
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    assert c.get(f"/review-meetings/{mid}/summary").json()["final"] is True
    sent = c.post(f"/review-meetings/{mid}/summary/send")
    assert sent.status_code == 200 and sent.json()["sent"] is True and sent.json()["sent_at"]
    twice = c.post(f"/review-meetings/{mid}/summary/send")
    assert twice.status_code == 200 and twice.json()["sent"] is False

    # another tenant sees none of this
    cov_pg.act(who, tenants[1])
    for method, path in (("get", f"/review-meetings/{mid}"), ("get", f"/review-meetings/{mid}/summary"),
                         ("post", f"/review-meetings/{mid}/start"), ("post", f"/review-meetings/{mid}/close"),
                         ("post", f"/review-meetings/{mid}/summary/send")):
        assert getattr(c, method)(path).status_code == 404, path
    assert c.put(f"/review-meetings/{mid}/attendance", json={"people": []}).status_code == 404
    assert c.post(f"/review-meetings/{mid}/items", json={"title": "Intruder"}).status_code == 404


def test_only_the_owner_changes_the_agenda(api, sites, tenants):
    c, who = api
    mid = _open(c, sites, week="2026-09-02")["id"]
    iid = c.post(f"/review-meetings/{mid}/items", json={"title": "Mine"}).json()["id"]
    # a second person in the same tenant (the viewer) is not the owner
    cov_pg.act(who, tenants[0], role="viewer")
    got = c.get(f"/review-meetings/{mid}").json()
    assert got["is_owner"] is False
    add = c.post(f"/review-meetings/{mid}/items", json={"title": "Not yours"})
    assert add.status_code == 403 and add.headers["x-error-code"] == "REVIEW_MEETING_OWNER_ONLY"
    assert c.put(f"/review-meetings/{mid}/order", json={"item_ids": [iid]}).status_code == 403
    hide = c.patch(f"/review-meetings/{mid}/items/{iid}", json={"hidden": True})
    assert hide.status_code == 403
    # anyone in the meeting may write notes
    notes = c.patch(f"/review-meetings/{mid}/items/{iid}", json={"notes": "I was there"})
    assert notes.status_code == 200


def test_scope_missing_means_403(api, sites, tenants):
    c, who = api
    cov_pg.act(who, tenants[0], scopes=cov_pg.READ)
    assert c.post("/review-meetings", json={"scope_kind": "line", "scope_ref": sites["a"][1]}).status_code == 403
    assert c.post(f"/review-meetings/{uuid.uuid4()}/start").status_code == 403
    assert c.post(f"/review-meetings/{uuid.uuid4()}/actions", json={"kind": "decision", "text": "x"}).status_code == 403
    assert c.get(f"/review-meetings/{uuid.uuid4()}").status_code == 404
    cov_pg.act(who, tenants[0], scopes=frozenset())
    assert c.get(f"/review-meetings/{uuid.uuid4()}").status_code == 403
    assert c.get("/review-meetings", params={"scope_kind": "line", "scope_ref": "x"}).status_code == 403


def test_a_company_viewer_records_nothing(api, sites, tenants):
    c, who = api
    mid = _open(c, sites, week="2026-08-05")["id"]
    cov_pg.act(who, tenants[0], role="viewer")
    r = c.post(f"/review-meetings/{mid}/actions", json={"kind": "decision", "text": "Sneaky"})
    assert r.status_code == 403                                        # brief 328: a viewer passes no matrix action
