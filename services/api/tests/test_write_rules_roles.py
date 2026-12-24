"""Owner, admin, member, operator and viewer against one route of every group (brief 328).

Without a database: the real app, real sign-in tokens, and a resolver that answers from the matrix rules. An allowed
call gets past the guard (the empty body then fails validation, 422); a refused one is a 403. The last tests read the
role from a real Postgres (skip without STORE_TEST_DATABASE_URL; give the module a fresh database)."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.auth import PLANT_SCOPES, READ_SCOPES, AuthConfig, Authenticator, get_authenticator
from api.core.permissions import get_permission_resolver
from api.main import create_app
from store import permissions as matrix
from tenants_harness import SECRET
from test_permissions_routes import _jwt

REPO = Path(__file__).resolve().parents[3]
ID = str(uuid.uuid4())

#: who -> (matrix role, tenant owner or admin, only an operator on their lines, token scopes)
WHO = {"owner": ("manager", True, False, PLANT_SCOPES), "admin": ("manager", True, False, PLANT_SCOPES),
       "member": ("line_owner", False, False, PLANT_SCOPES), "operator": ("operator", False, False, PLANT_SCOPES),
       "viewer": (None, False, False, READ_SCOPES)}
EVERY, ADMINS, WRITERS = tuple(WHO), ("owner", "admin"), ("owner", "admin", "member", "operator")
#: one route (or two, where the matrix splits them) of every group -> who gets through
CALLS = {
    "company setting: data retention": ("put", "/settings/data-retention", ADMINS),
    "company setting: single sign-on": ("put", "/settings/security/sso", ADMINS),
    "plant setup: lock a pilot's baseline": ("post", f"/lines/{ID}/pilot-ready/baseline-lock", ADMINS),
    "plant setup: change a machine": ("patch", f"/machines/{ID}", ("owner", "admin", "member")),
    "floor work: sync logs from a phone": ("post", "/floor/sync", WRITERS),
    "floor work: open a ticket": ("post", f"/plants/{ID}/tickets", WRITERS),
    "own record: my sidebar": ("put", "/me/sidebar", EVERY),
    "own rule, public link: cost estimate": ("post", "/public/roi", EVERY),
}


class Matrix:
    """What the database resolver answers for this person."""

    def __init__(self, who: str):
        self.role, self.admin, self.floor_only, _ = WHO[who]

    def allowed(self, principal, action: str) -> bool:
        if principal.kind == "service":
            return True
        return matrix.is_allowed(action, role=self.role, tenant_admin=self.admin, floor_only=self.floor_only)


def client(resolver) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="test", jwt_secret=SECRET), None)
    app.dependency_overrides[get_permission_resolver] = lambda: resolver
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("who", WHO)
def test_one_route_of_every_group(who, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    c = client(Matrix(who))
    h = {"Authorization": "Bearer " + _jwt(str(uuid.uuid4()), str(uuid.uuid4()), sorted(WHO[who][3]))}
    for name, (method, path, allowed) in CALLS.items():
        r = getattr(c, method)(path, headers=h, content=b"[]")
        assert (r.status_code != 403) == (who in allowed), (who, name, r.status_code, r.text)
        assert r.status_code != 401, (who, name)


def test_the_refusal_says_who_can():
    c = client(Matrix("member"))
    h = {"Authorization": "Bearer " + _jwt(str(uuid.uuid4()), str(uuid.uuid4()), sorted(PLANT_SCOPES))}
    r = c.put("/settings/data-retention", headers=h, content=b"[]")
    assert r.status_code == 403 and "change company settings" in r.json()["detail"] and "admin" in r.json()["detail"]


def test_an_operator_keeps_every_floor_route():
    """Floor work must not get harder: no floor route asks for something an operator lacks."""
    from api.core.write_rules import RULES

    for key, rule in RULES.items():
        if rule.group == "floor" and rule.action:
            assert matrix.is_allowed(rule.action, role="line_owner", floor_only=True), key


def test_floor_only_means_only_operator_or_viewer_on_lines():
    assert matrix.is_floor_only(["operator"]) and matrix.is_floor_only(["operator", "viewer"])
    assert not matrix.is_floor_only([]) and not matrix.is_floor_only(["operator", "engineer"])


def test_an_api_key_is_decided_by_its_scopes_alone(monkeypatch):
    monkeypatch.setenv("INGEST_API_KEY", "secret")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    app = create_app()
    app.dependency_overrides[get_permission_resolver] = lambda: Matrix("member")
    r = TestClient(app, raise_server_exceptions=False).put("/settings/data-retention", headers={"X-API-Key": "secret"},
                                                           content=b"[]")
    assert r.status_code != 403, r.text


def test_a_route_the_table_does_not_know_is_for_admins_only():
    from fastapi import APIRouter

    for who, want in (("member", 403), ("owner", 200)):
        c = client(Matrix(who))
        r = APIRouter()

        @r.post("/brand-new-write-route")
        def endpoint():
            return {}

        c.app.include_router(r)
        h = {"Authorization": "Bearer " + _jwt(str(uuid.uuid4()), str(uuid.uuid4()), sorted(PLANT_SCOPES))}
        assert c.post("/brand-new-write-route", headers=h).status_code == want


# ---- the role read from a real database -------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from store import make_engine

    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    eng = make_engine(url)
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_the_database_tells_member_operator_viewer_and_admin_apart(engine, monkeypatch):
    from store import lines, plants, tenant_session

    users = {}
    with engine.begin() as conn:
        tid = str(conn.execute(text("insert into tenant (name) values ('Sample roles 328') returning id")).scalar_one())
        for who, role in (("owner", "owner"), ("admin", "admin"), ("member", "member"), ("operator", "member"),
                          ("viewer", "viewer")):
            users[who] = str(uuid.uuid4())
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": users[who]})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": users[who], "r": role})
    with tenant_session(engine, tid, users["owner"]) as s:
        s.conn.execute(text("insert into member_profile (tenant_id, user_id, persona, job) values (:t, :u, 'engineer', 'engineer')"),
                       {"t": tid, "u": users["member"]})
        line = lines.create(s, plants.create(s, "Sample plant").id, "Sample line")
        s.conn.execute(text("insert into line_member (tenant_id, line_id, user_id, role, display_name) "
                            "values (:t, :l, :u, 'operator', 'Sample operator')"),
                       {"t": tid, "l": line.id, "u": users["operator"]})
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    want = {"owner": (True, True, True), "admin": (True, True, True), "member": (False, True, True),
            "operator": (False, False, True), "viewer": (False, False, False)}
    for who, expected in want.items():
        with tenant_session(engine, tid, users[who]) as s:
            got = tuple(matrix.check(s, a) for a in ("company.settings", "plant_settings.lines", "tickets.create"))
        assert got == expected, who
