"""Trace continues api -> jobqueue -> worker in-process; no-op when unconfigured."""
import pytest

pytest.importorskip("opentelemetry.sdk.trace")

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from conftest import TENANT
from jobqueue import set_dispatcher, tracing
from jobqueue.client import get_status, submit
from worker import deps, telemetry
from worker.app import app
from worker.local import dispatch


@pytest.fixture(scope="module")
def spans():
    exporter = InMemorySpanExporter()
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    telemetry.install(app)
    return exporter


def _failing_lifecycle():
    from ai.core.config import ProviderConfigError

    def boom():
        raise ProviderConfigError("no key")
    deps.configure(documents=deps.documents(), llm_factory=boom, fetcher=object())


def test_traceparent_round_trip(spans, logs):
    spans.clear()
    _failing_lifecycle()
    set_dispatcher(tracing.traced_dispatcher(dispatch))
    with trace.get_tracer("api").start_as_current_span("POST /jobs/lifecycle") as parent:
        jid = submit("refresh_lifecycle", {"catalog_number": "X", "manufacturer": "Siemens",
                                           "candidate_urls": []}, request_id="req-9", tenant_id=TENANT)
        trace_id = parent.get_span_context().trace_id
    assert get_status(jid, TENANT).state == "failed"  # task ran; traceparent did not leak in
    job = [s for s in spans.get_finished_spans() if s.name == "job worker.refresh_lifecycle"]
    assert len(job) == 1
    assert job[0].context.trace_id == trace_id
    assert job[0].parent.span_id == parent.get_span_context().span_id
    assert job[0].attributes["request_id"] == "req-9"
    assert job[0].attributes["job_id"] == jid
    assert job[0].kind == trace.SpanKind.CONSUMER
    tid = f"{trace_id:032x}"
    assert logs and all(line.get("trace_id") == tid for line in logs)


def test_job_without_traceparent_still_runs(spans, logs):
    _failing_lifecycle()
    jid = submit("refresh_lifecycle", {"catalog_number": "X", "manufacturer": "Siemens",
                                       "candidate_urls": []}, request_id="req-1", tenant_id=TENANT)
    assert get_status(jid, TENANT).state == "failed"
    assert all("traceparent" not in line for line in logs)


def test_install_idempotent():
    telemetry.install(app)
    telemetry.install(app)
    from worker.logs import logger
    assert sum(isinstance(f, telemetry.TraceIdFilter) for f in logger.filters) == 1
    assert app.tasks["worker.ingest_file"].typing is False
