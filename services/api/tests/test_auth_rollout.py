"""Every route sits behind core/auth `require(scope)`: 401 without credentials, 403 with the wrong
scope, and both a Supabase JWT user and the legacy INGEST_API_KEY are accepted."""
import base64
import hashlib
import hmac
import io
import json
import time

import pytest
from fastapi.testclient import TestClient

from api.core.auth import hash_api_key
from api.core.logging import configure_logging
from api.main import app
from api.routes import jobs as jobs_routes

SECRET = "rollout-secret-rollout-secret-0123456789"
AUD, ISS = "authenticated", "https://synthetic.supabase.co/auth/v1"

# (method, path, scope). Bodies are omitted on purpose: auth runs before body validation.
ROUTES = [
    ("POST", "/ingest/file", "ingest:write"),
    ("POST", "/jobs/ingest", "ingest:write"),
    ("POST", "/jobs/nameplate", "ingest:write"),
    ("GET", "/jobs/some-job-id", "jobs:read"),
    ("POST", "/storeroom/import", "inventory:write"),
    ("POST", "/match", "inventory:write"),
    ("POST", "/nameplate", "ai:use"),
    ("POST", "/copilot/ask", "ai:use"),
    ("POST", "/verdict", "rules:read"),
]
ALSO_NEEDED = {"/jobs/nameplate": ["ai:use"]}       # the photo goes to the model (brief 321)
ALL_SCOPES = sorted({s for _, _, s in ROUTES})
IDS = [f"{m} {p}" for m, p, _ in ROUTES]


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def make_jwt(scopes, tenant="t-acme", sub="user-1"):
    claims = {"sub": sub, "aud": AUD, "iss": ISS, "exp": int(time.time()) + 600,
              "app_metadata": {"tenant_id": tenant, "scopes": list(scopes)}}
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(claims).encode())
    sig = hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return {"Authorization": f"Bearer {head}.{body}.{_b64(sig)}"}


def code(r):
    return r.json()["error"]["code"]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("API_KEYS_JSON", raising=False)
    monkeypatch.delenv("DEFAULT_TENANT_ID", raising=False)
    monkeypatch.setenv("INGEST_API_KEY", "legacy-key")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    monkeypatch.setenv("SUPABASE_JWT_AUD", AUD)
    monkeypatch.setenv("SUPABASE_JWT_ISS", ISS)
    if not any(getattr(r, "path", "") == "/jobs/ingest" for r in app.routes):
        app.include_router(jobs_routes.router)


@pytest.fixture
def c():
    return TestClient(app, raise_server_exceptions=False)


