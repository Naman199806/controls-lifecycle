"""Observability for the api: Prometheus metrics, OpenTelemetry tracing, Sentry-compatible errors.

Everything here is optional and off by default:
- tracing needs the `otel` extra and OTEL_EXPORTER_OTLP_ENDPOINT, otherwise it is a no-op;
- the Sentry hook needs `sentry-sdk` and SENTRY_DSN, otherwise it is a no-op;
- metrics are an in-process registry (no extra dependency) served by `metrics_router`.

Metric labels never carry tenant ids, prompts, file contents or raw paths (route templates only).
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import Any, Callable, Iterable, Optional

from fastapi import APIRouter, FastAPI
from fastapi.responses import PlainTextResponse

from jobqueue import tracing

from .request_id import request_id_var, tenant_id_var
from .telemetry_ops import record_request, router as ops_router
from .tenant_stats import TENANT_STATS

log = logging.getLogger("api")

# ---------------------------------------------------------------- metrics registry

DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _esc(v: str) -> str:
    return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _fmt_labels(names: tuple[str, ...], values: tuple[str, ...], extra: str = "") -> str:
    parts = [f'{n}="{_esc(v)}"' for n, v in zip(names, values)]
    if extra:
        parts.append(extra)
    return "{" + ",".join(parts) + "}" if parts else ""


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else repr(float(v))


class Counter:
    def __init__(self, name: str, help: str, labels: tuple[str, ...] = ()):
        self.name, self.help, self.labels = name, help, labels
        self._values: dict[tuple[str, ...], float] = {}
        self._lock = threading.Lock()

    def inc(self, amount: float = 1.0, **labels: str) -> None:
        key = tuple(str(labels.get(n, "")) for n in self.labels)
        with self._lock:
            self._values[key] = self._values.get(key, 0.0) + amount

    def value(self, **labels: str) -> float:
        return self._values.get(tuple(str(labels.get(n, "")) for n in self.labels), 0.0)

    def render(self) -> Iterable[str]:
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} counter"
        for key, v in sorted(self._values.items()):
            yield f"{self.name}{_fmt_labels(self.labels, key)} {_num(v)}"


class Histogram:
    def __init__(self, name: str, help: str, labels: tuple[str, ...] = (), buckets=DEFAULT_BUCKETS):
        self.name, self.help, self.labels, self.buckets = name, help, labels, tuple(buckets)
        self._values: dict[tuple[str, ...], list] = {}
        self._lock = threading.Lock()

    def observe(self, value: float, **labels: str) -> None:
        key = tuple(str(labels.get(n, "")) for n in self.labels)
        with self._lock:
            st = self._values.setdefault(key, [[0] * len(self.buckets), 0.0, 0])
            for i, b in enumerate(self.buckets):
                if value <= b:
                    st[0][i] += 1
            st[1] += value
            st[2] += 1

    def count(self, **labels: str) -> int:
        st = self._values.get(tuple(str(labels.get(n, "")) for n in self.labels))
        return st[2] if st else 0

    def render(self) -> Iterable[str]:
        yield f"# HELP {self.name} {self.help}"
        yield f"# TYPE {self.name} histogram"
        for key, (counts, total, n) in sorted(self._values.items()):
            for b, c in zip(self.buckets, counts):
                yield f"{self.name}_bucket{_fmt_labels(self.labels, key, f'le=\"{_num(b)}\"')} {c}"
            yield f"{self.name}_bucket{_fmt_labels(self.labels, key, 'le=\"+Inf\"')} {n}"
            yield f"{self.name}_sum{_fmt_labels(self.labels, key)} {_num(total)}"
            yield f"{self.name}_count{_fmt_labels(self.labels, key)} {n}"


class Registry:
    def __init__(self) -> None:
        self.http_requests = Counter("http_requests_total", "HTTP requests by route and status.",
                                     ("method", "route", "status"))
        self.http_latency = Histogram("http_request_duration_seconds", "HTTP request latency.",
                                      ("method", "route", "status"))
        self.jobs_submitted = Counter("jobs_submitted_total", "Background jobs submitted by kind.", ("kind",))
        self.llm_calls = Counter("llm_calls_total", "LLM calls by feature and model.", ("feature", "model"))
        self.llm_tokens = Counter("llm_tokens_total", "LLM tokens by feature, model and direction.",
                                  ("feature", "model", "direction"))
        self.llm_cost = Counter("llm_cost_usd_total", "Estimated LLM cost in USD.", ("feature", "model"))
        self.rate_limited = Counter("rate_limit_rejections_total", "Requests rejected by the rate limiter.",
                                    ("route",))
        self.http_errors = Counter("http_errors_total", "Failed requests by route template and class (4xx, 5xx).",
                                   ("route", "class"))

    def metrics(self) -> list:
        return [self.http_requests, self.http_latency, self.jobs_submitted, self.llm_calls,
                self.llm_tokens, self.llm_cost, self.rate_limited, self.http_errors]

    def render(self) -> str:
        return "\n".join(line for m in self.metrics() for line in m.render()) + "\n"


REGISTRY = Registry()


def reset_metrics() -> Registry:
    """Fresh registry (tests)."""
    global REGISTRY
    REGISTRY = Registry()
    return REGISTRY


def record_job_submit(kind: str) -> None:
    REGISTRY.jobs_submitted.inc(kind=kind)


def record_llm_call(feature: str, model: str, usage: Any = None, cost_usd: Optional[float] = None) -> None:
    REGISTRY.llm_calls.inc(feature=feature, model=model)
    if usage is not None:
        REGISTRY.llm_tokens.inc(getattr(usage, "input_tokens", 0) or 0, feature=feature, model=model, direction="input")
        REGISTRY.llm_tokens.inc(getattr(usage, "output_tokens", 0) or 0, feature=feature, model=model, direction="output")
    if cost_usd:
        REGISTRY.llm_cost.inc(cost_usd, feature=feature, model=model)


def metered_dispatcher(fn: Callable) -> Callable:
    """Wrap a jobqueue dispatcher: count submits by kind and inject the W3C traceparent."""
    traced = tracing.traced_dispatcher(fn)

    def dispatch(kind, *args, **kwargs):
        record_job_submit(kind)
        return traced(kind, *args, **kwargs)
    return dispatch


class MeteredLLM:
    """LLMClient wrapper that counts calls, tokens and estimated cost. Never records prompt text."""

    def __init__(self, inner: Any, feature: str, prices: Optional[dict] = None):
        self._inner, self.feature, self._prices = inner, feature, prices

    def complete(self, messages, **kwargs):
        resp = self._inner.complete(messages, **kwargs)
        model = getattr(resp, "model", None) or "unknown"
        usage = getattr(resp, "usage", None)
        cost = None
        if usage is not None:
            try:
                from ai.evals import estimate_cost
                cost = estimate_cost(usage, model, self._prices)
            except Exception:  # pricing is best effort; never break the call
                cost = None
        record_llm_call(self.feature, model, usage, cost)
        return resp

    def __getattr__(self, name):
        return getattr(self._inner, name)


class MetricsMiddleware:
    """Pure ASGI: request count + latency by route template and status; 429s as rate-limit rejections."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start = time.perf_counter()
        status = {"code": 500}

        async def _send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            route = scope.get("route")
            tmpl = getattr(route, "path", None) or "unmatched"
            code = str(status["code"])
            method = scope.get("method", "")
            REGISTRY.http_requests.inc(method=method, route=tmpl, status=code)
            REGISTRY.http_latency.observe(time.perf_counter() - start, method=method, route=tmpl, status=code)
            if code == "429":
                REGISTRY.rate_limited.inc(route=tmpl)
            if status["code"] >= 400:    # brief 291: error counts per route, by class
                REGISTRY.http_errors.inc(route=tmpl, **{"class": f"{code[0]}xx"})
            record_request(tmpl, status["code"], time.perf_counter() - start)    # brief 291: SLOs and burn-rate alerts
            # Brief 279: per-tenant error rate and slowest pages for /admin/health (set by auth, outlives the dependency)
            TENANT_STATS.record(tenant_id_var.get(), tmpl, int(code), time.perf_counter() - start)


