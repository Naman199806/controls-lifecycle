"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/problem-reports/demo-data.gen.py (from the repo root).

Builds the offline (mock mode) problem reports by running the real API flow on in-memory stand-ins: the incident
timeline (brief 88 contract fake), a scripted model for the AI draft and cause suggestions, rules.problem_solving
for every check and recurrence, and api.routes.problem_reports for the response shapes. Synthetic sample data."""
import json
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "services/api/src")
sys.path.insert(0, "services/api/tests")
import pytest  # noqa: E402
import store  # noqa: E402
from ai.core.llm import LLMResponse, Usage  # noqa: E402
from incidents_fake import FakeIncidents  # noqa: E402
from problem_reports_fake import FakeProblemReports  # noqa: E402
from v3_harness import TENANT_A, USER_A, FakeSession, install_fake_store, make_client, principal  # noqa: E402

from api.routes import problem_reports as routes  # noqa: E402

OUT = "apps/web/features/problem-reports/demo-data.ts"
T0 = datetime(2026, 12, 3, 2, 10, tzinfo=timezone.utc)


class Scripted:
    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        p = messages[0].text
        ev = re.findall(r"^\[(ev:[^\]]+)\]", p, re.M)
        if '"causes"' in system:
            rep = re.findall(r"^\[(report:[^\]]+)\]", p, re.M)
            body = {"causes": [
                {"category": "material", "text": "Vacuum cups worn past their service life", "cites": [ev[1]] + rep},
                {"category": "machine", "text": "Vacuum filter clogged with carton dust", "cites": [ev[0]]},
                {"category": "method", "text": "No cup inspection in the weekly PM", "cites": rep or [ev[1]]},
                {"category": "environment", "text": "Damp cartons from the overnight dock", "cites": [ev[0]]}]}
        else:
            body = {"disciplines": {
                "D0": {"emergency_response": {"text": "Cell stopped and locked out; pallets on hold for a check",
                                              "cites": [ev[0]]}},
                "D2": {"what": {"text": "Cartons fall from the gripper at the place position", "cites": [ev[0]]}},
                "D3": {"containment": {"text": "Spare vacuum cup set fitted; last 4 pallets checked by hand",
                                       "cites": [ev[2], ev[3]]}},
                "D4": {"occurrence_root_cause": {"text": "Suspected: vacuum at the gripper too low (0.2 bar, "
                                                         "expected 0.6) because the cups are worn", "cites": [ev[1]]},
                       "escape_root_cause": {"text": "Nobody checks the vacuum level", "cites": []}},
                "D6": {"implementation": {"text": "Cup set VC-40 fitted at 02:50", "cites": [ev[2]]}}}}
        return LLMResponse(text=json.dumps(body), model="sample-model", usage=Usage(0, 0))


mp = pytest.MonkeyPatch()
db = install_fake_store(mp)
inc = FakeIncidents()
repo = FakeProblemReports(db)
mp.setattr(store, "incidents", inc, raising=False)
mp.setattr(store, "problem_reports", repo, raising=False)
c, who = make_client(routes.router)
who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use", "review:write"}))
c.app.dependency_overrides[routes.get_problem_report_llm] = lambda: Scripted()
s = FakeSession(TENANT_A, USER_A)
line = db.insert(s, "line", plant_id="p", name="Pack line 4")
m = store.machines.create(s, line.id, "Palletizing robot", oem="Acme Robotics", model="PX-9")

# an earlier incident, already reported and approved: the confirmed knowledge
old = inc.add(s, machine_id=m.id, line_id=line.id, title="Palletizer dropped cartons on nights", fault_code="E-101",
              started_at=T0 - timedelta(days=24), resolved_at=T0 - timedelta(days=24, minutes=-35))
o1 = inc.log(old, "observation", "Cartons slip during the lift", ts=old.started_at + timedelta(minutes=3))
o2 = inc.log(old, "measurement", "Vacuum 0.3 bar at the gripper", ts=old.started_at + timedelta(minutes=15),
             data={"value": 0.3, "unit": "bar"})
inc.act(old, "containment", "Clean the cups and restart", status="done")
inc.act(old, "corrective", "Replace the vacuum cup set", status="done")
r_old = c.post(f"/incidents/{old.id}/reports", json={"kind": "3d", "draft": False}).json()
d = r_old["disciplines"]
d["D2"]["text"]["containment"] = "Cups cleaned, line restarted under watch"
d["D3"]["text"].update(root_cause="Worn vacuum cups lose grip on heavy cartons",
                       corrective_action="Replace the cup set; add cup check to the weekly PM",
                       verification="No drop over the next 5 night shifts")
d["D3"]["actions"][0].update(term="long", owner="M. Diaz", due_on="2026-11-20")
rca = {"root_causes": [{"statement": "Vacuum cups worn past their service life", "category": "material",
                        "evidence": [{"kind": "event", "ref": str(o2.id), "label": "Measurement: vacuum 0.3 bar"}]}]}
c.put(f"/problem-reports/{r_old['id']}", json={"disciplines": d, "rca": rca})
c.post(f"/problem-reports/{r_old['id']}/status", json={"status": "in_review"})
approved = c.post(f"/problem-reports/{r_old['id']}/status", json={"status": "approved"}).json()

# the current incident: an 8D drafted from its log
cur = inc.add(s, machine_id=m.id, line_id=line.id, title="Palletizer drops cartons at place", fault_code="E-101",
              started_at=T0, resolved_at=T0 + timedelta(minutes=48))
e = [inc.log(cur, "observation", "Cartons fall at the place position", ts=T0 + timedelta(minutes=2)),
     inc.log(cur, "check", "Vacuum at gripper 0.2 bar, expected 0.6", ts=T0 + timedelta(minutes=20),
             result="worked", data={"value": 0.2, "unit": "bar"}),
     inc.log(cur, "part_used", "Vacuum cup set VC-40 fitted", ts=T0 + timedelta(minutes=50 - 20),
             data={"part_id": "VC-40"}),
     inc.log(cur, "check", "Last 4 pallets checked by hand, 2 cartons re-stacked", ts=T0 + timedelta(minutes=40),
             result="worked")]
inc.act(cur, "containment", "Fit the spare cup set", status="done", source_event_id=e[2].id)
inc.act(cur, "preventive", "Vacuum switch with low-vacuum alarm on the gripper")
inc.act(cur, "corrective", "Add a cup swap to the 4-month PM")
draft8 = c.post(f"/incidents/{cur.id}/reports", json={"kind": "8d"}).json()
sugg = c.post(f"/problem-reports/{draft8['id']}/suggest-causes").json()

# the same report further along: root cause work done, in review
d = json.loads(json.dumps(draft8["disciplines"]))
d["D1"]["team"] = [{"name": "M. Diaz", "role": "Leader, maintenance"}, {"name": "K. Obi", "role": "Controls"},
                   {"name": "R. Silva", "role": "Production"}]
d["D4"]["text"]["escape_root_cause"] = "Vacuum level is not monitored; low vacuum gives no alarm"
d["D5"]["text"]["chosen_actions"] = "Low-vacuum alarm on the gripper and a cup swap every 4 months"
for a in d["D5"]["actions"]:
    a.update(term="long", owner="K. Obi" if a["kind"] == "preventive" else "M. Diaz",
             due_on="2026-12-20" if a["kind"] == "preventive" else "2026-12-12")
d["D6"]["text"]["validation"] = "Zero drops over 3 weeks; alarm tested at 0.35 bar"
d["D7"]["text"].update(pm_change="Cup swap every 4 months (PM-PAL-03)",
                       lessons_learned="Consumables on grippers need a PM interval and a monitored signal")
d["D8"]["text"]["closure"] = "Closed by the maintenance manager; team thanked at the shift meeting"
causes = [dict(x) for x in sugg["suggestions"]]
causes[0].update(status="accepted")
causes[1].update(status="rejected", note="Filter checked: clean")
causes[2].update(status="accepted")
causes[3].update(status="rejected", note="Dock is covered; cartons were dry")
rca8 = {"fishbone": {"effect": "Cartons fall at the place position", "causes": causes},
        "five_why": {"problem": "Cartons fall at the place position", "whys": [
            {"text": "The gripper loses vacuum on heavy cartons", "evidence": [
                {"kind": "event", "ref": str(e[1].id), "label": "Checked: vacuum 0.2 bar"}]},
            {"text": "The cups are worn and leak", "evidence": [
                {"kind": "part", "ref": "VC-40", "label": "Old cup set: torn lips"}]},
            {"text": "Cups are only swapped when they fail", "evidence": [
                {"kind": "report", "ref": str(approved["id"]), "label": "Approved 3D v1"}]},
            {"text": "The PM plan has no cup interval", "hypothesis": True}]},
        "is_is_not": [{"dimension": "where", "is_": "Cell 3 gripper", "is_not": "Cells 1 and 2"},
                      {"dimension": "when", "is_": "Heavy cartons (12 kg)", "is_not": "Light cartons"}],
        "root_causes": [{"statement": "Vacuum cups worn past their service life; no PM interval for them",
                         "category": "material", "evidence": [
                             {"kind": "event", "ref": str(e[1].id), "label": "Checked: vacuum 0.2 bar"},
                             {"kind": "report", "ref": str(approved["id"]), "label": "Approved 3D v1"}]}]}
rca8_open = json.loads(json.dumps(rca8))
rca8_open["fishbone"]["causes"] = [dict(x) for x in sugg["suggestions"]]       # still to accept / reject
rca8_open["root_causes"][0]["evidence"] = []
working = c.put(f"/problem-reports/{draft8['id']}", json={"disciplines": d, "rca": rca8_open}).json()
rca8["five_why"]["whys"][3] = {"text": "The PM plan has no cup interval", "evidence": [
    {"kind": "document", "ref": "PM-PAL-03", "label": "PM plan: no cup task"}]}
done = c.put(f"/problem-reports/{draft8['id']}", json={"disciplines": d, "rca": rca8}).json()
review = c.post(f"/problem-reports/{draft8['id']}/status", json={"status": "in_review"}).json()
mp.undo()



def rid_map(obj, mapping):
    s_ = json.dumps(obj)
    for k, v in mapping.items():
        s_ = s_.replace(k, v)
    return json.loads(s_)


IDS = {str(line.id): "line-a1", str(m.id): "mach-pal", str(cur.id): "inc-pal-2", str(old.id): "inc-pal-1",
       str(USER_A): "user-demo", str(draft8["id"]): "rep-8d-1", str(approved["id"]): "rep-3d-1"}


def ts(obj):
    return rid_map(obj, IDS)


data = {
    "DEMO_INCIDENTS": {
        "inc-pal-1": {"id": "inc-pal-1", "title": old.title, "machine_id": "mach-pal", "machine_name": m.name,
                      "line_id": "line-a1", "line_name": "Pack line 4", "fault_code": "E-101",
                      "started_at": old.started_at.isoformat()},
        "inc-pal-2": {"id": "inc-pal-2", "title": cur.title, "machine_id": "mach-pal", "machine_name": m.name,
                      "line_id": "line-a1", "line_name": "Pack line 4", "fault_code": "E-101",
                      "started_at": cur.started_at.isoformat()},
    },
    "DEMO_DRAFT_8D": ts(draft8), "DEMO_WORKING_8D": ts(working), "DEMO_REVIEW_8D": ts(review),
    "DEMO_APPROVED_3D": ts(approved), "DEMO_SUGGESTIONS": ts(sugg),
}
with open(OUT, "w", encoding="utf-8", newline="\n") as f:
    f.write("/* Generated by demo-data.gen.py from the real API flow (rules.problem_solving, api.routes.problem_reports)\n"
            " * on synthetic data. Do not edit by hand. */\n")
    f.write('import type { DemoIncident, ProblemReport, SuggestResult } from "./types";\n\n')
    f.write(f"export const DEMO_INCIDENTS: Record<string, DemoIncident> = {json.dumps(data['DEMO_INCIDENTS'], indent=1)};\n\n")
    for k in ("DEMO_DRAFT_8D", "DEMO_WORKING_8D", "DEMO_REVIEW_8D", "DEMO_APPROVED_3D"):
        f.write(f"export const {k}: ProblemReport = {json.dumps(data[k], indent=1)};\n\n")
    f.write(f"export const DEMO_SUGGESTIONS: SuggestResult = {json.dumps(data['DEMO_SUGGESTIONS'], indent=1)};\n")
print("wrote", OUT)