def test_route_table_covers_every_protected_route():
    open_paths = {"/health", "/ready", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
    served = {(m, r.path) for r in app.routes for m in getattr(r, "methods", ()) or ()
              if r.path not in open_paths and m not in ("HEAD", "OPTIONS")}
    listed = {(m, p.replace("some-job-id", "{job_id}")) for m, p, _ in ROUTES}
    assert served <= listed, served - listed


@pytest.mark.parametrize("method,path,scope", ROUTES, ids=IDS)
def test_missing_auth_is_401(c, method, path, scope):
    r = c.request(method, path)
    assert r.status_code == 401 and code(r) == "AUTH_INVALID"


@pytest.mark.parametrize("method,path,scope", ROUTES, ids=IDS)
def test_bad_key_is_401(c, method, path, scope):
    r = c.request(method, path, headers={"X-API-Key": "not-the-key"})
    assert r.status_code == 401 and code(r) == "AUTH_INVALID"


@pytest.mark.parametrize("method,path,scope", ROUTES, ids=IDS)
def test_wrong_scope_is_403_for_user(c, method, path, scope):
    others = [s for s in ALL_SCOPES if s != scope]
    r = c.request(method, path, headers=make_jwt(others))
    assert r.status_code == 403 and code(r) == "FORBIDDEN"


@pytest.mark.parametrize("method,path,scope", ROUTES, ids=IDS)
def test_wrong_scope_is_403_for_service_key(c, monkeypatch, method, path, scope):
    others = [s for s in ALL_SCOPES if s != scope]
    monkeypatch.setenv("API_KEYS_JSON", json.dumps(
        [{"hash": hash_api_key("narrow-key"), "tenant_id": "t-svc", "scopes": others}]))
    r = c.request(method, path, headers={"X-API-Key": "narrow-key"})
    assert r.status_code == 403 and code(r) == "FORBIDDEN"


@pytest.mark.parametrize("method,path,scope", ROUTES, ids=IDS)
def test_user_admin_scope_does_not_bypass(c, method, path, scope):
    r = c.request(method, path, headers=make_jwt(["admin"]))
    assert r.status_code == 403 and code(r) == "FORBIDDEN"


@pytest.mark.parametrize("method,path,scope", ROUTES, ids=IDS)
def test_jwt_user_with_scope_is_accepted(c, method, path, scope):
    r = c.request(method, path, headers=make_jwt([scope, *ALSO_NEEDED.get(path, [])]))
    assert r.status_code not in (401, 403), r.text


@pytest.mark.parametrize("method,path,scope", ROUTES, ids=IDS)
def test_legacy_key_is_accepted(c, method, path, scope):
    r = c.request(method, path, headers={"X-API-Key": "legacy-key"})
    assert r.status_code not in (401, 403), r.text


@pytest.mark.parametrize("method,path,scope", ROUTES, ids=IDS)
def test_service_key_from_api_keys_json_is_accepted(c, monkeypatch, method, path, scope):
    monkeypatch.setenv("API_KEYS_JSON", json.dumps(
        [{"hash": hash_api_key("svc-key"), "tenant_id": "t-svc", "scopes": [scope, *ALSO_NEEDED.get(path, [])]}]))
    r = c.request(method, path, headers={"X-API-Key": "svc-key"})
    assert r.status_code not in (401, 403), r.text


def test_dev_mode_only_when_app_env_is_dev(c, monkeypatch):
    monkeypatch.delenv("INGEST_API_KEY")
    monkeypatch.delenv("SUPABASE_JWT_SECRET")
    assert c.post("/verdict").status_code == 401
    monkeypatch.setenv("APP_ENV", "development")
    assert c.post("/verdict").status_code == 401
    monkeypatch.setenv("APP_ENV", "dev")
    assert c.post("/verdict").status_code not in (401, 403)


def _access_lines(buf):
    lines = [json.loads(x) for x in buf.getvalue().splitlines() if x.strip()]
    return [l for l in lines if l.get("event") == "request"]


def test_tenant_id_in_access_log(c, monkeypatch):
    monkeypatch.setenv("DEFAULT_TENANT_ID", "t-legacy")
    buf = io.StringIO()
    configure_logging("INFO", stream=buf)
    try:
        c.post("/verdict", headers=make_jwt(["rules:read"], tenant="t-acme"))
        c.post("/verdict", headers={"X-API-Key": "legacy-key"})
        c.post("/verdict")
    finally:
        configure_logging("INFO")
    user, legacy, anon = _access_lines(buf)[-3:]
    assert user["tenant_id"] == "t-acme" and user["path"] == "/verdict"
    assert legacy["tenant_id"] == "t-legacy"
    assert anon["tenant_id"] is None and anon["status"] == 401
    assert "legacy-key" not in buf.getvalue()


@pytest.fixture
def job_wiring(tmp_path, monkeypatch):
    monkeypatch.setenv("CELERY_EAGER", "1")
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps as worker_deps
    from worker.local import dispatch
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    worker_deps.configure(documents=LocalDocumentStore(tmp_path))
    yield
    worker_deps.configure()
    set_store(None)


def test_tenants_cannot_read_each_others_jobs(c, monkeypatch, job_wiring, l5x_bytes):
    scopes = ["ingest:write", "jobs:read"]
    monkeypatch.setenv("API_KEYS_JSON", json.dumps([
        {"hash": hash_api_key("key-a"), "tenant_id": "t-a", "scopes": scopes},
        {"hash": hash_api_key("key-b"), "tenant_id": "t-b", "scopes": scopes},
    ]))
    a = c.post("/jobs/ingest", files={"file": ("a.L5X", l5x_bytes)}, headers={"X-API-Key": "key-a"})
    assert a.status_code == 202, a.text
    job_id = a.json()["job_id"]
    assert c.get(f"/jobs/{job_id}", headers={"X-API-Key": "key-a"}).status_code == 200
    assert c.get(f"/jobs/{job_id}", headers={"X-API-Key": "key-b"}).status_code == 404
    # A JWT user of tenant t-b cannot see it either; one of t-a can.
    assert c.get(f"/jobs/{job_id}", headers=make_jwt(["jobs:read"], tenant="t-b")).status_code == 404
    assert c.get(f"/jobs/{job_id}", headers=make_jwt(["jobs:read"], tenant="t-a")).status_code == 200
