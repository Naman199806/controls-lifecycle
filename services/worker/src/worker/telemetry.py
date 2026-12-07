"""Worker-side tracing: continue the api trace from the job's ``traceparent`` kwarg.

`install(celery_app)` is idempotent and safe without the ``otel`` extra:
- disables Celery's producer-side signature check on ``worker.*`` tasks, so a
  ``traceparent`` kwarg added by `jobqueue.tracing.inject` is accepted;
- on ``task_prerun`` pops ``traceparent`` (the task body never sees it) and starts a
  CONSUMER span parented on it, with request_id / tenant_id / job_id attributes;
- on ``task_postrun`` ends the span;
- adds ``trace_id`` to the worker's JSON log lines.
Spans are exported only when OTEL_EXPORTER_OTLP_ENDPOINT is set.
"""
from __future__ import annotations

import logging
from typing import Any

from celery import signals

from jobqueue import tracing

from .logs import logger as worker_logger

try:
    from opentelemetry import context as _otel_context
    from opentelemetry import trace as _trace
except ImportError:  # pragma: no cover
    _trace = None
    _otel_context = None

_ATTRS = ("request_id", "tenant_id", "job_id")
_active: dict[str, tuple[Any, Any]] = {}
_installed = False


class TraceIdFilter(logging.Filter):
    """Adds trace_id to records' `fields` (worker JsonFormatter reads them)."""

    def filter(self, record: logging.LogRecord) -> bool:
        tid = tracing.current_trace_id()
        if tid:
            record.fields = {**getattr(record, "fields", {}), "trace_id": tid}
        return True


def _on_prerun(sender=None, task_id=None, task=None, kwargs=None, **_: Any) -> None:
    if kwargs is None or not str(getattr(task, "name", "")).startswith("worker."):
        return
    parent = tracing.extract(kwargs)  # always pop, even when tracing is off
    if _trace is None:
        return
    span = _trace.get_tracer("worker").start_span(
        f"job {task.name}", context=parent, kind=_trace.SpanKind.CONSUMER
    )
    for key in _ATTRS:
        if kwargs.get(key) is not None:
            span.set_attribute(key, str(kwargs[key]))
    span.set_attribute("job.kind", task.name.removeprefix("worker."))
    token = _otel_context.attach(_trace.set_span_in_context(span))
    _active[task_id] = (span, token)


def _on_postrun(sender=None, task_id=None, state=None, **_: Any) -> None:
    entry = _active.pop(task_id, None)
    if entry is None:
        return
    span, token = entry
    if state:
        span.set_attribute("job.state", str(state))
    span.end()
    try:
        _otel_context.detach(token)
    except Exception:  # pragma: no cover - detach from a different context
        pass


def install(celery_app: Any, *, service_name: str = "worker") -> None:
    global _installed
    for name, task in celery_app.tasks.items():
        if name.startswith("worker."):
            task.typing = False
    if _installed:
        return
    tracing.configure_provider(service_name)
    signals.task_prerun.connect(_on_prerun, weak=False, dispatch_uid="worker.telemetry.prerun")
    signals.task_postrun.connect(_on_postrun, weak=False, dispatch_uid="worker.telemetry.postrun")
    if not any(isinstance(f, TraceIdFilter) for f in worker_logger.filters):
        worker_logger.addFilter(TraceIdFilter())
    _installed = True
