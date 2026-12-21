"""Brief 111 routes on a real Postgres with RLS (skipped without STORE_TEST_DATABASE_URL), plus the pure link
signing (always). SSO settings and discovery, the lockout guard, export with a signed expiring link,
deletion requests, member vs admin, tenant isolation, API keys refused."""
from __future__ import annotations

import csv
import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import text

from api.core.auth import Principal
from api.routes import tenant_admin as ta_routes

SCOPES = frozenset({"plant:read", "plant:write"})


# ---- always: link signing ------------------------------------------------------------------------------

def test_sign_and_verify_link():
    exp = datetime(2030, 1, 1, tzinfo=timezone.utc)
    url = ta_routes.sign_link("t1", "e1", exp, "k")
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert urlparse(url).path == "/tenant/exports/e1/download" and q["t"] == "t1"
    assert ta_routes.verify_link("t1", "e1", int(q["e"]), q["s"], "k", now=0)
    assert not ta_routes.verify_link("t2", "e1", int(q["e"]), q["s"], "k", now=0)        # other tenant
    assert not ta_routes.verify_link("t1", "e1", int(q["e"]) + 1, q["s"], "k", now=0)    # longer expiry
    assert not ta_routes.verify_link("t1", "e1", int(q["e"]), q["s"], "other", now=0)    # other key
    assert not ta_routes.verify_link("t1", "e1", int(q["e"]), q["s"], "k", now=exp.timestamp())   # expired


def test_link_secret_needs_config_outside_dev():
    assert ta_routes.link_secret({"EXPORT_LINK_SECRET": "a"}) == "a"
    assert ta_routes.link_secret({"SUPABASE_JWT_SECRET": "b"}) == "b"
    assert ta_routes.link_secret({"APP_ENV": "test"}) == ta_routes.DEV_LINK_SECRET
    assert ta_routes.link_secret({"APP_ENV": "prod"}) is None


# ---- database ------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def engine():
    from compliance_harness import migrated_engine

    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture
def org(engine):
    """Fresh tenant with an owner and a member: (tenant_id, owner_id, member_id, name)."""
    name = f"Org {uuid.uuid4().hex[:8]}"
    owner, member = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        for uid, role in ((owner, "owner"), (member, "member")):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
    return str(tid), str(owner), str(member), name


@pytest.fixture
def client(engine, monkeypatch, tmp_path):
    from jobqueue import LocalDocumentStore, configure_documents
    from v3_harness import make_client

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.tenant_admin.get_engine", lambda: engine)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("EXPORT_LINK_SECRET", raising=False)
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
    docs = LocalDocumentStore(tmp_path)
    configure_documents(docs)
    from jobqueue import set_dispatcher
    from worker.jobs_tenant_export import run_export

    def run_now(kind, kwargs):                         # the worker, in process
        try:
            run_export(engine, docs, tenant_id=kwargs["tenant_id"], user_id=kwargs["user_id"],
                       export_id=kwargs["export_id"], email=kwargs["email"])
        except Exception:  # noqa: BLE001 - a failed job is recorded on the request
            pass

    set_dispatcher(run_now)
    c, who = make_client(ta_routes.router)
    yield c, who
    set_dispatcher(None)
    configure_documents(None)


def as_user(who, tenant, user, *, sso=False, email=None, kind="user"):
    who.current = Principal(kind, user, tenant, SCOPES, sso=sso, email=email)


def _domain():
    return f"plant-{uuid.uuid4().hex[:8]}.example.com"


