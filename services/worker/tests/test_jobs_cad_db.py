"""build_cad_part over the real store and Postgres (RLS on). Set STORE_TEST_DATABASE_URL to a throwaway
database (see packages/store/tests/conftest.py). Needs the cad build extra."""
from __future__ import annotations

import importlib.util
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

URL = os.environ.get("STORE_TEST_DATABASE_URL")
cad = pytest.importorskip("cad")
pytestmark = [pytest.mark.skipif(not URL, reason="STORE_TEST_DATABASE_URL not set"),
              pytest.mark.skipif(not cad.geometry_available(), reason="cad build extra not installed")]

ROOT = Path(__file__).resolve().parents[3]


def _store_conftest():
    spec = importlib.util.spec_from_file_location("store_conftest", ROOT / "packages" / "store" / "tests" / "conftest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def engine():
    import store

    c = _store_conftest()
    eng = store.make_engine(c._psycopg_url(URL))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.cad_part')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute(c.SUPABASE_SHIM)
                for f in sorted(c.MIGRATIONS.glob("0*_*.sql")):
                    raw.execute(f.read_text(encoding="utf-8"))
            else:  # an older test DB: apply what is missing
                raw.execute((c.MIGRATIONS / "0023_cad_parts.sql").read_text(encoding="utf-8"))
            raw.execute(c.GRANTS)
    yield eng
    eng.dispose()


@pytest.fixture
def tenant(engine):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('CAD Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


def test_build_records_files_then_a_person_approves(engine, tenant, tmp_path):
    import store
    from jobqueue.documents import LocalDocumentStore
    from store import cad_parts

    from worker.jobs_cad import build_part

    tid, uid = tenant
    e = cad.evaluate("mounting_plate", {"quantity": 3})
    with store.tenant_session(engine, tid, uid) as s:
        part = cad_parts.create(s, cad_parts.PartIn(
            title="Valve plate", template="mounting_plate", template_version=e.template.version, parameters=e.params,
            quantity=3, process=e.params["process"], material=e.params["material"],
            checks=[c.to_dict() for c in e.checks], checks_version=cad.CHECKS_VERSION, checks_passed=e.passed))
    docs = LocalDocumentStore(tmp_path)
    out = build_part(engine, tid, uid, part.id, documents=docs)
    assert out["applied"]
    with store.tenant_session(engine, tid, uid) as s:
        got = cad_parts.get(s, part.id)
        assert got.files_current and docs.get(got.files["pdf"]["ref"], tid).startswith(b"%PDF")
        assert cad_parts.approve(s, part.id).status == "approved"
