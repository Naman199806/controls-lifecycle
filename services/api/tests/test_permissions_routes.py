"""Permission routes and the shared dependency (brief 206). Without a database: validation and the fake-resolver
dependency. On a real Postgres (skips without STORE_TEST_DATABASE_URL; give each module a fresh database): every role
refused where it should be, tighten-only overrides, the audit trail, links and the session timeout."""
from __future__ import annotations

import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.core.permissions import get_permission_resolver, require_permission
from api.routes import permissions as routes
from store import permissions as matrix
from tenants_harness import SECRET

REPO = Path(__file__).resolve().parents[3]
SCOPES = ["plant:read", "plant:write"]


def probe_router() -> APIRouter:
    r = APIRouter()
    for key in matrix.ACTIONS:
        def endpoint(principal=Depends(require_permission(key))):
            return {"ok": True}
        r.add_api_route(f"/probe/{key}", endpoint, methods=["POST"])
    return r


def make_app(*routers) -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    for r in routers:
        app.include_router(r)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="test", jwt_secret=SECRET), None)
    return app


def auth(user: str, tenant: str, scopes=SCOPES) -> dict[str, str]:
    return {"Authorization": "Bearer " + _jwt(user, tenant, scopes)}


def _jwt(user: str, tenant: str, scopes) -> str:
    import base64, hashlib, hmac, json

    def b64(b: bytes) -> str:
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    claims = {"sub": user, "aud": "authenticated", "exp": int(time.time()) + 300,
              "app_metadata": {"tenant_id": tenant, "scopes": list(scopes)}}
    head, body = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()), b64(json.dumps(claims).encode())
    sig = hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{b64(sig)}"


# ---- the dependency, without a database -----------------------------------------------------------------------

class FakeResolver:
    def __init__(self, role=None, admin=False, overrides=()):
        self.role, self.admin, self.overrides = role, admin, list(overrides)

    def allowed(self, principal: Principal, action: str) -> bool:
        return matrix.is_allowed(action, role=self.role, tenant_admin=self.admin, overrides=self.overrides)


@pytest.mark.parametrize("role", matrix.ROLES)
def test_every_role_is_refused_exactly_where_the_matrix_says(role):
    app = make_app(probe_router())
    fake = FakeResolver(role=role)
    app.dependency_overrides[get_permission_resolver] = lambda: fake
    c = TestClient(app, raise_server_exceptions=False)
    h = auth(str(uuid.uuid4()), str(uuid.uuid4()))
    for key, spec in matrix.ACTIONS.items():
        got = c.post(f"/probe/{key}", headers=h).status_code
        assert got == (200 if role in spec.default else 403), (role, key, got)


def test_admin_passes_everything_and_the_refusal_names_the_action():
    app = make_app(probe_router())
    fake = FakeResolver(role="maintenance", admin=True)
    app.dependency_overrides[get_permission_resolver] = lambda: fake
    c = TestClient(app, raise_server_exceptions=False)
    h = auth(str(uuid.uuid4()), str(uuid.uuid4()))
    assert all(c.post(f"/probe/{k}", headers=h).status_code == 200 for k in matrix.ACTIONS)
    fake.admin = False
    r = c.post("/probe/routing.edit", headers=h)
    assert r.status_code == 403 and "edit teams, routing rules and owners" in r.json()["detail"]


def test_the_scope_is_still_checked_first_and_no_credentials_is_401():
    app = make_app(probe_router())
    app.dependency_overrides[get_permission_resolver] = lambda: FakeResolver(admin=True)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.post("/probe/tickets.create").status_code == 401
    assert c.post("/probe/tickets.create", headers=auth(str(uuid.uuid4()), str(uuid.uuid4()), scopes=["plant:read"])).status_code == 403


def test_unknown_action_fails_at_import_time():
    with pytest.raises(ValueError):
        require_permission("tickets.teleport")


def test_validation_without_a_database():
    app = make_app(routes.router)
    app.dependency_overrides[get_permission_resolver] = lambda: FakeResolver(admin=True)
    c = TestClient(app, raise_server_exceptions=False)
    h = auth(str(uuid.uuid4()), str(uuid.uuid4()))
    plant = uuid.uuid4()
    assert c.put(f"/plants/{plant}/security", json={"session_timeout_minutes": 5}, headers=h).status_code == 422
    assert c.put(f"/plants/{plant}/security", json={"session_timeout_minutes": 99999}, headers=h).status_code == 422
    assert c.post("/settings/links", json={"plant_id": str(plant), "kind": "pigeon", "your_name": "E"}, headers=h).status_code == 422
    assert c.post("/settings/links", json={"plant_id": str(plant), "kind": "guest", "your_name": "E", "days": 0}, headers=h).status_code == 422
    assert c.put("/settings/permissions", json={"overrides": [{"action": "x" * 81, "role": "manager"}]}, headers=h).status_code == 422


