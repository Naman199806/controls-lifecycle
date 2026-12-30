"""What stands around the plant PC in the install rig (brief 337): a real API on a real Postgres, reached over HTTPS
through an inspecting proxy, and a simulated OPC UA line. Sample data only, everything on 127.0.0.1.

    api (uvicorn, inline jobs) <- TLS front <- inspecting proxy <- the installed collector
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

import net

REPO = Path(__file__).resolve().parents[4]
ROLES = ("run_state", "good_count", "reject_count", "fault_code", "speed")
TAG_PERIOD_S = 10.0                # every counting and speed tag changes this often
ADMIN_TOKEN_S = 6 * 3600


def until(what: Callable[[], Any], seconds: float, why: str, *, every: float = 1.0) -> Any:
    end = time.monotonic() + seconds
    while True:
        got = what()
        if got:
            return got
        if time.monotonic() > end:
            raise AssertionError(f"not within {seconds:.0f} s: {why}")
        time.sleep(every)


def _database(work: Path) -> tuple[Any, str]:
    """A throwaway Postgres 16 with pgvector (pip `pgserver`). It has no pgcrypto; nothing here needs more than the name."""
    import pgserver
    import psycopg

    extensions = Path(pgserver.__file__).parent / "pginstall" / "share" / "postgresql" / "extension"
    if not (extensions / "pgcrypto.control").exists():
        (extensions / "pgcrypto.control").write_text("default_version = '1.3'\nrelocatable = true\n", encoding="ascii")
        (extensions / "pgcrypto--1.3.sql").write_text("", encoding="ascii")
    try:
        server = pgserver.get_server(work / "pg")
    except subprocess.CalledProcessError as e:
        logs = "".join(f.read_text(encoding="utf-8", errors="replace")[-3000:] for f in work.rglob("*.log"))
        raise AssertionError(f"the test database did not start:\n{e.output}\n{e.stderr}\n{logs}") from e
    uri = server.get_uri()
    with psycopg.connect(uri, autocommit=True) as conn:
        conn.execute("create database rig")
    head, _, query = uri.partition("?")
    return server, head.rsplit("/", 1)[0] + "/rig" + (f"?{query}" if query else "")


class Plant:
    """One OPC UA server with ``tags`` integer variables, five per machine, one for each role of a signal map."""

    def __init__(self, tags: int, port: int) -> None:
        self.tags, self.endpoint = tags, f"opc.tcp://127.0.0.1:{port}/rig/"
        self.addresses: list[str] = []
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=lambda: asyncio.run(self._run()), name="rig-plant", daemon=True)

    def start(self) -> "Plant":
        self._thread.start()
        assert self._ready.wait(300), "the simulated line did not start"
        return self

    async def _run(self) -> None:
        import logging

        from asyncua import Server, ua

        logging.getLogger("asyncua").setLevel(logging.CRITICAL)
        server = Server()
        await server.init()
        server.set_endpoint(self.endpoint)
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        ns = await server.register_namespace("urn:rig:sample-line")
        line = await server.nodes.objects.add_object(ns, "SampleLine")
        nodes = []
        for i in range(self.tags):
            name = f"T{i:04d}"
            first = 1 if ROLES[i % 5] == "run_state" else 0
            nodes.append(await line.add_variable(ua.NodeId(f"SampleLine.{name}", ns), name, first, ua.VariantType.Int32))
            self.addresses.append(f"ns={ns};s=SampleLine.{name}")
        async with server:
            self._ready.set()
            moving = [n for i, n in enumerate(nodes) if ROLES[i % 5] in ("good_count", "reject_count", "speed")]
            slices, turn, count = 10, 0, 0
            while not self._stop.is_set():
                count += 1
                stamp = datetime.now(timezone.utc)
                value = ua.DataValue(ua.Variant(count, ua.VariantType.Int32), SourceTimestamp=stamp)
                for node in moving[turn::slices]:
                    await server.write_attribute_value(node.nodeid, value)
                turn = (turn + 1) % slices
                await asyncio.sleep(TAG_PERIOD_S / slices)

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(30)


class Stand:
    def __init__(self, work: Path, *, host: str = "api.collector.test", https_port: int = 443, proxy_port: int = 8899,
                 api_port: int = 8166) -> None:
        self.work, self.host = Path(work), host
        self.https_port, self.proxy_port, self.api_port = https_port, proxy_port, api_port
        self.api_url = f"https://{host}" + ("" if https_port == 443 else f":{https_port}")
        self.proxy_url = f"http://127.0.0.1:{proxy_port}"
        self.secret = secrets.token_hex(32)
        self.cloud = net.Cloud()
        self.firewall_ca = net.Authority("Racklore rig firewall CA", self.work / "certs")
        self.server_ca = net.Authority("Racklore rig server CA", self.work / "certs")
        self._api: Optional[subprocess.Popen] = None
        self._db: Any = None
        self.admin: httpx.Client

    def start(self) -> "Stand":
        sys.path[:0] = [str(REPO / "tests" / "stack"), str(REPO / "scripts")]
        import stack
        from fake_auth import sign_hs256

        self._db, self.database_url = _database(self.work)
        stack.migrate(self.database_url)
        ids = stack.seed(self.database_url)
        env = {**os.environ, "APP_ENV": "test", "DATABASE_URL": stack._sqlalchemy_url(self.database_url),
               "JOBS_MODE": "inline", "DOCUMENT_STORE": "local", "DOCUMENT_ROOT": str(self.work / "documents"),
               "SUPABASE_JWT_SECRET": self.secret, "LOG_LEVEL": "WARNING", "RATE_LIMIT_PER_MIN": "0",
               "PUBLIC_WEB_URL": "https://web.collector.test"}
        for k in ("REDIS_URL", "SUPABASE_JWKS_URL", "SUPABASE_JWT_ISS", "AI_PROVIDER", "LLM_PROVIDER",
                  "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            env.pop(k, None)
        log = open(self.work / "api.log", "w", encoding="utf-8")
        self._api = subprocess.Popen([sys.executable, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1",
                                      "--port", str(self.api_port)], env=env, stdout=log, stderr=subprocess.STDOUT)
        until(self._ready, 180, "the API did not start (see api.log)")

        self.cloud.tls_front(self.server_ca.leaf(self.host), self.api_port, port=self.https_port)
        leaves: dict[str, net.Leaf] = {}
        self.cloud.inspecting_proxy(lambda h: leaves.setdefault(h, self.firewall_ca.leaf(h)),
                                    lambda h, p: ("127.0.0.1", self.https_port), self.server_ca.cert_file,
                                    port=self.proxy_port)

        now = int(time.time())
        claims = {"sub": ids["user_id"], "aud": "authenticated", "role": "authenticated", "email": stack.DEMO_EMAIL,
                  "iat": now, "exp": now + ADMIN_TOKEN_S,
                  "app_metadata": {"tenant_id": ids["tenant_id"], "scopes": [*stack._owner_scopes(), "admin"]}}
        self.admin = httpx.Client(base_url=f"http://127.0.0.1:{self.api_port}", timeout=60.0,
                                  limits=httpx.Limits(max_keepalive_connections=0),    # quiet for minutes at a time
                                  headers={"Authorization": f"Bearer {sign_hs256(claims, self.secret)}"})
        return self

    def _ready(self) -> bool:
        assert self._api is not None and self._api.poll() is None, "the API stopped: see api.log"
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.api_port}/ready", timeout=5) as r:
                return r.status == 200
        except OSError:
            return False

    def stop(self) -> None:
        self.cloud.close()
        if self._api is not None:
            self._api.kill()
            self._api.wait(30)
        if self._db is not None:
            self._db.cleanup()

    # ---- the web side, as a signed-in owner ---------------------------------------------------------
    def call(self, method: str, path: str, **kw: Any) -> Any:
        r = self.admin.request(method, path, **kw)
        assert r.status_code < 300, f"{method} {path} -> {r.status_code}: {r.text[:500]}"
        return r.json() if r.content else None

    def new_collector_key(self) -> str:
        """Shown once, as on the web (Settings > API keys). It names the line this plant PC reads."""
        return self.call("POST", "/api-keys", json={"name": "rig plant PC", "scopes": ["ingest:write", "jobs:read"],
                                                    "line_ids": [self.line()]})["key"]

    def line(self) -> str:
        """The one sample line, made on first use."""
        if not getattr(self, "_line", ""):
            plant = self.call("POST", "/plants", json={"name": f"Sample plant {secrets.token_hex(3)}"})["id"]
            self._line = self.call("POST", f"/plants/{plant}/lines", json={"name": "Sample line 1"})["id"]
        return self._line

    def new_connection(self, machines: int) -> tuple[str, list[str]]:
        line = self.line()
        ids = [self.call("POST", f"/lines/{line}/machines", json={"name": f"Sample machine {secrets.token_hex(2)} {n:03d}"})["id"]
               for n in range(machines)]
        cid = self.call("POST", "/connections",
                        json={"line_id": line, "kind": "opcua", "endpoint_label": "Sample PLC"})["id"]
        return cid, ids

    def map_and_turn_on(self, cid: str, machines: list[str], addresses: list[str]) -> None:
        params = {"run_state": {"running": [1], "stopped": [0]}, "good_count": {"ideal_cycle_seconds": 5.0}}
        items = [{"address": a, "machine_id": machines[i // 5], "role": ROLES[i % 5],
                  "params": params.get(ROLES[i % 5], {})} for i, a in enumerate(addresses)]
        self.call("PUT", f"/connections/{cid}/map", json={"items": items})
        self.call("POST", f"/connections/{cid}/status", json={"on": True})

    def fleet(self) -> list[dict[str, Any]]:
        """What the fleet page shows."""
        return self.call("GET", "/collector-fleet")["items"]

    def values(self, cid: str, since: Optional[datetime] = None, until_: Optional[datetime] = None) -> int:
        """Values of this connection that are in Postgres."""
        import psycopg

        sql, args = "select count(*) from connection_signal_all where connection_id = %s", [cid]
        if since:
            sql, args = sql + " and ts >= %s", [*args, since]
        if until_:
            sql, args = sql + " and ts < %s", [*args, until_]
        with psycopg.connect(self.database_url) as conn:
            return conn.execute(sql, args).fetchone()[0]


__all__ = ["Plant", "Stand", "until", "REPO", "ROLES", "TAG_PERIOD_S"]
