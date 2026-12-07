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