# ---- on a real database ---------------------------------------------------------------------------------------

def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.permission_override')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0206_permissions.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def world(engine, monkeypatch):
    """One plant: boss (owner), Mo (maintenance), Quin (quality), Cy (controls), Lou (line owner); a Controls team with Cy."""
    from store import lines, personas, plants, tenant_session
    from api.routes import audit as audit_routes, routing as routing_routes, tickets as ticket_routes

    users: dict[str, str] = {}
    with engine.begin() as conn:
        tid = str(conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Perm {uuid.uuid4().hex[:6]}"}).scalar_one())
        for key, role in (("boss", "owner"), ("mo", "member"), ("quin", "member"), ("cy", "member"), ("lou", "member"), ("nobody", "member")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tid, "u": uid, "r": role})
            users[key] = str(uid)
    with tenant_session(engine, tid, users["boss"]) as s:
        plant = plants.create(s, "Plant 1")
        for key, persona in (("mo", "maintenance"), ("quin", "quality"), ("cy", "controls"), ("lou", "engineer")):
            personas.set_profile(s, uuid.UUID(users[key]), persona=persona)
            s.conn.execute(text("update member_profile set job = :j where tenant_id = :t and user_id = :u"),
                           {"j": "technician" if persona == "maintenance" else persona, "t": tid, "u": users[key]})     # brief 335
        s.conn.execute(text("insert into team (id, tenant_id, plant_id, name) values (:i, :t, :p, 'Controls')"),
                       {"i": (team := uuid.uuid4()), "t": tid, "p": plant.id})
        s.conn.execute(text("insert into team_member (team_id, tenant_id, user_id, user_name) values (:tm, :t, :u, 'Cy')"),
                       {"tm": team, "t": tid, "u": users["cy"]})
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routing_routes, "get_engine", lambda: engine)
    app = make_app(routes.router, probe_router(), ticket_routes.router, audit_routes.router)
    c = TestClient(app, raise_server_exceptions=False)

    def as_(key, scopes=SCOPES):
        return {"Authorization": "Bearer " + _jwt(users[key], tid, scopes)}

    return c, as_, users, tid, str(plant.id), str(team), engine


def test_every_role_is_refused_where_the_matrix_says_on_the_real_database(world):
    c, as_, users, *_ = world
    for who, role in (("mo", "maintenance"), ("quin", "quality"), ("cy", "controls"), ("lou", "line_owner")):
        for key, spec in matrix.ACTIONS.items():
            got = c.post(f"/probe/{key}", headers=as_(who)).status_code
            assert got == (200 if role in spec.default else 403), (who, key, got)
    assert all(c.post(f"/probe/{k}", headers=as_("boss")).status_code == 200 for k in matrix.ACTIONS)
    # A member nobody gave a job has floor work only (brief 335).
    assert c.post("/probe/tickets.create", headers=as_("nobody")).status_code == 200
    assert c.post("/probe/routing.edit", headers=as_("nobody")).status_code == 403
    assert c.post("/probe/plant_settings.lines", headers=as_("nobody")).status_code == 403


def test_matrix_page_shows_everyone_the_table_and_what_they_may_do(world):
    c, as_, *_ = world
    r = c.get("/settings/permissions", headers=as_("quin")).json()
    assert [x["id"] for x in r["roles"]] == list(matrix.ROLES) and len(r["matrix"]) == len(matrix.ACTIONS)
    assert r["me"]["role"] == "quality" and "tickets.see_restricted" in r["me"]["allowed"] and "routing.edit" not in r["me"]["allowed"]
    assert c.get("/settings/permissions", headers=as_("boss")).json()["me"]["tenant_admin"] is True


