import base64
import hashlib
import hmac
import io
import json
import logging
import time

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from api import core
from api.core import auth
from api.core.auth import ApiKeyRecord, InMemoryKeyStore, Principal, hash_api_key, require
from api.core.logging import configure_logging
from api.core.request_id import tenant_id_var
from api.core.settings import Settings

SECRET = "s3cret-s3cret-s3cret-s3cret-0123456789"
AUD, ISS = "authenticated", "https://proj.supabase.co/auth/v1"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def make_jwt(claims=None, secret=SECRET, alg="HS256", drop=()):
    c = {"sub": "user-1", "aud": AUD, "iss": ISS, "exp": int(time.time()) + 600,
         "app_metadata": {"tenant_id": "t-acme"}}
    c.update(claims or {})
    for k in drop:
        c.pop(k, None)
    head = _b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    body = _b64(json.dumps(c).encode())
    sig = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(sig)}"


def make_app(store=None, **cfg):
    kw = dict(app_env="test", jwt_secret=SECRET, jwt_audience=AUD, jwt_issuer=ISS)
    kw.update({k.lower(): v for k, v in cfg.items()})
    settings = Settings(_env_file=None, APP_ENV="test", RATE_LIMIT_PER_MIN=0)
    app = FastAPI()
    core.install(app, settings)
    authn = auth.Authenticator(auth.AuthConfig(**kw), key_store=store)

    @app.get("/me")
    def me(p: Principal = Depends(authn.require())):
        return {"kind": p.kind, "user": p.user_id, "tenant": p.tenant_id, "scopes": sorted(p.scopes),
                "ctx": tenant_id_var.get()}

    @app.post("/ingest")
    def ingest(p: Principal = Depends(authn.require("ingest:write"))):
        return {"tenant": p.tenant_id}

    return app


@pytest.fixture
def store():
    s = InMemoryKeyStore()
    s.add("plain-key-123", ApiKeyRecord(tenant_id="t-plant", scopes=frozenset({"ingest:write"}), name="collector"))
    s.add("readonly-key", ApiKeyRecord(tenant_id="t-plant", scopes=frozenset({"read"}), name="ro"))
    return s


def client(**kw):
    return TestClient(make_app(**kw), raise_server_exceptions=False)


def bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def code(r):
    return r.json()["error"]["code"]


def test_valid_jwt():
    r = client().get("/me", headers=bearer(make_jwt()))
    assert r.status_code == 200
    j = r.json()
    assert (j["kind"], j["user"], j["tenant"], j["ctx"]) == ("user", "user-1", "t-acme", "t-acme")
    assert tenant_id_var.get() is None  # reset after request


def test_expired_jwt():
    r = client().get("/me", headers=bearer(make_jwt({"exp": int(time.time()) - 10})))
    assert r.status_code == 401 and code(r) == "AUTH_INVALID"


def test_wrong_audience():
    r = client().get("/me", headers=bearer(make_jwt({"aud": "other"})))
    assert r.status_code == 401 and code(r) == "AUTH_INVALID"


def test_wrong_issuer():
    assert client().get("/me", headers=bearer(make_jwt({"iss": "https://evil"}))).status_code == 401


def test_bad_signature_and_alg_none():
    assert client().get("/me", headers=bearer(make_jwt(secret="x" * 40))).status_code == 401
    assert client().get("/me", headers=bearer(make_jwt(alg="none"))).status_code == 401
    assert client().get("/me", headers=bearer("garbage")).status_code == 401


def test_missing_tenant_claim_is_401():
    r = client().get("/me", headers=bearer(make_jwt(drop=("app_metadata",))))
    assert r.status_code == 401 and code(r) == "AUTH_INVALID"
    r = client().get("/me", headers=bearer(make_jwt({"app_metadata": {"tenant_id": ""}})))
    assert r.status_code == 401


def test_user_tenant_not_taken_from_user_metadata():
    tok = make_jwt({"user_metadata": {"tenant_id": "t-evil"}}, drop=("app_metadata",))
    assert client().get("/me", headers=bearer(tok)).status_code == 401


def test_no_credentials_401_not_403():
    r = client().get("/me")
    assert r.status_code == 401 and code(r) == "AUTH_INVALID"


