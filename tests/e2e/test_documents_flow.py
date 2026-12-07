"""E2E: upload to a machine with DOCUMENT_STORE=s3 (moto) -> object stored under the tenant prefix
with SSE -> document row created -> devices carry source_document_id -> GET /devices/{id} returns it.
Uploading the same file to another machine reuses the document row (dedupe by tenant + sha256).
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

boto3 = pytest.importorskip("boto3")
moto = pytest.importorskip("moto")

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

BUCKET = "e2e-documents"


@pytest.fixture
def flow(monkeypatch):
    from jobqueue import set_dispatcher
    from jobqueue.documents import configure_documents
    from jobqueue.status import MemoryJobStore, set_store
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.routes import jobs, machine_ingest, machines, plants
    from documents_fake import install_fake_documents
    from v3_harness import TENANT_A, install_fake_store, make_client

    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "DOCUMENT_STORE": "s3", "S3_BUCKET": BUCKET, "S3_REGION": "us-east-1"}.items():
        monkeypatch.setenv(k, v)
    with moto.mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=BUCKET)
        install_fake_store(monkeypatch)
        docs = install_fake_documents(monkeypatch)
        monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
        old_eager = celery_app.conf.task_always_eager
        celery_app.conf.task_always_eager = True
        set_store(MemoryJobStore())
        set_dispatcher(dispatch)
        configure_documents(None)  # get_documents() now builds the S3 store from env
        client, _ = make_client(plants.router, machines.router, machine_ingest.router, jobs.router)
        try:
            yield client, s3, docs, TENANT_A
        finally:
            configure_documents(None)
            set_store(None)
            set_dispatcher(None)
            celery_app.conf.task_always_eager = old_eager


def _machine(c, name):
    pid = c.post("/plants", json={"name": f"Plant {name}"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line"}).json()["id"]
    return c.post(f"/lines/{lid}/machines", json={"name": name}).json()["id"]


def _ingest(c, mid, data):
    r = c.post(f"/machines/{mid}/ingest", files={"file": ("sample_controller.L5X", data)})
    assert r.status_code == 202, r.text
    job = c.get(f"/jobs/{r.json()['job_id']}").json()
    assert job["state"] == "succeeded", job
    return job["result"]


def test_upload_is_stored_in_s3_and_linked_to_devices(flow):
    c, s3, docs, tenant = flow
    data = (FIXTURES / "sample_controller.L5X").read_bytes()

    m1 = _machine(c, "Press 1")
    res1 = _ingest(c, m1, data)
    key = f"{tenant}/{res1['document_ref']}"
    head = s3.head_object(Bucket=BUCKET, Key=key)
    assert head["ServerSideEncryption"] == "AES256" and head["ContentType"] == "application/xml"

    (doc,) = docs.rows.values()
    assert str(doc.id) == res1["document_id"]
    assert doc.sha256 == hashlib.sha256(data).hexdigest() and doc.storage_ref == key

    devices = c.get(f"/machines/{m1}/devices").json()["items"]
    assert devices and all(d["source_document_id"] == res1["document_id"] for d in devices)
    one = c.get(f"/devices/{devices[0]['id']}").json()
    assert one["source_document_id"] == res1["document_id"]

    m2 = _machine(c, "Press 2")
    res2 = _ingest(c, m2, data)
    assert res2["document_id"] == res1["document_id"] and len(docs.rows) == 1