def test_only_admins_change_permissions_and_only_by_tightening(world):
    c, as_, users, tid, plant, team, engine = world
    body = {"overrides": [{"action": "tickets.close", "role": "maintenance"}]}
    assert c.put("/settings/permissions", json=body, headers=as_("mo")).status_code == 403
    assert c.put("/settings/permissions", json=body, headers=as_("cy")).status_code == 403
    # Loosening, an unknown action and the safety floor are refused with a clean 4xx.
    for bad in ({"action": "routing.edit", "role": "maintenance"},
                {"action": "tickets.teleport", "role": "manager"},
                {"action": "line_book.approve.safety", "role": "quality"},
                {"action": "tickets.create", "role": "janitor"}):
        assert c.put("/settings/permissions", json={"overrides": [bad]}, headers=as_("boss")).status_code == 422, bad
    assert c.post("/probe/tickets.close", headers=as_("mo")).status_code == 200
    r = c.put("/settings/permissions", json=body, headers=as_("boss"))
    assert r.status_code == 200
    row = next(x for x in r.json()["matrix"] if x["action"] == "tickets.close")
    assert row["roles"]["maintenance"]["tightened"] is True
    assert c.post("/probe/tickets.close", headers=as_("mo")).status_code == 403          # now refused
    assert c.post("/probe/tickets.close", headers=as_("cy")).status_code == 200          # others unchanged
    assert c.post("/probe/tickets.close", headers=as_("boss")).status_code == 200        # admin never locked out
    assert c.put("/settings/permissions", json={"overrides": []}, headers=as_("boss")).status_code == 200
    assert c.post("/probe/tickets.close", headers=as_("mo")).status_code == 200


def test_a_team_scoped_override_only_hits_that_teams_members(world):
    c, as_, users, tid, plant, team, engine = world
    body = {"overrides": [{"action": "connections.edit", "role": "controls", "team_id": team}]}
    assert c.post("/probe/connections.edit", headers=as_("cy")).status_code == 200
    assert c.put("/settings/permissions", json=body, headers=as_("boss")).status_code == 200
    assert c.post("/probe/connections.edit", headers=as_("cy")).status_code == 403       # Cy is on that team
    assert c.put("/settings/permissions", json={"overrides": [{"action": "connections.edit", "role": "controls", "team_id": str(uuid.uuid4())}]},
                 headers=as_("boss")).status_code == 404                                  # unknown team
    c.put("/settings/permissions", json={"overrides": []}, headers=as_("boss"))


def test_changes_are_audited_with_before_after_ip_and_device_and_the_log_is_append_only(world):
    from store import audit, tenant_session
    c, as_, users, tid, plant, team, engine = world
    h = {**as_("boss"), "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)", "X-Forwarded-For": "203.0.113.9"}
    assert c.put("/settings/permissions", json={"overrides": [{"action": "tickets.close", "role": "maintenance"}]}, headers=h).status_code == 200
    assert c.put(f"/plants/{plant}/security", json={"session_timeout_minutes": 60}, headers=h).status_code == 200
    with tenant_session(engine, tid, users["boss"]) as s:
        items = audit.search(s, audit.AuditFilter(action="permissions.")).items
        assert items, "no audit row for the permission change"
        d = items[0].detail
        assert items[0].user_id == uuid.UUID(users["boss"]) and d["after"]["denied"] == 1 and d["before"]["denied"] == 0
        assert d["device"] == "phone" and d["ip"] == "203.0.113.9"
        sec = audit.search(s, audit.AuditFilter(action="plant_security.")).items[0].detail
        assert sec["before"]["session_timeout_minutes"] == 480 and sec["after"]["session_timeout_minutes"] == 60
    # Settings > Audit: the filter finds it and the CSV export carries who, what, device and IP.
    page = c.get("/audit", params={"q": "permission"}, headers=h).json()
    assert any(i["action"] == "permissions.changed" for i in page["items"])
    csv_text = c.get("/audit/export.csv", params={"q": "permission"}, headers=h).text
    assert "permissions.changed" in csv_text and "203.0.113.9" in csv_text and users["boss"] in csv_text
    # Append-only: members cannot rewrite or remove history (no update/delete policy, and a trigger behind it).
    with tenant_session(engine, tid, users["boss"]) as s:
        n = s.conn.execute(text("select count(*) from audit_log where tenant_id = :t"), {"t": tid}).scalar_one()
        assert s.conn.execute(text("update audit_log set action = 'x' where tenant_id = :t"), {"t": tid}).rowcount == 0
        assert s.conn.execute(text("delete from audit_log where tenant_id = :t"), {"t": tid}).rowcount == 0
        assert s.conn.execute(text("select count(*) from audit_log where tenant_id = :t"), {"t": tid}).scalar_one() == n
    with pytest.raises(Exception, match="append-only"):
        with engine.begin() as conn:                         # even the table owner is stopped by the trigger
            conn.execute(text("update audit_log set action = 'x' where tenant_id = :t"), {"t": tid})
    c.put("/settings/permissions", json={"overrides": []}, headers=as_("boss"))


