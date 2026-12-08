"""Floor app routes on a real Postgres (all migrations, RLS): print labels -> resolve -> revoke -> card -> offline
sync with a conflict, and the other tenant sees none of it. Needs STORE_TEST_DATABASE_URL; skips otherwise."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
SCOPES = frozenset({"plant:read", "plant:write", "review:read", "review:write"})
BASE = "https://floor.example.com"
NOW = "2026-12-08T09:30:00Z"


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
        if raw.execute("select to_regclass('public.machine_tag')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0043 existed
                files = [REPO / "db" / "migrations" / "0043_machine_tags.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Floor Tenant A", "Floor Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def env(engine, tenants, monkeypatch, tmp_path):
    import store
    from jobqueue import LocalDocumentStore, configure_documents
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import floor as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    for name in ("machine_tags", "lines", "machines"):       # the real modules, never a fake left by another test
        monkeypatch.setattr(store, name, __import__(f"store.{name}", fromlist=["x"]), raising=False)
    configure_documents(LocalDocumentStore(tmp_path))
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, f"Floor plant {uuid.uuid4().hex[:5]}").id, "Assembly 2")
        ms = [machines.create(s, line.id, n).id for n in ("Robot cell", "Leak tester")]
    c, who = make_client(routes.router)
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    yield c, who, {"line": str(line.id), "machines": [str(m) for m in ms]}
    configure_documents(None)


def test_labels_resolve_revoke_card_and_sync_on_postgres(env, tenants):
    from v3_harness import principal

    c, who, ids = env
    r = c.post(f"/lines/{ids['line']}/floor/labels.pdf", json={"base_url": BASE})
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF") and r.headers["x-labels"] == "2"
    tags = c.get(f"/lines/{ids['line']}/floor/tags").json()["items"]
    assert [t["machine_name"] for t in tags] == ["Leak tester", "Robot cell"]
    tester = tags[0]
    res = c.get(f"/floor/resolve/{tester['token']}").json()
    assert res["machine_id"] == ids["machines"][1] and res["line_name"] == "Assembly 2"

    card = c.get(f"/machines/{res['machine_id']}/floor/card").json()
    assert card["machine"]["name"] == "Leak tester" and card["open_faults"] == [] and card["spares"] == []

    a = {"client_id": str(uuid.uuid4()), "machine_id": res["machine_id"], "logged_at": NOW, "minutes": 40,
         "note": "Swapped the seal", "tag_id": res["tag_id"],
         "parts_used": [{"catalog_number": "1734-IB8", "quantity": 1}]}
    out = c.post("/floor/sync", json={"logs": [a]}).json()
    assert len(out["accepted"]) == 1 and out["accepted"][0]["stock_status"] == "proposed"
    out = c.post("/floor/sync", json={"logs": [a, {**a, "note": "Swapped the seal and the O-ring"}]}).json()
    assert out["duplicates"] == [a["client_id"]] and len(out["conflicts"]) == 1
    assert len(c.get(f"/machines/{res['machine_id']}/floor/logs").json()["items"]) == 2
    assert len(c.get(f"/machines/{res['machine_id']}/floor/card").json()["recent_logs"]) == 2

    assert c.post(f"/floor/tags/{tester['id']}/revoke").json()["revoked"] is True
    assert c.get(f"/floor/resolve/{tester['token']}").status_code == 404

    tid_b, uid_b = tenants[1]
    who.current = principal(tenant=tid_b, user=uid_b, scopes=SCOPES)
    robot = tags[1]
    assert c.get(f"/floor/resolve/{robot['token']}").status_code == 404           # live token, other company
    assert c.get(f"/lines/{ids['line']}/floor/tags").status_code == 404
    assert c.get(f"/machines/{res['machine_id']}/floor/card").status_code == 404
    assert c.post("/floor/sync", json={"logs": [{**a, "client_id": str(uuid.uuid4())}]}).status_code == 404
    assert c.get("/floor/stock-proposals").json()["items"] == []
