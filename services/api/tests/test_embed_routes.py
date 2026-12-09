"""Embed panel routes (brief 117). Token, scope and origin checks run without a database (backend stand-in);
the full flow (create token -> panel -> revoke, line scope, floor label scan, other tenant) runs on a real
Postgres with RLS (STORE_TEST_DATABASE_URL, skipped otherwise)."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import embed

REPO = Path(__file__).resolve().parents[3]
M4 = uuid.UUID("0190d0a8-6a1e-7c2b-9a3e-000000000004")
M5 = uuid.UUID("0190d0a8-6a1e-7c2b-9a3e-000000000005")
L4 = uuid.UUID("0190d0a8-6a1e-7c2b-9a3e-0000000000a4")
T0 = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
GOOD = "emb_machine_token_for_robot4_xxxxxxxxxxxxx"
LINE_TOKEN = "emb_line_token_for_line4_xxxxxxxxxxxxxxxxx"


def _panel(machine_id):
    return {
        "machine": embed.EmbedMachineRef(id=str(machine_id), name="Robot 4", line_id=str(L4), line_name="Line 4",
                                         plant_name="Plant 2"),
        "open_faults": [embed.EmbedFaultOut(id=str(uuid.uuid4()), title="J2 encoder", severity=1, fault_code="F214",
                                            started_at=T0, meaning="Pulse coder disconnected", remedy="Reseat J2",
                                            manual="R-2000iC manual.pdf", page=12, quote="Reseat connector",
                                            rung=embed.EmbedRungOut(citation="MainProgram/Faults rung 7",
                                                                    program="MainProgram", routine="Faults", number=7,
                                                                    text="XIC(J2_Enc_Err)OTE(F214)"))],
        "fixes": [], "spares": [embed.EmbedSpareOut(catalog_number="A860-2020-T301", raw_catalog_number="A860-2020-T301",
                                                    installed=1, on_shelf=2, locations=["Main storeroom · bin B-14"])],
        "sops": [],
    }


class Backend:
    def __init__(self):
        self.grants = {
            GOOD: SimpleNamespace(token_id=uuid.uuid4(), tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), scope="machine",
                                  machine_id=M4, line_id=None, allowed_origins=("https://acme.maintainx.com",)),
            LINE_TOKEN: SimpleNamespace(token_id=uuid.uuid4(), tenant_id=uuid.uuid4(), user_id=uuid.uuid4(),
                                        scope="line", machine_id=None, line_id=L4,
                                        allowed_origins=("https://teams.microsoft.com",)),
        }
        self.calls = []

    def resolve(self, token):
        return self.grants.get(token)

    def machine_panel(self, grant, machine_id):
        self.calls.append(("machine", machine_id))
        ok = machine_id == grant.machine_id if grant.scope == "machine" else machine_id in (M4, M5)
        return _panel(machine_id) if ok else None

    def line_panel(self, grant, line_id):
        return SimpleNamespace(line_id=line_id, line_name="Line 4", plant_name="Plant 2", machines=(
            SimpleNamespace(id=M4, name="Robot 4", open_faults=1, top_title="J2 encoder", top_code="F214",
                            top_severity=1, top_started_at=T0),
            SimpleNamespace(id=M5, name="Robot 5", open_faults=0, top_title=None, top_code=None, top_severity=None,
                            top_started_at=None)))

    def scan(self, grant, floor_token):
        return SimpleNamespace(machine_id=M4, machine_name="Robot 4") if floor_token == "floor-tag-1" else None


@pytest.fixture
def client(monkeypatch):
    embed.get_embed_settings.cache_clear()
    embed._bucket.cache_clear()
    monkeypatch.setenv("EMBED_WEB_BASE_URL", "https://app.racklore.test")
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(embed.router)
    backend = Backend()
    app.dependency_overrides[embed.get_embed_backend] = lambda: backend
    c = TestClient(app, raise_server_exceptions=False)
    c.backend = backend
    yield c
    embed.get_embed_settings.cache_clear()


def test_machine_panel_with_token(client):
    r = client.get(f"/embed/machine/{M4}", headers={"X-Embed-Token": GOOD})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["view_only"] is True and d["scope"] == "machine"
    f = d["open_faults"][0]
    assert (f["fault_code"], f["manual"], f["page"]) == ("F214", "R-2000iC manual.pdf", 12)
    assert f["rung"]["citation"] == "MainProgram/Faults rung 7"
    assert d["spares"][0]["on_shelf"] == 2
    assert d["app_path"] == f"/machines/{M4}"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["content-security-policy"] == "frame-ancestors 'self' https://acme.maintainx.com"


def test_token_missing_unknown(client):
    assert client.get(f"/embed/machine/{M4}").status_code == 401
    assert client.get(f"/embed/machine/{M4}", headers={"X-Embed-Token": "emb_nope"}).status_code == 401


def test_token_scope(client):
    r = client.get(f"/embed/machine/{M5}", headers={"X-Embed-Token": GOOD})
    assert r.status_code == 403
    assert client.get(f"/embed/line/{L4}", headers={"X-Embed-Token": GOOD}).status_code == 403   # machine token
    r = client.get(f"/embed/machine/{M5}", headers={"X-Embed-Token": LINE_TOKEN})                # a line token: any
    assert r.status_code == 200 and r.json()["scope"] == "line"
    other_line = uuid.uuid4()
    assert client.get(f"/embed/line/{other_line}", headers={"X-Embed-Token": LINE_TOKEN}).status_code == 403


def test_origin_check(client):
    h = {"X-Embed-Token": GOOD}
    assert client.get(f"/embed/machine/{M4}", headers={**h, "X-Embed-Parent": "https://acme.maintainx.com"}).status_code == 200
    assert client.get(f"/embed/machine/{M4}", headers={**h, "X-Embed-Parent": "https://app.racklore.test"}).status_code == 200
    r = client.get(f"/embed/machine/{M4}", headers={**h, "X-Embed-Parent": "https://evil.example.com"})
    assert r.status_code == 403 and "origin" in r.text
    assert client.get(f"/embed/machine/{M4}", headers={**h, "X-Embed-Parent": "garbage"}).status_code == 403


def test_line_panel(client):
    r = client.get(f"/embed/line/{L4}", headers={"X-Embed-Token": LINE_TOKEN})
    assert r.status_code == 200
    d = r.json()
    assert [m["name"] for m in d["machines"]] == ["Robot 4", "Robot 5"] and d["machines"][0]["top_code"] == "F214"
    assert "https://teams.microsoft.com" in r.headers["content-security-policy"]


def test_frame_policy(client):
    r = client.get("/embed/frame-policy", headers={"X-Embed-Token": LINE_TOKEN})
    assert r.json() == {"frame_ancestors": "'self' https://teams.microsoft.com",
                        "allowed_origins": ["https://teams.microsoft.com"]}
    assert client.get("/embed/frame-policy").status_code == 401


def test_scan_label(client):
    r = client.get("/embed/scan/floor-tag-1", headers={"X-Embed-Token": LINE_TOKEN})
    assert r.status_code == 200 and r.json()["machine_id"] == str(M4)
    assert client.get("/embed/scan/other", headers={"X-Embed-Token": LINE_TOKEN}).status_code == 404


def test_rate_limited(client, monkeypatch):
    monkeypatch.setenv("EMBED_VIEW_PER_MIN", "2")
    embed.get_embed_settings.cache_clear()
    embed._bucket.cache_clear()
    codes = [client.get(f"/embed/machine/{M4}", headers={"X-Embed-Token": GOOD}).status_code for _ in range(4)]
    assert codes[:2] == [200, 200] and codes[-1] == 429


def test_panel_routes_are_read_only():
    for route in embed.router.routes:
        if route.path.startswith("/embed/") and not route.path.startswith("/embed/tokens"):
            assert route.methods == {"GET"}, route.path


# ---- the real store ----------------------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.embed_token')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0049_embed_and_chat.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def _tenant(engine, name):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


@pytest.fixture
def db_env(engine, monkeypatch, tmp_path):
    import store
    from jobqueue import LocalDocumentStore, configure_documents
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(embed, "get_engine", lambda: engine)
    for name in ("machine_tags", "lines", "machines", "fault_codes", "devices", "documents"):
        monkeypatch.setattr(store, name, __import__(f"store.{name}", fromlist=["x"]), raising=False)
    configure_documents(LocalDocumentStore(tmp_path))
    embed.get_embed_settings.cache_clear()
    embed._bucket.cache_clear()
    a, b = _tenant(engine, "Embed A"), _tenant(engine, "Embed B")
    with tenant_session(engine, *a) as s:
        p = plants.create(s, f"Embed plant {uuid.uuid4().hex[:5]}")
        l4, l5 = lines.create(s, p.id, "Line 4"), lines.create(s, p.id, "Line 5")
        r4, r5 = machines.create(s, l4.id, "Robot 4"), machines.create(s, l5.id, "Robot 5")
        s.conn.execute(text("insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, "
                            "fault_code, started_at) values (gen_random_uuid(), :t, :m, :l, 'J2 encoder', 'open', 1, "
                            "'F214', now())"), {"t": a[0], "m": r4.id, "l": l4.id})
        import store.machine_tags as mt
        tag = mt.issue(s, r4.id)
    c, who = make_client(embed.router)
    who.current = principal(tenant=a[0], user=a[1], scopes=frozenset({"plant:read", "plant:write"}))
    return SimpleNamespace(c=c, who=who, a=a, b=b, l4=l4.id, l5=l5.id, r4=r4.id, r5=r5.id, tag=tag.token,
                           principal=principal)


def test_db_flow_token_panel_revoke(db_env):
    e = db_env
    r = e.c.post("/embed/tokens", json={"scope": "machine", "target_id": str(e.r4),
                                        "allowed_origins": ["https://acme.maintainx.com"], "label": "MaintainX"})
    assert r.status_code == 201, r.text
    created = r.json()
    tok = created["token"]
    assert created["embed_url"] == f"/embed/machine/{e.r4}?t={tok}" and created["prefix"] == tok[:10]
    h = {"X-Embed-Token": tok, "X-Embed-Parent": "https://acme.maintainx.com"}
    p = e.c.get(f"/embed/machine/{e.r4}", headers=h)
    assert p.status_code == 200, p.text
    assert p.json()["machine"]["name"] == "Robot 4" and p.json()["open_faults"][0]["fault_code"] == "F214"
    assert e.c.get(f"/embed/machine/{e.r5}", headers=h).status_code == 403
    assert e.c.get(f"/embed/machine/{e.r4}", headers={**h, "X-Embed-Parent": "https://evil.example.com"}).status_code == 403
    listed = e.c.get(f"/embed/tokens?machine_id={e.r4}").json()["items"]
    assert [x["id"] for x in listed] == [created["id"]] and "token" not in listed[0]
    # another company cannot see or revoke it
    e.who.current = e.principal(tenant=e.b[0], user=e.b[1], scopes=frozenset({"plant:read", "plant:write"}))
    assert e.c.get(f"/embed/tokens?machine_id={e.r4}").json()["items"] == []
    assert e.c.post(f"/embed/tokens/{created['id']}/revoke").status_code == 404
    assert e.c.post("/embed/tokens", json={"scope": "machine", "target_id": str(e.r4)}).status_code == 404
    e.who.current = e.principal(tenant=e.a[0], user=e.a[1], scopes=frozenset({"plant:read", "plant:write"}))
    assert e.c.post(f"/embed/tokens/{created['id']}/revoke").json()["revoked"] is True
    assert e.c.get(f"/embed/machine/{e.r4}", headers=h).status_code == 401


def test_db_line_token_and_label_scan(db_env):
    e = db_env
    tok = e.c.post("/embed/tokens", json={"scope": "line", "target_id": str(e.l4),
                                          "allowed_origins": ["https://teams.microsoft.com"]}).json()["token"]
    h = {"X-Embed-Token": tok}
    board = e.c.get(f"/embed/line/{e.l4}", headers=h)
    assert board.status_code == 200 and [m["name"] for m in board.json()["machines"]] == ["Robot 4"]
    assert e.c.get(f"/embed/line/{e.l5}", headers=h).status_code == 403
    assert e.c.get(f"/embed/machine/{e.r4}", headers=h).status_code == 200
    assert e.c.get(f"/embed/machine/{e.r5}", headers=h).status_code == 403
    scan = e.c.get(f"/embed/scan/{e.tag}", headers=h)
    assert scan.status_code == 200 and scan.json()["machine_id"] == str(e.r4)
    assert e.c.get("/embed/scan/not-a-label", headers=h).status_code == 404
    assert e.c.get("/embed/frame-policy", headers=h).json()["frame_ancestors"] == "'self' https://teams.microsoft.com"


def test_db_bad_input(db_env):
    e = db_env
    r = e.c.post("/embed/tokens", json={"scope": "machine", "target_id": str(e.r4),
                                        "allowed_origins": ["https://*.maintainx.com"]})
    assert r.status_code == 422
    r = e.c.post("/embed/tokens", json={"scope": "machine", "target_id": str(e.r4), "expires_in_days": 0})
    assert r.status_code == 422
