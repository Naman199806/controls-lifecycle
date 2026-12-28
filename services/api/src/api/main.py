"""App entry point: create the app, install platform plumbing, include routers. No logic here.

Uploaded bytes are held in memory only, never written to disk.
"""
from __future__ import annotations

from fastapi import Depends, FastAPI

from .core import install
from .core.gc_tune import freeze_startup_objects
from .core.auth import require
from .core.inline_jobs import install_inline_jobs
from .core.telemetry import install_telemetry, metrics_router
from .deps import MAX_BYTES  # noqa: F401  (re-exported for tests/clients)
from .routes.v1 import router as v1_router  # brief 296: a package, so the registry does not pick it up
from .core.security import install_security
from .core.security_routes import router as security_router
from .registry import include_route_modules
from .core.write_rules import enforce_write_rules
from .routes.access import enforce_access
from .routes.jobs import register_readiness


def create_app() -> FastAPI:
    # Brief 230: one check on every read of a department's, another person's or an admin-only record (routes/access.py).
    # Brief 328: and one on every change (core/write_rules.py).
    app = FastAPI(title="Controls Lifecycle API", version="0.2.0", dependencies=[Depends(enforce_access), Depends(enforce_write_rules)])
    app.state.hold_collector_keys = True  # brief 370: core/collector_keys.py
    install(app)
    install_security(app)  # brief 295: security headers + per-credential write limits
    # Metrics are not public: scrape with an API key that has metrics:read (or admin).
    install_telemetry(app, include_metrics_route=False)
    app.include_router(metrics_router, dependencies=[Depends(require("metrics:read"))])
    # Brief 298: every module in routes/ that defines `router` (and `public_router`) is included by api/registry.py; add a
    # route file and nothing else. ingest and public_lookup go first, the rest alphabetically (a test fails if order ever matters).
    include_route_modules(app)
    app.include_router(security_router)
    app.include_router(v1_router)
    register_readiness(app)
    install_inline_jobs(app)  # JOBS_MODE=inline (free staging): jobs run in-process, no Redis
    freeze_startup_objects()  # brief 327: short garbage collections; last, after everything is built
    return app


app = create_app()