def test_session_timeout_default_change_and_who_may(world):
    c, as_, users, tid, plant, *_ = world
    assert c.get(f"/plants/{plant}/security", headers=as_("mo")).json()["session_timeout_minutes"] == 480
    assert c.put(f"/plants/{plant}/security", json={"session_timeout_minutes": 30}, headers=as_("mo")).status_code == 403
    assert c.put(f"/plants/{plant}/security", json={"session_timeout_minutes": 30}, headers=as_("boss")).json()["session_timeout_minutes"] == 30
    assert c.get(f"/plants/{plant}/security", headers=as_("mo")).json()["session_timeout_minutes"] == 30
    assert c.put(f"/plants/{plant}/security", json={"session_timeout_minutes": 1}, headers=as_("boss")).status_code == 422
    assert c.put(f"/plants/{uuid.uuid4()}/security", json={"session_timeout_minutes": 30}, headers=as_("boss")).status_code == 404


def test_links_one_list_default_expiry_last_opened_and_revoke(world):
    from store import routing, service_session
    c, as_, users, tid, plant, team, engine = world
    boss = as_("boss")
    ticket = c.post(f"/plants/{plant}/tickets", json={"title": "Servo fault", "your_name": "Erin", "priority": "high",
                                                     "owner": {"user_id": users["boss"], "name": "Erin"}}, headers=boss)
    assert ticket.status_code in (200, 201), ticket.text
    ticket_id = ticket.json()["id"]
    now = datetime.now(timezone.utc)
    board = c.post("/settings/links", json={"plant_id": plant, "kind": "board", "your_name": "Erin"}, headers=boss)
    guest = c.post("/settings/links", json={"plant_id": plant, "kind": "guest", "ticket_id": ticket_id, "your_name": "Erin"}, headers=boss)
    assert board.status_code == 201 and guest.status_code == 201, (board.text, guest.text)
    b_exp, g_exp = (datetime.fromisoformat(x.json()["expires_at"].replace("Z", "+00:00")) for x in (board, guest))
    assert timedelta(days=29, hours=23) < b_exp - now < timedelta(days=30, hours=1)
    assert timedelta(days=6, hours=23) < g_exp - now < timedelta(days=7, hours=1)
    assert c.post("/settings/links", json={"plant_id": plant, "kind": "guest", "ticket_id": ticket_id, "days": 90, "your_name": "E"}, headers=boss).status_code == 201  # capped to 14, not refused

    listing = c.get("/settings/links", headers=boss).json()
    assert listing["defaults"] == {"board_days": 30, "guest_days": 7}
    kinds = sorted(i["kind"] for i in listing["items"])
    assert kinds.count("board") == 1 and kinds.count("guest") == 2
    item = next(i for i in listing["items"] if i["kind"] == "guest")
    assert item["created_by"] == users["boss"] and item["created_at"] and item["expires_at"] and item["last_opened_at"] is None
    assert item["ticket_number"] is not None and item["plant_name"] == "Plant 1" and item["status"] == "active"

    # the public page notes the open (service role, no login)
    token = guest.json()["token"]
    with service_session(engine) as s:
        link = routing.resolve_link(s, token)
        assert link is not None
        matrix.touch_link(s, link["id"])
        matrix.touch_link(s, link["id"])
    opened = next(i for i in c.get("/settings/links", headers=boss).json()["items"] if i["id"] == guest.json()["id"])
    assert opened["open_count"] == 2 and opened["last_opened_at"]

    # one-click revoke: gone from the active list, dead on the public side, audited
    assert c.get("/settings/links", headers=as_("mo")).status_code == 403
    assert c.delete(f"/settings/links/{guest.json()['id']}", headers=as_("mo")).status_code == 403
    assert c.delete(f"/settings/links/{guest.json()['id']}", headers=boss).status_code == 204
    assert c.delete(f"/settings/links/{uuid.uuid4()}", headers=boss).status_code == 404
    assert guest.json()["id"] not in [i["id"] for i in c.get("/settings/links", headers=boss).json()["items"]]
    assert guest.json()["id"] in [i["id"] for i in c.get("/settings/links?include_inactive=true", headers=boss).json()["items"]]
    with service_session(engine) as s:
        assert routing.resolve_link(s, token) is None
    from store import audit, tenant_session
    with tenant_session(engine, tid, users["boss"]) as s:
        assert audit.search(s, audit.AuditFilter(action="link.revoked")).items
        assert {e.action for e in audit.search(s, audit.AuditFilter(action="link.")).items} == {"link.created", "link.revoked"}
