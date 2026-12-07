"""Observability end to end: trace api -> jobqueue -> worker, counters on /metrics.

Celery eager, memory store, in-memory span exporter. No network, no collector.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("opentelemetry.sdk.trace")

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

ROOT = Path(__file__).resolve().parents[2]
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
TENANT = "t1"


@pytest.fixture(scope="module")
def spans():
    exporter = InMemorySpanExporter()
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return exporter


@pytest.fixture()
def wired(tmp_path, monkeypatch, spans):
    monkeypatch.delenv("INGEST_API_KEY", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setenv("APP_ENV", "dev")
    from api.core import telemetry as api_tel
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import telemetry as worker_tel
    from worker.app import app as celery_app
    from worker.local import dispatch

    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = False
    worker_tel.install(celery_app)
    set_store(MemoryJobStore())
    set_dispatcher(api_tel.metered_dispatcher(dispatch))
    (tmp_path / TENANT).mkdir()
    deps.configure(documents=LocalDocumentStore(tmp_path))
    api_tel.reset_metrics()
    spans.clear()
    yield tmp_path
    deps.configure()
    set_store(None)
    set_dispatcher(dispatch)


def test_trace_continues_from_submit_into_worker(wired, spans):
    from jobqueue.client import get_status, submit

    (wired / TENANT / "c.L5X").write_bytes(L5X.read_bytes())
    tracer = trace.get_tracer("api")
    with tracer.start_as_current_span("POST /jobs/ingest") as parent:
        jid = submit("ingest_file", {"document_ref": "c.L5X", "filename": "c.L5X"},
                     request_id="req-obs", tenant_id=TENANT)
        trace_id = parent.get_span_context().trace_id
    status = get_status(jid, TENANT)
    assert status.state == "succeeded" and status.result["devices"]
    job = [s for s in spans.get_finished_spans() if s.name == "job worker.ingest_file"]
    assert len(job) == 1
    assert job[0].context.trace_id == trace_id
    assert job[0].parent.span_id == parent.get_span_context().span_id
    assert job[0].attributes["request_id"] == "req-obs"


def test_metrics_endpoint_counts_job_submits(wired):
    from api.core import telemetry as api_tel
    from api.main import app
    from jobqueue.client import submit

    (wired / TENANT / "c.L5X").write_bytes(L5X.read_bytes())
    submit("ingest_file", {"document_ref": "c.L5X", "filename": "c.L5X"}, request_id="r", tenant_id=TENANT)
    assert api_tel.REGISTRY.jobs_submitted.value(kind="ingest_file") == 1
    if not any(getattr(r, "path", "") == "/metrics" for r in app.routes):
        app.include_router(api_tel.metrics_router)
    res = TestClient(app).get("/metrics")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/plain")
    assert 'jobs_submitted_total{kind="ingest_file"} 1' in res.text