def test_sso_settings_discovery_and_lockout_guard(client, org):
    c, who = client
    tid, owner, member, _ = org
    d = _domain()
    as_user(who, tid, owner, email=f"owner@{d}")
    got = c.get("/settings/security/sso").json()
    assert got["configured"] is False and {p["id"] for p in got["providers"]} == {"azure", "google", "saml", "oidc"}
    r = c.put("/settings/security/sso", json={"provider": "azure", "domain": d.upper(), "enforced": False})
    assert r.status_code == 200 and r.json()["domain"] == d and r.json()["provider_name"] == "Microsoft Entra ID"

    # discovery before sign-in: provider + authorize URL, never the tenant
    disc = c.get("/auth/sso/discover", params={"email": f"ann@{d}", "redirect_to": "https://app.example.com/cb"}).json()
    assert disc["sso"] is True and disc["provider"] == "azure" and disc["enforced"] is False
    assert tid not in json.dumps(disc)
    q = {k: v[0] for k, v in parse_qs(urlparse(disc["authorize_url"]).query).items()}
    assert q["domain_hint"] == d and q["login_hint"] == f"ann@{d}" and q["redirect_to"] == "https://app.example.com/cb"
    assert c.get("/auth/sso/discover", params={"email": "ann@nowhere.example.org"}).json() == {
        "sso": False, "provider": None, "provider_name": None, "enforced": False, "authorize_url": None}
    assert c.get("/auth/sso/discover", params={"email": "ann@gmail.com"}).json()["sso"] is False

    # "SSO required" only from an SSO session in the domain
    body = {"provider": "azure", "domain": d, "enforced": True}
    r = c.put("/settings/security/sso", json=body)
    assert r.status_code == 409 and "locked out" in r.json()["error"]["message"]
    as_user(who, tid, owner, sso=True, email="owner@elsewhere.example.net")
    assert c.put("/settings/security/sso", json=body).status_code == 409
    as_user(who, tid, owner, sso=True, email=f"owner@{d}")
    r = c.put("/settings/security/sso", json=body)
    assert r.status_code == 200 and r.json()["enforced"] is True and r.json()["session_sso"] is True
    assert c.get("/auth/sso/discover", params={"email": f"x@{d}"}).json()["enforced"] is True

    # a member reads but cannot change it
    as_user(who, tid, member, email=f"m@{d}")
    assert c.get("/settings/security/sso").json()["enforced"] is True
    assert c.put("/settings/security/sso", json={**body, "enforced": False}).status_code == 403
    assert c.delete("/settings/security/sso").status_code == 403
    as_user(who, tid, owner)
    assert c.delete("/settings/security/sso").status_code == 204
    assert c.get("/settings/security/sso").json()["configured"] is False


def test_sso_bad_input_and_domain_taken(client, org, engine):
    c, who = client
    tid, owner, _, _ = org
    as_user(who, tid, owner)
    assert c.put("/settings/security/sso", json={"provider": "okta", "domain": _domain()}).status_code == 422
    assert c.put("/settings/security/sso", json={"provider": "google", "domain": "gmail.com"}).status_code == 422
    d = _domain()
    assert c.put("/settings/security/sso", json={"provider": "google", "domain": d}).status_code == 200
    other = str(uuid.uuid4())
    with engine.begin() as conn:
        t2 = conn.execute(text("insert into tenant (name) values ('Other') returning id")).scalar_one()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": other})
        conn.execute(text("insert into tenant_member values (:t, :u, 'owner')"), {"t": t2, "u": other})
    as_user(who, str(t2), other)
    r = c.put("/settings/security/sso", json={"provider": "azure", "domain": d})
    assert r.status_code == 409 and "another organization" in r.json()["error"]["message"]


def test_export_with_signed_expiring_link(client, org, engine):
    c, who = client
    tid, owner, member, name = org
    from store import plants, tenant_session

    with tenant_session(engine, tid, owner) as s:
        plants.create(s, "=Plant 1")                      # formula-like name: the CSV must defuse it
    as_user(who, tid, owner)
    r = c.post("/tenant/exports")
    assert r.status_code == 202
    eid = r.json()["id"]
    got = c.get(f"/tenant/exports/{eid}").json()          # the job ran before the client returned
    assert got["status"] == "ready" and got["table_count"] > 10 and got["download_url"]
    assert [x["id"] for x in c.get("/tenant/exports").json()["items"]] == [eid]
    url = got["download_url"]

    z = c.get(url)
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
        names = set(zf.namelist())
        assert {"README.txt", "manifest.json", "tables/plant.json", "tables/plant.csv", "tables/tenant_member.csv"} <= names
        rows = list(csv.DictReader(io.StringIO(zf.read("tables/plant.csv").decode())))
        assert [r["name"] for r in rows] == ["'=Plant 1"]
        assert json.loads(zf.read("tables/plant.json"))[0]["name"] == "=Plant 1"
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["tenant_id"] == tid and manifest["tables"]["plant"] == 1
        assert "hash" not in zf.read("tables/export_request.json").decode()
    assert c.get(f"/tenant/exports/{eid}").json()["downloads"] == 1

    # tampered, other tenant, expired
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    path = urlparse(url).path
    assert c.get(path, params={**q, "s": "0" * 64}).status_code == 403
    assert c.get(path, params={**q, "t": str(uuid.uuid4())}).status_code == 403
    past = int((datetime.now(timezone.utc) - timedelta(minutes=1)).timestamp())
    signed_past = ta_routes._sig(ta_routes.DEV_LINK_SECRET, tid, eid, past)
    assert c.get(path, params={"t": tid, "e": past, "s": signed_past}).status_code == 410
    with engine.begin() as conn:                          # the record expired although the link would not
        conn.execute(text("alter table export_request disable trigger export_request_guard"))
        conn.execute(text("update export_request set expires_at = now() - interval '1 second', "
                          "ready_at = now() - interval '1 hour' where id = :i"), {"i": eid})
        conn.execute(text("alter table export_request enable trigger export_request_guard"))
    assert c.get(url).status_code == 410
    after = c.get(f"/tenant/exports/{eid}").json()
    assert after["expired"] is True and after["download_url"] is None

    # members cannot export; the download was audited
    as_user(who, tid, member)
    assert c.post("/tenant/exports").status_code == 403
    assert c.get("/tenant/exports").status_code == 403
    with engine.begin() as conn:
        acts = [r.action for r in conn.execute(text(
            "select action from audit_log where tenant_id = :t and target_table = 'export_request' order by id"),
            {"t": tid})]
    key = [a for a in acts if a != "export_request.updated"]     # the download counter's row change
    assert key[:3] == ["export_request.created", "export_request.ready", "export_request.downloaded"]


