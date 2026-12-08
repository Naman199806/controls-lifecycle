"""Cross-cutting API plumbing. Wire it with one line: ``api.core.install(app)``."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .errors import CODE_TO_STATUS, ErrorMiddleware, install_error_handlers
from .health import ReadinessChecks, router as health_router
from .logging import AccessLogMiddleware, configure_logging
from .rate_limit import RateLimitMiddleware, RateLimitStore
from .request_id import RequestIdMiddleware, get_request_id, tenant_id_var
from .settings import Settings, SettingsError, get_settings


def install(app: FastAPI, settings: Settings | None = None, rate_limit_store: RateLimitStore | None = None) -> Settings:
    settings = settings or get_settings()
    configure_logging(settings.LOG_LEVEL)
    app.state.settings = settings
    app.state.readiness = ReadinessChecks()
    install_error_handlers(app)
    app.include_router(health_router)
    # add_middleware: last added is outermost. Order outer->inner:
    # request id, access log, CORS, rate limit, error mapping.
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(RateLimitMiddleware, per_minute=settings.RATE_LIMIT_PER_MIN, store=rate_limit_store)
    if settings.CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.CORS_ORIGINS,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-Request-ID"],
        )
    from .audit import AuditMiddleware, default_sink  # brief 101: mutating requests -> audit_log

    app.add_middleware(AuditMiddleware, sink=default_sink())
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
    return settings


__all__ = [
    "CODE_TO_STATUS", "ReadinessChecks", "Settings", "SettingsError", "get_request_id",
    "get_settings", "install", "tenant_id_var",
]
