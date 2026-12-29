"""Coverage for api.routes.ticket_views (brief 267): saved views, extras paging, batches, preview, undo, mentions."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace as N

import store

from api.core.auth import Principal
from api.core.permissions import get_permission_resolver
from api.routes import ticket_views as tv
from cov267_api_helpers import READ, WRITE, client_for, install_session, principal, repo
from v3_harness import TENANT_B, USER_B

PID, VID, BID, TID = (uuid.uuid4() for _ in range(4))
NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)


class Resolver:
    def __init__(self, deny=()):
        self.deny, self.asked = set(deny), []

    def allowed(self, principal, action):
        self.asked.append(action)
        return action not in self.deny


def _client(monkeypatch, deny=(), scopes=WRITE):
    install_session(monkeypatch)
    monkeypatch.setattr("api.core.people.members_among", lambda s, ids: set(ids))    # brief 371: all are members
    c, who = client_for(tv.router, scopes=scopes)
    res = Resolver(deny)
    c.app.dependency_overrides[get_permission_resolver] = lambda: res
    return c, who, res


def _view(**kw):
    d = dict(id=VID, plant_id=PID, name="Mine", scope="personal", team_id=None, mine=True, config={"sort": "due"})
    d.update(kw)
    return d


def test_views_list_save_get_delete(monkeypatch):
    c, who, _ = _client(monkeypatch)
    r = repo(monkeypatch, "ticket_views", list_views=[_view()], save_view=_view(name="New"), get_view=_view(), delete_view=None)
    assert c.get(f"/plants/{PID}/ticket-views").json()[0]["name"] == "Mine"
    made = c.post(f"/plants/{PID}/ticket-views", json={"name": "New", "config": {"a": 1}})
    assert made.status_code == 201 and made.json()["name"] == "New"
    assert r.save_view.call_args.kwargs["scope"] == "personal"
    assert c.get(f"/ticket-views/{VID}").json()["id"] == str(VID)
    assert c.delete(f"/ticket-views/{VID}").status_code == 204
    r.delete_view.assert_called_once()
    assert c.post(f"/plants/{PID}/ticket-views", json={"name": "", "config": {}}).status_code == 422
    assert c.post(f"/plants/{PID}/ticket-views", json={"name": "x", "scope": "all", "config": {}}).status_code == 422
    assert c.post(f"/plants/{PID}/ticket-views", json={"name": "x"}).status_code == 422
    # another company's view is a 404, and a read-only key cannot save or delete
    r.get_view.side_effect = store.StoreNotFound("view")
    r.delete_view.side_effect = store.StoreNotFound("view")
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/ticket-views/{VID}").status_code == 404
    assert c.delete(f"/ticket-views/{VID}").status_code == 404
    who.current = principal(scopes=READ)
    assert c.post(f"/plants/{PID}/ticket-views", json={"name": "x", "config": {}}).status_code == 403
    assert c.delete(f"/ticket-views/{VID}").status_code == 403
    assert c.get(f"/plants/{PID}/ticket-views").status_code == 200


def test_service_principal_is_refused(monkeypatch):
    c, who, _ = _client(monkeypatch)
    repo(monkeypatch, "ticket_views", list_views=[])
    who.current = Principal("service", None, who.current.tenant_id, WRITE)
    assert c.get(f"/plants/{PID}/ticket-views").status_code == 403


def test_extras_paging_cursor(monkeypatch):
    c, _, _ = _client(monkeypatch)
    rows = [{"ticket_id": uuid.uuid4(), "sla_due_at": NOW, "stop_label": "Jam", "stop_href": "/x"},
            {"ticket_id": uuid.uuid4(), "sla_due_at": None, "stop_label": None, "stop_href": None}]
    repo(monkeypatch, "ticket_views", list_extras=rows)
    full = c.get(f"/plants/{PID}/ticket-list-extras", params={"limit": 2}).json()
    assert full["next_cursor"] == str(rows[-1]["ticket_id"])
    assert c.get(f"/plants/{PID}/ticket-list-extras", params={"limit": 5}).json()["next_cursor"] is None
    assert c.get(f"/plants/{PID}/ticket-list-extras", params={"limit": 0}).status_code == 422
    assert c.get(f"/plants/{PID}/ticket-list-extras", params={"cursor": "zz"}).status_code == 422


def test_run_batch_checks_permission_labels_and_maps_result(monkeypatch):
    c, who, res = _client(monkeypatch)
    out = {"batch_id": BID, "changed": 2, "skipped": [{"ticket_id": TID, "message": "closed"}]}
    r = repo(monkeypatch, "ticket_views", run_batch=out)
    repo(monkeypatch, "tickets", unknown_labels=["brand-new"])
    body = {"your_name": " Ana ", "ticket_ids": [str(TID)], "action": "assign",
            "assignee": {"user_id": str(USER_B), "name": " Raj "}}
    ok = c.post(f"/plants/{PID}/ticket-batches", json=body)
    assert ok.status_code == 201 and ok.json()["changed"] == 2 and ok.json()["skipped"][0]["message"] == "closed"
    assert r.run_batch.call_args.args[2][1] == "Ana"
    assert r.run_batch.call_args.args[4] == "assign"
    assert r.run_batch.call_args.args[5]["assignee"][1] == "Raj"
    assert "tickets.assign" in res.asked
    lab = {"your_name": "Ana", "ticket_ids": [str(TID)], "action": "label", "label": "brand-new"}
    assert c.post(f"/plants/{PID}/ticket-batches", json=lab).status_code == 201
    assert "tickets.create_label" in res.asked
    res.deny.add("tickets.create_label")
    assert c.post(f"/plants/{PID}/ticket-batches", json=lab).status_code == 403
    res.deny.add("tickets.assign")
    assert c.post(f"/plants/{PID}/ticket-batches", json=body).status_code == 403
    for bad in ({**body, "ticket_ids": []}, {**body, "action": "delete"}, {**body, "ticket_ids": [str(TID)] * 201},
                {**body, "your_name": ""}, {**body, "priority": "asap"}, {**body, "label": "x" * 31}):
        assert c.post(f"/plants/{PID}/ticket-batches", json=bad).status_code == 422
    who.current = principal(scopes=READ)
    res.deny.clear()
    assert c.post(f"/plants/{PID}/ticket-batches", json=body).status_code == 403


def test_preview_and_undo(monkeypatch):
    c, who, res = _client(monkeypatch)
    prev = {"changed": 1, "items": [{"ticket_id": TID, "number": 7, "title": "Jam", "before": {"p": "low"}, "after": {"p": "high"}}],
            "skipped": [{"ticket_id": uuid.uuid4(), "message": "locked"}]}
    r = repo(monkeypatch, "ticket_views", preview_batch=prev,
             undo_batch={"batch_id": BID, "changed": 1, "skipped": []})
    body = {"your_name": "Ana", "ticket_ids": [str(TID)], "action": "priority", "priority": "high"}
    got = c.post(f"/plants/{PID}/ticket-batches/preview", json=body).json()
    assert got["items"][0]["after"] == {"p": "high"} and got["skipped"][0]["message"] == "locked"
    assert r.preview_batch.call_args.args[4] == "priority"
    assert c.post(f"/ticket-batches/{BID}/undo", json={"your_name": " Ana "}).json()["changed"] == 1
    assert r.undo_batch.call_args.args[2][1] == "Ana"
    assert c.post(f"/ticket-batches/{BID}/undo", json={"your_name": ""}).status_code == 422
    res.deny.add("tickets.create")
    assert c.post(f"/plants/{PID}/ticket-batches/preview", json=body).status_code == 403
    res.deny.clear()
    r.undo_batch.side_effect = store.StoreNotFound("batch")
    who.current = principal(tenant=TENANT_B, user=USER_B)               # another company's batch
    assert c.post(f"/ticket-batches/{BID}/undo", json={"your_name": "x"}).status_code == 404


def test_my_mentions(monkeypatch):
    c, _, _ = _client(monkeypatch)
    r = repo(monkeypatch, "ticket_views", my_mentions=[{"id": uuid.uuid4(), "ticket_id": TID, "number": 3, "title": "Jam",
                                                       "by_name": "Ana", "created_at": NOW}])
    assert c.get("/me/ticket-mentions", params={"limit": 5}).json()[0]["by_name"] == "Ana"
    assert r.my_mentions.call_args.kwargs == {"limit": 5}
    assert c.get("/me/ticket-mentions", params={"limit": 201}).status_code == 422
