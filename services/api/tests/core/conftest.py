import io
import logging

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from api import core
from api.core.logging import configure_logging
from api.core.rate_limit import InMemoryTokenBucket
from api.core.settings import Settings


class AppErrorLike(Exception):
    def __init__(self, code, message="boom detail"):
        self.code, self.message = code, message
        super().__init__(message)


class Body(BaseModel):
    n: int


def make_app(**overrides):
    settings = Settings(_env_file=None, APP_ENV="test", **overrides)
    app = FastAPI()
    clock = overrides.pop("_clock", None)
    store = InMemoryTokenBucket(clock=clock) if clock else None
    core.install(app, settings, rate_limit_store=store)

    @app.get("/ok")
    def ok():
        return {"ok": True}

    @app.get("/app-error/{code}")
    def app_error(code: str):
        raise AppErrorLike(code)

    @app.get("/http")
    def http():
        raise HTTPException(404, "nope")

    @app.get("/crash")
    def crash():
        raise RuntimeError("secret internals /etc/passwd")

    @app.post("/body")
    def body(b: Body):
        return b

    return app


@pytest.fixture
def client():
    return TestClient(make_app(RATE_LIMIT_PER_MIN=0), raise_server_exceptions=False)


@pytest.fixture
def log_stream():
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)
    yield stream
    logging.getLogger("api").handlers.clear()
