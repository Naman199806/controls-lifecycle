"""scripts/smoke_hosted.py against a real local API (api.core.install: real health, auth, CORS).

No database: an env-backed API key (API_KEYS_JSON) and one read-only route stand in for the tenant routes.
"""
from __future__ import annotations

import importlib.util
import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn

ORIGIN = "https://pilot.netlify.app"
KEY = "smoke-test-key-synthetic"


def _load_smoke():
    spec = importlib.util.spec_from_file_location(
        "smoke_hosted", Path(__file__).resolve().parents[2] / "scripts" / "smoke_hosted.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["smoke_hosted"] = mod
    spec.loader.exec_module(mod)
    return mod


smoke = _load_smoke()


def _serve(monkeypatch, app_env="staging", cors=ORIGIN, with_key=True):
    from api.core import get_settings, install
    from api.core.auth import hash_api_key
    from api.deps import require
    from fastapi import Depends, FastAPI

    monkeypatch.setenv("APP_ENV", app_env)
    monkeypatch.setenv("CORS_ORIGINS", cors)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", "x" * 32)  # sign-in configured, so dev mode is off
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setenv("API_KEYS_JSON", json.dumps(
        [{"hash": hash_api_key(KEY), "tenant_id": "smoke-tenant", "scopes": ["plant:read"]}] if with_key else []))
    get_settings.cache_clear()

    app = FastAPI()
    install(app)
    app.state.readiness.register("jobs", lambda: True)

    @app.get("/plants")
    def plants(principal=Depends(require("plant:read"))):
        return {"items": [], "next_cursor": None}

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    return server, t, f"http://127.0.0.1:{port}"


@pytest.fixture()
def serve(monkeypatch):
    started = []

    def make(**kw):
        server, t, url = _serve(monkeypatch, **kw)
        started.append((server, t))
        return url

    yield make
    for server, t in started:
        server.should_exit = True
        t.join(5)
    from api.core import get_settings
    get_settings.cache_clear()


def _by_name(results):
    return {r.name: r for r in results}


def test_all_checks_pass(serve):
    r = _by_name(smoke.run(serve(), ORIGIN, KEY, wait=5))
    assert {n: x.status for n, x in r.items()} == {
        "health": "PASS", "ready": "PASS", "auth": "PASS", "read": "PASS", "cors": "PASS"}


def test_main_exit_zero_and_key_never_printed(serve, monkeypatch, capsys):
    url = serve()
    monkeypatch.setenv("SMOKE_API_KEY", KEY)
    assert smoke.main(["--base-url", url, "--origin", ORIGIN, "--wait", "5"]) == 0
    out = capsys.readouterr().out
    assert "SMOKE OK" in out and KEY not in out


def test_read_skipped_without_key(serve, monkeypatch, capsys):
    url = serve()
    monkeypatch.delenv("SMOKE_API_KEY", raising=False)
    assert smoke.main(["--base-url", url, "--origin", ORIGIN, "--wait", "5"]) == 0
    out = capsys.readouterr().out
    assert "SKIP" in out and "1 skipped" in out


def test_wrong_key_fails_read(serve):
    r = _by_name(smoke.run(serve(), ORIGIN, "not-the-key", wait=5))
    assert r["read"].status == "FAIL" and "refused" in r["read"].detail


def test_wrong_cors_origin_fails_with_plain_reason(serve, monkeypatch, capsys):
    url = serve(cors="https://other.netlify.app")
    monkeypatch.setenv("SMOKE_API_KEY", KEY)
    assert smoke.main(["--base-url", url, "--origin", ORIGIN, "--wait", "5"]) == 1
    out = capsys.readouterr().out
    assert "SMOKE FAILED at 'cors'" in out and "trailing slash" in out


def test_trailing_slash_in_cors_setting_is_caught(serve):
    r = _by_name(smoke.run(serve(cors=ORIGIN + "/"), ORIGIN, KEY, wait=5))
    assert r["cors"].status == "FAIL"


def test_open_api_is_a_failure(serve, monkeypatch):
    """APP_ENV=dev with no sign-in configured lets anyone in: the smoke test must say so."""
    from api.core import get_settings
    url = serve(app_env="dev")
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    get_settings.cache_clear()
    r = _by_name(smoke.run(url, ORIGIN, KEY, wait=5))
    assert r["auth"].status == "FAIL" and "open" in r["auth"].detail


def test_nothing_listening_fails_fast(monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setattr(smoke.time, "sleep", lambda _s: None)
    r = smoke.run(f"http://127.0.0.1:{port}", ORIGIN, KEY, wait=0)
    assert [x.name for x in r] == ["health"] and r[0].status == "FAIL"
