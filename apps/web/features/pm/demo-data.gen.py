"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/pm/demo-data.gen.py (from the repo root).

Builds the offline (mock mode) PM optimiser and PFMEA for the demo line by running the real API flow on in-memory
stand-ins: PM tasks (CSV, a scripted model reading a manual), a synthetic failure history, rules.reliability for
every recommendation, rules.pfmea for every row, and api.routes.pm for the response shapes. Synthetic sample data."""
import importlib
import json
import math
import sys
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "services/api/src")
sys.path.insert(0, "services/api/tests")
import pytest  # noqa: E402
import store  # noqa: E402
from ai.core.llm import LLMResponse, Usage  # noqa: E402
from parser.documents import PdfPage  # noqa: E402
from pm_plans_fake import FakePmPlans  # noqa: E402
from v3_harness import TENANT_A, USER_A, FakeSession, install_fake_store, make_client, principal  # noqa: E402

from api.routes import pm as routes  # noqa: E402

real = importlib.import_module("store.pm_plans")
OUT = "apps/web/features/pm/demo-data.ts"
END = datetime(2026, 12, 7, tzinfo=timezone.utc)
T0 = END - timedelta(days=365)


class Scripted:
    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        body = {"tasks": [{"page": 42, "line": 3, "quote": "Inspect toothed belt tension of axis J1 every 6 months",
                           "title": "Inspect J1 toothed belt tension", "kind": "inspection", "interval_value": 6,
                           "interval_unit": "months", "failure_mode": "Belt slack", "confidence": 0.86}]}
        return LLMResponse(text=json.dumps(body), model="sample-model", usage=Usage(0, 0))


mp = pytest.MonkeyPatch()
db = install_fake_store(mp)
repo = FakePmPlans(db)
mp.setattr(store, "pm_plans", repo, raising=False)
mp.setattr(routes, "_manual_pages", lambda p, m, d: ([PdfPage(42, (
    "9 Maintenance", "Table 9-1 Periodic maintenance",
    "Inspect toothed belt tension of axis J1 every 6 months"))], "Palletizing robot"))
c, who = make_client(routes.router)
who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use", "review:write"}))
c.app.dependency_overrides[routes.get_pm_llm] = lambda: Scripted()
s = FakeSession(TENANT_A, USER_A)
line = db.insert(s, "line", plant_id="plant-akron", name="Filler line 1")
filler = store.machines.create(s, line.id, "Filler PLC cell")
press = store.machines.create(s, line.id, "Cap press")
robot = store.machines.create(s, line.id, "Palletizing robot")
L = line.id


def ok(r):
    assert r.status_code < 300, r.text
    return r.json()


csv_in = ("machine,title,kind,interval_days,fault_codes,task_id,last_done\n"
          "Palletizing robot,Replace gripper vacuum cups,replacement,60,E-101,PM-1040,2026-11-02\n"
          "Filler PLC cell,Replace filler valve seals,replacement,90,F-12,PM-2210,2026-10-15\n"
          "Filler PLC cell,Inspect filler valve seals,inspection,14,F-12,PM-2211,2026-11-30\n"
          "Cap press,Lubricate press ram,lubrication,30,,PM-3100,2026-11-20\n")
ok(c.post(f"/lines/{L}/pm/tasks/import", files={"file": ("pm-tasks.csv", csv_in, "text/csv")}))
ok(c.post(f"/machines/{robot.id}/pm/manual-suggestions", json={"document_id": "00000000-0000-4000-8000-0000000000d1"}))

t = T0 + timedelta(days=15)
for d in (31, 29, 33, 30, 28, 32, 30, 31, 29):
    t += timedelta(days=d)
    repo.add_failure(s, robot.id, t, code="E-101", repair=42, label="Gripper drops cartons")
t = T0 + timedelta(days=10)
for d in (38, 41, 36, 44, 40, 37):
    t += timedelta(days=d)
    repo.add_failure(s, robot.id, t, code="E-9", repair=18, source="work_order", label="WO: carton jam at infeed")
n = 9
t = T0 + timedelta(days=5)
for i in range(1, n + 1):
    t += timedelta(days=-32 * math.log(1 - (i - 0.3) / (n + 0.4)))
    repo.add_failure(s, filler.id, t, code="F-12", repair=55, label="Filler valve leaks")
repo.add_failure(s, press.id, T0 + timedelta(days=200), code="P-3", repair=90, label="Press ram sticks")

ok(c.post(f"/lines/{L}/pm/analyse", json={"until": END.isoformat()}))

inc = [uuid.uuid4() for _ in range(3)]
repo.add_mode(s, L, real.FailureMode(machine_id=robot.id, machine_name="Palletizing robot", fault_code="E-101",
                                     title="Gripper drops cartons", failures=9, worst_severity=2, incident_ids=inc,
                                     latest_incident_id=inc[0], first_at=T0, last_at=END))
repo.add_mode(s, L, real.FailureMode(machine_id=filler.id, machine_name="Filler PLC cell", fault_code="F-12",
                                     title="Filler valve leaks", failures=9, worst_severity=3, incident_ids=[inc[1]],
                                     latest_incident_id=inc[1], first_at=T0, last_at=END))
repo.add_mode(s, L, real.FailureMode(machine_id=press.id, machine_name="Cap press", fault_code="P-3",
                                     title="Press ram sticks", failures=1, worst_severity=1, incident_ids=[inc[2]],
                                     latest_incident_id=inc[2], first_at=T0, last_at=END))
repo.add_cause(s, L, real.ApprovedCause(incident_id=uuid.UUID("00000000-0000-4000-8000-000000000088"),
                                        report_id=uuid.UUID("00000000-0000-4000-8000-000000000089"),
                                        machine_id=robot.id, fault_code="E-101", root_cause="Vacuum cups worn past "
                                        "their life (lip cracks)", root_cause_category="material",
                                        permanent_fixes=["Cup swap moved into the PM"], approved_at=END))
items = ok(c.post(f"/lines/{L}/pfmea/propose", json={"until": END.isoformat()}))["items"]
first = items[0]
row = dict(first["row"], function="Place cartons on the pallet in the programmed pattern",
           effect="Carton dropped: damaged product, line stop up to 45 min", detection=5,
           detection_controls=[{"kind": "automatic_alarm", "text": "Vacuum low alarm on the gripper"}],
           actions=[{"text": "Add a vacuum switch interlock that stops the robot", "owner": "J. Ortiz",
                     "due_on": "2027-01-29", "status": "open"}])
ok(c.put(f"/pfmea/{first['id']}", json={"row": row}))
ok(c.post(f"/pfmea/{first['id']}/status", json={"status": "approved"}))

data = {
    "DEMO_PM_OVERVIEW": ok(c.get(f"/lines/{L}/pm", params={"until": END.isoformat()})),
    "DEMO_PM_TASKS": ok(c.get(f"/lines/{L}/pm/tasks", params={"limit": 200}))["items"],
    "DEMO_PM_RECOMMENDATIONS": ok(c.get(f"/lines/{L}/pm/recommendations", params={"status": "proposed",
                                                                                   "limit": 200}))["items"],
    "DEMO_PFMEA": ok(c.get(f"/lines/{L}/pfmea")),
}
ids = {str(L): "line-a1", str(filler.id): "mach-filler", str(press.id): "mach-press", str(robot.id): "mach-robot",
       str(USER_A): "user-demo"}
text = json.dumps(data, indent=1)
for k, v in ids.items():
    text = text.replace(k, v)
data = json.loads(text)
types = {"DEMO_PM_OVERVIEW": "LinePm", "DEMO_PM_TASKS": "PmTask[]", "DEMO_PM_RECOMMENDATIONS": "PmRecommendation[]",
         "DEMO_PFMEA": "PfmeaPage"}
with open(OUT, "w", encoding="utf-8", newline="\n") as f:
    f.write("/* Generated by demo-data.gen.py from the real API flow (rules.reliability, rules.pfmea, api.routes.pm)\n"
            " * on synthetic data for the demo line. Regenerate rather than edit by hand. Sample data, not plant records. */\n")
    f.write('import type { LinePm, PfmeaPage, PmRecommendation, PmTask } from "./types";\n\n')
    for k, ty in types.items():
        f.write(f"export const {k}: {ty} = {json.dumps(data[k], indent=1)};\n\n")
mp.undo()
print("wrote", OUT, {k: (len(v) if isinstance(v, list) else len(v.get("items", v.get("machines", [])))) for k, v in data.items()})
