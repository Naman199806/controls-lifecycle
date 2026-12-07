"""App entry point: create the app, install platform plumbing, include routers. No logic here.

Uploaded bytes are held in memory only, never written to disk.
"""
from __future__ import annotations

from fastapi import FastAPI

from .core import install
from .deps import MAX_BYTES  # noqa: F401  (re-exported for tests/clients)
from .routes.ingest import router as ingest_router
from .routes.v2 import router as v2_router


def create_app() -> FastAPI:
    app = FastAPI(title="Controls Lifecycle API", version="0.2.0")
    install(app)
    app.include_router(ingest_router)
    app.include_router(v2_router)
    return app


app = create_app()
