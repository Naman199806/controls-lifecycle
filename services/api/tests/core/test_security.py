"""Brief 295: security headers, rate limits per user/key, session age and re-auth, audit classification and export."""
from __future__ import annotations

import base64
import csv
import io
import json
import time
from datetime import datetime, timezone

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from api.core.auth import Principal
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.core.rate_limit import InMemoryTokenBucket
from api.core.security import (
    SecurityHeadersMiddleware, SecurityRateLimitMiddleware, classify_action, recent_auth)
from api.core.security_audit import CATEGORIES, entries_to_csv, entries_to_json, select_entries


def _jwt(**claims) -> str:
    def b(d): return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{b({'alg': 'HS256'})}.{b(claims)}.sig"


def make(per_min_write=3, per_min_signin=2, clock=None, principal=None):
    app = FastAPI()
    install_error_handlers(app)
    store = InMemoryTokenBucket(clock=clock or time.monotonic)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(SecurityRateLimitMiddleware, write_per_min=per_min_write, sign_in_per_min=per_min_signin,
                       store=store)
    app.add_middleware(SecurityHeadersMiddleware, hsts=True)
    who = principal or Principal("user", "u1", "t1", frozenset({"plant:write"}))

    @app.post("/things")
    def create(): return {"ok": True}

    @app.get("/things")
    def read(): return []

    @app.post("/security/sign-in-events")
    def sign_in(): return {"ok": True}

    @app.get("/health")
    def health(): return {"ok": True}

    @app.get("/custom-csp")
    def custom():
        from fastapi.responses import JSONResponse
        return JSONResponse({}, headers={"Content-Security-Policy": "frame-ancestors https://a.example"})

    async def principal_dep(): return who
    app.state.who = who

    @app.post("/admin/change")
    def admin_change(p=Depends(recent_auth(principal_dep, max_age_s=900, session_max_s=3600))): return {"ok": True}

    return TestClient(app, raise_server_exceptions=False)


# ---- headers ---------------------------------------------------------------------------------------------

def test_headers_on_every_response_including_errors():
    c = make()
    for r in (c.get("/things"), c.get("/missing")):
        h = r.headers
        assert h["strict-transport-security"].startswith("max-age=31536000")
        assert "includeSubDomains" in h["strict-transport-security"]
        assert h["x-content-type-options"] == "nosniff"
        assert h["x-frame-options"] == "DENY"
        assert h["referrer-policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in h["content-security-policy"]
        assert "unsafe-inline" not in h["content-security-policy"] and "unsafe-eval" not in h["content-security-policy"]
        assert "cache-control" not in h   # a blanket no-store defeats browsers' CORS preflight cache: a request storm


def test_a_route_that_sets_its_own_csp_keeps_it():
    r = make().get("/custom-csp")
    assert r.headers["content-security-policy"] == "frame-ancestors https://a.example"
    assert "x-frame-options" not in r.headers   # would contradict an allowed embed origin


def test_hsts_can_be_off_for_plain_http_dev():
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware, hsts=False)

    @app.get("/x")
    def x(): return {}
    assert "strict-transport-security" not in TestClient(app).get("/x").headers


# ---- rate limits -----------------------------------------------------------------------------------------

def test_writes_are_limited_per_credential_and_reads_are_not():
    c = make(per_min_write=3)
    a = {"Authorization": "Bearer " + _jwt(sub="u1")}
    b = {"X-API-Key": "key-b"}
    assert [c.post("/things", headers=a).status_code for _ in range(3)] == [200, 200, 200]
    r = c.post("/things", headers=a)
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"
    assert int(r.headers["retry-after"]) >= 1
    assert "strict-transport-security" in r.headers          # headers also on a 429
    assert c.post("/things", headers=b).status_code == 200   # another credential has its own bucket
    assert all(c.get("/things", headers=a).status_code == 200 for _ in range(10))