def test_export_failure_is_recorded(client, org, monkeypatch):
    c, who = client
    tid, owner, _, _ = org
    as_user(who, tid, owner)

    class Broken:
        def __call__(self, *a, **k):
            raise OSError("disk full")

    monkeypatch.setattr("store.tenant_export.write_export", Broken())
    eid = c.post("/tenant/exports").json()["id"]
    got = c.get(f"/tenant/exports/{eid}").json()
    assert got["status"] == "failed" and got["error"] == "export failed (OSError)" and got["download_url"] is None


def test_deletion_request_flow(client, org):
    c, who = client
    tid, owner, member, name = org
    as_user(who, tid, member)
    assert c.post("/tenant/deletion-requests", json={"reason": "x", "confirm_name": name}).status_code == 403
    as_user(who, tid, owner)
    assert c.post("/tenant/deletion-requests", json={"reason": "Pilot over", "confirm_name": "nope"}).status_code == 422
    r = c.post("/tenant/deletion-requests", json={"reason": "Pilot over", "confirm_name": name})
    assert r.status_code == 201
    d = r.json()
    hold = datetime.fromisoformat(d["hold_until"]) - datetime.fromisoformat(d["requested_at"])
    assert d["status"] == "pending" and hold >= timedelta(days=7)
    assert c.post("/tenant/deletion-requests", json={"reason": "again", "confirm_name": name}).status_code == 409
    assert c.get("/tenant/deletion-requests").json()["items"][0]["id"] == d["id"]
    r = c.post(f"/tenant/deletion-requests/{d['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert c.post(f"/tenant/deletion-requests/{d['id']}/cancel").status_code == 409
    assert c.post(f"/tenant/deletion-requests/{uuid.uuid4()}/cancel").status_code == 404


def test_api_keys_are_refused(client, org):
    c, who = client
    tid, owner, _, name = org
    as_user(who, tid, owner, kind="service")
    for method, path, body in (("get", "/settings/security/sso", None), ("post", "/tenant/exports", None),
                               ("post", "/tenant/deletion-requests", {"reason": "x", "confirm_name": name})):
        r = getattr(c, method)(path, **({"json": body} if body else {}))
        assert r.status_code == 403, path


def test_tenants_are_isolated(client, org, engine):
    c, who = client
    tid, owner, _, name = org
    as_user(who, tid, owner)
    eid = c.post("/tenant/exports").json()["id"]
    did = c.post("/tenant/deletion-requests", json={"reason": "Pilot over", "confirm_name": name}).json()["id"]
    other = str(uuid.uuid4())
    with engine.begin() as conn:
        t2 = conn.execute(text("insert into tenant (name) values ('Iso') returning id")).scalar_one()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": other})
        conn.execute(text("insert into tenant_member values (:t, :u, 'owner')"), {"t": t2, "u": other})
    as_user(who, str(t2), other)
    assert c.get(f"/tenant/exports/{eid}").status_code == 404
    assert c.get("/tenant/exports").json()["items"] == []
    assert c.get("/tenant/deletion-requests").json()["items"] == []
    assert c.post(f"/tenant/deletion-requests/{did}/cancel").status_code == 404
