"""Brief 392: a company's API keys, webhooks, integrations and partner connections are its owners' and admins'
(``company.settings``), reads as well as writes. Every other role, and every key without the ``admin`` scope, is refused.
No database: the check runs before any route reads one. Synthetic ids only."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.core.auth import PLANT_SCOPES, Authenticator, AuthConfig, Principal, get_authenticator
from api.core.permissions import get_permission_resolver
from api.main import create_app
from api.routes import api_keys as key_routes

TENANT, USER = str(uuid.uuid4()), str(uuid.uuid4())
ID = str(uuid.uuid4())

#: Every read and every write of the four kinds of page.
CALLS = [("GET", "/api-keys"), ("POST", "/api-keys"), ("PATCH", f"/api-keys/{ID}"), ("DELETE", f"/api-keys/{ID}"),
         ("GET", "/integrations"), ("GET", f"/integrations/{ID}"), ("POST", "/integrations"),
         ("POST", "/integrations/test"), ("POST", f"/integrations/{ID}/sync"), ("DELETE", f"/integrations/{ID}"),
         ("GET", "/partners"), ("GET", f"/partners/{ID}"), ("POST", "/partners"), ("POST", f"/partners/{ID}/sync"),
         ("DELETE", f"/partners/{ID}"),
         ("GET", "/v1/webhooks"), ("GET", "/v1/webhooks/events"), ("GET", "/v1/webhooks/deliveries"),
         ("POST", "/v1/webhooks"), ("PATCH", f"/v1/webhooks/{ID}"), ("DELETE", f"/v1/webhooks/{ID}"),
         ("POST", f"/v1/webhooks/deliveries/{ID}/replay"), ("POST", "/v1/webhooks/dispatch")]

BODIES = {"/api-keys": {"name": "Sample", "scopes": ["plant:read"]}, "/integrations": {"kind": "maintainx"},
          "/integrations/test": {"kind": "maintainx"}, "/partners": {"partner": "copia"},
          "/v1/webhooks": {"url": "https://sample.example/in", "events": ["stop.ended"]}}


class Auth(Authenticator):
    def __init__(self):
        super().__init__(AuthConfig(), None)
        self.principal = None

    def authenticate(self, request):
        return self.principal


@pytest.fixture
def env():
    app, auth = create_app(), Auth()
    owner = SimpleNamespace(is_=False, asked=[])

    def allowed(principal, action):
        owner.asked.append(action)
        return owner.is_

    app.dependency_overrides[get_authenticator] = lambda: auth
    app.dependency_overrides[get_permission_resolver] = lambda: SimpleNamespace(allowed=allowed)
    app.dependency_overrides[key_routes.get_api_key_repo] = lambda: SimpleNamespace(
        create=lambda *a, **k: (_ for _ in ()).throw(AssertionError("a refused call reached the store")))
    return SimpleNamespace(client=TestClient(app, raise_server_exceptions=False), auth=auth, owner=owner)


def _call(env, method, path):
    body = {"json": BODIES.get(path, {"active": False, "line_ids": [ID]})} if method in ("POST", "PATCH") else {}
    return env.client.request(method, path, **body)


@pytest.mark.parametrize("method,path", CALLS)
def test_a_member_who_is_not_an_owner_or_admin_is_refused(env, method, path):
    """Operator, technician, engineer and manager alike: the matrix gives ``company.settings`` to nobody."""
    env.auth.principal = Principal("user", USER, TENANT, PLANT_SCOPES)
    got = _call(env, method, path)
    assert got.status_code == 403, got.text
    assert env.owner.asked and set(env.owner.asked) == {"company.settings"}


@pytest.mark.parametrize("method,path", CALLS)
def test_a_key_without_the_admin_scope_is_refused(env, method, path):
    env.owner.is_ = True                                       # the matrix passes every key: the scope must not
    env.auth.principal = Principal("service", USER, TENANT, frozenset({"read", "plant:read", "plant:write"}))
    assert _call(env, method, path).status_code == 403


@pytest.mark.parametrize("path", ["/integrations", "/integrations/test", "/partners"])
def test_an_owner_may_not_name_a_secret_our_host_holds(env, path):
    env.owner.is_ = True
    env.auth.principal = Principal("user", USER, TENANT, PLANT_SCOPES)
    body = {"/integrations": {"kind": "maintainx", "secret_env": "CMMS_SAMPLE"},
            "/integrations/test": {"kind": "maintainx", "secret_env": "CMMS_SAMPLE"},
            "/partners": {"partner": "copia", "org": "sample", "secret_env": "PARTNER_SAMPLE"}}[path]
    got = env.client.post(path, json=body)
    assert got.status_code == 403 and "Racklore staff" in got.json()["detail"], got.text


@pytest.mark.parametrize("scope", ["oem:read", "oem:write"])
def test_an_owner_cannot_mint_a_key_for_the_equipment_builders_portal(env, scope):
    env.owner.is_ = True
    env.auth.principal = Principal("user", USER, TENANT, PLANT_SCOPES)
    got = env.client.post("/api-keys", json={"name": "Sample", "scopes": [scope]})
    assert got.status_code == 422, got.text
