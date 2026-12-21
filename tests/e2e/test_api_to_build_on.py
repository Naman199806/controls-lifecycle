"""E2E (brief 296): an API other systems can build on.

One flow through the real auth (persistent API keys), the real /v1 routes, the real Postgres and a real HTTP receiver:

1. an admin creates a scoped key (`plant:read`) through /api-keys and subscribes a receiver to stop events;
2. the simulated plant (plantsim) has a stop; it lands in the stop log as the ingest would store it;
3. one dispatch pass: the receiver gets a request whose HMAC signature verifies with the secret shown at subscribe time,
   whose body names the same stop the key reads through GET /v1/stops;
4. the receiver is down for the first try: the retry is backed off, then delivered, byte-identical (same delivery id);
5. a replay re-sends it; another tenant's key sees nothing, and a key cannot subscribe webhooks.
"""
from __future__ import annotations

import json
import sys
import threading
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "plantsim" / "src"))

from plantsim import LineSpec, simulate  # noqa: E402
from v1_support import make_tenant, migrated_engine, seed_plant  # noqa: E402

from api.core import webhooks as hooks  # noqa: E402
from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator  # noqa: E402
from api.core.auth_store_keys import StoreKeyStore  # noqa: E402
from api.core.errors import ErrorMiddleware, install_error_handlers  # noqa: E402
from api.routes import api_keys as key_routes  # noqa: E402
from api.routes.v1 import router as v1_router  # noqa: E402


class Receiver:
    """A real HTTP endpoint on localhost that records every request and answers from a script."""

    def __init__(self):
        self.requests, self.answers = [], []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.requests.append((dict(self.headers), body))
                code = outer.answers.pop(0) if outer.answers else 200
                self.send_response(code)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(scope="module")
def engine():
    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture
def stack(engine, monkeypatch):
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.v1.webhooks._allow_private", lambda: True)      # the receiver is on localhost
    from api.routes.api_keys import StoreApiKeyRepo

    tenant, user = make_tenant(engine, "Build-on A")
    other_tenant, other_user = make_tenant(engine, "Build-on B")
    who = {"admin": Principal("user", user, tenant, frozenset({"admin", "plant:read", "plant:write"}))}

    class Auth(Authenticator):
        def authenticate(self, request):
            if request.headers.get("x-api-key"):
                return super().authenticate(request)
            return who["admin"]

    auth = Auth(AuthConfig(), StoreKeyStore.from_engine(engine))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(key_routes.router)
    app.include_router(v1_router)
    app.dependency_overrides[get_authenticator] = lambda: auth
    app.dependency_overrides[key_routes.get_api_key_repo] = lambda: StoreApiKeyRepo(engine)
    rx = Receiver()
    yield TestClient(app, raise_server_exceptions=False), rx, engine, tenant, (other_tenant, other_user)
    rx.close()


def test_key_subscribe_stop_signed_webhook_retry_replay(stack):
    c, rx, engine, tenant, (other_tenant, other_user) = stack

    # 1. a scoped key, and a subscription
    made = c.post("/api-keys", json={"name": "bi tool", "scopes": ["plant:read"]})
    assert made.status_code == 201, made.text
    key = made.json()["key"]
    sub = c.post("/v1/webhooks", json={"url": rx.url, "events": ["stop.started", "stop.ended"], "description": "bi"})
    assert sub.status_code == 201, sub.text
    secret = sub.json()["secret"]

    # 2. the plant has a stop (plantsim ground truth), stored the way the ingest stores stops
    truth = simulate(LineSpec(seed=7))
    stop = truth.stops[0]
    _, line, machine = seed_plant(engine, tenant)
    with engine.begin() as conn:
        conn.execute(text("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, reason_text) "
                          "values (:t, :l, :m, :k, :a, :b, :rc, :rt)"),
                     dict(t=tenant, l=line, m=machine, k=str(uuid.uuid4()), a=stop.start, b=stop.end, rc=stop.reason_code, rt=stop.reason_text))

    # 3. the receiver is down at first: the attempt fails and is scheduled for later
    rx.answers = [503, 503]
    first = c.post("/v1/webhooks/dispatch").json()
    assert first["sent"] == 2 and first["retrying"] == 2 and first["delivered"] == 0
    assert c.post("/v1/webhooks/dispatch").json()["sent"] == 0                       # backed off, not hammered
    with engine.begin() as conn:
        conn.execute(text("update webhook_delivery set next_attempt_at = now() where tenant_id = :t"), {"t": tenant})
    second = c.post("/v1/webhooks/dispatch").json()
    assert second["delivered"] == 2

    # the receiver verifies what arrived: signed with the secret shown once, same bytes on the retry
    assert len(rx.requests) == 4
    by_type: dict[str, list] = {}
    for headers, body in rx.requests:
        h = {k.lower(): v for k, v in headers.items()}
        assert hooks.verify_signature(secret, h["x-racklore-timestamp"], body, h["x-racklore-signature"])
        by_type.setdefault(h["x-racklore-event"], []).append((h["x-racklore-delivery"], body))
    assert set(by_type) == {"stop.started", "stop.ended"}
    for pair in by_type.values():
        assert pair[0] == pair[1]                                                    # retry == first attempt, byte for byte
    ended = json.loads(by_type["stop.ended"][0][1])
    assert ended["data"]["reason_code"] == stop.reason_code and ended["data"]["line_id"] == line
    assert ended["occurred_at"].endswith("Z") and ended["api_version"] == "v1"

    # the key reads the same stop through the API: the webhook and the pull agree
    pulled = TestClient(c.app).get("/v1/stops", headers={"X-API-Key": key}).json()["items"]
    assert [s["id"] for s in pulled] == [ended["data"]["stop_id"]]
    assert pulled[0]["reason_code"] == stop.reason_code

    # 5. replay sends the same delivery again; scope and tenant boundaries hold
    log = c.get("/v1/webhooks/deliveries", params={"status": "delivered"}).json()["items"]
    assert len(log) == 2 and all(d["attempts"] == 2 for d in log)
    target = next(d for d in log if d["event_type"] == "stop.ended")
    assert c.post(f"/v1/webhooks/deliveries/{target['id']}/replay").status_code == 200
    assert c.post("/v1/webhooks/dispatch").json()["delivered"] == 1
    assert rx.requests[-1][0]["X-Racklore-Delivery"] == target["id"]
    keyed = TestClient(c.app)
    assert keyed.post("/v1/webhooks", headers={"X-API-Key": key}, json={"url": rx.url, "events": ["stop.ended"]}).status_code == 403
    assert keyed.post("/v1/assets", headers={"X-API-Key": key}, json={"line_id": line, "name": "x"}).status_code == 403   # read-only key
    from store import api_keys, tenant_session                                        # a key of another tenant
    with tenant_session(engine, other_tenant, other_user) as s:
        _, other_key = api_keys.create(s, "other", ["plant:read"])
    assert keyed.get("/v1/stops", headers={"X-API-Key": other_key}).json()["items"] == []
    revoked = c.delete(f"/api-keys/{made.json()['record']['id']}")
    assert revoked.status_code == 204 and keyed.get("/v1/stops", headers={"X-API-Key": key}).status_code == 401
