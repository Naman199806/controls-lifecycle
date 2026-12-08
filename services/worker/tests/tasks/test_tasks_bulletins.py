"""Nightly bulletin match (brief 108). The failure isolation runs without a database; the match runs on a real
Postgres with RLS (STORE_TEST_DATABASE_URL, skipped otherwise). Synthetic data only."""
from __future__ import annotations

import importlib.util
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[4]
URL = os.environ.get("STORE_TEST_DATABASE_URL")


@dataclass
class Target:
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    tenant_name: str = "Co"


def test_one_company_failing_never_blocks_the_rest(monkeypatch):
    from worker.tasks import bulletins as tb

    seen = []

    class FakeSession:
        def __init__(self, tid):
            self.tid = tid

        def __enter__(self):
            if self.tid == "bad":
                raise RuntimeError("db down for this tenant")
            return self

        def __exit__(self, *a):
            return False

    import store

    monkeypatch.setattr(store, "tenant_session", lambda engine, tid, uid: FakeSession(tid))
    monkeypatch.setattr(tb, "match", lambda s: seen.append(s.tid) or {"alerts_created": 2})
    out = tb.nightly_run(object(), targets=[Target("bad", "u"), Target("good", "u")])
    assert out == {"tenants": 1, "failed": 1, "alerts_created": 2} and seen == ["good"]


def test_task_is_registered_under_its_job_kind():
    from worker.app import app
    from worker.tasks import bulletins as tb

    assert "worker.match_bulletins" in app.tasks and "worker.nightly_bulletins" in app.tasks
    assert tb.JOB_KIND == "match_bulletins"


# ---- on a real database ----------------------------------------------------------------------------------------

def _store_conftest():
    spec = importlib.util.spec_from_file_location("store_conftest", ROOT / "packages" / "store" / "tests" / "conftest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def engine():
    if not URL:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    import store

    c = _store_conftest()
    eng = store.make_engine(c._psycopg_url(URL))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.service_bulletin')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute(c.SUPABASE_SHIM)
                files = sorted(c.MIGRATIONS.glob("0*_*.sql"))
            else:
                files = [c.MIGRATIONS / "0041_service_bulletins.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute(c.GRANTS)
    yield eng
    eng.dispose()


def _company(engine, name: str) -> Target:
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return Target(tid, uid, name)


def test_nightly_match_raises_each_alert_once_per_company(engine):
    import store
    import store.bulletins as sb
    from parser import Device
    from worker.tasks import bulletins as tb

    tag = uuid.uuid4().hex[:6]
    a, b = _company(engine, f"Bulletin A {tag}"), _company(engine, f"Bulletin B {tag}")
    for t in (a, b):
        with store.tenant_session(engine, t.tenant_id, t.user_id) as s:
            p = store.plants.create(s, "Plant")
            ln = store.lines.create(s, p.id, "Line")
            m = store.machines.create(s, ln.id, "Filler 3")
            s.conn.execute(text("update machine set oem = 'Krones', model = :m where id = :id"),
                           {"m": f"FX-{tag}", "id": m.id})
            store.devices.upsert_from_ingest(s, m.id, None, [Device(
                name="Servo", catalog_number=f"2198-H{tag[:3]}", series=None, raw_catalog_number=f"2198-H{tag[:3]}",
                vendor="Rockwell Automation", firmware="2.0", parent=None, slot=1, address=None, keying=None)])
    with store.tenant_session(engine, a.tenant_id, a.user_id) as s:
        sb.create(s, sb.BulletinIn(oem="Krones", model=f"FX-{tag}", title="SB-12 servo", firmware_fix="2.1",
                                   fault_codes=["F214"]))
        sb.create(s, sb.BulletinIn(oem="Rockwell Automation", title="Drive notice",
                                   part_numbers=[f"2198-H{tag[:3]}"]))

    first = tb.nightly_run(engine, targets=[a, b])
    assert first == {"tenants": 2, "failed": 0, "alerts_created": 2}       # company B has no bulletins
    assert tb.nightly_run(engine, targets=[a, b])["alerts_created"] == 0   # a rerun raises nothing new
    with store.tenant_session(engine, a.tenant_id, a.user_id) as s:
        texts = sorted(m.alert_text for m in sb.list_matches(s).items)
        assert texts == ["Bulletin: Drive notice", "Bulletin: firmware 2.1 fixes fault F214"]
    with store.tenant_session(engine, b.tenant_id, b.user_id) as s:
        assert sb.list_matches(s).items == []                                # RLS: A's alerts are A's
