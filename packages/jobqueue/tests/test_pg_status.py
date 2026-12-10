"""PostgresJobStore against a real Postgres (migration 0067). Skips without STORE_TEST_DATABASE_URL.

Each test applies the migration in its own schema and drops it afterwards.
"""
from __future__ import annotations

import os
import uuid as _uuid_mod
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from jobqueue import (INTERRUPTED_CODE, JobStatus, PostgresJobStore, get_status, set_dispatcher, set_store,
                      submit)
from jobqueue.status import uuid7

MIGRATION = Path(__file__).resolve().parents[3] / "db" / "migrations" / "0067_job_status.sql"



def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL", "")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _schema_url(url: str, schema: str) -> str:
    return url + ("&" if "?" in url else "?") + f"options=-csearch_path%3D{schema},public"


def _base_shim(schema: str) -> str:
    """Roles and my_tenant_ids() as Supabase / 0001 have them (kept if present), plus a throwaway schema
    so these tests never leave job tables in a shared test database."""
    return f"""
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then create role service_role nologin bypassrls; end if;
end $$;
grant usage on schema public to authenticated, service_role;
do $f$ begin
  if not exists (select 1 from pg_proc where proname = 'my_tenant_ids') then
    create function public.my_tenant_ids() returns setof uuid language sql stable as $$ select null::uuid where false $$;
  end if;
end $f$;
create schema {schema};
grant usage on schema {schema} to authenticated, service_role;
"""


