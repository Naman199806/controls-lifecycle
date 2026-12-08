"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/roadmap/demo-data.gen.py (from the repo root).

Builds the demo plant's capex roadmaps for offline (mock) mode by calling the real API routes
(api.routes.roadmaps) on the in-memory store stand-ins from services/api/tests: packages, costs, risk and plans
come from the real rules.roadmap; the summary paragraph is a scripted sample that passes the real post-check.
Parts, prices and lifecycle records are synthetic sample data, not plant records."""
import json
import sys
from datetime import datetime, timezone
from uuid import UUID

sys.path.insert(0, "services/api/src")
sys.path.insert(0, "services/api/tests")
import pytest  # noqa: E402
import store  # noqa: E402
from parser import Device  # noqa: E402
from roadmaps_fake import FakeRoadmaps  # noqa: E402
from v3_harness import FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal  # noqa: E402

from ai.core.llm import LLMResponse, Usage  # noqa: E402
from api.routes import roadmaps as r  # noqa: E402
from rules import FailureHistory  # noqa: E402
from rules.roadmap import PartIn, PriceFact, SuccessorOption  # noqa: E402

RA = "Rockwell Automation"
OUT = "apps/web/features/roadmap/demo-data.ts"
IDS = {"plant-akron": UUID(int=0xA0), "line-a1": UUID(int=0xA1), "line-a2": UUID(int=0xA2),
       "mach-filler": UUID(int=0xF1), "mach-press": UUID(int=0xF2), "mach-robot": UUID(int=0xF3),
       "mach-case": UUID(int=0xF4)}


def dev(name, cat, *, ctrl=False, slot=None, parent=None, vendor=RA, fw="20.11"):
    return Device(name=name, catalog_number=cat, series=None, raw_catalog_number=cat, vendor=vendor, firmware=fw,
                  parent=parent, slot=slot, address=None, keying=None, is_controller=ctrl)


def part(machine, mname, d, status, *, succ=None, kind="needs_migration", price=None, crit=3, cost=None, wo=()):
    return PartIn(
        device_id=f"dev-{d.name}", machine_id=machine, machine_name=mname, device=d, lifecycle_status=status,
        lifecycle_source=f"https://example.test/lifecycle/{d.catalog_number}" if status else None,
        successor=SuccessorOption(catalog_number=succ, vendor=d.vendor, kind=kind,
                                  source=f"https://example.test/migration/{d.catalog_number}",
                                  lifecycle_status="active") if succ else None,
        successor_price=PriceFact(amount=price, source=f"Storeroom Akron main crib unit cost ({succ})") if price else None,
        criticality=crit, downtime_cost_per_hour=cost,
        failure_history=FailureHistory(failures=len(wo), downtime_minutes=sum(m for _, m in wo),
                                       citations=[f"cmms-2026.csv row {i + 12} ({w})" for i, (w, _) in enumerate(wo)]))


F, P, R, C = (str(IDS[k]) for k in ("mach-filler", "mach-press", "mach-robot", "mach-case"))
PARTS = {
    str(IDS["line-a1"]): [
        part(F, "Filler PLC cell", dev("Filler_Line1", "1756-L61", ctrl=True), "discontinued", succ="1756-L83E",
             price=9800, crit=5, cost=4800, wo=[("WO-4471", 240), ("WO-4502", 95), ("WO-4630", 180)]),
        part(F, "Filler PLC cell", dev("ENET_1", "1756-ENBT", parent="Local", slot=1, fw="6.1"), "discontinued",
             succ="1756-EN2T", kind="drop_in", price=1450, crit=5, cost=4800),
        part(F, "Filler PLC cell", dev("DI_Slot2", "1756-IB16", parent="Local", slot=2), "active", crit=5, cost=4800),
        part(P, "Cap press", dev("Press_PLC", "1769-L32E", ctrl=True), "end_of_life", succ="5069-L306ER",
             kind="needs_program_change", price=4200, crit=3, cost=900, wo=[("WO-4519", 60)]),
        part(P, "Cap press", dev("Press_HMI", "2711P-T10C4D8", parent=None), "discontinued", succ="2711P-T10C22D8S",
             kind="needs_program_change", price=3900, crit=3, cost=900),
        part(R, "Palletizing robot", dev("Robot_ctrl", "R-30iA", vendor="FANUC", ctrl=True), "end_of_life",
             crit=4, cost=2200, wo=[("WO-4588", 300)]),
    ],
    str(IDS["line-a2"]): [
        part(C, "Case packer", dev("Packer_PLC", "1769-L35E", ctrl=True), "discontinued", succ="5069-L310ER",
             kind="needs_program_change", price=5600, crit=4, cost=1500, wo=[("WO-4701", 120)]),
    ],
}


class Board:
    def complete(self, messages, **kw):
        import re
        facts = {label: (fid, value) for fid, label, value in re.findall(r"\[(F\d+)\] ([^:\n]+): ([^\n]+)", messages[0].text)}
        now, hi, years = facts["Line risk now (points)"], facts["Total spend, high end"], facts["Years"]
        end = next(v for k, v in facts.items() if k.startswith("Risk at the end of"))
        text = (f"Migrating the line's obsolete controllers from {years[1]} for up to {hi[1]} brings line risk from "
                f"{now[1]} to {end[1]} points, starting with the filler rack that caused the most downtime.")
        return LLMResponse(text=json.dumps({"paragraph": text, "cites": [now[0], hi[0], years[0], end[0]]}),
                           model="sample-model", usage=Usage(0, 0))


def main():
    mp = pytest.MonkeyPatch()
    db = install_fake_store(mp)
    repo = FakeRoadmaps(db)
    mp.setattr(store, "roadmaps", repo, raising=False)
    client, who = make_client(r.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    s = FakeSession(TENANT_A, USER_A)
    db.insert(s, "plant", name="Akron Assembly").id = IDS["plant-akron"]
    for key, name in (("line-a1", "Filler line 1"), ("line-a2", "Packaging line 2")):
        db.insert(s, "line", plant_id=IDS["plant-akron"], name=name).id = IDS[key]

    def loader(sess, line_id, as_of):
        line = store.lines.get(sess, line_id)
        return r.LineFacts(line_id=line.id, line_name=line.name, plant_id=line.plant_id, parts=PARTS[str(line_id)])

    app = client.app
    app.dependency_overrides[r.get_parts_loader] = lambda: loader
    app.dependency_overrides[r.get_roadmap_llm] = lambda: Board()
    app.dependency_overrides[r.get_this_year] = lambda: 2027
    app.dependency_overrides[r.get_roadmap_clock] = lambda: (lambda: datetime(2026, 12, 7, 8, 30, tzinfo=timezone.utc))

    l1, l2 = IDS["line-a1"], IDS["line-a2"]
    pk = client.get(f"/lines/{l1}/roadmap").json()["packages"]["packages"]
    robot = next(p for p in pk if p["machine_name"] == "Palletizing robot")
    filler = next(p for p in pk if p["machine_name"] == "Filler PLC cell")
    client.put(f"/lines/{l1}/roadmap/packages/{robot['key']}/estimate",
               json={"cost": {"low": 38000, "high": 52000}, "note": "FANUC budgetary quote, R-30iB Plus retrofit"})
    client.put(f"/lines/{l1}/roadmap/packages/{filler['key']}/estimate",
               json={"extra_cost": {"low": 8000, "high": 12000}, "downtime_hours": {"low": 16, "high": 24},
                     "note": "Integrator labour and panel rework (quote IQ-2207)"})
    steady = client.post(f"/lines/{l1}/roadmap/scenarios", json={
        "name": "Steady 30k a year", "start_year": 2027, "years": 3, "budgets": [30000, 30000, 30000]}).json()
    front = client.post(f"/lines/{l1}/roadmap/scenarios", json={
        "name": "Front-load 2027", "start_year": 2027, "years": 3, "budgets": [60000, 55000, 10000],
        "must_do": [filler["key"]]}).json()
    client.post(f"/roadmap-scenarios/{front['id']}/summary")
    client.post(f"/roadmap-scenarios/{front['id']}/decision", json={"decision": "approved", "note": "Capex board, Dec 2026"})
    client.post(f"/roadmap-scenarios/{steady['id']}/summary")
    p2 = client.post(f"/lines/{l2}/roadmap/scenarios", json={
        "name": "Packer 2028", "start_year": 2027, "years": 3, "budgets": [0, 15000, 0]}).json()
    client.post(f"/roadmap-scenarios/{p2['id']}/decision", json={"decision": "approved", "note": "Capex board, Dec 2026"})

    lines = {k: client.get(f"/lines/{IDS[k]}/roadmap").json() for k in ("line-a1", "line-a2")}
    for k, body in lines.items():
        for sc in body["scenarios"]:
            sc["approvals"] = client.get(f"/roadmap-scenarios/{sc['id']}").json()["approvals"]
    plant = client.get(f"/plants/{IDS['plant-akron']}/roadmap").json()
    cmp = client.get(f"/lines/{l1}/roadmap/compare", params={"ids": f"{steady['id']},{front['id']}"}).json()

    text = json.dumps({"lines": lines, "plant": plant, "compare": cmp}, indent=1, ensure_ascii=False)
    for k, v in IDS.items():
        text = text.replace(str(v), k)
    data = json.loads(text)
    ts = ["/** Demo capex roadmaps for offline (mock) mode. GENERATED by demo-data.gen.py from the real rules.roadmap and",
          " *  API routes with synthetic parts, prices and lifecycle records; regenerate rather than edit. Sample data. */",
          'import type { CompareResult, LineRoadmap, PlantRoadmap } from "./types";', "",
          f"export const DEMO_LINE_ROADMAPS: Record<string, LineRoadmap> = {json.dumps(data['lines'], indent=1, ensure_ascii=False)};",
          "", f"export const DEMO_PLANT_ROADMAP: PlantRoadmap = {json.dumps(data['plant'], indent=1, ensure_ascii=False)};",
          "", f"export const DEMO_COMPARE: CompareResult = {json.dumps(data['compare'], indent=1, ensure_ascii=False)};", ""]
    open(OUT, "w", encoding="utf-8", newline="\n").write("\n".join(ts))
    mp.undo()
    print("wrote", OUT)


if __name__ == "__main__":
    main()