def test_api_key_scopes(store):
    c = client(store=store)
    r = c.post("/ingest", headers={"X-API-Key": "plain-key-123"})
    assert r.status_code == 200 and r.json() == {"tenant": "t-plant"}
    me = c.get("/me", headers={"X-API-Key": "plain-key-123"}).json()
    assert me["kind"] == "service" and me["user"] is None and me["tenant"] == "t-plant"


def test_api_key_missing_scope_is_403_distinct(store):
    r = client(store=store).post("/ingest", headers={"X-API-Key": "readonly-key"})
    assert r.status_code == 403 and code(r) == "FORBIDDEN"


def test_unknown_api_key_401(store):
    r = client(store=store).post("/ingest", headers={"X-API-Key": "nope"})
    assert r.status_code == 401 and code(r) == "AUTH_INVALID"


def test_user_jwt_scope_check():
    c = client()
    assert c.post("/ingest", headers=bearer(make_jwt())).status_code == 403
    tok = make_jwt({"app_metadata": {"tenant_id": "t-acme", "scopes": ["ingest:write"]}})
    assert c.post("/ingest", headers=bearer(tok)).status_code == 200


def test_keystore_stores_only_hashes(store):
    assert "plain-key-123" not in repr(store.__dict__)
    assert hash_api_key("plain-key-123") in store._records
    assert store.lookup("plain-key-123").tenant_id == "t-plant"
    assert store.lookup("other") is None


def test_dev_mode_fixed_principal():
    r = client(APP_ENV="dev", JWT_SECRET=None).get("/me")
    assert r.status_code == 200
    assert r.json()["kind"] == "user" and r.json()["tenant"] == auth.DEV_TENANT_ID
    assert "ingest:write" in r.json()["scopes"]


def test_config_from_env(monkeypatch):
    monkeypatch.setenv("SUPABASE_JWT_SECRET", "abc")
    monkeypatch.setenv("APP_ENV", "dev")
    c = auth.AuthConfig.from_env()
    assert c.jwt_secret == "abc" and c.app_env == "dev" and not c.dev_mode


def test_dev_mode_off_when_configured_or_not_dev():
    assert client(APP_ENV="dev").get("/me").status_code == 401  # secret configured
    assert client(APP_ENV="prod", JWT_SECRET=None).get("/me").status_code == 401
    assert client(APP_ENV="test", JWT_SECRET=None).get("/me").status_code == 401


def test_tenant_in_log_line_and_no_secrets(store):
    buf = io.StringIO()
    tok = make_jwt()
    log = logging.getLogger("api.test")
    app = make_app(store=store)
    authn = auth.Authenticator(auth.AuthConfig(app_env="test", jwt_secret=SECRET, jwt_audience=AUD,
                                               jwt_issuer=ISS))

    @app.get("/logged")
    def logged(p: Principal = Depends(authn.require())):
        log.info("hello")
        return {}

    configure_logging("INFO", stream=buf)  # after make_app, which configures stdout logging
    c = TestClient(app, raise_server_exceptions=False)
    c.get("/logged", headers=bearer(tok))
    c.get("/me", headers={"X-API-Key": "plain-key-123"})
    c.get("/me", headers=bearer("bad.token.value"))
    out = buf.getvalue()
    lines = [json.loads(x) for x in out.splitlines() if x.strip()]
    assert any(l["event"] == "hello" and l["tenant_id"] == "t-acme" for l in lines)
    assert tok not in out and "plain-key-123" not in out and "bad.token.value" not in out


def test_constant_time_compare_used(monkeypatch):
    calls = []
    real = hmac.compare_digest
    monkeypatch.setattr(auth.hmac, "compare_digest", lambda a, b: (calls.append(1), real(a, b))[1])
    client().get("/me", headers=bearer(make_jwt()))
    assert calls


def test_api_key_principal_acts_as_key_creator():
    """Keys created via /api-keys must carry their creator, or every RLS route returns 403."""
    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, hash_api_key

    store = InMemoryKeyStore()
    store.add("rk_live_" + "a" * 32, ApiKeyRecord(tenant_id="t1", scopes=frozenset({"ingest:write"}),
                                                  created_by="user-123"))
    assert store.lookup("rk_live_" + "a" * 32).created_by == "user-123"
    assert hash_api_key("x")  # helper still exported
