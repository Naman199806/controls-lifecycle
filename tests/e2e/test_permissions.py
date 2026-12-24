"""E2E (brief 206): an admin makes a shift-board link (30-day expiry), sees it in the one list, tightens a permission and
watches a maintenance user get refused; a member cannot change permissions or links; the admin revokes the board link and
the public page stops; the audit trail says who did each thing, from which device and address, with before/after.

Real api.main app and Postgres with row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module).
Read-only toward plant systems.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SECRET = "test-secret-tenants"
SCOPES = ["plant:read", "plant:write"]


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
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def _jwt(user: str, tenant: str) -> str:
    def b64(b: bytes) -> str:
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    claims = {"sub": user, "aud": "authenticated", "exp": int(time.time()) + 300,
              "app_metadata": {"tenant_id": tenant, "scopes": SCOPES}}
    head, body = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()), b64(json.dumps(claims).encode())
    return f"{head}.{body}." + b64(hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())


def test_admin_tightens_and_revokes_member_is_refused_and_everything_is_audited(engine, monkeypatch):
    from fastapi.testclient import TestClient
    from store import personas, plants, tenant_session

    from api.core.auth import AuthConfig, Authenticator, get_authenticator
    from api.main import create_app
    from api.routes import routing

    users: dict[str, str] = {}
    with engine.begin() as conn:
        tid = str(conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"E2E perm {uuid.uuid4().hex[:6]}"}).scalar_one())
        for key, role in (("boss", "owner"), ("mo", "member")):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": tid, "u": uid, "r": role})
            users[key] = str(uid)
    with tenant_session(engine, tid, users["boss"]) as s:
        plant = plants.create(s, "Plant 1")
        personas.set_profile(s, uuid.UUID(users["mo"]), persona="maintenance")
        s.conn.execute(text("update member_profile set job = 'technician' where tenant_id = :t and user_id = :u"),
                       {"t": tid, "u": users["mo"]})     # brief 335: the job, not the view, is the role
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routing, "get_engine", lambda: engine)
    monkeypatch.setenv("DATABASE_URL", _url())          # the audit middleware writes its rows to the database
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="test", jwt_secret=SECRET), None)
    c = TestClient(app, raise_server_exceptions=False)
    boss = {"Authorization": "Bearer " + _jwt(users["boss"], tid), "User-Agent": "Mozilla/5.0 (iPad; CPU OS 17_0)", "X-Forwarded-For": "203.0.113.20"}
    mo = {"Authorization": "Bearer " + _jwt(users["mo"], tid)}

    # 1. A board link with the default 30-day expiry, listed in one place, open without login.
    made = c.post("/settings/links", json={"plant_id": str(plant.id), "kind": "board", "your_name": "Erin"}, headers=boss)
    assert made.status_code == 201, made.text
    token = made.json()["token"]
    assert c.get(f"/public/board/{token}").status_code == 200
    items = c.get("/settings/links", headers=boss).json()["items"]
    assert [i["kind"] for i in items] == ["board"] and items[0]["created_by"] == users["boss"] and items[0]["expires_at"]

    # 2. A member cannot read the link list, change permissions or revoke.
    assert c.get("/settings/links", headers=mo).status_code == 403
    assert c.put("/settings/permissions", json={"overrides": []}, headers=mo).status_code == 403
    assert c.delete(f"/settings/links/{made.json()['id']}", headers=mo).status_code == 403
    assert c.get(f"/public/board/{token}").status_code == 200                      # the refused revoke changed nothing

    # 3. The admin tightens; the matrix page tells the maintenance user what they may still do.
    assert c.put("/settings/permissions", headers=boss,
                 json={"overrides": [{"action": "tickets.close", "role": "maintenance"}]}).status_code == 200
    me = c.get("/settings/permissions", headers=mo).json()["me"]
    assert me["role"] == "maintenance" and "tickets.close" not in me["allowed"] and "tickets.create" in me["allowed"]

    # 4. Revoke: the public page stops at once.
    assert c.delete(f"/settings/links/{made.json()['id']}", headers=boss).status_code == 204
    assert c.get(f"/public/board/{token}").status_code == 404
    assert c.get("/settings/links", headers=boss).json()["items"] == []

    # 5. The audit trail names each change with who, device, address and before/after (and the refused attempts exist as 403 rows).
    page = c.get("/audit", params={"limit": 100}, headers=boss).json()["items"]
    mine = {i["action"]: i for i in page if i["source"] == "app"}
    assert {"link.created", "permissions.changed", "link.revoked"} <= set(mine)
    changed = mine["permissions.changed"]
    assert changed["user_id"] == users["boss"] and changed["detail"]["device"] == "tablet" and changed["detail"]["ip"] == "203.0.113.20"
    assert changed["detail"]["before"]["denied"] == 0 and changed["detail"]["after"]["denied"] == 1
    refused = [i for i in page if i["source"] == "api" and i["user_id"] == users["mo"] and i["status_code"] == 403]
    assert refused, "the member's refused attempts should be in the trail"
    csv_text = c.get("/audit/export.csv", headers=boss).text
    assert "link.revoked" in csv_text and "203.0.113.20" in csv_text
