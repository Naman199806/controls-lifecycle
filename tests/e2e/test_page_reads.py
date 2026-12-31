"""E2E (brief 386): the reads `GET /access/me` calls refused are refused by the real routes, and the others are not, on
real Postgres with row-level security. A role changed by the admin changes the list at the next question, and another
company's plant is in nobody's list. Sample data only. Skips without STORE_TEST_DATABASE_URL."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from test_access_by_role import _seed, engine  # noqa: F401  (the same sample company and fixture)


def test_the_refused_list_is_what_the_routes_answer(engine, monkeypatch):  # noqa: F811
    import store
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    from store import org as store_org

    from api import access_reads
    from api.core.auth import Principal, get_authenticator
    from api.main import create_app
    from api.routes import access as routes

    ids = {k: str(uuid.uuid4()) for k in ("tenant", "boss", "lead", "tech", "plant")}
    _seed(engine, ids)
    other_tenant, other_plant = str(uuid.uuid4()), str(uuid.uuid4())
    with engine.begin() as c:
        c.execute(text("insert into tenant (id, name) values (:t, 'Sample other company')"), {"t": other_tenant})
        c.execute(text("insert into plant (id, tenant_id, name) values (:p, :t, 'Sample other plant')"),
                  {"p": other_plant, "t": other_tenant})
    with store.tenant_session(engine, ids["tenant"], ids["boss"]) as s:
        seats = {p.person_id: p.id for p in store_org.load(s).positions}
        for name, dept in (("boss", "plant_leadership"), ("lead", "maintenance"), ("tech", "maintenance")):
            store_org.update_position(s, seats[ids[name]], {"department": dept})

    who = SimpleNamespace(user=ids["tech"])

    class Authn:
        def authenticate(self, request):
            return Principal("user", who.user, ids["tenant"], frozenset({"plant:read", "plant:write"}))

        def require(self, scope):
            async def dependency(request):
                principal = self.authenticate(request)
                if scope and not principal.has_scope(scope):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield principal
            return dependency

    from api.core.settings import get_settings

    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    get_settings.cache_clear()
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "get_settings", lambda: SimpleNamespace(DATABASE_URL="set", APP_ENV="test"))
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Authn()
    client = TestClient(app, raise_server_exceptions=False)

    with engine.begin() as c:
        departments = [str(r.id) for r in c.execute(text("select id from org_department where tenant_id = :t"), {"t": ids["tenant"]})]

    def url(path: str) -> str:
        return path.replace("{tenant_id}", ids["tenant"]).replace("{plant_id}", ids["plant"])

    asked = [p for p in (*access_reads.STAFF, *access_reads.ADMINS, *access_reads.COMPANY) if p != "/oem/me"] + [
        "/company/overview", "/org/health", "/portfolio", "/connections", "/my-team/departments",
        "/departments/quality/work", "/departments/maintenance/work",
        f"/plants/{ids['plant']}/overview", f"/my-team/departments?plant_id={ids['plant']}",
        *(f"/my-team/departments/{d}" for d in departments)]
    assert departments

    def check(name: str) -> set[str]:
        who.user = ids[name]
        me = client.get("/access/me")
        assert me.status_code == 200, me.text
        refused = set(me.json()["refused"])
        assert not any(other_plant in p for p in refused)
        for path in asked:
            status = client.get(url(path)).status_code
            if path in refused:
                assert status == 403, (name, path, status)
            else:
                assert status != 403, (name, path, status)
        return refused

    tech, boss = check("tech"), check("boss")
    assert "/tenant/exports" in tech and "/tenant/exports" not in boss
    assert "/my-team/departments" in tech and "/my-team/departments" not in boss

    with store.tenant_session(engine, ids["tenant"], ids["boss"]) as s:       # the admin moves the technician
        seats = {p.person_id: p.id for p in store_org.load(s).positions}
        store_org.update_position(s, seats[ids["tech"]], {"department": "plant_leadership"})
    assert "/my-team/departments" not in check("tech")
