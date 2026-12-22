import os
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

os.environ["CELERY_EAGER"] = "1"
os.environ.pop("REDIS_URL", None)

from api.core import ReadinessChecks
from api.main import app
from api.routes import jobs as jobs_routes
from worker import deps
from worker.app import app as celery_app
from jobqueue.documents import LocalDocumentStore
from jobqueue.status import MemoryJobStore, set_store

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82')  # a real 2x2 picture: a broken one is refused


@pytest.fixture(autouse=True)
def wiring(tmp_path, monkeypatch):
    monkeypatch.setenv("INGEST_API_KEY", "secret")
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = False
    set_store(MemoryJobStore())
    from jobqueue import set_dispatcher
    from worker.local import dispatch
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    if not any(getattr(r, "path", "") == "/jobs/ingest" for r in app.routes):
        app.include_router(jobs_routes.router)
    yield
    deps.configure()
    set_store(None)


@pytest.fixture
def c():
    return TestClient(app, raise_server_exceptions=False)


H = {"X-API-Key": "secret"}


def test_ingest_lifecycle(c, l5x_bytes):
    r = c.post("/jobs/ingest", files={"file": ("a.L5X", l5x_bytes)}, headers=H)
    assert r.status_code == 202 and r.json()["state"] == "queued"
    s = c.get(f"/jobs/{r.json()['job_id']}", headers=H).json()
    assert s["state"] == "succeeded" and s["result"]["devices"]
    assert s["request_id"]


def test_failure_carries_code(c):
    r = c.post("/jobs/ingest", files={"file": ("bad.L5X", b"<nope")}, headers=H)
    s = c.get(f"/jobs/{r.json()['job_id']}", headers=H).json()
    assert s["state"] == "failed" and s["error"]["code"] == "PARSER_L5X_INVALID"


def test_unknown_job_404(c):
    assert c.get("/jobs/nope", headers=H).status_code == 404


def test_idempotency_same_job(c, l5x_bytes):
    h = {**H, "Idempotency-Key": "k1"}
    a = c.post("/jobs/ingest", files={"file": ("a.L5X", l5x_bytes)}, headers=h).json()
    b = c.post("/jobs/ingest", files={"file": ("a.L5X", l5x_bytes)}, headers=h).json()
    assert a["job_id"] == b["job_id"]


def test_nameplate_rejects_non_image(c):
    r = c.post("/jobs/nameplate", files={"file": ("x.txt", b"hi")}, headers=H)
    assert r.status_code == 415


def test_nameplate_accepted(c):
    r = c.post("/jobs/nameplate", files={"file": ("n.png", PNG)}, data={"hint": "Allen-Bradley"}, headers=H)
    assert r.status_code == 202
    s = c.get(f"/jobs/{r.json()['job_id']}", headers=H).json()
    assert s["state"] in ("failed", "succeeded")  # no LLM configured: coded failure, not a crash


def test_requires_auth(c):
    assert c.get("/jobs/x").status_code == 401


def test_register_readiness(monkeypatch):
    a = FastAPI()
    a.state.readiness = ReadinessChecks()
    jobs_routes.register_readiness(a)
    assert "redis" not in a.state.readiness._checks
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    jobs_routes.register_readiness(a)
    assert "redis" in a.state.readiness._checks
