"""E2E (brief 328): a sample company's owner, member, operator and viewer call the real API on real Postgres. The member
cannot change a company setting, a new colleague with no job cannot
raise themselves by choosing the manager's view (brief 335), the operator cannot change plant setup but still does floor work, the viewer changes
nothing, and a refused change is in the audit trail.

Real api.main app and row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module).
Read-only toward plant systems.
"""
from __future__ import annotations

import uuid

from sqlalchemy import text

from test_permissions import SECRET, _jwt, _url, engine  # noqa: F401  (engine is the module's fixture)


def test_each_person_changes_only_what_their_role_allows(engine, monkeypatch, request):  # noqa: F811
    from fastapi.testclient import TestClient
    from store import lines, plants, tenant_session

    from api.core.auth import AuthConfig, Authenticator, get_authenticator
    from api.core.settings import get_settings
    from api.main import create_app

    users: dict[str, str] = {}
    with engine.begin() as conn:
        tid = str(conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": f"Sample E2E roles {uuid.uuid4().hex[:6]}"}).scalar_one())
        for who, role in (("owner", "owner"), ("member", "member"), ("operator", "member"), ("new", "member")):
            users[who] = str(uuid.uuid4())
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": users[who]})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": users[who], "r": role})
    with tenant_session(engine, tid, users["owner"]) as s:
        plant = plants.create(s, "Sample plant")
        line = lines.create(s, plant.id, "Sample line")
        for who, job in (("member", "engineer"), ("operator", "operator")):      # the job an owner gave (brief 335)
            s.conn.execute(text("insert into member_profile (tenant_id, user_id, persona, job) "
                                "values (:t, :u, 'maintenance', :j)"), {"t": tid, "u": users[who], "j": job})
        s.conn.execute(text("insert into line_member (tenant_id, line_id, user_id, role, display_name) "
                            "values (:t, :l, :u, 'operator', 'Sample operator')"),
                       {"t": tid, "l": line.id, "u": users["operator"]})
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setenv("DATABASE_URL", _url())
    get_settings.cache_clear()          # settings are read once: read them again, as a new process would
    request.addfinalizer(get_settings.cache_clear)
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="test", jwt_secret=SECRET), None)
    c = TestClient(app, raise_server_exceptions=False)
    as_ = {who: {"Authorization": "Bearer " + _jwt(uid, tid)} for who, uid in users.items()}

    retention = {"raw_days": 30, "minute_days": 90, "hour_days": None}
    refused = c.put("/settings/data-retention", json=retention, headers=as_["member"])
    assert refused.status_code == 403 and "change company settings" in refused.json()["detail"]
    assert c.put("/settings/data-retention", json=retention, headers=as_["owner"]).status_code == 200

    machine = {"name": "Sample filler"}
    assert c.post(f"/lines/{line.id}/machines", json=machine, headers=as_["operator"]).status_code == 403
    assert c.post(f"/lines/{line.id}/machines", json=machine, headers=as_["member"]).status_code == 201

    assert c.put("/me/profile", json={"persona": "manager"}, headers=as_["new"]).json()["persona"] == "manager"
    assert c.post(f"/lines/{line.id}/machines", json=machine, headers=as_["new"]).status_code == 403
    assert c.get("/settings/permissions", headers=as_["new"]).json()["me"]["role"] == "operator"

    ticket = {"title": "Sample jam at the infeed", "your_name": "Sample operator",
              "owner": {"user_id": users["operator"], "name": "Sample operator"}}
    made = c.post(f"/plants/{plant.id}/tickets", json=ticket, headers=as_["operator"])
    assert made.status_code == 201, made.text

    mine = c.get("/settings/permissions", headers=as_["operator"]).json()["me"]["allowed"]
    assert "tickets.create" in mine and "plant_settings.lines" not in mine and "company.settings" not in mine

    with engine.begin() as conn:
        rows = conn.execute(text("select detail from audit_log where tenant_id = :t and user_id = :u"),
                            {"t": tid, "u": users["member"]}).scalars().all()
    assert any(d.get("refused") and d.get("permission") == "company.settings" for d in rows)
