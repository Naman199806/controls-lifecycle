"""E2E: zero-cost staging shape. JOBS_MODE=inline, no Redis, no Celery worker, no eager mode.

Upload an L5X to /jobs/ingest -> 202 -> the API's own bounded thread pool runs the real worker
job (worker.local:run_inline) -> documents live in S3-compatible storage (moto standing in for
Supabase Storage, path-style) -> poll /jobs/{id} until it succeeds with devices.
Synthetic fixture only, no network.
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

boto3 = pytest.importorskip("boto3")
moto = pytest.importorskip("moto")

ROOT = Path(__file__).resolve().parents[2]
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
BUCKET = "staging-documents"


@pytest.fixture
def staging(monkeypatch):
    from jobqueue import set_dispatcher
    from jobqueue.documents import configure_documents
    from jobqueue.status import set_store
    from worker.app import app as celery_app

    for k, v in {"APP_ENV": "dev", "JOBS_MODE": "inline", "JOBS_INLINE_WORKERS": "2",
                 "DOCUMENT_STORE": "s3", "S3_BUCKET": BUCKET, "S3_REGION": "us-east-1",
                 "S3_FORCE_PATH_STYLE": "true", "AWS_ACCESS_KEY_ID": "testing",
                 "AWS_SECRET_ACCESS_KEY": "testing"}.items():
        monkeypatch.setenv(k, v)
    for k in ("REDIS_URL", "INGEST_API_KEY", "JOBS_INLINE_RUNNER", "DATABASE_URL"):
        monkeypatch.delenv(k, raising=False)
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = False  # inline mode must not depend on Celery eager
    with moto.mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=BUCKET)
        set_store(None)            # no REDIS_URL -> in-memory job status
        configure_documents(None)  # built from env -> S3DocumentStore
        from api.main import create_app
        app = create_app()
        try:
            with TestClient(app) as client:
                yield client
        finally:
            set_dispatcher(None)
            set_store(None)
            configure_documents(None)
            celery_app.conf.task_always_eager = old_eager


def _poll(client, job_id, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s = client.get(f"/jobs/{job_id}").json()
        if s["state"] in ("succeeded", "failed"):
            return s
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish: {s}")


def test_inline_ingest_runs_without_redis_or_worker(staging):
    r = staging.post("/jobs/ingest", files={"file": ("plant.L5X", L5X.read_bytes())},
                     headers={"Idempotency-Key": "inline-1", "X-Request-ID": "rid-inline-e2e"})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    s = _poll(staging, job_id)
    assert s["state"] == "succeeded", s
    assert s["request_id"] == "rid-inline-e2e"
    assert len(s["result"]["devices"]) > 0

    # the upload went to object storage under the tenant prefix, not API disk
    keys = [o["Key"] for o in boto3.client("s3", region_name="us-east-1")
            .list_objects_v2(Bucket=BUCKET).get("Contents", [])]
    assert len(keys) == 1 and keys[0].startswith("dev-tenant/")

    # same idempotency key -> same job, not a second run
    again = staging.post("/jobs/ingest", files={"file": ("plant.L5X", L5X.read_bytes())},
                         headers={"Idempotency-Key": "inline-1"})
    assert again.json()["job_id"] == job_id


def test_inline_bad_file_fails_with_parser_code(staging):
    r = staging.post("/jobs/ingest", files={"file": ("broken.L5X", b"<RSLogix5000Content><oops")})
    assert r.status_code == 202
    s = _poll(staging, r.json()["job_id"])
    assert s["state"] == "failed" and s["error"]["code"] == "PARSER_L5X_INVALID"


def test_ready_reports_inline_jobs(staging):
    r = staging.get("/ready")
    assert r.status_code == 200 and "jobs" in r.json()["checks"]
