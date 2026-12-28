"""E2E (brief 367): the plant PC warns before it fails.

The real collector code measures a fake PC (disk, service, starts), its real heartbeat posts to the API's routes, the
fixed rules track the problem, our side and the plant's admins hear once, the plant's page shows the same line, and it
clears by itself. A second plant sees nothing of it. In-memory stand-ins for the store and delivery log; synthetic.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "worker" / "tests"))

GB = 1024**3
START = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)


def test_a_filling_disk_is_warned_about_days_ahead_and_clears(tmp_path, monkeypatch):
    from api.core import telemetry_ops as ops
    from api.routes import plant_pc as route
    from collector import pc_health
    from collector.heartbeat import Heartbeat, Snapshot
    from plant_pc_fake import FakePcStore
    from schedules_fakes import OWNER, TENANT, FakeFacts, MemoryRepo, recipient, team
    from v3_harness import make_client, principal
    from worker.schedules import MemorySinks, Tick, run_tick
    from worker.schedules.jobs import plant_pc_problems

    monkeypatch.setenv("OPS_MONITOR_INTERVAL_S", "0")
    ops.reset_ops()
    ours: list[dict] = []
    ops.OPS.alerts.sinks = [SimpleNamespace(name="sample", send=ours.append)]
    pcs = FakePcStore()
    monkeypatch.setattr(ops, "pc_session", pcs.session)

    client, who = make_client(ops.router, route.router)
    box = {"now": START, "free": 40 * GB}
    client.app.dependency_overrides[ops.get_ops_now] = lambda: box["now"]
    client.app.dependency_overrides[route.get_now] = lambda: box["now"]
    client.app.dependency_overrides[route.get_pc_rows] = lambda: pcs.list_rows(
        SimpleNamespace(tenant_id=str(who.current.tenant_id)))
    who.current = principal(tenant=str(TENANT), scopes=frozenset({"ingest:write"}))

    probes = pc_health.Probes(wall=lambda: box["now"], free_disk=lambda _p: box["free"], uptime_s=lambda: 86_400,
                              restart_pending=lambda: (False, False), service_start=lambda: "delayed",
                              memory=lambda: 60_000_000)
    health = pc_health.PcHealth(tmp_path, version="1.5.0", probes=probes)
    health.started()
    beat = Heartbeat(client, site="Sample line", snapshot=lambda: Snapshot(0, 100, None), pc=health.report,
                     wall=lambda: box["now"].timestamp(), version="1.5.0")

    def hours(n, fill_per_hour=0):
        for _ in range(n):
            box["now"] += timedelta(hours=1)
            box["free"] -= fill_per_hour
            assert beat.send(), beat.last_error

    def lines(tenant=str(TENANT)):
        who.current = principal(tenant=tenant, scopes=frozenset({"plant:read"}))
        got = client.get("/plant-pc").json()["items"]
        who.current = principal(tenant=str(TENANT), scopes=frozenset({"ingest:write"}))
        return got

    hours(1)
    assert [x["state"] for x in lines()] == ["ok"] and ours == []
    hours(10, fill_per_hour=GB // 2)                      # 12 GB a day with about 35 GB left
    (line,) = lines()
    assert line["state"] == "problem"
    assert line["problems"][0]["message"].startswith("Disk full in about 3 days at this rate")
    assert [e["kind"] for e in ours] == ["plant_pc_disk"]
    assert lines(tenant="00000000-0000-0000-0000-0000000000b2") == []

    @dataclass
    class Facts(FakeFacts):
        def plant_pc(self):
            rows = SimpleNamespace(list_rows=lambda s: pcs.list_rows(s))
            return plant_pc_problems(SimpleNamespace(tenant_id=str(TENANT)), now=box["now"], store_module=rows)

    repo = MemoryRepo([recipient(OWNER, "engineer", role="owner")], team(), clock=lambda: box["now"])
    sinks = MemorySinks()
    for _ in range(2):
        run_tick(Tick(tenant_id=TENANT, now=box["now"], repo=repo, facts=Facts(), sink_factory=sinks,
                      app_url="https://app.example"))
    subjects = {(r.channel, r.subject) for r in repo.find(kind="alert")}
    assert len(repo.find(kind="alert")) == len(subjects) >= 1
    assert all("Disk full in about 3 days" in s for _, s in subjects)

    box["free"] = 60 * GB                                  # someone made room
    hours(1)
    assert [x["state"] for x in lines()] == ["ok"]
    assert [e["state"] for e in ours] == ["firing", "resolved"]
    ops.reset_ops()
