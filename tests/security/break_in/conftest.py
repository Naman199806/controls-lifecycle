"""The rig for the break-in tests (brief 370): a fresh database, the real API and sign-in stand-in from
``tests/stack``, two sample companies, and a trap that records every outbound connection the API tries.

Set ``BREAK_IN_DATABASE_URL`` to a throwaway Postgres server (CI does); without it the tests that need the running
platform skip. Everything listens on 127.0.0.1. Never point this at a hosted site: the rig starts its own API.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "tests" / "stack"))

DATABASE_URL = os.environ.get("BREAK_IN_DATABASE_URL", "")
CONTRACT = REPO / "contracts" / "openapi.json"


@pytest.fixture(scope="session")
def contract() -> dict:
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


class Trap:
    """A stand-in proxy: anything the API tries to reach outside this machine lands here and is written down."""

    def __init__(self):
        self.hits: list[str] = []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(64)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(2)
                try:
                    self.hits.append(conn.recv(200).split(b"\r\n")[0].decode("latin-1"))
                    conn.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                except OSError:
                    pass

    def close(self):
        self.sock.close()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Rig:
    def __init__(self, stack, info, world, dsn, trap):
        self.stack, self.info, self.world, self.dsn, self.trap = stack, info, world, dsn, trap
        self.api = info["api"]

    @property
    def pid(self) -> int:
        return self.stack.procs[0].pid

    def token(self, person, *, ttl: int = 3600, **claims) -> dict[str, str]:
        from fake_auth import sign_hs256

        now = int(time.time())
        body = {"sub": person.user_id, "aud": "authenticated", "role": "authenticated", "iat": now, "exp": now + ttl,
                "amr": [{"method": "otp", "timestamp": now}],
                "app_metadata": {"provider": "email", "tenant_id": person.tenant_id, "scopes": list(person.scopes)},
                **claims}
        return {"Authorization": "Bearer " + sign_hs256(body, self.stack.secret)}

    def client(self, headers: dict[str, str] | None = None):
        import httpx

        return httpx.Client(base_url=self.api, headers=headers or {}, timeout=60.0, trust_env=False)


@pytest.fixture(scope="session")
def rig(contract):
    if not DATABASE_URL:
        pytest.skip("BREAK_IN_DATABASE_URL is not set: the running platform is attacked in CI (break-in.yml)")
    import bi_world
    import stack as stack_mod
    from fresh_db import fresh_database, libpq
    from api.core.auth import ROUTE_SCOPES

    trap = Trap()
    patch = pytest.MonkeyPatch()
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        patch.setenv(name, trap.url)
    patch.setenv("NO_PROXY", "127.0.0.1,localhost")
    patch.setenv("no_proxy", "127.0.0.1,localhost")
    patch.setenv("SECURITY_SIGN_IN_PER_MIN", "0")     # the walk is thousands of requests from one address
    patch.delenv("INGEST_API_KEY", raising=False)
    patch.delenv("API_KEYS_JSON", raising=False)
    try:
        with fresh_database(DATABASE_URL, "break_in") as url:
            stack_mod.migrate(url)
            stack_mod.seed(url)
            ids = stack_mod.demo_ids()
            dsn = libpq(url)
            # A company's people never hold "admin" (our staff's scope); the walk adds it where a route asks for it.
            scopes = tuple(sorted({s for s in ROUTE_SCOPES if not s.startswith("oem:")} | {"admin"}))
            world = bi_world.build(dsn, ids["tenant_id"], ids["user_id"], contract, scopes)
            stack = stack_mod.Stack(argparse.Namespace(
                database_url=url, web_port=_free_port(), api_port=_free_port(), auth_port=_free_port(),
                no_web=True, skip_build=True))
            try:
                info = stack.start()
                yield Rig(stack, info, world, dsn, trap)
            finally:
                stack.stop()
    finally:
        patch.undo()
        trap.close()
