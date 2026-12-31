"""E2E (brief 392): a company's owner manages their own API keys, webhooks, integrations and partner connections, on
real Postgres with row-level security. They never read, change or list another company's, and their operator,
technician, engineer and manager are refused. Sample data only. Skips without STORE_TEST_DATABASE_URL."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import text

from test_access_by_role import _seed, engine  # noqa: F401  (the same sample company and fixture)
from test_integrations_routes import VAULT_SHIM

#: Sample values, built from parts so no scanner takes them for real keys.
SAMPLE_TOKEN = "-".join(("sample", "partner", "token"))


def _company(engine, name):
    ids = {k: str(uuid.uuid4()) for k in ("tenant", "boss", "lead", "tech", "plant")}
    _seed(engine, ids)
    with engine.begin() as c:
        c.execute(text("update tenant set name = :n where id = :t"), {"n": name, "t": ids["tenant"]})
    return ids


def test_an_owner_keeps_their_own_company_and_nobody_elses(engine, monkeypatch):  # noqa: F811
    import store
    from store import org as store_org

    from api.core.auth import PLANT_SCOPES, AuthConfig, Authenticator, Principal, get_authenticator
    from api.core.settings import get_settings
    from api.main import create_app

    with engine.begin() as c:
        c.connection.driver_connection.execute(VAULT_SHIM)
    a, b = _company(engine, "Sample company A"), _company(engine, "Sample company B")
    # A's people: a manager (plant leadership), an engineer, a technician, and an operator with no seat in the chart.
    a["operator"] = str(uuid.uuid4())
    with engine.begin() as c:
        c.execute(text("insert into auth.users (id) values (:u)"), {"u": a["operator"]})
        c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                  {"t": a["tenant"], "u": a["operator"]})
        for who, role in (("manager", "member"), ("engineer", "member")):
            a[who] = str(uuid.uuid4())
            c.execute(text("insert into auth.users (id) values (:u)"), {"u": a[who]})
            c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                      {"t": a["tenant"], "u": a[who], "r": role})
            c.execute(text("insert into org_person (tenant_id, id, name, joined) values (:t, :i, :n, true)"),
                      {"t": a["tenant"], "i": a[who], "n": f"Sample {who}"})
            c.execute(text("insert into org_position (id, tenant_id, person_id, title, level) "
                           "values (:i, :t, :u, :n, 'lead')"),
                      {"i": str(uuid.uuid4()), "t": a["tenant"], "u": a[who], "n": f"Sample {who} seat"})
    with store.tenant_session(engine, a["tenant"], a["boss"]) as s:
        seats = {p.person_id: p.id for p in store_org.load(s).positions}
        for name, dept in (("manager", "plant_leadership"), ("engineer", "production"), ("tech", "maintenance")):
            store_org.update_position(s, seats[a[name]], {"department": dept})

    now = SimpleNamespace(user=a["boss"], tenant=a["tenant"])

    class Authn(Authenticator):
        def authenticate(self, request):
            return Principal("user", now.user, now.tenant, PLANT_SCOPES)     # never `admin`: that is Racklore's

    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()
    for target in ("api.db.get_engine", "api.routes.integrations.get_engine", "api.routes.partners.get_engine"):
        monkeypatch.setattr(target, lambda: engine)
    app = create_app()
    app.dependency_overrides[get_authenticator] = lambda: Authn(AuthConfig(), None)
    client = TestClient(app, raise_server_exceptions=False)

    def as_(company, person):
        now.user, now.tenant = company[person], company["tenant"]

    def ok(response, status=200):
        assert response.status_code == status, (response.request.method, response.request.url.path, response.text)
        return response.json() if response.content else None

    def make(company):
        as_(company, "boss")
        key = ok(client.post("/api-keys", json={"name": "Sample reader", "scopes": ["plant:read"]}), 201)
        hook = ok(client.post("/v1/webhooks", json={"url": "http://127.0.0.1:9/in", "events": ["stop.ended"]}), 201)
        cmms = ok(client.post("/integrations", json={"kind": "maintainx", "api_key": SAMPLE_TOKEN}), 201)
        partner = ok(client.post("/partners", json={"partner": "copia", "org": "sample", "api_key": SAMPLE_TOKEN}), 201)
        return SimpleNamespace(key=key["record"]["id"], plain=key["key"], hook=hook["webhook"]["id"],
                               secret=hook["secret"], cmms=cmms["id"], partner=partner["id"])

    theirs, mine = make(b), make(a)

    # A's owner reads their own, and no secret comes back a second time.
    as_(a, "boss")
    lists = {path: client.get(path) for path in ("/api-keys", "/v1/webhooks", "/integrations", "/partners")}
    for (path, got), own, other in zip(lists.items(), (mine.key, mine.hook, mine.cmms, mine.partner),
                                       (theirs.key, theirs.hook, theirs.cmms, theirs.partner)):
        assert [i["id"] for i in ok(got)["items"]] == [own], path
        assert other not in got.text
        assert all(secret not in got.text for secret in (mine.plain, mine.secret, SAMPLE_TOKEN)), path
    ok(client.get("/v1/webhooks/deliveries"))
    ok(client.get(f"/integrations/{mine.cmms}"))
    ok(client.get(f"/partners/{mine.partner}"))
    refused = ok(client.get("/access/me"))["refused"]
    assert not {"/api-keys", "/v1/webhooks", "/integrations", "/partners"} & set(refused)
    assert "/admin/pipeline/summary" in refused

    # B's records answer "not found" to A's owner, and stay as they were. The sales pipeline stays Racklore's.
    for method, path, body in (("PATCH", f"/api-keys/{theirs.key}", {"line_ids": [str(uuid.uuid4())]}),
                               ("DELETE", f"/api-keys/{theirs.key}", None),
                               ("PATCH", f"/v1/webhooks/{theirs.hook}", {"active": False}),
                               ("DELETE", f"/v1/webhooks/{theirs.hook}", None),
                               ("GET", f"/integrations/{theirs.cmms}", None),
                               ("DELETE", f"/integrations/{theirs.cmms}", None),
                               ("GET", f"/partners/{theirs.partner}", None),
                               ("DELETE", f"/partners/{theirs.partner}", None)):
        got = client.request(method, path, **({"json": body} if body else {}))
        assert got.status_code == 404, (method, path, got.status_code, got.text)
    assert client.get("/admin/pipeline/summary").status_code == 403

    # Everyone else in A is refused, their own company's included.
    for person in ("operator", "tech", "engineer", "manager"):
        as_(a, person)
        for method, path, body in (("GET", "/api-keys", None), ("GET", "/v1/webhooks", None),
                                   ("GET", "/v1/webhooks/deliveries", None), ("GET", "/integrations", None),
                                   ("GET", f"/integrations/{mine.cmms}", None), ("GET", "/partners", None),
                                   ("GET", f"/partners/{mine.partner}", None),
                                   ("POST", "/api-keys", {"name": "Sample", "scopes": ["plant:read"]}),
                                   ("DELETE", f"/api-keys/{mine.key}", None),
                                   ("DELETE", f"/v1/webhooks/{mine.hook}", None),
                                   ("DELETE", f"/integrations/{mine.cmms}", None),
                                   ("DELETE", f"/partners/{mine.partner}", None)):
            got = client.request(method, path, **({"json": body} if body else {}))
            assert got.status_code == 403, (person, method, path, got.status_code, got.text)
        assert {"/api-keys", "/v1/webhooks", "/integrations", "/partners"} <= set(ok(client.get("/access/me"))["refused"])

    # B still has everything it made, untouched.
    as_(b, "boss")
    [key] = ok(client.get("/api-keys"))["items"]
    assert key["id"] == theirs.key and key["revoked_at"] is None
    [hook] = ok(client.get("/v1/webhooks"))["items"]
    assert hook["id"] == theirs.hook and hook["active"] is True
    assert ok(client.get(f"/integrations/{theirs.cmms}"))["status"] == "connected"
    assert ok(client.get(f"/partners/{theirs.partner}"))["status"] == "connected"

    # And A's owner can end their own.
    as_(a, "boss")
    for path, status in ((f"/api-keys/{mine.key}", 204), (f"/v1/webhooks/{mine.hook}", 204),
                         (f"/integrations/{mine.cmms}", 200), (f"/partners/{mine.partner}", 200)):
        ok(client.delete(path), status)
