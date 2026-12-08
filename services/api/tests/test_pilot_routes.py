"""Pilot routes (brief 107) without a database: scopes per route and the onboarding layout."""
from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from v3_harness import make_client, principal

from api.core.auth import get_authenticator
from api.core.errors import install_error_handlers
from api.routes import pilot

ID = str(uuid.uuid4())

ROUTES = [
    ("get", "/pilot/layout", "plant:read"),
    ("get", f"/lines/{ID}/onboarding", "plant:read"),
    ("post", f"/lines/{ID}/pilot", "plant:write"),
    ("get", f"/lines/{ID}/pilot", "plant:read"),
    ("get", "/pilots", "plant:read"),
    ("patch", f"/pilots/{ID}", "plant:write"),
    ("post", f"/pilots/{ID}/baseline", "plant:write"),
    ("get", f"/lines/{ID}/review-queue", "plant:read"),
    ("get", f"/lines/{ID}/health", "plant:read"),
    ("get", f"/pilots/{ID}/tracker", "plant:read"),
    ("post", f"/pilots/{ID}/results", "plant:write"),
    ("post", f"/pilot-results/{ID}/confirm", "review:write"),
    ("delete", f"/pilot-results/{ID}", "plant:write"),
    ("get", f"/pilots/{ID}/report.pdf", "plant:read"),
]


@pytest.mark.parametrize("method,path,scope", ROUTES)
def test_each_route_needs_its_scope(method, path, scope):
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(pilot.router)
    others = frozenset({"plant:read", "plant:write", "review:read", "review:write", "ingest:write"}) - {scope}

    class Stub:
        def require(self, need):
            async def dep(request):
                p = principal(scopes=others)
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    c = TestClient(app, raise_server_exceptions=False)
    body = {"json": {}} if method in ("post", "patch") else {}
    assert getattr(c, method)(path, **body).status_code == 403, path


def test_every_route_is_listed_above():
    listed = {(m.upper(), p.replace(ID, "{x}")) for m, p, _ in ROUTES}
    have = set()
    for r in pilot.router.routes:
        for m in r.methods:
            path = r.path
            for name in ("line_id", "pilot_id", "result_id"):
                path = path.replace("{" + name + "}", "{x}")
            have.add((m, path))
    assert have == listed


def test_layout_needs_no_database():
    c, _ = make_client(pilot.router)
    lay = c.get("/pilot/layout").json()
    assert [x["label"] for x in lay["cards"]] == ["PLC project", "Robot / HMI backups", "Manuals", "Spares list",
                                                  "CMMS work-order export"]
    assert lay["window_days"] == 90 and "obsolete_no_spare" in lay["headline_templates"]
    assert "parts_found" in lay["result_kinds"] and "hours" in lay["units"]


def test_bad_inputs_are_422_before_any_database_call():
    c, _ = make_client(pilot.router)
    assert c.post(f"/lines/{ID}/pilot", json={"cost_per_hour": -1}).status_code == 422
    assert c.post(f"/pilots/{ID}/results", json={"kind": "vibes", "value": 1, "unit": "parts",
                                                 "summary": "x"}).status_code == 422
    assert c.get(f"/lines/{ID}/health", params={"format": "docx"}).status_code == 422
