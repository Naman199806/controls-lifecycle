"""Brief 230: /access and the app-wide read check, with a fake source (no database)."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from store.access import Facts, Grant

from api.core.auth import Principal, get_authenticator
from api.core.permissions import get_permission_resolver
from api.main import create_app
from api.routes.access import get_source_factory

ME = "0193b000-0000-7000-8000-000000000001"
OTHER = "0193b000-0000-7000-8000-000000000002"
BELOW = "0193b000-0000-7000-8000-000000000003"

BASE = Facts(user_id=ME, department="quality", level="individual", persona="manager", org_configured=True, admin=False,
             has_reports=False, contribution_off=False, visible_people=(ME, BELOW))


class Fake:
    def __init__(self):
        self.f, self.stored, self.asked = BASE, [], []

    def facts(self):
        return self.f

    def grants(self):
        return self.stored

    def add_grant(self, g):
        self.stored.append(g)

    def remove_grant(self, page, department, level):
        self.stored = [g for g in self.stored if (g.page_key, g.department, g.level) != (page, department, level)]

    def department_key(self, value):
        return {"dept-uuid": "npi"}.get(value, value)

    def department_ids(self):
        return {"dept-uuid": "npi"}

    def admin_name(self):
        return "Dana Ortiz"

    def request_access(self, label, your_name):
        self.asked.append((label, your_name))
        return {"ticket_id": "t1", "number": 1002, "admin_name": "Dana Ortiz", "already": False}


class Authn:
    def __init__(self, kind="user"):
        self.kind = kind

    def authenticate(self, request):
        return Principal(self.kind, ME, "tenant-1", frozenset({"plant:read", "plant:write"}))

    def require(self, scope):
        async def dependency(request):
            yield self.authenticate(request)
        return dependency


class Allow:
    def __init__(self, ok):
        self.ok = ok

    def allowed(self, principal, action):
        return self.ok


def client(fake, *, kind="user", admin_writes=True):
    app = create_app()

    @contextmanager
    def source(principal):
        yield fake

    app.dependency_overrides[get_source_factory] = lambda: source
    app.dependency_overrides[get_authenticator] = lambda: Authn(kind)
    app.dependency_overrides[get_permission_resolver] = lambda: Allow(admin_writes)
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def fake():
    return Fake()


def test_me_derives_the_role_from_the_position_not_the_persona(fake):
    body = client(fake).get("/access/me").json()
    assert body["role"]["department"] == "quality" and body["role"]["legacy_role"] == "quality"
    assert body["pages"]["tickets"] == "open" and body["pages"]["settings"] == "none"
    assert body["departments"]["quality"] == "open" and body["departments"]["npi"] == "none"
    assert body["department_ids"] == {"dept-uuid": "npi"} and body["admin_name"] == "Dana Ortiz"


def test_another_departments_queue_is_refused_by_the_server(fake):
    c = client(fake)
    for path in ("/departments/npi/work", "/departments/npi/work-counts"):
        r = c.get(path, params={"plant_id": ME})
        assert r.status_code == 403, path
        assert "plant admin" in r.json()["detail"]


def test_own_department_leadership_admins_and_api_keys_pass_the_check(fake):
    url, q = "/departments/npi/work-counts", {"plant_id": ME}
    for f in (replace(BASE, department="npi"), replace(BASE, department="plant_leadership"), replace(BASE, admin=True),
              replace(BASE, org_configured=False, department=None)):
        fake.f = f
        assert client(fake).get(url, params=q).status_code != 403, f
    fake.f = BASE
    assert client(fake, kind="service").get(url, params=q).status_code != 403


def test_another_persons_records_need_can_see(fake):
    c = client(fake)
    assert c.get(f"/line-hub/members/{OTHER}/owned").status_code == 403
    assert c.get(f"/line-hub/members/{BELOW}/owned").status_code != 403
    fake.f = replace(BASE, visible_people=None)
    assert client(fake).get(f"/line-hub/members/{OTHER}/owned").status_code != 403


def test_admin_only_reads_stay_closed_without_an_org_chart(fake):
    fake.f = replace(BASE, org_configured=False, department=None, persona="manager")
    assert client(fake).get("/settings/links").status_code == 403


def test_shared_reads_are_not_touched(fake):
    fake.facts = lambda: (_ for _ in ()).throw(AssertionError("asked for a shared record"))
    assert client(fake).get("/health").status_code == 200


def test_widening_is_limited_and_then_applies(fake):
    c = client(fake)
    body = {"page_key": "settings", "department": "quality", "level": None, "access": "read-only"}
    assert c.put("/access/grants", json=body).status_code == 200
    assert fake.stored == [Grant("settings", "quality", None, "read-only")]
    assert c.get("/access/me").json()["pages"]["settings"] == "read-only"
    for bad in ({**body, "page_key": "admin"}, {**body, "page_key": "tickets"}, {**body, "page_key": "people"}):
        assert c.put("/access/grants", json=bad).status_code == 422, bad
    assert c.put("/access/grants", json={**body, "access": "none"}).status_code == 422
    gone = c.request("DELETE", "/access/grants", json={k: body[k] for k in ("page_key", "department", "level")})
    assert gone.status_code == 200 and fake.stored == []


def test_only_an_admin_may_widen(fake):
    body = {"page_key": "settings", "department": "quality", "access": "open"}
    assert client(fake, admin_writes=False).put("/access/grants", json=body).status_code == 403
    assert fake.stored == []


def test_the_matrix_lists_every_page(fake):
    rows = client(fake).get("/access/matrix").json()["rows"]
    assert {"home", "settings", "department", "people"} <= {r["key"] for r in rows}


def test_anyone_can_ask_for_a_page_and_the_admin_is_named(fake):
    c = client(fake)
    r = c.post("/access/requests", json={"page_key": "settings", "your_name": "Avery"})
    assert r.status_code == 201 and r.json()["admin_name"] == "Dana Ortiz"
    assert fake.asked == [("Settings", "Avery")]
    assert c.post("/access/requests", json={"page_key": "nope"}).status_code == 422