@pytest.fixture
def engine():
    if not os.environ.get("STORE_TEST_DATABASE_URL"):
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    sqlalchemy = pytest.importorskip("sqlalchemy")
    schema = f"jobq_{_uuid_mod.uuid4().hex[:10]}"
    base = sqlalchemy.create_engine(_url())
    with base.begin() as c:
        c.exec_driver_sql(_base_shim(schema))
    eng = sqlalchemy.create_engine(_schema_url(_url(), schema))
    with eng.begin() as c:
        c.exec_driver_sql("create table tenant (id uuid primary key)")  # stand-in for 0001's tenant
        c.exec_driver_sql(MIGRATION.read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    with base.begin() as c:
        c.exec_driver_sql(f"drop schema {schema} cascade")
    base.dispose()


@pytest.fixture
def pg(engine):
    store = PostgresJobStore(engine)
    set_store(store)
    yield store
    set_store(None)
    set_dispatcher(None)


def _job(store: PostgresJobStore, kind: str, state: str, params: dict | None = None, tenant: str = "t1") -> str:
    now = datetime.now(timezone.utc)
    jid = uuid7()
    store.put(JobStatus(job_id=jid, state=state, request_id="r", created_at=now, updated_at=now, kind=kind,
                        tenant_id=tenant))
    if params is not None:
        store.save_params(jid, params)
    return jid


def test_submit_and_status_roundtrip_through_postgres(pg):
    sent = []
    set_dispatcher(lambda kind, kw: sent.append(kw))
    jid = submit("ingest_file", {"document_ref": "d1", "filename": "a.L5X"}, request_id="r1", tenant_id="t1")
    assert get_status(jid, "t1").state == "queued"
    assert get_status(jid, "t2") is None
    cur = pg.get(jid)
    pg.put(cur.model_copy(update={"state": "succeeded", "result": {"devices": [{"catalog": "1756-L85E"}]}}))
    done = get_status(jid, "t1")
    assert done.state == "succeeded" and done.result == {"devices": [{"catalog": "1756-L85E"}]}


def test_status_survives_a_new_store_instance(engine):
    """A restart builds a new store: the status is still there (it was lost from memory before)."""
    jid = _job(PostgresJobStore(engine), "ingest_file", "running")
    assert PostgresJobStore(engine).get(jid).state == "running"


def test_unknown_or_malformed_job_id_is_none(pg):
    assert pg.get(uuid7()) is None
    assert pg.get("not-a-uuid") is None


def test_idempotency_same_key_same_job(pg):
    set_dispatcher(lambda kind, kw: None)
    a = submit("ingest_file", {}, request_id="r1", tenant_id="t", idempotency_key="k")
    b = submit("ingest_file", {}, request_id="r2", tenant_id="t", idempotency_key="k")
    c = submit("ingest_file", {}, request_id="r3", tenant_id="other", idempotency_key="k")
    assert a == b and c != a


def test_restart_requeues_safe_jobs_once_and_interrupts_the_rest(pg):
    running = _job(pg, "ingest_file", "running", {"document_ref": "d1", "filename": "a.L5X", "job_id": "x"})
    queued = _job(pg, "ingest_into_machine", "queued", {"document_ref": "d2", "filename": "b.L5X"})
    unsafe = _job(pg, "extract_nameplate", "running", {"document_ref": "d3"})
    no_params = _job(pg, "ingest_file", "running")
    finished = _job(pg, "ingest_file", "succeeded", {"document_ref": "d4"})

    rec = pg.recover_unfinished({"ingest_file", "ingest_into_machine"})
    assert sorted(r.job_id for r in rec.requeued) == sorted([running, queued])
    assert {r.job_id: r.params["document_ref"] for r in rec.requeued} == {running: "d1", queued: "d2"}
    assert sorted(rec.interrupted) == sorted([unsafe, no_params])
    assert pg.get(running).state == "queued"
    lost = pg.get(unsafe)
    assert lost.state == "interrupted" and lost.error.code == INTERRUPTED_CODE
    assert "Upload the file again" in lost.error.message
    assert pg.get(finished).state == "succeeded"

    # Restart again with the re-queued job still running: it already had its one retry.
    pg.put(pg.get(running).model_copy(update={"state": "running"}))
    rec2 = pg.recover_unfinished({"ingest_file", "ingest_into_machine"})
    assert rec2.requeued == []
    assert sorted(rec2.interrupted) == sorted([running, queued])


def test_recovery_with_nothing_unfinished_is_a_no_op(pg):
    _job(pg, "ingest_file", "failed")
    rec = pg.recover_unfinished({"ingest_file"})
    assert rec.requeued == [] and rec.interrupted == []


def test_prune_drops_old_finished_jobs_only(pg, engine):
    old_done = _job(pg, "ingest_file", "succeeded")
    old_running = _job(pg, "ingest_file", "running")
    fresh = _job(pg, "ingest_file", "failed")
    with engine.begin() as c:
        c.exec_driver_sql("update job_status set updated_at = %s where job_id in (%s, %s)",
                          (datetime.now(timezone.utc) - timedelta(days=8), old_done, old_running))
    assert pg.prune() == 1
    assert pg.get(old_done) is None
    assert pg.get(old_running) is not None and pg.get(fresh) is not None


def test_plant_users_cannot_write_job_status(pg, engine):
    jid = _job(pg, "ingest_file", "running")
    from sqlalchemy import exc, text
    with pytest.raises(exc.ProgrammingError):
        with engine.begin() as c:
            c.execute(text("set local role authenticated"))
            c.execute(text("update job_status set state = 'succeeded' where job_id = :id"), {"id": jid})
    with engine.begin() as c:
        c.execute(text("set local role authenticated"))
        assert c.execute(text("select count(*) from job_status")).scalar() == 0  # RLS: not a member of t1


def test_deleting_a_tenant_removes_its_job_rows(pg, engine):
    import uuid as _uuid

    from sqlalchemy import text
    tid = str(_uuid.uuid4())
    with engine.begin() as c:
        c.execute(text("insert into tenant (id) values (:t)"), {"t": tid})
    mine = _job(pg, "ingest_file", "succeeded", {"document_ref": "d"}, tenant=tid)
    other = _job(pg, "ingest_file", "succeeded", tenant="t-other")
    pg.claim_idempotency(tid, "k1", mine)
    with engine.begin() as c:
        c.execute(text("delete from tenant where id = :t"), {"t": tid})
    assert pg.get(mine) is None
    assert pg.get(other) is not None
    with engine.begin() as c:
        assert c.execute(text("select count(*) from job_idempotency where tenant = :t"), {"t": tid}).scalar() == 0
