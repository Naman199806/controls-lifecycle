"""E2E (briefs 109 + 113): a line's live connection goes down and the line's people get a "Connection down" alert.

An engineer connects Line 1 (OPC UA, one run-state tag), confirms the map and turns it on. The collector's
heartbeat then reports the source down (POST /connections/{id}/collector/health, API key with ingest:write). The
worker's notifications tick (frozen clock) reads the down connection with ``worker.schedules.connections_down``
and delivers one alert, in-app and email, to the line's owner and technician and to the plant manager, not to the
engineer of another line. The next tick sends nothing twice; when the collector reports up and later down again,
the new outage alerts again.

In-memory stand-ins: the API's connection store (services/api/tests/connections_fake.py) and the notification
delivery log and facts (services/worker/tests/schedules_fakes.py). No database, no network, no SMTP.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "worker" / "tests"))

KEY = "e2e-connection-down-key"


@pytest.fixture
def api(monkeypatch):
    import store
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import connections, kpis, machines, plants
    from connections_fake import install_fake_connections
    from kpis_fake import FakeRiskScores
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    conns, _, _ = install_fake_connections(monkeypatch, db)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    engineer, _ = make_client(plants.router, machines.router, connections.router, kpis.router)
    pid = engineer.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = engineer.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = engineer.post(f"/lines/{lid}/machines", json={"name": "Filler3"}).json()["id"]

    keys = InMemoryKeyStore()
    keys.add(KEY, ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"ingest:write"}),
                               name="line 1 live connection", created_by=principal().user_id))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(connections.router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    collector = TestClient(app, base_url="https://api.example.test", headers={"X-API-Key": KEY},
                           raise_server_exceptions=False)
    return engineer, collector, conns, lid, mid


def test_connection_down_reaches_the_line_through_notifications(api):
    from types import SimpleNamespace
    from uuid import UUID

    from schedules_fakes import MANAGER, OTHER, OWNER, TECH, TENANT, FakeFacts, MemoryRepo, at, recipient, team
    from v3_harness import principal
    from worker.schedules import MemorySinks, Tick, run_tick
    from worker.schedules.jobs import connections_down

    engineer, collector, conns, lid, mid = api
    line = UUID(lid)

    # 1. Connect the line, confirm one tag, turn it on
    r = engineer.post("/connections", json={"line_id": lid, "kind": "opcua", "endpoint_label": "Line 1 PLC"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert collector.post(f"/connections/{cid}/collector/browse",
                          json={"ok": True, "items": [{"address": "ns=2;s=Filler3.State", "name": "Filler3/State"}]}
                          ).status_code == 200
    r = engineer.put(f"/connections/{cid}/map", json={"items": [{
        "address": "ns=2;s=Filler3.State", "machine_id": mid, "role": "run_state",
        "params": {"running": [1], "stopped": [0]}}]})
    assert r.status_code == 200, r.text
    r = engineer.post(f"/connections/{cid}/status", json={"on": True})
    assert r.status_code == 200 and r.json()["status"] == "on", r.text

    # 2. The collector's heartbeat says the source is down
    r = collector.post(f"/connections/{cid}/collector/health", json={"status": "down", "error": "OPC UA session closed"})
    assert r.status_code == 200, r.text
    assert engineer.get(f"/connections/{cid}/health").json()["alert"].startswith("Connection down: Line 1 PLC")

    # 3. The worker's notifications tick delivers it to the line's people and the manager
    @dataclass
    class Facts(FakeFacts):
        now: datetime = field(default_factory=lambda: at(9))

        def connections_down(self):
            session = SimpleNamespace(tenant_id=principal().tenant_id)          # the tick's tenant session
            return connections_down(session, now=self.now, store_module=conns)

    people = [recipient(OWNER, "engineer", owned=[line]), recipient(TECH, "maintenance", member=[line]),
              recipient(MANAGER, "manager", role="owner"), recipient(OTHER, "engineer", owned=[])]
    clock = {"now": at(9)}
    repo = MemoryRepo(people, team(), clock=lambda: clock["now"])
    facts = Facts()
    sinks = MemorySinks()

    def tick(when: datetime):
        clock["now"] = facts.now = when
        return run_tick(Tick(tenant_id=TENANT, now=when, repo=repo, facts=facts, sink_factory=sinks,
                             app_url="https://app.example"))

    tick(at(9, 5))
    alerts = repo.find(kind="alert")
    assert {r.user_id for r in alerts} == {OWNER, TECH, MANAGER}
    owner = [r for r in alerts if r.user_id == OWNER]
    assert {r.channel for r in owner} >= {"in_app", "email"}
    assert all(r.subject == "Connection down: Line 1 PLC (Line 1)" for r in alerts)
    assert all(r.data["alert_type"] == "connection_down" for r in alerts)
    assert "OPC UA session closed" in owner[0].body
    assert f"/settings/integrations/connections?id={cid}" in owner[0].body
    assert any(m.subject.startswith("Connection down") for m in sinks.by_channel["email"].sent)

    # 4. Same outage: nothing is sent twice
    n = len(repo.find(kind="alert"))
    tick(at(9, 10))
    assert len(repo.find(kind="alert")) == n

    # 5. Back up, then down again later: the new outage is a new alert
    assert collector.post(f"/connections/{cid}/collector/health", json={"status": "up"}).status_code == 200
    assert collector.post(f"/connections/{cid}/collector/health", json={"status": "down"}).status_code == 200
    tick(at(9, 20))
    assert len(repo.find(kind="alert")) > n
