import pytest

from jobqueue import tracing

otel = pytest.importorskip("opentelemetry.sdk.trace")


@pytest.fixture()
def tracer():
    from opentelemetry.sdk.trace import TracerProvider

    return TracerProvider().get_tracer("test")


def test_inject_noop_without_span():
    kw = {"a": 1}
    assert tracing.inject(kw) == {"a": 1}


def test_inject_and_extract_round_trip(tracer):
    from opentelemetry import trace

    with tracer.start_as_current_span("submit") as span:
        kw = tracing.inject({"a": 1})
        trace_id = span.get_span_context().trace_id
    tp = kw["traceparent"]
    assert tp.startswith("00-") and f"{trace_id:032x}" in tp
    ctx = tracing.extract(kw)
    assert "traceparent" not in kw
    parent = trace.get_current_span(ctx).get_span_context()
    assert parent.trace_id == trace_id


def test_extract_absent_returns_none():
    kw = {"a": 1}
    assert tracing.extract(kw) is None
    assert kw == {"a": 1}


def test_traced_dispatcher_does_not_mutate_input(tracer):
    seen = {}
    wrapped = tracing.traced_dispatcher(lambda kind, kw: seen.update(kind=kind, kw=kw))
    original = {"x": 1}
    with tracer.start_as_current_span("s"):
        wrapped("ingest_file", original)
    assert "traceparent" in seen["kw"] and "traceparent" not in original


def test_configure_provider_noop_when_endpoint_unset():
    assert tracing.configure_provider("t", env={}) is None


def test_current_trace_id(tracer):
    assert tracing.current_trace_id() is None
    with tracer.start_as_current_span("s") as span:
        assert tracing.current_trace_id() == f"{span.get_span_context().trace_id:032x}"
