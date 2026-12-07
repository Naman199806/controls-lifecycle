"""App entry point: create the app, install platform plumbing, include routers. No logic here.

Uploaded bytes are held in memory only, never written to disk.
"""
from __future__ import annotations

from fastapi import FastAPI

from .core import install
from .deps import MAX_BYTES  # noqa: F401  (re-exported for tests/clients)
from .routes.ingest import router as ingest_router
from .routes.jobs import register_readiness
from .routes.jobs import router as jobs_router
from .routes.copilot import router as copilot_router
from .routes.match import router as match_router
from .routes.nameplate import router as nameplate_router
from .routes.storeroom import router as storeroom_router
from .routes.verdict import router as verdict_router


def create_app() -> FastAPI:
    app = FastAPI(title="Controls Lifecycle API", version="0.2.0")
    install(app)
    app.include_router(ingest_router)
    for r in (storeroom_router, match_router, nameplate_router, copilot_router, verdict_router, jobs_router):
        app.include_router(r)
    register_readiness(app)
    return app


app = create_app()
