"""E2E (brief 151): the free host restarts mid-upload and the upload still finishes.

Zero-cost staging shape: JOBS_MODE=inline, no Redis, job status in Postgres (migration 0067), documents in
S3-compatible storage (moto). Process 1 accepts an L5X upload and starts it, then dies (the host sleeps or
redeploys). Process 2 boots, finds the job left running, re-queues it once (ingest is idempotent by file hash)
and the real worker code finishes it: the uploader's poll on the same job id ends in "succeeded".
A job of a kind that is not safe to repeat ends "interrupted" with JOB_INTERRUPTED instead of spinning forever.

Needs STORE_TEST_DATABASE_URL; the job tables live in a throwaway schema, dropped afterwards. Synthetic fixture only.
"""
from __future__ import annotations

import os
import uuid
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

boto3 = pytest.importorskip("boto3")
moto = pytest.importorskip("moto")
sqlalchemy = pytest.importorskip("sqlalchemy")

ROOT = Path(__file__).resolve().parents[2]
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
MIGRATION = ROOT / "db" / "migrations" / "0067_job_status.sql"
BUCKET = "staging-documents"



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
def free_tier(monkeypatch):
    if not os.environ.get("STORE_TEST_DATABASE_URL"):
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from jobqueue import set_dispatcher
    from jobqueue.documents import configure_documents
    from jobqueue.status import set_store
    from worker.app import app as celery_app

    schema = f"jobq_{uuid.uuid4().hex[:10]}"
    base = sqlalchemy.create_engine(_url())
    with base.begin() as c:
        c.exec_driver_sql(_base_shim(schema))
    url = _schema_url(_url(), schema)
    engine = sqlalchemy.create_engine(url)
    with engine.begin() as c:
        c.exec_driver_sql(MIGRATION.read_text(encoding="utf-8"))

    for k, v in {"APP_ENV": "dev", "JOBS_MODE": "inline", "JOBS_INLINE_WORKERS": "2",
                 "DOCUMENT_STORE": "s3", "S3_BUCKET": BUCKET, "S3_REGION": "us-east-1",
                 "S3_FORCE_PATH_STYLE": "true", "AWS_ACCESS_KEY_ID": "testing",
                 "AWS_SECRET_ACCESS_KEY": "testing", "DATABASE_URL": url}.items():
        monkeypatch.setenv(k, v)
    for k in ("REDIS_URL", "INGEST_API_KEY", "JOBS_INLINE_RUNNER"):
        monkeypatch.delenv(k, raising=False)
    import api.core.audit as audit
    monkeypatch.setattr(audit, "default_sink", lambda: audit.LogAuditSink())  # this test DB has only 0067
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = False
    with moto.mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=BUCKET)
        configure_documents(None)
        try:
            yield engine
        finally:
            set_dispatcher(None)
            set_store(None)
            configure_documents(None)
            celery_app.conf.task_always_eager = old_eager
            engine.dispose()
            with base.begin() as c:
                c.exec_driver_sql(f"drop schema {schema} cascade")
            base.dispose()


def _boot():
    from api.main import create_app
    return create_app()


def _poll(client, job_id, timeout=20.0):
    end = time.monotonic() + timeout
    s: dict = {}
    while time.monotonic() < end:
        s = client.get(f"/jobs/{job_id}").json()
        if s["state"] in ("succeeded", "failed", "interrupted"):
            return s
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish: {s}")


def test_upload_survives_a_restart_and_unsafe_jobs_say_upload_again(free_tier):
    from jobqueue.status import transition

    release = threading.Event()

    def host_goes_to_sleep(kind, kw):
        transition(kw["job_id"], "running")
        release.wait(10)  # never finishes in this process

    # Process 1: accept the upload, start it, then the host sleeps.
    app1 = _boot()
    with TestClient(app1) as c1:
        app1.state.inline_jobs._runner = host_goes_to_sleep
        r = c1.post("/jobs/ingest", files={"file": ("plant.L5X", L5X.read_bytes())},
                    headers={"Idempotency-Key": "restart-1", "X-Request-ID": "rid-restart-e2e"})
        assert r.status_code == 202, r.text
        job_id = r.json()["job_id"]
        end = time.monotonic() + 5
        while c1.get(f"/jobs/{job_id}").json()["state"] != "running" and time.monotonic() < end:
            time.sleep(0.02)
        assert c1.get(f"/jobs/{job_id}").json()["state"] == "running"
        n = c1.post("/jobs/nameplate", files={"file": ("plate.png", (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82'))})
        assert n.status_code == 202, n.text
        nameplate_id = n.json()["job_id"]

    # Process 2: a fresh boot (same database, same storage) picks the job up.
    app2 = _boot()
    try:
        with TestClient(app2) as c2:
            s = _poll(c2, job_id)
            assert s["state"] == "succeeded", s
            assert s["request_id"] == "rid-restart-e2e"
            assert len(s["result"]["devices"]) > 0

            lost = c2.get(f"/jobs/{nameplate_id}").json()
            assert lost["state"] == "interrupted", lost
            assert lost["error"]["code"] == "JOB_INTERRUPTED"
            assert "Upload the file again" in lost["error"]["message"]

            # the same Idempotency-Key still names the same job after the restart
            again = c2.post("/jobs/ingest", files={"file": ("plant.L5X", L5X.read_bytes())},
                            headers={"Idempotency-Key": "restart-1"})
            assert again.json()["job_id"] == job_id
    finally:
        release.set()

    with free_tier.begin() as c:
        attempts = c.exec_driver_sql("select attempts from job_status where job_id = %s", (job_id,)).scalar()
    assert attempts == 1
