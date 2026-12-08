"""CMMS sync job (brief 81) over the real store and Postgres (RLS on), recorded synthetic JSON, no network.

Set STORE_TEST_DATABASE_URL to a throwaway database (see packages/store/tests/conftest.py).
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

URL = os.environ.get("STORE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="STORE_TEST_DATABASE_URL not set")

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "packages" / "parser" / "tests" / "cmms" / "fixtures"
MX = json.loads((FIX / "maintainx_recorded.json").read_text(encoding="utf-8"))
FX = json.loads((FIX / "fiix_recorded.json").read_text(encoding="utf-8"))
KEY = "mx-test-key-do-not-log"
ENV = {"CMMS_MAINTAINX_T": KEY, "CMMS_FIIX_T": "app:access:fiix-secret-do-not-log"}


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
        if raw.execute("select to_regclass('public.integration')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute(c.SUPABASE_SHIM)
                for f in sorted(c.MIGRATIONS.glob("0*_*.sql")):
                    raw.execute(f.read_text(encoding="utf-8"))
            else:  # an older test DB: apply what is missing
                raw.execute((c.MIGRATIONS / "0022_integrations.sql").read_text(encoding="utf-8"))
            raw.execute(c.GRANTS)
    yield eng
    eng.dispose()


@pytest.fixture
def tenant(engine):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Sync Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return tid, uid


def _connect(engine, tenant, kind="maintainx", **config):
    import store
    from store import integrations

    ref = "env:CMMS_MAINTAINX_T" if kind == "maintainx" else "env:CMMS_FIIX_T"
    with store.tenant_session(engine, *tenant) as s:
        return integrations.connect(s, kind, secret_ref=ref, config=config)[0]


def _get(engine, tenant, iid):
    import store
    from store import integrations

    with store.tenant_session(engine, *tenant) as s:
        return integrations.get(s, iid)


def _no_llm():
    raise RuntimeError("not configured")


def test_maintainx_sync_stores_assets_and_work_orders_and_advances_cursor(engine, tenant, caplog):
    import store
    from parser.cmms.testing import RecordedTransport
    from worker.jobs_cmms import sync_integration

    integ = _connect(engine, tenant)
    t = RecordedTransport(MX)
    caplog.set_level(logging.DEBUG)
    out = sync_integration(engine, *tenant, integ.id, transport=t, environ=ENV, llm_factory=_no_llm)
    assert {r.method for r in t.sent} == {"GET"}
    assert (out["assets_imported"], out["assets_rejected"], out["machines_created"]) == (3, 1, 3)
    assert (out["work_orders_imported"], out["work_orders_rejected"], out["work_orders_matched"]) == (2, 2, 2)
    assert KEY not in json.dumps(out) and KEY not in caplog.text

    got = _get(engine, tenant, integ.id)
    assert got.status == "ok" and got.last_sync_at is not None and got.last_error_code is None
    assert got.cursor["work_orders"] == "2026-11-27T06:00:00+00:00"
    assert got.counts["work_orders_matched"] == 2 and got.last_asset_import_id is not None
    with store.tenant_session(engine, *tenant) as s:
        imp = store.assets.get_import(s, got.last_asset_import_id)
        assert imp.format == "maintainx" and imp.filename.startswith("MaintainX sync ")
        names = {r.name for r in s.conn.execute(text("select name from machine where source_format = 'maintainx'"))}
        assert names == {"Case packer 1", "Case packer 1 PLC", "Air compressor 2"}
        plant = s.conn.execute(text("select p.name from plant p join line l on l.plant_id = p.id "
                                    "join machine m on m.line_id = l.id limit 1")).scalar_one()
        assert plant == "Asset register"

    # Second sync: same recording, cursor set -> no work order is new; machines updated, not duplicated.
    again = sync_integration(engine, *tenant, integ.id, transport=RecordedTransport(MX), environ=ENV,
                             llm_factory=_no_llm)
    assert again["work_orders_read"] == 1 and again["machines_created"] == 0   # updatedAt == cursor is re-read
    with store.tenant_session(engine, *tenant) as s:
        n = s.conn.execute(text("select count(*) from machine where source_format = 'maintainx'")).scalar_one()
        w = s.conn.execute(text("select count(*) from work_order where source_format = 'maintainx'")).scalar_one()
    assert (n, w) == (3, 2)


def _messy() -> dict:
    """The recording plus one asset fixed rules cannot resolve (no make, no model)."""
    rec = json.loads(json.dumps(MX))
    rec["/assets"][1]["assets"].append({"id": 9004, "name": "KEYENCE IV3 SENSOR STN4", "locationId": 501,
                                        "updatedAt": "2026-11-23T10:00:00Z"})
    return rec


def test_unresolved_machines_get_ai_proposals_for_a_person(engine, tenant):
    import store
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Usage
    from parser.cmms.testing import RecordedTransport
    from worker.jobs_cmms import sync_integration

    integ = _connect(engine, tenant)
    reply = {"items": [{"key": "9004", "manufacturer": "Keyence", "model": "IV3", "category": "other",
                        "confidence": 0.8}]}
    llm = FakeLLM([LLMResponse(text=json.dumps(reply), usage=Usage(120, 40), model="fake-1")])
    out = sync_integration(engine, *tenant, integ.id, transport=RecordedTransport(_messy()), environ=ENV,
                           llm_factory=lambda: llm)
    assert out["needs_review"] == 1 and out["proposals"] == 1 and len(llm.calls) == 1
    with store.tenant_session(engine, *tenant) as s:
        imp = store.assets.get_import(s, _get(engine, tenant, integ.id).last_asset_import_id)
        props = store.assets.list_proposals(s, imp.id).items
    assert imp.ai_status == "done" and imp.proposals == 1
    assert props[0].status == "proposed" and props[0].payload["external_id"] == "9004"   # waits for a person
    with store.service_session(engine) as svc:
        n = svc.conn.execute(text("select count(*) from llm_call_log where tenant_id = :t"), {"t": tenant[0]}).scalar_one()
    assert n == 1


def test_no_llm_leaves_rows_for_a_person(engine, tenant):
    import store
    from parser.cmms.testing import RecordedTransport
    from worker.jobs_cmms import sync_integration

    integ = _connect(engine, tenant)
    out = sync_integration(engine, *tenant, integ.id, transport=RecordedTransport(_messy()), environ=ENV,
                           llm_factory=_no_llm)
    with store.tenant_session(engine, *tenant) as s:
        imp = store.assets.get_import(s, _get(engine, tenant, integ.id).last_asset_import_id)
        unmatched = store.assets.list_unmatched(s, imp.id).items
    assert out["proposals"] == 0 and imp.ai_status == "not_configured"
    assert [m.external_id for m in unmatched] == ["9004"]


def test_fiix_sync_reads_with_find_requests_only(engine, tenant):
    from parser.cmms.testing import RecordedTransport
    from worker.jobs_cmms import sync_integration

    integ = _connect(engine, tenant, "fiix", base_url="https://acme.macmms.com")
    t = RecordedTransport(FX)
    out = sync_integration(engine, *tenant, integ.id, transport=t, environ=ENV, llm_factory=_no_llm)
    assert {(r.method, r.json["_maCn"]) for r in t.sent} == {("POST", "FindRequest")}
    assert all(r.url == "https://acme.macmms.com/api/" for r in t.sent)
    assert (out["assets_imported"], out["work_orders_imported"], out["work_orders_matched"]) == (2, 2, 2)
    assert "fiix-secret" not in json.dumps(out)


def test_auth_failure_is_recorded_and_permanent(engine, tenant):
    from jobqueue.errors import PermanentJobError
    from parser.cmms.testing import RecordedTransport
    from worker.jobs_cmms import sync_integration

    integ = _connect(engine, tenant)
    with pytest.raises(PermanentJobError) as e:
        sync_integration(engine, *tenant, integ.id, transport=RecordedTransport(MX, fail=[401]), environ=ENV)
    assert e.value.code == "PARSER_CMMS_AUTH" and KEY not in str(e.value)
    got = _get(engine, tenant, integ.id)
    assert (got.status, got.last_error_code) == ("error", "PARSER_CMMS_AUTH") and got.cursor == {}


def test_rate_limit_exhaustion_is_retryable_and_nothing_is_stored(engine, tenant):
    from jobqueue.errors import RetryableJobError
    from parser.cmms.testing import RecordedTransport
    from worker.jobs_cmms import sync_integration

    integ = _connect(engine, tenant)
    with pytest.raises(RetryableJobError) as e:
        sync_integration(engine, *tenant, integ.id, transport=RecordedTransport(MX, fail=[429] * 20),
                         environ=ENV, sleep=lambda s: None)
    assert e.value.code == "PARSER_CMMS_RATE_LIMITED"
    got = _get(engine, tenant, integ.id)
    assert got.status == "error" and got.last_asset_import_id is None


def test_missing_host_secret_is_a_clear_error(engine, tenant):
    from jobqueue.errors import PermanentJobError
    from parser.cmms.testing import RecordedTransport
    from worker.jobs_cmms import sync_integration

    integ = _connect(engine, tenant)
    t = RecordedTransport(MX)
    with pytest.raises(PermanentJobError):
        sync_integration(engine, *tenant, integ.id, transport=t, environ={})
    assert t.sent == []
    got = _get(engine, tenant, integ.id)
    assert got.status == "error" and "CMMS_MAINTAINX_T" in got.last_error


def test_disconnected_integration_does_not_sync(engine, tenant):
    import store
    from jobqueue.errors import PermanentJobError
    from parser.cmms.testing import RecordedTransport
    from store import integrations
    from worker.jobs_cmms import sync_integration

    integ = _connect(engine, tenant)
    with store.tenant_session(engine, *tenant) as s:
        integrations.disconnect(s, integ.id)
    t = RecordedTransport(MX)
    with pytest.raises(PermanentJobError):
        sync_integration(engine, *tenant, integ.id, transport=t, environ=ENV)
    assert t.sent == []


def test_daily_run_syncs_every_connected_integration_and_survives_failures(engine, tenant):
    from parser.cmms.testing import RecordedTransport
    from store.integrations import SyncTarget
    from worker.jobs_cmms import daily_run

    good = _connect(engine, tenant)
    bad = _connect(engine, tenant, "fiix", base_url="https://acme.macmms.com")
    targets = [SyncTarget(tenant[0], tenant[1], bad.id, "fiix"), SyncTarget(tenant[0], tenant[1], good.id, "maintainx")]
    # Fiix has no credentials in this environment: it fails, MaintainX still syncs.
    out = daily_run(engine, targets=targets, transport=RecordedTransport(MX),
                    environ={"CMMS_MAINTAINX_T": KEY}, llm_factory=_no_llm)
    assert out == {"synced": 1, "failed": 1}
    assert _get(engine, tenant, good.id).status == "ok" and _get(engine, tenant, bad.id).status == "error"


def test_celery_task_runs_through_the_job_runner(engine, tenant, monkeypatch, wiring):
    from parser.cmms.testing import RecordedTransport
    from worker import jobs_cmms

    integ = _connect(engine, tenant)
    monkeypatch.setattr(jobs_cmms, "_store_engine", lambda: engine)
    real = jobs_cmms.sync_integration
    monkeypatch.setattr(jobs_cmms, "sync_integration", lambda *a, **k: real(
        *a, transport=RecordedTransport(MX), environ=ENV, llm_factory=_no_llm, **k))
    r = jobs_cmms.sync_cmms.apply(kwargs=dict(integration_id=str(integ.id), user_id=str(tenant[1]),
                                              request_id="req-1", tenant_id=str(tenant[0]))).get()
    assert r == {"ok": True}
    assert _get(engine, tenant, integ.id).status == "ok"
