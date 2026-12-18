"""Coverage for api.routes.project_health (brief 267): health list, weekly update read/edit/post, errors."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace as N

import store
from rules import project_health as H

from api.routes import project_health as ph
from api.routes import projects
from cov267_api_helpers import READ, WRITE, client_for, install_session, principal, repo
from v3_harness import TENANT_B, USER_B

NOW = datetime(2026, 12, 8, 9, tzinfo=timezone.utc)
PID = uuid.uuid4()


def _client(monkeypatch, scopes=WRITE):
    install_session(monkeypatch)
    c, who = client_for(ph.router, scopes=scopes)
    c.app.dependency_overrides[projects.get_projects_now] = lambda: NOW
    return c, who


def _facts(movement=None, ms=()):
    return {"inputs": dict(status="in_progress", start=date(2026, 11, 1), due=date(2026, 12, 20), milestones=list(ms),
                           tickets=[], kpi=None, last_update=date(2026, 12, 7)), "movement": movement}


def _update(**kw):
    d = dict(week_start=date(2026, 12, 7), health="on_track", body="All good", edited=False, posted_at=None)
    d.update(kw)
    return N(**d)


def test_health_list_with_milestone_and_kpi(monkeypatch):
    c, _ = _client(monkeypatch)
    ms = [H.MilestoneFact("m1", "Done one", date(2026, 12, 1), date(2026, 12, 1)),
          H.MilestoneFact("m2", "Commission", date(2026, 12, 15), None)]
    other = uuid.uuid4()
    r = repo(monkeypatch, "project_health", facts={
        PID: _facts({"label": "OEE", "unit": "%", "previous": 60.0, "latest": 65.0}, ms),
        other: {"inputs": {**_facts()["inputs"], "status": "done"}, "movement": None}})
    body = c.get("/project-health", params=[("ids", str(PID)), ("ids", str(other))]).json()
    by = {i["project_id"]: i for i in body["items"]}
    assert by[str(PID)]["next_milestone"] == {"title": "Commission", "due_date": "2026-12-15"}
    assert by[str(PID)]["kpi"]["latest"] == 65.0 and by[str(PID)]["health"] == "on_track"
    assert by[str(other)]["health"] is None and by[str(other)]["kpi"] is None
    assert by[str(other)]["next_milestone"] is None
    assert r.facts.call_args.args[1] == [PID, other]


def test_health_needs_read_scope_and_validates_ids(monkeypatch):
    c, who = _client(monkeypatch, scopes=frozenset())
    repo(monkeypatch, "project_health", facts={})
    c.app.dependency_overrides.clear()          # use the real scope check
    assert c.get("/project-health").status_code in (401, 403)
    c2, _ = _client(monkeypatch)
    assert c2.get("/project-health", params={"ids": "nope"}).status_code == 422
    assert c2.get("/project-health").json() == {"items": []}


def test_weekly_update_writer_gets_a_draft_reader_gets_the_stored_one(monkeypatch):
    c, who = _client(monkeypatch)
    install_session(monkeypatch)
    projects_repo = repo(monkeypatch, "projects", get=N(id=PID))
    r = repo(monkeypatch, "project_health", ensure_draft=_update(), get_update=None,
             week_of=date(2026, 12, 7))
    got = c.get(f"/projects/{PID}/weekly-update").json()
    assert got["update"]["body"] == "All good" and r.ensure_draft.called and not r.get_update.called
    who.current = principal(scopes=READ)
    assert c.get(f"/projects/{PID}/weekly-update").json() == {"update": None}
    r.get_update.assert_called_once()
    projects_repo.get.assert_called()


def test_weekly_update_404_for_another_tenants_project(monkeypatch):
    c, who = _client(monkeypatch)
    repo(monkeypatch, "projects", get=store.StoreNotFound("project not found"))
    repo(monkeypatch, "project_health", ensure_draft=_update())
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/projects/{PID}/weekly-update").status_code == 404


def test_edit_and_post_update(monkeypatch):
    c, who = _client(monkeypatch)
    r = repo(monkeypatch, "project_health", edit_draft=_update(edited=True, body="Edited"),
             post_draft=_update(posted_at=NOW))
    ok = {"week_start": "2026-12-07", "body": "Edited", "health": "at_risk"}
    assert c.put(f"/projects/{PID}/weekly-update", json=ok).json()["edited"] is True
    assert c.post(f"/projects/{PID}/weekly-update/post",
                  json={"week_start": "2026-12-07", "author_name": "Erin"}).json()["posted_at"] is not None
    r.post_draft.assert_called_once()
    assert c.put(f"/projects/{PID}/weekly-update", json={**ok, "body": ""}).status_code == 422
    assert c.put(f"/projects/{PID}/weekly-update", json={**ok, "health": "great"}).status_code == 422
    assert c.put(f"/projects/{PID}/weekly-update", json={**ok, "body": "x" * (H.MAX_DRAFT + 1)}).status_code == 422
    # a read-only key is refused by the scope check inside the route
    who.current = principal(scopes=READ)
    assert c.put(f"/projects/{PID}/weekly-update", json=ok).status_code == 403
    assert c.post(f"/projects/{PID}/weekly-update/post",
                  json={"week_start": "2026-12-07", "author_name": "Erin"}).status_code == 403


def test_edit_missing_draft_is_404_and_service_cannot_post(monkeypatch):
    c, who = _client(monkeypatch)
    repo(monkeypatch, "project_health", edit_draft=store.StoreNotFound("no draft"),
         post_draft=store.StoreNotFound("no draft"))
    ok = {"week_start": "2026-12-07", "body": "x", "health": "on_track"}
    assert c.put(f"/projects/{PID}/weekly-update", json=ok).status_code == 404
    post = {"week_start": "2026-12-07", "author_name": "Erin"}
    assert c.post(f"/projects/{PID}/weekly-update/post", json=post).status_code == 404
    from api.core.auth import Principal
    who.current = Principal("service", None, who.current.tenant_id, WRITE)
    assert c.post(f"/projects/{PID}/weekly-update/post", json=post).status_code == 403
    assert c.post(f"/projects/{PID}/weekly-update/post", json={**post, "author_name": ""}).status_code == 422
