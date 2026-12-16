"""E2E (brief 230): access by role on real Postgres with row-level security, over the real org chart, the real app.

The role comes from the person's position; another department's queue and another person's records are refused by the
server; a plant admin widens one page (audited) and a member cannot, not even in SQL; "Request access" makes one ticket
owned by an admin. Read-only toward plant systems. Skips without STORE_TEST_DATABASE_URL (one database per module).
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]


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
        if raw.execute("select to_regclass('public.access_grant')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0230_access.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    with eng.begin() as conn:                    # Supabase's auth.users has it; the local shim does not
        conn.execute(text("alter table auth.users add column if not exists email text"))
    yield eng
    eng.dispose()


def _seed(engine, ids):
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        t = ids["tenant"]
        x("insert into tenant (id, name) values (:t, 'T')", t=t)
        for k, role in (("boss", "owner"), ("lead", "member"), ("tech", "member")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=t, u=ids[k], r=role)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Akron')", p=ids["plant"], t=t)
        seats = {}
        for k, name, boss, level in (("boss", "Bo Boss", None, "director"), ("lead", "Lee Lead", "boss", "lead"),
                                     ("tech", "Tess Tech", "lead", "individual")):
            seats[k] = str(uuid.uuid4())
            x("insert into org_person (tenant_id, id, name, joined) values (:t, :i, :n, true)", t=t, i=ids[k], n=name)
            x("insert into org_position (id, tenant_id, person_id, title, level, reports_to_position_id) "
              "values (:i, :t, :u, :title, :l, :r)", i=seats[k], t=t, u=ids[k], title=f"{name} seat", l=level,
              r=seats.get(boss))


def test_access_by_role_end_to_end(engine, monkeypatch):
    import store
    from fastapi.testclient import TestClient
    from store import org as store_org

    from api.core.auth import Principal, get_authenticator
    from api.main import create_app
    from api.routes import access as routes

    ids = {k: str(uuid.uuid4()) for k in ("tenant", "boss", "lead", "tech", "plant")}
    _seed(engine, ids)
    # Departments through the store, as Settings > Org does it.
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
                yield self.authenticate(request)
            return dependency

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "get_settings", lambda: SimpleNamespace(DATABASE_URL="set", APP_ENV="test"))
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Authn()
    client = TestClient(app)

    def as_(name):
        who.user = ids[name]
        return client

    mine = as_("tech").get("/access/me").json()
    assert mine["role"]["department"] == "maintenance" and mine["role"]["level"] == "individual"
    assert mine["pages"]["tickets"] == "open" and mine["pages"]["settings"] == "none"
    assert mine["visible_people"] == [ids["tech"]] and mine["admin_name"] == "Bo Boss"
    assert as_("lead").get("/access/me").json()["visible_people"] == [ids["lead"], ids["tech"]]
    assert as_("boss").get("/access/me").json()["visible_people"] is None

    queue = f"/departments/quality/work-counts?plant_id={ids['plant']}"
    assert as_("tech").get(queue).status_code == 403
    assert as_("boss").get(queue).status_code == 200
    own = f"/departments/maintenance/work-counts?plant_id={ids['plant']}"
    assert as_("tech").get(own).status_code == 200
    assert as_("tech").get(f"/line-hub/members/{ids['lead']}/owned").status_code == 403
    assert as_("boss").get(f"/line-hub/members/{ids['tech']}/owned").status_code == 200

    wider = {"page_key": "settings", "department": "maintenance", "level": "individual", "access": "read-only"}
    assert as_("tech").put("/access/grants", json=wider).status_code == 403
    assert as_("boss").put("/access/grants", json=wider).status_code == 200
    assert as_("tech").get("/access/me").json()["pages"]["settings"] == "read-only"
    assert as_("lead").get("/access/me").json()["pages"]["settings"] == "none"
    with store.tenant_session(engine, ids["tenant"], ids["tech"]) as s:      # RLS: a member cannot widen or undo in SQL
        assert s.conn.execute(text("delete from access_grant")).rowcount == 0
    with engine.begin() as c:
        row = c.execute(text("select user_id, detail from audit_log where action = 'access.widened'")).one()
        assert str(row.user_id) == ids["boss"] and row.detail["after"] == "read-only"

    first = as_("tech").post("/access/requests", json={"page_key": "settings", "your_name": "Tess Tech"})
    assert first.status_code == 201, first.text
    again = as_("tech").post("/access/requests", json={"page_key": "settings", "your_name": "Tess Tech"}).json()
    assert again["already"] and again["ticket_id"] == first.json()["ticket_id"]
    with engine.begin() as c:
        got = c.execute(text("select owner_id, title from ticket where created_by = :u"), {"u": ids["tech"]}).all()
    assert [(str(r.owner_id), r.title) for r in got] == [(ids["boss"], "Access request: Settings")]