def test_sign_in_route_has_its_own_tighter_limit_per_address():
    c = make(per_min_write=100, per_min_signin=2)
    codes = [c.post("/security/sign-in-events").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_bucket_refills_with_time():
    now = [0.0]
    c = make(per_min_write=2, clock=lambda: now[0])
    h = {"X-API-Key": "k"}
    assert [c.post("/things", headers=h).status_code for _ in range(3)] == [200, 200, 429]
    now[0] += 31
    assert c.post("/things", headers=h).status_code == 200


def test_health_is_never_limited():
    c = make(per_min_write=1)
    assert all(c.get("/health").status_code == 200 for _ in range(20))


def test_a_collectors_uploads_have_their_own_larger_allowance():
    """Four connections with an upload a second each are 240 a minute from one login; the general limit is 120."""
    app = FastAPI()
    app.add_middleware(SecurityRateLimitMiddleware, write_per_min=5, sign_in_per_min=5,
                       store=InMemoryTokenBucket(clock=lambda: 0.0))

    @app.post("/connections/{cid}/collector/signals")
    def upload(cid: str): return {}

    @app.post("/things")
    def things(): return {}
    c, who = TestClient(app), {"Authorization": "Bearer t"}
    said = [c.post(f"/connections/{n % 4}/collector/signals", headers=who).status_code for n in range(51)]
    assert said == [200] * 50 + [429]
    assert [c.post("/things", headers=who).status_code for _ in range(6)] == [200] * 5 + [429]    # untouched by them


def test_raw_credentials_are_not_used_as_bucket_keys():
    store = InMemoryTokenBucket()
    app = FastAPI()
    app.add_middleware(SecurityRateLimitMiddleware, write_per_min=5, sign_in_per_min=5, store=store)

    @app.post("/x")
    def x(): return {}
    TestClient(app).post("/x", headers={"X-API-Key": "super-secret-key"})
    assert store._buckets and not any("super-secret-key" in k for k in store._buckets)


# ---- session age and re-auth ----------------------------------------------------------------------------

def test_admin_change_needs_a_recent_sign_in():
    now = int(time.time())
    c = make()
    fresh = {"Authorization": "Bearer " + _jwt(sub="u1", iat=now - 60)}
    stale = {"Authorization": "Bearer " + _jwt(sub="u1", iat=now - 1800)}
    assert c.post("/admin/change", headers=fresh).status_code == 200
    r = c.post("/admin/change", headers=stale)
    assert r.status_code == 401 and r.headers["x-reauth-required"] == "true"
    assert "sign in again" in r.json()["detail"].lower()


def test_session_older_than_the_maximum_is_refused_even_when_recently_refreshed():
    now = int(time.time())
    c = make()
    # auth_time is when the person typed their credentials; iat is only the last token refresh
    old = {"Authorization": "Bearer " + _jwt(sub="u1", iat=now - 10, auth_time=now - 7200)}
    r = c.post("/admin/change", headers=old)
    assert r.status_code == 401 and r.headers["x-reauth-required"] == "true"
    ok = {"Authorization": "Bearer " + _jwt(sub="u1", iat=now - 10, auth_time=now - 120)}
    assert c.post("/admin/change", headers=ok).status_code == 200


def test_token_without_a_time_claim_is_treated_as_stale():
    c = make()
    assert c.post("/admin/change", headers={"Authorization": "Bearer " + _jwt(sub="u1")}).status_code == 401


def test_api_keys_are_not_sessions():
    p = Principal("service", "u1", "t1", frozenset({"admin"}))
    c = make(principal=p)
    assert c.post("/admin/change", headers={"X-API-Key": "k"}).status_code == 200


# ---- audit classification and export --------------------------------------------------------------------

@pytest.mark.parametrize("method,route,expected", [
    ("PUT", "/settings/permissions", "permission_change"),
    ("POST", "/api-keys", "admin_change"),
    ("DELETE", "/api-keys/{key_id}", "admin_change"),
    ("PUT", "/settings/compliance", "admin_change"),
    ("PUT", "/plants/{plant_id}/security", "admin_change"),
    ("PUT", "/access/grants", "permission_change"),
    ("POST", "/tenant/export", "data_export"),
    ("GET", "/audit/export.csv", "data_export"),
    ("GET", "/lines/{line_id}/evidence.zip", "data_export"),
    ("GET", "/security/audit-log/export", "data_export"),
    ("POST", "/security/sign-in-events", "sign_in"),
    ("POST", "/lines/{line_id}/loto", None),
    ("POST", "/tickets", None),
])
def test_classify_action(method, route, expected):
    assert classify_action(method, route) == expected


class E:
    def __init__(self, id, method, route, action=None, source="api", status=200, user="u1", detail=None):
        self.id, self.method, self.route, self.source, self.status_code = id, method, route, source, status
        self.action = action or f"{method} {route}"
        self.at = datetime(2026, 12, 1, 8, id, tzinfo=timezone.utc)
        self.user_id, self.detail, self.request_id = user, detail or {"ip": "10.0.0.5"}, f"rq{id}"
        self.line_id = self.machine_id = self.target_table = self.target_id = None


ENTRIES = [
    E(1, "PUT", "/settings/permissions"), E(2, "POST", "/tickets"), E(3, "POST", "/tenant/export"),
    E(4, None, None, action="auth.sign_in", source="app", detail={"ip": "10.0.0.9", "method": "sso"}),
    E(5, "DELETE", "/api-keys/{key_id}", status=403),
]


def test_select_entries_keeps_only_security_relevant_rows_and_labels_them():
    got = select_entries(ENTRIES)
    assert [(e.id, cat) for e, cat in got] == [(5, "admin_change"), (4, "sign_in"), (3, "data_export"),
                                                (1, "permission_change")]
    assert set(CATEGORIES) == {"admin_change", "permission_change", "sign_in", "data_export"}


def test_select_entries_filters_by_category():
    got = select_entries(ENTRIES, categories={"sign_in"})
    assert [e.id for e, _ in got] == [4]


def test_csv_has_a_fixed_header_and_is_formula_safe():
    e = E(6, "POST", "/api-keys", user="=cmd|' /C calc'!A0")
    body = entries_to_csv(select_entries([e]))
    rows = list(csv.reader(io.StringIO(body)))
    assert rows[0] == ["id", "at", "category", "action", "user_id", "method", "route", "status_code", "source",
                       "ip", "request_id"]
    assert rows[1][4].startswith("'=")


def test_json_export_carries_tenant_retention_and_rows():
    doc = json.loads(entries_to_json(select_entries(ENTRIES), tenant_id="t1", retention_days=730,
                                     generated_at=datetime(2026, 12, 2, tzinfo=timezone.utc)))
    assert doc["tenant_id"] == "t1" and doc["retention_days"] == 730 and doc["sample"] is False
    assert doc["count"] == 4 and doc["entries"][0]["category"] == "admin_change"
    assert doc["entries"][0]["ip"] == "10.0.0.5"
    assert "detail" not in doc["entries"][0]          # only named, safe fields leave the system


def test_install_security_follows_the_global_limits_off_switch(monkeypatch):
    from api.core.security import install_security

    def limit(env):
        for k in ("RATE_LIMIT_PER_MIN", "SECURITY_WRITE_PER_MIN"):
            monkeypatch.delenv(k, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        app = FastAPI()
        install_security(app)
        return next(m for m in app.user_middleware if m.cls is SecurityRateLimitMiddleware).kwargs["write_per_min"]

    assert limit({}) == 120
    assert limit({"RATE_LIMIT_PER_MIN": "0"}) == 0
    assert limit({"RATE_LIMIT_PER_MIN": "0", "SECURITY_WRITE_PER_MIN": "30"}) == 30


def test_no_cross_origin_isolation_headers_on_the_api():
    # CORP same-site would block <img>/downloads served to a web app on another site; keep the API embeddable by it.
    r = make().get("/things")
    assert "cross-origin-resource-policy" not in r.headers and "cross-origin-opener-policy" not in r.headers
