"""E2E (brief 126): a messy seeded line scores low and lists the fixes that matter; a manual that has been read
for the worst machine raises the score and that fix leaves the list.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). The route is the real
``api.routes.readiness`` on a local app (the lead registers it in api.main). The finished upload is represented by
the row the ingest pipeline leaves behind (a ``manual`` document with status ``parsed`` linked to the machine).
Read-only: the score is computed from counts, nothing is written to a plant system. No LLM, no network.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
READ = frozenset({"plant:read"})


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted(MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture
def messy_line(engine):
    """Line 2 with a labeller (many faults, no manual), a filler and a capper; nothing else is known."""
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"Readiness E2E {uuid.uuid4().hex[:6]}"}).scalar_one()
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
        mk = conn.execute(text("insert into manufacturer (name) values (:n) returning id"),
                          {"n": f"Maker {uuid.uuid4().hex[:6]}"}).scalar_one()
        part = conn.execute(text("insert into catalog_part (manufacturer_id, catalog_number) values (:m, '1756-T9') "
                                 "returning id"), {"m": mk}).scalar_one()
    from store import lines, machines, plants, tenant_session
    with tenant_session(engine, tid, uid) as s:
        ln = lines.create(s, plants.create(s, "Plant").id, "Line 2")
        ids = {n: machines.create(s, ln.id, n).id for n in ("Line 2 labeller", "Line 2 filler", "Line 2 capper")}
        lab, fil = ids["Line 2 labeller"], ids["Line 2 filler"]
        for i in range(14):    # 14 past faults on the labeller, spread over three months
            s.conn.execute(text("insert into work_order (tenant_id, machine_id, opened_at) values (:t, :m, :d)"),
                           {"t": tid, "m": lab, "d": f"2026-{9 + i % 3}-{1 + i}T08:00Z"})
        for i in range(3):     # the filler has some parts, none matched
            s.conn.execute(text("insert into device (tenant_id, machine_id, raw_catalog_number, name, source) "
                                "values (:t, :m, :r, :n, 'manual')"), {"t": tid, "m": fil, "r": f"RAW-{i}", "n": f"d{i}"})
        s.conn.execute(text("insert into device (tenant_id, machine_id, catalog_part_id, raw_catalog_number, name, "
                            "source) values (:t, :m, :c, 'RAW-X', 'dx', 'manual')"), {"t": tid, "m": fil, "c": part})
    return str(tid), str(uid), str(ln.id), {k: str(v) for k, v in ids.items()}


def test_messy_line_scores_low_and_one_manual_moves_the_fix_off_the_list(engine, messy_line, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import readiness as routes

    tid, uid, line_id, ids = messy_line
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    who.current = principal(tenant=tid, user=uid, scopes=READ)     # read-only scope is enough

    first = c.get(f"/lines/{line_id}/readiness")
    assert first.status_code == 200, first.text
    before = first.json()
    assert before["score"] < 15
    assert {p["key"]: p["have"] for p in before["parts"]}["manuals"] == 0
    top = before["fixes"][0]
    assert top["kind"] == "upload_manual" and top["machine_id"] == ids["Line 2 labeller"]
    assert top["text"] == "Upload the manual for Line 2 labeller: 14 past faults would get a cited answer."
    assert len(before["fixes"]) == 10 and before["fixes_total"] > 10
    lab = next(m for m in before["machines"] if m["name"] == "Line 2 labeller")
    assert any("past faults" in x["text"] for x in lab["can"])
    assert any("manual" in x["text"] for x in lab["cannot"])

    # the manual for the labeller is uploaded and read: the ingest pipeline leaves a parsed manual document
    with engine.begin() as conn:
        conn.execute(text("insert into document (tenant_id, kind, storage_path, status, machine_id) "
                          "values (:t, 'manual', 'manuals/labeller.pdf', 'parsed', :m)"),
                     {"t": tid, "m": ids["Line 2 labeller"]})
    after = c.get(f"/lines/{line_id}/readiness").json()
    assert after["score"] > before["score"]
    assert {p["key"]: p["have"] for p in after["parts"]}["manuals"] == 1
    assert not any(f["kind"] == "upload_manual" and f["machine_id"] == ids["Line 2 labeller"] for f in after["fixes"])
    assert after["fixes"][0]["rank"] == 1
    lab = next(m for m in after["machines"] if m["name"] == "Line 2 labeller")
    assert any("manual" in x["text"] for x in lab["can"])
    assert not any(x["fix_kind"] == "upload_manual" for x in lab["cannot"])

    # another tenant cannot read this line's readiness
    with engine.begin() as conn:
        t2 = conn.execute(text("insert into tenant (name) values ('Other co') returning id")).scalar_one()
        u2 = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u2})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": t2, "u": u2})
    who.current = principal(tenant=str(t2), user=str(u2), scopes=READ)
    assert c.get(f"/lines/{line_id}/readiness").status_code == 404