metrics_router = APIRouter(tags=["observability"])


@metrics_router.get("/metrics", include_in_schema=False)
def metrics() -> PlainTextResponse:
    return PlainTextResponse(REGISTRY.render(), media_type="text/plain; version=0.0.4; charset=utf-8")


# ---------------------------------------------------------------- tracing


class TraceIdFilter(logging.Filter):
    """Adds trace_id to api log records (JsonFormatter copies extra attributes)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "trace_id"):
            record.trace_id = tracing.current_trace_id()
        return True


def _server_request_hook(span, scope) -> None:
    rid = request_id_var.get()
    if span is not None and span.is_recording() and rid:
        span.set_attribute("request_id", rid)


def setup_tracing(app: FastAPI, *, env: Optional[dict] = None, exporter: Any = None,
                  engine: Any = None) -> bool:
    """Instrument FastAPI/SQLAlchemy/Celery. No-op (returns False) without an endpoint or exporter."""
    if not tracing.enabled():
        return False
    provider = tracing.configure_provider("api", env=env, exporter=exporter)
    if provider is None:
        return False
    logging.getLogger("api").addFilter(TraceIdFilter())
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        FastAPIInstrumentor.instrument_app(app, tracer_provider=provider,
                                           server_request_hook=_server_request_hook,
                                           excluded_urls="/metrics,/health,/ready")
    except ImportError:
        log.warning("otel_fastapi_missing")
    try:
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
        if engine is not None:
            SQLAlchemyInstrumentor().instrument(engine=engine, tracer_provider=provider)
        elif not SQLAlchemyInstrumentor().is_instrumented_by_opentelemetry:
            SQLAlchemyInstrumentor().instrument(tracer_provider=provider)
    except ImportError:
        pass
    try:
        from opentelemetry.instrumentation.celery import CeleryInstrumentor
        if not CeleryInstrumentor().is_instrumented_by_opentelemetry:
            CeleryInstrumentor().instrument(tracer_provider=provider)
    except ImportError:
        pass
    return True


# ---------------------------------------------------------------- errors (Sentry-compatible)

FILTERED = "[Filtered]"
_SENSITIVE = re.compile(r"key|token|secret|password|passwd|authorization|cookie|session|dsn|credential", re.I)


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: (FILTERED if _SENSITIVE.search(str(k)) else _scrub(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return value


def scrub_event(event: dict, hint: Any = None) -> dict:
    """before_send hook: drop request bodies, headers, cookies, query strings; redact secret-looking keys."""
    req = event.get("request")
    if isinstance(req, dict):
        event["request"] = {k: req[k] for k in ("method", "url") if k in req}
        if "url" in event["request"]:
            event["request"]["url"] = str(event["request"]["url"]).split("?", 1)[0]
    for k in ("user",):
        event.pop(k, None)
    for exc in (event.get("exception") or {}).get("values", []) or []:
        for frame in ((exc.get("stacktrace") or {}).get("frames") or []):
            frame.pop("vars", None)
    if "extra" in event:
        event["extra"] = _scrub(event["extra"])
    if "contexts" in event:
        event["contexts"] = _scrub(event["contexts"])
    for crumb in (event.get("breadcrumbs") or {}).get("values", []) or []:
        crumb.pop("data", None)
    return event


def setup_sentry(*, env: Optional[dict] = None, init: Optional[Callable] = None) -> bool:
    """Initialise a Sentry-compatible client when SENTRY_DSN is set. No-op otherwise."""
    env = os.environ if env is None else env
    dsn = env.get("SENTRY_DSN")
    if not dsn:
        return False
    if init is None:
        try:
            import sentry_sdk
        except ImportError:
            log.warning("sentry_sdk_missing")
            return False
        init = sentry_sdk.init
    init(dsn=dsn, send_default_pii=False, max_request_body_size="never", include_local_variables=False,
         before_send=scrub_event, environment=env.get("APP_ENV"))
    return True


# ---------------------------------------------------------------- one entry point


def install_telemetry(app: FastAPI, *, env: Optional[dict] = None, include_metrics_route: bool = True) -> dict:
    """Add metrics middleware (+ /metrics), and tracing/Sentry when configured. Returns what got enabled."""
    app.add_middleware(MetricsMiddleware)
    if include_metrics_route:
        app.include_router(metrics_router)
    app.include_router(ops_router)  # brief 291: heartbeat, /admin/ops, public status
    return {"metrics": True, "tracing": setup_tracing(app, env=env), "sentry": setup_sentry(env=env)}
