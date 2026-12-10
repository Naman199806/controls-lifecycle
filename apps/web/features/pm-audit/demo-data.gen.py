"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/pm-audit/demo-data.gen.py (from the repo root).

Builds the offline (mock mode) PM audit for the demo line by running the real route (api.routes.pm, rules.pm_audit)
on in-memory stand-ins with a synthetic PM work-order history, stops and one manual page. Synthetic sample data."""
import json
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

sys.path.insert(0, "services/api/src")
sys.path.insert(0, "services/api/tests")
import pytest  # noqa: E402
import store  # noqa: E402
from pm_plans_fake import FakePmPlans  # noqa: E402
from v3_harness import TENANT_A, USER_A, FakeSession, install_fake_store, make_client, principal  # noqa: E402

from api.routes import pm as routes  # noqa: E402

OUT = "apps/web/features/pm-audit/demo-data.ts"
END = datetime(2026, 12, 7, tzinfo=timezone.utc)


class WorkOrders:
    def __init__(self):
        self.rows = []

    def list_by_machine(self, s, machine_id, cursor=None, limit=None):
        got = sorted((w for w in self.rows if w.machine_id == machine_id), key=lambda w: w.opened_at, reverse=True)
        return SimpleNamespace(items=got, next_cursor=None)


mp = pytest.MonkeyPatch()
db = install_fake_store(mp)
repo = FakePmPlans(db)
wos = WorkOrders()
mp.setattr(store, "pm_plans", repo, raising=False)
mp.setattr(store, "work_orders", wos, raising=False)
c, who = make_client(routes.router)
who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
s = FakeSession(TENANT_A, USER_A)
line = db.insert(s, "line", plant_id="plant-akron", name="Filler line 1")
filler = store.machines.create(s, line.id, "Filler PLC cell")
press = store.machines.create(s, line.id, "Cap press")
robot = store.machines.create(s, line.id, "Palletizing robot")
L = line.id
manuals = {robot.id: [routes.pm_audit.PmAuditManualPage(
    document_id="doc-fanuc-manual", page=42, filename="R-2000iC maintenance manual.pdf",
    text="Periodic maintenance\nInspect toothed belt tension of axis J1 every 6 months\n"
         "Replace grease in J2 to J6 reducers every 3 years")]}
mp.setattr(routes, "_audit_manual_pages", lambda p, m: (manuals.get(m, []), []))


def ok(r):
    assert r.status_code < 300, r.text
    return r.json()


def wo(machine, days, desc, *, ext, part=None, code=None, closed=True, kind="preventive"):
    at = END - timedelta(days=days)
    wos.rows.append(SimpleNamespace(id=uuid4(), machine_id=machine, external_id=ext, opened_at=at - timedelta(hours=1),
                                    closed_at=at if closed else None, description=desc, failure_code=code,
                                    part_ref=part, raw_part_ref=part, type=kind))


def task(machine, title, interval, codes=(), kind="inspection"):
    return ok(c.post(f"/lines/{L}/pm/tasks", json={"machine_id": str(machine), "title": title, "kind": kind,
                                                    "interval_days": interval, "fault_codes": list(codes)}))


# Filler: a weekly nozzle inspection that ran, then a leak 2 days later (failure despite PM)
task(filler.id, "Inspect filler nozzles and seals", 7, ["F-210"])
for i, d in enumerate(range(3, 90, 7)):
    wo(filler.id, d, "Inspect filler nozzles and seals", ext=f"WO-41{i:02d}", part="SEAL-KIT-12" if d in (31, 59) else None)
repo.add_failure(s, filler.id, END - timedelta(days=29), code="F-210", label="Nozzle 4 dripping, line stopped")
repo.add_failure(s, filler.id, END - timedelta(days=64), code="F-118", label="Level probe fault")
# Cap press: monthly torque check, 1 of 3 done in 90 days
task(press.id, "Check capping head torque", 30, ["P-44"])
wo(press.id, 12, "Check capping head torque", ext="WO-4301")
wo(press.id, 44, "Check capping head torque", ext="WO-4288", closed=False)
wo(press.id, 140, "Check capping head torque", ext="WO-4190")
# Robot: a monthly vacuum-cup inspection that never finds anything, and a belt check longer than the manual's
task(robot.id, "Inspect gripper vacuum cups", 30, ["R-101"])
for i, d in enumerate((6, 36, 66, 96, 126, 156, 186)):
    wo(robot.id, d, "Inspect gripper vacuum cups", ext=f"WO-42{i:02d}")
task(robot.id, "Inspect J1 toothed belt tension", 365)
wo(robot.id, 200, "Inspect J1 toothed belt tension", ext="WO-4050")

audit = ok(c.get(f"/lines/{L}/pm/audit", params={"until": END.isoformat()}))
flags = {f["kind"]: f["id"] for m in audit["audit"]["machines"] for f in m["flags"]}
summary = {"ai_status": "ok", "model": "sample-model", "label": "AI suggestion · needs review · cites the rule flags",
           "message": None,
           "text": (f"The filler had a nozzle leak 2 days after its weekly inspection, so start with what that PM "
                    f"checks [{flags['failure_despite_pm']}]. The palletizing robot's J1 belt check runs longer than "
                    f"the FANUC manual states [{flags['longer_than_oem']}]."),
           "cites": []}
by_id = {f["id"]: f for m in audit["audit"]["machines"] for f in m["flags"]}
summary["cites"] = [{"id": i, "machine": by_id[i]["machine_name"], "rule": by_id[i]["title"]}
                    for i in (flags["failure_despite_pm"], flags["longer_than_oem"])]

ids = {str(L): "line-a1", str(filler.id): "mach-filler", str(press.id): "mach-press", str(robot.id): "mach-robot"}
text = json.dumps({"DEMO_PM_AUDIT": audit, "DEMO_PM_AUDIT_SUMMARY": summary}, indent=1, sort_keys=False)
for real_id, demo in ids.items():
    text = text.replace(real_id, demo)
data = json.loads(text)
task_ids = {}
for m in data["DEMO_PM_AUDIT"]["audit"]["machines"]:
    for chk in m["oem_checks"]:
        task_ids.setdefault(chk["task_id"], f"pm-audit-task-{len(task_ids) + 1}")
for real_id, demo in task_ids.items():
    text = text.replace(real_id, demo)
data = json.loads(text)
with open(OUT, "w", encoding="utf-8", newline="\n") as f:
    f.write("/* Generated by demo-data.gen.py: the real PM audit route (rules.pm_audit) run on synthetic data for the "
            "demo line.\n * Regenerate rather than edit by hand. Sample data, not plant records. */\n")
    f.write('import type { PmAudit, PmAuditSummary } from "./types";\n\n')
    f.write(f"export const DEMO_PM_AUDIT: PmAudit = {json.dumps(data['DEMO_PM_AUDIT'], indent=1)};\n\n")
    f.write(f"export const DEMO_PM_AUDIT_SUMMARY: PmAuditSummary = {json.dumps(data['DEMO_PM_AUDIT_SUMMARY'], indent=1)};\n")
mp.undo()
print("wrote", OUT, {k: v for k, v in data["DEMO_PM_AUDIT"]["audit"]["counts"].items()})
