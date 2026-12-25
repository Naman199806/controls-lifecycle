"""The Racklore API the rig talks to: the real routes (connections, machines, KPIs) on the e2e suite's in-memory store
stand-ins (services/api/tests), with the collector's own API-key authenticator in front of the collector routes.

This is the same harness tests/e2e/test_live_connection.py uses, so what the rig checks is what the API stored through
its real code. It needs the repository checkout. A Postgres-backed variant is an open question in the brief 194 PR.
"""
from __future__ import annotations

import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from uuid import UUID

import httpx

from plantsim.servers._fixtures import api_test_dir

KEY = "plantsim-collector-key"
BASE = "https://api.plantsim.test"


class Patches:
    """Just enough of pytest's monkeypatch for the fakes' `install_*` helpers, without pytest."""

    def __init__(self) -> None:
        self._undo: list[tuple[Any, str, Any, bool]] = []

    def setattr(self, target: Any, name: Any, value: Any = None, raising: bool = True) -> None:
        if isinstance(target, str):                      # setattr("package.module.attribute", value)
            import importlib
            mod, _, attr = target.rpartition(".")
            target, name, value = importlib.import_module(mod), attr, name
        existed = hasattr(target, name)
        self._undo.append((target, name, getattr(target, name, None), existed))
        setattr(target, name, value)

    def undo(self) -> None:
        for target, name, old, existed in reversed(self._undo):
            setattr(target, name, old) if existed else delattr(target, name)
        self._undo.clear()


class GatedHttp:
    """The collector's HTTP client, with a switch: while `down`, every call fails like an unreachable API."""

    def __init__(self, inner: Any, lock: Optional[Any] = None) -> None:
        self.inner = inner
        # The API's stand-in store is a plain in-memory object, not safe for two requests at once: two collectors (OPC UA and
        # MQTT) rebuilding their stops at the same moment overwrote each other's rows and a stop went missing, about one run
        # in twenty. A real database serialises these writes, so the harness does too: one API request at a time.
        self.lock = lock or threading.RLock()
        self.down = False
        self.calls = 0
        self.refused = 0
        self.latency_s = 0.0                    # every upload takes this long: a slow runner, on purpose

    def _go(self, method: str, *a, **kw):
        self.calls += 1
        if self.down:
            self.refused += 1
            raise httpx.ConnectError("API unreachable (simulated outage)")
        if self.latency_s and method == "post":
            time.sleep(self.latency_s)
        with self.lock:
            return getattr(self.inner, method)(*a, **kw)

    def get(self, *a, **kw):
        return self._go("get", *a, **kw)

    def post(self, *a, **kw):
        return self._go("post", *a, **kw)

    def put(self, *a, **kw):
        return self._go("put", *a, **kw)

    def __getattr__(self, name: str):
        return getattr(self.inner, name)


class ApiHarness:
    def __init__(self) -> None:
        d = str(api_test_dir())
        if d not in sys.path:
            sys.path.insert(0, d)
        import store
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
        from api.core.errors import ErrorMiddleware, install_error_handlers
        from api.routes import connections, kpis, machines, plants
        from connections_fake import install_fake_connections
        from kpis_fake import FakeRiskScores
        from v3_harness import install_fake_store, make_client, principal

        self.patches = Patches()
        self.connections_module = connections
        self.sim_now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
        db = install_fake_store(self.patches)
        self.conns, self.kpi_store, _ = install_fake_connections(self.patches, db)
        self.patches.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
        self.patches.setattr(connections, "_now", lambda: self.sim_now())
        self.engineer, _ = make_client(plants.router, machines.router, connections.router, kpis.router)
        pid = self.engineer.post("/plants", json={"name": "Plant 1"}).json()["id"]
        self.line_id = self.engineer.post(f"/plants/{pid}/lines", json={"name": "Packaging line 1"}).json()["id"]
        keys = InMemoryKeyStore()
        keys.add(KEY, ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"ingest:write"}),
                                   name="plantsim collector", created_by=principal().user_id))
        app = FastAPI()
        install_error_handlers(app)
        app.add_middleware(ErrorMiddleware)
        app.include_router(connections.router)
        app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
        self.http = GatedHttp(TestClient(app, base_url=BASE, headers={"X-API-Key": KEY}, raise_server_exceptions=False))
        self.lock = self.http.lock                      # the engineer's calls share it with the collectors' uploads

    def set_clock(self, fn: Callable[[], datetime]) -> None:
        self.sim_now = fn

    def machine(self, name: str) -> str:
        r = self.engineer.post(f"/lines/{self.line_id}/machines", json={"name": name})
        assert r.status_code in (200, 201), r.text
        return r.json()["id"]

    def connection(self, kind: str, label: str) -> str:
        r = self.engineer.post("/connections", json={"line_id": self.line_id, "kind": kind, "endpoint_label": label})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def confirm_map(self, cid: str, items: list[dict]) -> None:
        with self.lock:
            r = self.engineer.put(f"/connections/{cid}/map", json={"items": items})
        assert r.status_code == 200, r.text

    def turn_on(self, cid: str) -> None:
        with self.lock:
            r = self.engineer.post(f"/connections/{cid}/status", json={"on": True})
        assert r.status_code == 200 and r.json()["status"] == "on", r.text

    def health(self, cid: str) -> dict:
        with self.lock:
            return self.engineer.get(f"/connections/{cid}/health").json()

    def gaps(self, cid: str) -> list[tuple]:
        """The stretches the product recorded as not read for this connection (brief 336)."""
        return [(g.start, g.end) for g in self.conns.gaps.get(UUID(cid), {}).values()]

    def stops(self, cid: str, machine_id: str) -> list:
        tag = f"conn:{cid}"
        return sorted((e for e in self.kpi_store.events if e.source_file == tag and str(e.machine_id) == str(machine_id)),
                      key=lambda e: e.started_at)

    def runs(self, cid: str, machine_id: str) -> list:
        tag = f"conn:{cid}"
        return [r for r in self.kpi_store.runs if r.source_file == tag and str(r.machine_id) == str(machine_id)]

    def signals(self, cid: str) -> dict:
        from uuid import UUID
        return self.conns.signals.get(UUID(str(cid)), {})

    def close(self) -> None:
        self.patches.undo()


__all__ = ["ApiHarness", "BASE", "GatedHttp", "KEY", "Patches"]
