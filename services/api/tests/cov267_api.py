"""Local helpers for the brief-267 coverage tests (api routes): a client whose auth really checks scopes, and a fake
tenant session. Kept separate from v3_harness, whose client bypasses the scope check."""
from __future__ import annotations

from contextlib import contextmanager

import store
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.core.auth import get_authenticator
from api.core.errors import ErrorMiddleware, install_error_handlers
from v3_harness import AsUser, FakeSession


class _StubAuth:
    def __init__(self, who: AsUser):
        self.who = who

    def require(self, scope=None):
        who = self.who

        async def dependency(request):
            p = who.current
            if scope is not None and not p.has_scope(scope):
                raise HTTPException(403, "Not allowed to perform this action")
            request.state.principal = p
            yield p

        return dependency


def make_client(*routers):
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    who = AsUser()
    app.dependency_overrides[get_authenticator] = lambda: _StubAuth(who)
    for r in routers:
        app.include_router(r)
    return TestClient(app, raise_server_exceptions=False), who


def install_session(monkeypatch):
    @contextmanager
    def fake_tenant_session(engine, tenant_id, user_id):
        yield FakeSession(tenant_id=tenant_id, user_id=user_id)

    monkeypatch.setattr(store, "tenant_session", fake_tenant_session)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
