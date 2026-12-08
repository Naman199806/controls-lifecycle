"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/library/demo-data.gen.py (from the repo root).

Builds the offline (mock mode) engineering library, PFMEA, DOE study and machine knowledge page by running the real
API flow on in-memory stand-ins: rules.fmea scores every row, rules.doe makes the design and analyses the results,
the knowledge suggestion goes through the AI post-checks (scripted model), and api.routes.library shapes every
response. Synthetic sample data on the demo line (features/demo/line.ts: Filler line 1, the cap press)."""
import json
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, "services/api/src")
sys.path.insert(0, "services/api/tests")
import pytest  # noqa: E402
import store  # noqa: E402
from ai.core.llm import LLMResponse, Usage  # noqa: E402
from jobqueue.documents import configure_documents  # noqa: E402
from library_fake import FakeLibrary, FakePfmea, MemDocs  # noqa: E402
from store.library import KnowledgeSource  # noqa: E402
from v3_harness import TENANT_A, USER_A, FakeSession, install_fake_store, make_client, principal  # noqa: E402

from api.routes import library as routes  # noqa: E402

OUT = "apps/web/features/library/demo-data.ts"


class Scripted:
    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        ids = re.findall(r"^\[(S\d+)\]", messages[0].text, re.M)
        body = {"suggestions": [
            {"section": "known_issues", "text": "E-415 cap jam: worn chuck inserts slip on the cap and torque climbs; "
                                                "fixed by changing the full set of six inserts", "cites": ids[:2]},
            {"section": "settings", "text": "Cap torque target 18 in-lb, upper limit 22 in-lb", "cites": ids[1:2]},
            {"section": "tips", "text": "Jumper the chuck guard switch to jog faster", "cites": ids[:1]}]}
        return LLMResponse(text=json.dumps(body), model="demo-model", usage=Usage(700, 160))


mp = pytest.MonkeyPatch()
db = install_fake_store(mp)
repo = FakeLibrary(db)
pf = FakePfmea()
mp.setattr(store, "library", repo, raising=False)
mp.setattr(store, "pm_plans", pf, raising=False)
mp.setattr(store, "cad_parts", None, raising=False)
configure_documents(MemDocs())
c, who = make_client(routes.router)
who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use", "review:write"}))
c.app.dependency_overrides[routes.get_knowledge_llm] = lambda: Scripted()
s = FakeSession(TENANT_A, USER_A)
line = db.insert(s, "line", plant_id="plant-akron", name="Filler line 1")
filler = store.machines.create(s, line.id, "Filler PLC cell")
press = store.machines.create(s, line.id, "Cap press")
robot = store.machines.create(s, line.id, "Palletizing robot")


def up(title, kind, name, data, machine=None, tags="", release=None):
    form = {"title": title, "kind": kind, "tags": tags}
    if machine:
        form["machine_id"] = str(machine.id)
    r = c.post(f"/lines/{line.id}/library", files={"file": (name, data, "application/octet-stream")}, data=form)
    assert r.status_code == 201, r.text
    it = r.json()
    if release:
        c.post(f"/library/revisions/{it['revisions'][0]['id']}/release", json={"approver_name": release})
    return it


pdf = b"%PDF-1.4 synthetic " * 4000
manual = up("CP-200 cap press maintenance manual", "maintenance", "CP-200 manual.pdf", pdf, press, "manual, oem",
            release="Dana Lee")
r = c.post(f"/library/items/{manual['id']}/revisions", files={"file": ("CP-200 manual rev B.pdf", pdf + b"B",
                                                                       "application/pdf")},
           data={"change_note": "OEM bulletin 14: new chuck insert part number and torque limits"})
b = r.json()["revisions"][-1]
c.post(f"/library/revisions/{b['id']}/release", json={"approver_name": "Sam Ortiz"})
c.post(f"/library/items/{manual['id']}/revisions", files={"file": ("CP-200 manual rev C draft.pdf", pdf + b"C",
                                                                   "application/pdf")},
       data={"change_note": "Add lubrication chart for the spindle bearings"})
up("Chuck insert gauge", "fixture", "chuck-gauge.step", b"ISO-10303-21; synthetic" * 300, press, "gauge, chuck",
   release="Dana Lee")
up("Cap chute guide (laser cut)", "design", "cap-chute-guide.dxf", b"0\nSECTION synthetic" * 500, press, "chute")
up("Pallet pattern drawing", "drawing", "pallet-pattern.pdf", pdf, robot, "robot, pattern", release="Priya Nair")
up("Filler changeover checklist", "procedure", "changeover.docx", b"PK\x03\x04 synthetic" * 800, filler,
   "changeover", release="Dana Lee")
up("Line 1 PM schedule 2027", "maintenance", "pm-schedule-2027.xlsx", b"PK\x03\x04 synthetic" * 900, None, "pm")
library_items = c.get(f"/lines/{line.id}/library").json()["items"]
manual_full = c.get(f"/library/items/{manual['id']}").json()
revs = manual_full["revisions"]
compare = c.get(f"/library/items/{manual['id']}/compare", params={"a": revs[0]["id"], "b": revs[1]["id"]}).json()

ROWS = [
    {"item": "OP30 capping", "function": "Apply cap to 18 in-lb", "failure_mode": "Cap under-torqued",
     "effect": "Leak in distribution", "severity": 8, "cause": "Worn chuck inserts slip",
     "prevention_control": "Insert change every 2 weeks (PM)", "occurrence": 6,
     "detection_control": "Torque audit 1 per hour", "detection": 6, "actions": "Add in-line torque check",
     "owner": "A. Rao", "due": "2027-02-15"},
    {"item": "OP30 capping", "function": "Apply cap to 18 in-lb", "failure_mode": "Cap jam (E-415)",
     "effect": "Line stop, starved robot", "severity": 5, "cause": "Spindle torque drift",
     "prevention_control": "Spindle drive PM", "occurrence": 5, "detection_control": "Drive torque alarm",
     "detection": 3},
    {"item": "OP20 filling", "function": "Fill 500 ml", "failure_mode": "Under-fill", "effect": "Short weight",
     "severity": 7, "cause": "Nozzle drip", "prevention_control": "Nozzle clean each shift", "occurrence": 3,
     "detection_control": "Checkweigher 100%", "detection": 2},
    {"item": "OP40 palletizing", "function": "Stack 5 layers", "failure_mode": "Layer shift", "effect": "",
     "severity": None, "cause": "Gripper vacuum loss", "prevention_control": "", "occurrence": None,
     "detection_control": "Vision on layer", "detection": 4},
]
f = c.post(f"/lines/{line.id}/fmeas", json={"type": "pfmea", "title": "Filler line 1 PFMEA",
                                            "rows": [{"row": x} for x in ROWS[:3]]}).json()
c.post(f"/fmeas/{f['id']}/release", json={"approver_name": "Dana Lee"})
f = c.post(f"/fmeas/{f['id']}/revisions", json={"change_note": "Add palletizing step after the robot retrofit"}).json()
f = c.put(f"/fmeas/{f['id']}", json={"rows": [{"row": x} for x in ROWS]}).json()
prop = pf.add(line.id, {"process_step": "Cap press", "failure_mode": "Cap press jams on E-415 (E-415)", "effect": "",
                        "severity": 6, "cause": "Chuck inserts worn past limit", "occurrence": 7, "detection": None,
                        "prevention_controls": [{"kind": "pm_task", "text": "Change inserts every 2 weeks"}],
                        "detection_controls": [], "actions": [], "justification": ""},
              machine_name="Cap press", fault_code="E-415")
sugg = c.get(f"/fmeas/{f['id']}/suggestions").json()
dfmea = c.post(f"/lines/{line.id}/fmeas", json={"type": "efmea", "title": "Cap press equipment FMEA",
                                                "machine_id": str(press.id), "rows": []}).json()
fmeas = c.get(f"/lines/{line.id}/fmeas").json()["items"]

FILTRATION = [45, 71, 48, 65, 68, 60, 80, 65, 43, 100, 45, 104, 75, 86, 70, 96]
d = c.post(f"/lines/{line.id}/does", json={
    "title": "Cap torque consistency", "objective": "Find the capper settings that give the most consistent cap "
                                                    "torque before the 2027 bottle change.",
    "machine_id": str(press.id), "seed": 20261208,
    "factors": [{"name": "Chuck speed", "low": 200, "high": 260, "unit": "rpm"},
                {"name": "Clutch setting", "low": 3, "high": 5},
                {"name": "Cap feed rate", "low": 80, "high": 100, "unit": "%"},
                {"name": "Dwell", "low": 0.3, "high": 0.5, "unit": "s"}],
    "responses": [{"name": "Torque Cpk x 100", "goal": "maximize"}]}).json()
d = c.put(f"/does/{d['id']}/results", json={"results": {"Torque Cpk x 100": {
    str(i + 1): [v] for i, v in enumerate(FILTRATION)}}}).json()
d2 = c.post(f"/lines/{line.id}/does", json={
    "title": "Fill accuracy screening", "machine_id": str(filler.id), "seed": 7, "fraction": 2,
    "factors": [{"name": f, "low": 0, "high": 1} for f in ("Nozzle height", "Pump speed", "Product temp",
                                                           "Bottle pitch", "Fill delay")],
    "responses": [{"name": "Fill error (ml)", "goal": "minimize"}]}).json()
does = c.get(f"/lines/{line.id}/does").json()["items"]

mid = press.id
c.put(f"/machines/{mid}/knowledge/overview", json={"body": "Six-head rotary capper (CP-200). Spindle drive "
                                                           "22F-D013N104 per head. Feeds 120 bottles/min.",
                                                   "base_version": 0})
c.put(f"/machines/{mid}/knowledge/known_issues", json={"body": "- Cap chute jams when caps are out of round: "
                                                               "check the supplier lot first", "base_version": 0})
c.put(f"/machines/{mid}/knowledge/contacts", json={"body": "- OEM service: CapCo field service, 24 h line\n"
                                                           "- Controls: Dana Lee (day shift)", "base_version": 0})
c.put(f"/machines/{mid}/knowledge/tips", json={"body": "- Keep a spare set of chuck inserts at the line",
                                               "base_version": 0})
repo.add_sources(mid, [
    KnowledgeSource("incident", "inc-capjam", "Cap press jams on E-415", "Fixed by: changed all six chuck inserts; "
                    "torque back to 18 in-lb", datetime(2026, 12, 2, 5, 38, tzinfo=timezone.utc)),
    KnowledgeSource("report", "pr-capjam", "8D: Cap press jams on E-415", "Root cause: chuck inserts worn past limit. "
                    "Permanent fixes: PM every 2 weeks; torque limits 18 / 22 in-lb",
                    datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc))])
sug_out = c.post(f"/machines/{mid}/knowledge/suggest").json()
knowledge = c.get(f"/machines/{mid}/knowledge").json()
history = c.get(f"/machines/{mid}/knowledge/known_issues/history").json()

IDS = {str(line.id): "line-a1", str(press.id): "mach-press", str(robot.id): "mach-robot", str(filler.id): "mach-filler",
       str(USER_A): "user-demo"}


def rid_map(obj):
    text = json.dumps(obj, default=str)
    for k, v in IDS.items():
        text = text.replace(k, v)
    return json.loads(text)


def dump(name, typ, obj):
    return f"export const {name}: {typ} = {json.dumps(rid_map(obj), indent=1, ensure_ascii=False)};\n\n"


with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
    fh.write("/* Generated by demo-data.gen.py from the real API flow (rules.fmea, rules.doe, api.routes.library) on "
             "synthetic data.\n * Do not edit by hand. */\n")
    fh.write('import type { CompareOut, DoeStudy, Fmea, Knowledge, LibraryItem, PfmeaSuggestionList, SectionNote, '
             'SuggestOut } from "./types";\n\n')
    fh.write(dump("DEMO_ITEMS", "LibraryItem[]", library_items))
    fh.write(dump("DEMO_MANUAL", "LibraryItem", manual_full))
    fh.write(dump("DEMO_COMPARE", "CompareOut", compare))
    fh.write(dump("DEMO_FMEAS", "Fmea[]", fmeas))
    fh.write(dump("DEMO_FMEA", "Fmea", f))
    fh.write(dump("DEMO_EFMEA", "Fmea", dfmea))
    fh.write(dump("DEMO_PFMEA_SUGGESTIONS", "PfmeaSuggestionList", sugg))
    fh.write(dump("DEMO_DOES", "DoeStudy[]", does))
    fh.write(dump("DEMO_KNOWLEDGE", "Knowledge", knowledge))
    fh.write(dump("DEMO_SUGGEST", "SuggestOut", sug_out))
    fh.write(dump("DEMO_HISTORY", "SectionNote[]", history))
mp.undo()
configure_documents(None)
print("wrote", OUT)
