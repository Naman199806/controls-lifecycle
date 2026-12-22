"""Brief 327: the line health inputs (the cockpit's parts card) resolve a line's catalog parts once, however many
machines it has."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace as N
from uuid import uuid4

from api.reports.line_health import LineContext, gather


def test_parts_are_resolved_once_for_the_whole_line(monkeypatch):
    machines = [N(id=uuid4(), name=f"M{i}", pm_tasks=0, manuals=0, fault_codes=0) for i in range(12)]
    devices = [N(id=uuid4(), machine_id=m.id, device=N(name="PLC", catalog_number="1769-L33ER")) for m in machines]
    calls: list[str] = []

    def resolve(s, got):
        calls.append(f"resolve {len(got)}")
        return {d.id: uuid4() for d in got}

    def lifecycle(s, ids):
        calls.append(f"lifecycle {len(ids)}")
        return {}

    counts = N(plc_devices=12, robot_files=0, hmi_alarms=0, manuals=0, spare_items=0, work_orders=0)
    monkeypatch.setattr(gather.pilot_store, "onboarding_counts", lambda s, i: counts)
    monkeypatch.setattr(gather.pilot_store, "line_machines", lambda s, i: machines)
    monkeypatch.setattr(gather.pilot_store, "line_work_orders", lambda s, i, **kw: [])
    monkeypatch.setattr(gather.store.risk_scores, "plant_storeroom_ids", lambda s, m: [])
    monkeypatch.setattr(gather.store.search_index, "devices_for_machines", lambda s, ids: devices)
    monkeypatch.setattr(gather.store.risk_scores, "resolve_parts", resolve)
    monkeypatch.setattr(gather.store.catalog, "latest_lifecycle", lifecycle)
    monkeypatch.setattr(gather, "line_context", lambda s, i: (_ for _ in ()).throw(AssertionError("already known")))

    ctx = LineContext(line_id=uuid4(), line="L", plant_id=uuid4(), plant="P", pilot=None, cost_per_hour=1.0,
                      cost_source="test")
    got = gather.gather_line(None, ctx.line_id, as_of=date(2026, 12, 22), ctx=ctx)

    assert calls == ["resolve 12", "lifecycle 12"]
    assert [p.machine for p in got.inputs.parts] == [m.name for m in machines]
