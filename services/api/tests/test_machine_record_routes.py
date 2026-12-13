"""Machine record routes (brief 197) on a real Postgres (all migrations, RLS). Skips without STORE_TEST_DATABASE_URL.
The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from api.routes import machine_record as routes

REPO = Path(__file__).resolve().parents[3]
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


def test_patch_changes_only_what_was_sent_and_never_the_name():
    p = routes.RecordPatch(your_name="Erin", firmware="V3.4", notes=None)
    assert p.changes() == {"firmware": "V3.4", "notes": None}
    with pytest.raises(ValueError):
        routes.RecordPatch(year_built=1800)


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
        if raw.execute("select to_regclass('public.machine_record')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0080_machine_record.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    out = {}
    with engine.begin() as conn:
        for name in ("tech", "other"):
            t = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Record {name}"}).scalar_one()
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": t, "u": uid})
            out[name] = (str(t), str(uid))
    return out


@pytest.fixture
def as_(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)

    def go(name, scopes=WRITE):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=scopes)
        return c
    return go


def _seed(engine, who):
    from store import lines, machines, plants, tenant_session
    with tenant_session(engine, *who) as s:
        ln = lines.create(s, plants.create(s, f"Rec plant {uuid.uuid4().hex[:6]}").id, "Filler line 1")
        a = machines.create(s, ln.id, "Filler 1", criticality=1)
        b = machines.create(s, ln.id, "Filler 2", criticality=2)
    return str(ln.id), str(a.id), str(b.id)


def test_record_flow_edit_documents_fault_codes_copy_changes_and_line_view(engine, as_, people):
    line, m1, m2 = _seed(engine, people["tech"])
    c = as_("tech")
    r = c.get(f"/machines/{m1}/record")
    assert r.status_code == 200 and r.json()["vendor"] is None and r.json()["documents"] == []

    r = c.patch(f"/machines/{m1}/record", json={"your_name": "Erin Walsh", "vendor": "Krones", "firmware": "V3.4",
                                                "contacts": [{"role": "oem", "name": "Krones service", "phone": "555-0100"}]})
    assert r.status_code == 200, r.text
    assert r.json()["vendor"] == "Krones" and r.json()["contacts"][0]["role"] == "oem"
    assert c.patch(f"/machines/{m1}/record", json={"year_built": 1800}).status_code == 422
    assert c.patch(f"/machines/{m1}/record", json={"contacts": [{"role": "boss", "name": "X"}]}).status_code in (400, 422)

    r = c.post(f"/machines/{m1}/record/documents", json={"kind": "wiring", "title": "Wiring pack", "link": "https://example.com/w.pdf"})
    assert r.status_code == 201 and r.json()["documents"][0]["title"] == "Wiring pack"
    assert c.post(f"/machines/{m1}/record/documents", json={"kind": "wiring", "title": "No target"}).status_code in (400, 422)
    r = c.post(f"/machines/{m1}/record/fault-codes", json={"items": [{"code": "F-231", "meaning": "Infeed jam", "source": "Manual p.88"}]})
    assert r.json()["added"] == 1 and r.json()["record"]["fault_codes"][0]["code"] == "F-231"

    r = c.post(f"/machines/{m2}/record/copy", json={"source_machine_id": m1, "your_name": "Erin Walsh"})
    assert r.status_code == 200 and r.json()["vendor"] == "Krones" and len(r.json()["fault_codes"]) == 1
    ch = c.get(f"/machines/{m1}/record/changes").json()
    assert {"firmware", "vendor"} <= {x["field"] for x in ch} and ch[0]["changed_by_name"] in ("Erin Walsh", None)

    rec = c.get(f"/lines/{line}/machine-records").json()
    assert [x["name"] for x in rec] == ["Filler 1", "Filler 2"] and rec[0]["record"]["vendor"] == "Krones"

    doc = c.get(f"/machines/{m1}/record").json()["documents"][0]["id"]
    assert c.delete(f"/machine-record/documents/{doc}").status_code == 204
    assert c.delete(f"/machine-record/documents/{doc}").status_code == 404


def test_other_tenant_sees_nothing(engine, as_, people):
    _, m1, _ = _seed(engine, people["tech"])
    assert as_("tech", READ).get(f"/machines/{m1}/record").status_code == 200
    assert as_("other").get(f"/machines/{m1}/record").status_code == 404
    assert as_("other").patch(f"/machines/{m1}/record", json={"vendor": "X"}).status_code == 404
