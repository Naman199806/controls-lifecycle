import logging

import pytest
from fastapi.testclient import TestClient

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.core import telemetry
from conftest import make_app


@pytest.fixture(autouse=True)
def fresh_registry():
    telemetry.reset_metrics()
    yield
    telemetry.reset_metrics()


def _client(**overrides):
    app = make_app(**overrides)
    enabled = telemetry.install_telemetry(app, env={})
    return TestClient(app, raise_server_exceptions=False), enabled


def test_noop_when_unconfigured():
    _, enabled = _client(RATE_LIMIT_PER_MIN=0)
    assert enabled == {"metrics": True, "tracing": False, "sentry": False}


def test_request_counter_and_latency_by_route_template():
    c, _ = _client(RATE_LIMIT_PER_MIN=0)
    assert c.get("/ok").status_code == 200
    c.get("/app-error/X")
    r = telemetry.REGISTRY
    assert r.http_requests.value(method="GET", route="/ok", status="200") == 1
    assert r.http_latency.count(method="GET", route="/ok", status="200") == 1
    body = c.get("/metrics")
    assert body.status_code == 200
    assert body.headers["content-type"].startswith("text/plain; version=0.0.4")
    text = body.text
    assert 'http_requests_total{method="GET",route="/ok",status="200"} 1' in text
    assert "_bucket{" in text
    assert "/app-error/{code}" in text


def test_rate_limit_rejections_counted():
    c, _ = _client(RATE_LIMIT_PER_MIN=1)
    codes = [c.get("/ok").status_code for _ in range(3)]
    assert 429 in codes
    assert telemetry.REGISTRY.rate_limited.value(route="unmatched") == codes.count(429)


def test_metered_dispatcher_counts_and_propagates_trace():
    trace_sdk = pytest.importorskip("opentelemetry.sdk.trace")
    seen = []
    d = telemetry.metered_dispatcher(lambda kind, kw: seen.append((kind, kw)))
    d("ingest_file", {"a": 1})
    assert "traceparent" not in seen[0][1]
    tracer = trace_sdk.TracerProvider().get_tracer("t")
    with tracer.start_as_current_span("submit") as span:
        d("ingest_file", {"a": 1})
        tid = f"{span.get_span_context().trace_id:032x}"
    assert tid in seen[1][1]["traceparent"]
    assert telemetry.REGISTRY.jobs_submitted.value(kind="ingest_file") == 2
    assert 'jobs_submitted_total{kind="ingest_file"} 2' in telemetry.REGISTRY.render()


def test_metered_llm_counts_tokens_and_cost():
    resp = LLMResponse(text="secret prompt echo", usage=Usage(input_tokens=1_000_000, output_tokens=100_000),
                       model="claude-sonnet-5-5")
    fake = FakeLLM([resp])
    llm = telemetry.MeteredLLM(fake, feature="nameplate")
    assert llm.complete([{"role": "user", "content": "hi"}]) is resp
    r = telemetry.REGISTRY
    lab = dict(feature="nameplate", model="claude-sonnet-5-5")
    assert r.llm_calls.value(**lab) == 1
    assert r.llm_tokens.value(direction="input", **lab) == 1_000_000
    assert r.llm_tokens.value(direction="output", **lab) == 100_000
    assert r.llm_cost.value(**lab) == pytest.approx(3.0 + 1.5)
    text = r.render()
    assert "secret prompt" not in text and "hi" not in text.split("llm_")[-1]
    assert len(fake.calls) == 1


def test_scrub_event_strips_bodies_headers_and_secrets():
    event = {
        "request": {"method": "POST", "url": "https://x/api/v1/devices?token=abc",
                    "data": {"n": 1}, "headers": {"Authorization": "Bearer abc"},
                    "cookies": "s=1", "query_string": "token=abc", "env": {"REMOTE_ADDR": "1.2.3.4"}},
        "user": {"email": "a@b.c"},
        "extra": {"api_key": "k", "count": 3},
        "contexts": {"db": {"password": "p", "host": "h"}},
        "exception": {"values": [{"stacktrace": {"frames": [{"function": "f", "vars": {"x": "secret"}}]}}]},
        "breadcrumbs": {"values": [{"category": "http", "data": {"body": "x"}}]},
    }
    out = telemetry.scrub_event(event)
    flat = repr(out)
    for leaked in ("Bearer abc", "token=abc", "a@b.c", "1.2.3.4", "'n': 1", "'secret'", "'body'"):
        assert leaked not in flat, leaked
    assert out["request"]["method"] == "POST"
    assert out["request"]["url"] == "https://x/api/v1/devices"
    assert out["extra"] == {"api_key": telemetry.FILTERED, "count": 3}
    assert out["contexts"]["db"] == {"password": telemetry.FILTERED, "host": "h"}


def test_setup_sentry_noop_and_configured():
    calls = []
    assert telemetry.setup_sentry(env={}, init=lambda **kw: calls.append(kw)) is False
    assert calls == []
    assert telemetry.setup_sentry(env={"SENTRY_DSN": "https://k@sentry.example/1", "APP_ENV": "staging"},
                                  init=lambda **kw: calls.append(kw)) is True
    kw = calls[0]
    assert kw["before_send"] is telemetry.scrub_event
    assert kw["send_default_pii"] is False and kw["max_request_body_size"] == "never"
    assert kw["environment"] == "staging"


def test_trace_id_filter():
    rec = logging.LogRecord("api", logging.INFO, __file__, 1, "x", None, None)
    assert telemetry.TraceIdFilter().filter(rec) and rec.trace_id is None
    trace_sdk = pytest.importorskip("opentelemetry.sdk.trace")
    with trace_sdk.TracerProvider().get_tracer("t").start_as_current_span("s") as span:
        rec2 = logging.LogRecord("api", logging.INFO, __file__, 1, "x", None, None)
        telemetry.TraceIdFilter().filter(rec2)
    assert rec2.trace_id == f"{span.get_span_context().trace_id:032x}"
