"""W3C trace-context propagation through job kwargs.

`inject(kwargs)` adds a ``traceparent`` key taken from the current OpenTelemetry span;
the worker calls `extract(kwargs)` to pop it and continue the trace. Both are no-ops when
`opentelemetry` is not installed or no span is recording, so the job payload is unchanged
in unconfigured deployments.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

TRACEPARENT = "traceparent"

try:  # optional dependency group `otel`
    from opentelemetry import trace as _trace
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    _PROPAGATOR: Optional[Any] = TraceContextTextMapPropagator()
except ImportError:  # pragma: no cover - exercised only without the otel extra
    _trace = None
    _PROPAGATOR = None


def enabled() -> bool:
    return _PROPAGATOR is not None


def inject(kwargs: dict) -> dict:
    """Add ``traceparent`` to kwargs when a valid span is current. Returns kwargs."""
    if _PROPAGATOR is None:
        return kwargs
    if not _trace.get_current_span().get_span_context().is_valid:
        return kwargs
    carrier: dict[str, str] = {}
    _PROPAGATOR.inject(carrier)
    if TRACEPARENT in carrier:
        kwargs[TRACEPARENT] = carrier[TRACEPARENT]
    return kwargs


def extract(kwargs: dict) -> Optional[Any]:
    """Pop ``traceparent`` from kwargs and return an OTel Context (or None)."""
    value = kwargs.pop(TRACEPARENT, None)
    if value is None or _PROPAGATOR is None:
        return None
    return _PROPAGATOR.extract({TRACEPARENT: str(value)})


def traced_dispatcher(fn: Callable[[str, dict], Any]) -> Callable[[str, dict], Any]:
    """Wrap a jobqueue dispatcher so every submitted job carries the current trace."""

    def dispatch(kind: str, kwargs: dict) -> Any:
        return fn(kind, inject(dict(kwargs)))

    dispatch.__wrapped__ = fn  # type: ignore[attr-defined]
    return dispatch


ENDPOINT_ENV = "OTEL_EXPORTER_OTLP_ENDPOINT"
_configured: Optional[Any] = None


def configure_provider(service_name: str, *, env: Optional[dict] = None, exporter: Any = None) -> Optional[Any]:
    """Install a global TracerProvider exporting via OTLP/HTTP.

    No-op (returns None) unless ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set or an explicit
    ``exporter`` is given (tests). Idempotent per process.
    """
    global _configured
    import os

    if _configured is not None:
        return _configured
    endpoint = (env if env is not None else os.environ).get(ENDPOINT_ENV, "").strip()
    if _trace is None or (not endpoint and exporter is None):
        return None
    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
    except ImportError:  # pragma: no cover
        return None
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    else:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    _trace.set_tracer_provider(provider)
    _configured = provider
    return provider


def current_trace_id() -> Optional[str]:
    """Hex trace id of the current span, or None."""
    if _trace is None:
        return None
    sc = _trace.get_current_span().get_span_context()
    return f"{sc.trace_id:032x}" if sc.is_valid else None
