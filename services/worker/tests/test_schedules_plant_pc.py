"""Brief 367: the plant PC's problems reach the plant's admins, once, and not at night unless urgent. Synthetic."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from schedules_fakes import MANAGER, OTHER, OWNER, TECH, TENANT, FakeFacts, MemoryRepo, at, recipient, team
from worker.schedules import MemorySinks, Tick, run_tick
from worker.schedules.jobs import plant_pc_problems

PEOPLE = [recipient(OWNER, "engineer", role="owner"), recipient(TECH, "maintenance"),
          recipient(MANAGER, "manager", role="admin"), recipient(OTHER, "engineer")]


def rows(now, *, urgent=False, told_urgent=False, code="disk_low"):
    kept = {"code": code, "urgent": urgent, "values": {"free_gb": 3.0, "days": None}, "opened_at": "2026-12-20T00:00",
            "told": True, "told_urgent": told_urgent}
    row = SimpleNamespace(tenant_id=TENANT, site="Line 1", reported_at=now, facts={"utc_offset_min": 0},
                          problems={"disk": kept})
    return SimpleNamespace(list_rows=lambda s: [row])


def world():
    clock = {"now": at(9), "pc": {}}

    @dataclass
    class Facts(FakeFacts):
        def plant_pc(self):
            return plant_pc_problems(None, now=clock["now"], store_module=rows(clock["now"], **clock["pc"]))

    repo = MemoryRepo(PEOPLE, team(), clock=lambda: clock["now"])
    facts, sinks = Facts(), MemorySinks()

    def tick(when, **pc):
        clock["now"], clock["pc"] = when, pc
        run_tick(Tick(tenant_id=TENANT, now=when, repo=repo, facts=facts, sink_factory=sinks,
                      app_url="https://app.example"))
        return [r for r in repo.find(kind="alert")]

    return tick


def test_the_admins_hear_once_with_three_steps():
    tick = world()
    sent = tick(at(9))
    assert {r.user_id for r in sent} == {OWNER, MANAGER}
    one = next(r for r in sent if r.user_id == OWNER)
    assert one.subject == "Plant PC (Line 1): Disk nearly full: 3.0 GB free."
    assert "What to do: 1. " in one.body and " 3. " in one.body and f"/trust/status/{TENANT}" in one.body
    assert len(tick(at(9, 5))) == len(sent)


def test_nothing_at_night_until_it_is_urgent():
    tick = world()
    assert tick(at(23)) == []
    urgent = tick(at(23, 5), urgent=True, code="disk_full")
    assert {r.user_id for r in urgent} == {OWNER, MANAGER}
    assert len(tick(at(23, 10), urgent=True, told_urgent=True, code="disk_full")) == len(urgent)
    later = at(9) + timedelta(days=1)
    assert len(tick(later, told_urgent=True)) == len(urgent)          # calmer again: still the same notice


def test_a_pc_gone_for_weeks_is_not_nagged_about():
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    assert plant_pc_problems(None, now=now + timedelta(days=8), store_module=rows(now)) == []
