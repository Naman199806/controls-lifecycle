"""Coverage for api.routes.routing (brief 267). No Postgres: store.routing is a mock repo; tenant sessions are fakes.
Errors use the real store classes so the 403/404/409 mapping is the production one."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
import store
from fastapi import FastAPI
from fastapi.testclient import TestClient
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.tenants import TenantForbidden

from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import routing as routes
from cov267_api_helpers import READ, WRITE, client_for, install_session
from v3_harness import TENANT_B, USER_B, principal

PLANT, TID, TEAM, LINK = (uuid.uuid4() for _ in range(4))
PERSON = {"user_id": str(uuid.uuid4()), "name": " Ana "}
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


@pytest.fixture
def env(monkeypatch):
    install_session(monkeypatch)
    monkeypatch.setattr("api.core.people.members_among", lambda s, ids: set(ids))    # brief 371: all are members
    repo = MagicMock(name="routing")
    repo.is_admin.return_value = True
    monkeypatch.setattr(routes, "_repo", lambda: repo)
    monkeypatch.setattr(routes, "_ticket_out", lambda t: {"id": str(t["id"]), "team_id": None, "routing": t.get("routing")})
    c, who = client_for(routes.router, scopes=WRITE)
    return c, who, repo


def test_config_is_read_only_and_jsonable(env):
    c, who, repo = env
    repo.config.return_value = {"teams": [{"id": TEAM, "members": ({"user_id": TEAM, "name": "x"},)}],
                                "pair": (1, (2, 3))}
    who.current = principal(scopes=READ)
    b = c.get(f"/plants/{PLANT}/routing").json()
    assert b["teams"][0]["id"] == str(TEAM) and b["teams"][0]["members"][0]["name"] == "x" and b["pair"] == [1, [2, 3]]
    repo.config.side_effect = StoreNotFound("plant not found")
    assert c.get(f"/plants/{PLANT}/routing").status_code == 404
    assert c.get("/plants/nope/routing").status_code == 422


def test_admin_setup_needs_write_scope_and_admin_role(env):
    c, who, repo = env
    repo.save_team.return_value = TEAM
    body = {"name": "Maintenance", "lead": PERSON, "members": [PERSON]}
    ok = c.post(f"/plants/{PLANT}/teams", json=body)
    assert ok.status_code == 201 and ok.json() == {"id": str(TEAM)}
    assert repo.save_team.call_args.kwargs["lead"][1] == "Ana"
    assert c.put(f"/plants/{PLANT}/teams/{TEAM}", json=body).json() == {"id": str(TEAM)}
    repo.require_admin.side_effect = TenantForbidden("Only owners and admins can change teams")
    assert c.post(f"/plants/{PLANT}/teams", json=body).status_code == 403
    assert c.put(f"/plants/{PLANT}/teams/{TEAM}", json=body).status_code == 403
    assert c.delete(f"/teams/{TEAM}").status_code == 403
    assert c.put(f"/plants/{PLANT}/routing/rules", json={"rules": []}).status_code == 403
    assert c.put(f"/plants/{PLANT}/routing/owners", json={"machine_id": str(TEAM), "team_id": str(TEAM)}).status_code == 403
    assert c.put(f"/plants/{PLANT}/routing/settings", json={}).status_code == 403
    assert c.get(f"/plants/{PLANT}/access-links").status_code == 403
    assert c.delete(f"/access-links/{LINK}").status_code == 403
    who.current = principal(scopes=READ)
    repo.require_admin.side_effect = None
    for method, url, kw in (("post", f"/plants/{PLANT}/teams", {"json": body}), ("delete", f"/teams/{TEAM}", {}),
                            ("post", f"/tickets/{TID}/take", {"json": {"your_name": "A"}}),
                            ("post", f"/plants/{PLANT}/routing/escalate", {})):
        assert getattr(c, method)(url, **kw).status_code == 403, url


def test_team_validation(env):
    c, _, _ = env
    assert c.post(f"/plants/{PLANT}/teams", json={"name": ""}).status_code == 422
    assert c.post(f"/plants/{PLANT}/teams", json={"name": "x" * 61}).status_code == 422
    assert c.post(f"/plants/{PLANT}/teams", json={"name": "T", "members": [{"user_id": "u", "name": "n"}]}).status_code == 422
    assert c.post(f"/plants/{PLANT}/teams", json={"name": "T", "members": [PERSON] * 201}).status_code == 422


def test_delete_team_refused_while_a_rule_uses_it(env):
    c, _, repo = env
    assert c.delete(f"/teams/{TEAM}").status_code == 204
    repo.delete_team.side_effect = StoreInvalidTransition("a rule still sends to this team")
    assert c.delete(f"/teams/{TEAM}").status_code == 409
    repo.delete_team.side_effect = StoreNotFound("team not found")
    assert c.delete(f"/teams/{TEAM}").status_code == 404


def test_rules_owners_and_settings(env):
    c, _, repo = env
    repo.save_rules.return_value = [{"id": TEAM, "team_id": TEAM, "kinds": ("work_order",)}]
    rule = {"label": "Controls", "kinds": ["controls_check"], "fault_patterns": ["F1*"], "team_id": str(TEAM)}
    assert c.put(f"/plants/{PLANT}/routing/rules", json={"rules": [rule]}).json()[0]["kinds"] == ["work_order"]
    assert repo.save_rules.call_args.args[2][0]["source"] == "Added by an admin"
    assert c.put(f"/plants/{PLANT}/routing/rules", json={"rules": [rule] * 101}).status_code == 422
    assert c.put(f"/plants/{PLANT}/routing/rules", json={"rules": [{**rule, "kinds": ["poem"]}]}).status_code == 422
    owner = {"machine_id": str(TEAM), "team_id": str(TEAM), "owner": PERSON, "backup": None}
    assert c.put(f"/plants/{PLANT}/routing/owners", json=owner).status_code == 204
    kw = repo.set_machine_owner.call_args.kwargs
    assert kw["shift_id"] == "*" and kw["owner"][1] == "Ana" and kw["backup"] is None
    assert c.put(f"/plants/{PLANT}/routing/owners", json={**owner, "shift_id": ""}).status_code == 422
    repo.save_settings.return_value = {"escalation_minutes": 30}
    shifts = [{"id": "a", "label": "A", "start": "06:00", "end": "14:00"}]
    assert c.put(f"/plants/{PLANT}/routing/settings", json={"escalation_minutes": 30, "shifts": shifts,
                                                            "channels": {"email": True}}).json() == {"escalation_minutes": 30}
    assert repo.save_settings.call_args.kwargs["shifts"] == shifts
    assert c.put(f"/plants/{PLANT}/routing/settings", json={}).status_code == 200
    assert repo.save_settings.call_args.kwargs["shifts"] is None
    for bad in ({"escalation_minutes": 4}, {"escalation_minutes": 481}, {"shifts": []},
                {"shifts": [{**shifts[0], "start": "25:00"}]}, {"shifts": [shifts[0]] * 9}):
        assert c.put(f"/plants/{PLANT}/routing/settings", json=bad).status_code == 422, bad


def test_acting_on_a_ticket_goes_through_the_store_with_who_did_it(env):
    c, _, repo = env
    out = {"id": TID, "routing": {"team": "x"}}
    for name in ("route_ticket", "take", "hand_back", "reassign", "hand_off", "release_and_return"):
        getattr(repo, name).return_value = out
    by = {"your_name": " Erin "}
    assert c.post(f"/tickets/{TID}/route", json=by).json()["routing"] == {"team": "x"}
    assert repo.route_ticket.call_args.args[2][1] == "Erin"
    assert c.post(f"/tickets/{TID}/take", json=by).status_code == 200 and repo.take.call_args.kwargs["admin"] is True
    assert c.post(f"/tickets/{TID}/hand-back", json={**by, "reason": "wrong team"}).status_code == 200
    assert repo.hand_back.call_args.args[3] == "wrong team"
    assert c.post(f"/tickets/{TID}/reassign", json={**by, "reason": "r", "to": PERSON}).status_code == 200
    assert repo.reassign.call_args.args[2] == (uuid.UUID(PERSON["user_id"]), "Ana")
    assert c.post(f"/tickets/{TID}/hand-off", json={**by, "team_id": str(TEAM), "mode": "signoff", "label": "L",
                                                    "note": "n"}).status_code == 200
    assert repo.hand_off.call_args.kwargs["mode"] == "signoff"
    assert c.post(f"/ticket-signoffs/{LINK}/release", json=by).status_code == 200
    for bad_url, body in ((f"/tickets/{TID}/take", {}), (f"/tickets/{TID}/take", {"your_name": ""}),
                          (f"/tickets/{TID}/hand-back", {**by, "reason": ""}),
                          (f"/tickets/{TID}/hand-back", {**by, "reason": "x" * 301}),
                          (f"/tickets/{TID}/hand-off", {**by, "team_id": str(TEAM), "note": "x" * 1001})):
        assert c.post(bad_url, json=body).status_code == 422, (bad_url, body)


def test_ticket_errors_map_to_404_and_409(env):
    c, _, repo = env
    by = {"your_name": "E"}
    repo.take.side_effect = StoreNotFound("ticket not found")
    assert c.post(f"/tickets/{TID}/take", json=by).status_code == 404
    repo.hand_back.side_effect = StoreInvalidTransition("you do not hold this ticket")
    assert c.post(f"/tickets/{TID}/hand-back", json={**by, "reason": "r"}).status_code == 409
    repo.route_ticket.side_effect = StoreInvalidInput("no rule matches")
    assert c.post(f"/tickets/{TID}/route", json=by).status_code == 422


def test_other_tenant_cannot_act_on_a_ticket(env):
    c, who, repo = env
    repo.take.side_effect = lambda s, tid, by, admin: (_ for _ in ()).throw(StoreNotFound("ticket not found")) \
        if s.tenant_id == TENANT_B else {"id": tid}
    assert c.post(f"/tickets/{TID}/take", json={"your_name": "E"}).status_code == 200
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert c.post(f"/tickets/{TID}/take", json={"your_name": "E"}).status_code == 404


def test_escalate_reports_what_moved(env):
    c, _, repo = env
    repo.escalate_due.return_value = [{"ticket_id": TID, "level": 2, "role": "lead", "to": (TEAM, "Ana")}]
    assert c.post(f"/plants/{PLANT}/routing/escalate").json() == {
        "escalated": [{"ticket_id": str(TID), "level": 2, "role": "lead", "to": str(TEAM)}]}


def test_access_links_list_make_and_revoke(env):
    c, who, repo = env
    repo.list_links.return_value = [dict(id=LINK, kind="board", ticket_id=None, label="Board", created_at=NOW,
                                         expires_at=NOW + timedelta(days=3), token_hash="secret")]
    listed = c.get(f"/plants/{PLANT}/access-links").json()
    assert listed[0]["kind"] == "board" and "token" not in {k for k, v in listed[0].items() if v}
    repo.create_link.return_value = {"id": LINK, "kind": "board", "expires_at": NOW, "token": "tok123"}
    b = c.post(f"/plants/{PLANT}/access-links", json={"your_name": "E", "kind": "board"}).json()
    assert b["path"] == "/tickets/board/tok123" and b["token"] == "tok123" and b["label"] == "Board"
    assert repo.create_link.call_args.kwargs["days"] == 3
    repo.require_admin.reset_mock()
    repo.create_link.return_value = {"id": LINK, "kind": "guest", "expires_at": NOW, "token": "g1"}
    g = c.post(f"/plants/{PLANT}/access-links", json={"your_name": "E", "kind": "guest", "ticket_id": str(TID),
                                                        "label": "Vendor", "days": 14}).json()
    assert g["path"] == "/tickets/guest/g1" and g["label"] == "Vendor" and g["ticket_id"] == str(TID)
    repo.require_admin.assert_not_called()                  # a guest link needs no admin
    assert c.delete(f"/access-links/{LINK}").status_code == 204
    for bad in ({"kind": "guest", "days": 0}, {"kind": "guest", "days": 15}, {"kind": "pigeon"}, {"kind": "board", "label": "x" * 61}):
        assert c.post(f"/plants/{PLANT}/access-links", json={"your_name": "E", **bad}).status_code == 422, bad


# ---- public ------------------------------------------------------------------------------------------

@pytest.fixture
def public(monkeypatch):
    repo = MagicMock(name="routing")
    monkeypatch.setattr(routes, "_repo", lambda: repo)
    monkeypatch.setattr(routes, "get_engine", lambda: object())

    @contextmanager
    def svc(engine):
        yield object()

    monkeypatch.setattr(store, "service_session", svc)
    monkeypatch.setattr(routes, "_bucket", routes.InMemoryTokenBucket())
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(routes.public_router)
    return TestClient(app, raise_server_exceptions=False), repo


def test_public_board_by_token(public):
    c, repo = public
    repo.resolve_link.return_value = {"kind": "board", "tenant_id": "t", "plant_id": PLANT}
    repo.board.return_value = [{"id": TID, "title": "Jam", "since": (1, 2)}]
    assert c.get("/public/board/tok").json() == {"items": [{"id": str(TID), "title": "Jam", "since": [1, 2]}]}
    assert repo.board.call_args.args[1:] == ("t", PLANT)


def test_one_404_for_every_bad_token_and_wrong_kind(public):
    c, repo = public
    repo.resolve_link.return_value = None
    unknown = c.get("/public/board/nope")
    assert unknown.status_code == 404
    repo.resolve_link.return_value = {"kind": "guest", "tenant_id": "t", "plant_id": PLANT}
    wrong_kind = c.get("/public/board/tok")
    assert wrong_kind.status_code == 404 and wrong_kind.json()["detail"] == unknown.json()["detail"]
    repo.resolve_link.return_value = {"kind": "board", "tenant_id": "t", "plant_id": PLANT}
    assert c.get("/public/guest/tok").status_code == 404
    assert c.post("/public/guest/tok/comments", json={"text": "hi"}).status_code == 404


def test_public_guest_ticket_and_comment(public):
    c, repo = public
    link = {"kind": "guest", "tenant_id": "t", "plant_id": PLANT, "label": "Vendor", "expires_at": NOW}
    repo.resolve_link.return_value = link
    repo.guest_ticket.return_value = {"title": "Jam", "comments": [{"id": TID, "at": NOW, "by_name": "Ana", "body": "hello"}]}
    b = c.get("/public/guest/tok").json()
    assert b["comments"] == [{"id": str(TID), "at": NOW.isoformat(), "by": "Ana", "text": "hello"}]
    assert b["shared_with"] == "Vendor" and b["expires_at"] == NOW.isoformat()
    repo.resolve_link.return_value = {**link, "expires_at": None}
    assert c.get("/public/guest/tok").json()["expires_at"] is None
    repo.guest_comment.return_value = TID
    ok = c.post("/public/guest/tok/comments", json={"text": "on it"})
    assert ok.status_code == 201 and ok.json() == {"id": str(TID)}
    assert c.post("/public/guest/tok/comments", json={"text": ""}).status_code == 422
    assert c.post("/public/guest/tok/comments", json={"text": "x" * 4001}).status_code == 422


def test_public_routes_are_rate_limited(public):
    c, repo = public
    repo.resolve_link.return_value = None
    codes = [c.get("/public/board/x").status_code for _ in range(routes.PUBLIC_PER_MIN + 5)]
    assert codes[0] == 404 and codes[-1] == 429 and codes.count(429) >= 1
    assert c.get("/public/guest/x").status_code == 429
    assert c.post("/public/guest/x/comments", json={"text": "hi"}).status_code == 429


def test_path_for_each_kind():
    assert routes._path("board", "t") == "/tickets/board/t" and routes._path("guest", "t") == "/tickets/guest/t"
    assert routes._person(None) is None
    assert routes._jsonable({"a": (1, [2, (3,)])}) == {"a": [1, [2, [3]]]}
