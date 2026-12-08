"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/sops/demo-data.gen.py (from the repo root).

Builds the offline (mock mode) SOPs, one-point lessons and skills matrix by running the real API flow on in-memory
stand-ins: the incident timeline (brief 88 contract fake), a scripted model for the AI drafts, rules.sop for every
check, proposal and gap, and api.routes.sops for the response shapes. Synthetic sample data on the demo line
(features/demo/line.ts: Filler line 1, the cap press and its E-415 jam)."""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from uuid import UUID

sys.path.insert(0, "services/api/src")
sys.path.insert(0, "services/api/tests")
import pytest  # noqa: E402
import store  # noqa: E402
from ai.core.llm import LLMResponse, Usage  # noqa: E402
from incidents_fake import FakeIncidents  # noqa: E402
from problem_reports_fake import FakeProblemReports  # noqa: E402
from sops_fake import FakeFaultCodes, FakeSops  # noqa: E402
from v3_harness import TENANT_A, USER_A, FakeSession, install_fake_store, make_client, principal  # noqa: E402

from api.routes import sops as routes  # noqa: E402

OUT = "apps/web/features/sops/demo-data.ts"
T0 = datetime(2026, 12, 2, 4, 50, tzinfo=timezone.utc)


class Scripted:
    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        p = messages[0].text
        ev = re.findall(r"^\[(ev:[^\]]+)\]", p, re.M)
        ph = re.findall(r"^\[(photo:[^\]]+)\]", p, re.M)
        if "Kind: OPL" in p:
            body = {"key_point": {"text": "Chuck inserts with a shiny, rounded grip edge slip on the cap: change the "
                                          "full set of six, never one", "cites": [ev[1]]},
                    "photo": ph[0], "hazards": [{"kind": "cut", "text": "Sharp insert edges", "cites": [ev[1]]}],
                    "ppe": [{"text": "Cut-resistant gloves", "cites": [ev[1]]}],
                    "steps": [{"kind": "inspect", "text": "Look at the grip edge of each insert under the work light",
                               "cites": [ev[1]], "photo": ph[0]},
                              {"kind": "inspect", "text": "Worn: edge shiny and rounded. Good: sharp knurl",
                               "cites": [ev[1]]}]}
        elif "Gripper" in p:
            body = {"title": {"text": "Replace the gripper vacuum cups", "cites": [ev[0]]},
                    "ppe": [{"text": "Safety glasses", "cites": [ev[0]]}],
                    "steps": [{"kind": "hands_on", "text": "Unscrew the four cups and fit the new set",
                               "cites": [ev[1]]},
                              {"kind": "verify", "text": "Vacuum reads at least 0.6 bar on the HMI", "cites": [ev[2]]},
                              {"kind": "hands_on", "text": "Jumper the door interlock to jog the arm to the cups",
                               "cites": [ev[0]]}],
                    "cautions": [{"text": "The arm drops when the air is bled", "cites": [ev[0]]}]}
        else:
            body = {"title": {"text": "Clear a cap jam (E-415) and check the spindle", "cites": [ev[0]]},
                    "hazards": [{"kind": "electrical", "text": "480 V at the spindle drive 22F-D013N104", "cites": [ev[3]]},
                                {"kind": "pinch", "text": "Chuck closes on the cap", "cites": [ev[1]]}],
                    "ppe": [{"text": "Safety glasses", "cites": [ev[0]]}, {"text": "Cut-resistant gloves", "cites": [ev[1]]}],
                    "tools": [{"text": "5 mm hex key", "cites": [ev[1]]}, {"text": "Torque gauge", "cites": [ev[4]]}],
                    "steps": [
                        {"kind": "prepare", "text": "Stop the line at the end of the cycle and clear caps from the chute",
                         "cites": [ev[0]]},
                        {"kind": "isolate", "text": "Lock out the capper main disconnect and the air; try-start to "
                                                    "verify zero energy", "cites": [ev[0]]},
                        {"kind": "hands_on", "text": "Remove the jammed cap and replace all six chuck inserts",
                         "cites": [ev[1], ev[2]], "photo": ph[0], "caution": "Inserts are sharp"},
                        {"kind": "inspect", "text": "Check the spindle drive current limit is at its set value",
                         "cites": [ev[3]]},
                        {"kind": "restore", "text": "Refit the guard, remove your lock, restore air and power",
                         "cites": [ev[4]]},
                        {"kind": "verify", "text": "Spindle torque reads 2.3 N·m on the first ten caps",
                         "cites": [ev[4]]}],
                    "cautions": [{"text": "If torque stays above the limit after new inserts, the drive is suspect: "
                                          "call the controls technician", "cites": [ev[3]]}]}
        return LLMResponse(text=json.dumps({"sop": body}), model="demo-model", usage=Usage(800, 250))


mp = pytest.MonkeyPatch()
db = install_fake_store(mp)
inc = FakeIncidents()
repo = FakeSops(db, inc)
faults = FakeFaultCodes()
mp.setattr(store, "incidents", inc, raising=False)
mp.setattr(store, "sops", repo, raising=False)
mp.setattr(store, "problem_reports", FakeProblemReports(db), raising=False)
mp.setattr(store, "fault_codes", faults, raising=False)
c, who = make_client(routes.router)
who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use", "review:write"}))
c.app.dependency_overrides[routes.get_sop_llm] = lambda: Scripted()
s = FakeSession(TENANT_A, USER_A)
line = db.insert(s, "line", plant_id="plant-akron", name="Filler line 1")
filler = store.machines.create(s, line.id, "Filler PLC cell")
press = store.machines.create(s, line.id, "Cap press")
robot = store.machines.create(s, line.id, "Palletizing robot")
faults.add(press.id, "E-415", "Cap jam: spindle torque high")
faults.add(robot.id, "SRVO-050", "Collision detected")

jam = inc.add(s, machine_id=press.id, line_id=line.id, title="Cap press jams on E-415", fault_code="E-415",
              started_at=T0, resolved_at=T0 + timedelta(minutes=48))
e = [inc.log(jam, "observation", "Capper stopped on E-415, caps jammed in the chuck", ts=T0 + timedelta(minutes=3)),
     inc.log(jam, "check", "Chuck inserts worn: grip edge shiny and rounded", ts=T0 + timedelta(minutes=15),
             result="worked"),
     inc.log(jam, "part_used", "Chuck insert set fitted", ts=T0 + timedelta(minutes=30),
             data={"catalog": "CP-CI-200", "qty": 1}),
     inc.log(jam, "check", "Spindle drive 22F-D013N104 current limit drifting high", ts=T0 + timedelta(minutes=36),
             result="partial"),
     inc.log(jam, "check", "Torque 2.3 N·m on the first ten caps", ts=T0 + timedelta(minutes=46), result="worked")]
inc.log(jam, "photo", "Worn chuck insert next to a new one", ts=T0 + timedelta(minutes=16), data={"photo_ref": "doc:1"})
inc.log(jam, "part_used", "Spindle drive ordered, none on the shelf", ts=T0 + timedelta(minutes=40),
        data={"catalog": "22F-D013N104", "qty": 1})

cups = inc.add(s, machine_id=robot.id, line_id=line.id, title="Gripper drops cases", fault_code=None,
               started_at=T0 + timedelta(days=4), resolved_at=T0 + timedelta(days=4, minutes=30))
for t, txt, res in ((5, "Gripper drops cases at the place position", None), (15, "Cups cracked", "worked"),
                    (25, "Vacuum 0.6 bar after the change", "worked")):
    inc.log(cups, "check" if res else "observation", txt, ts=cups.started_at + timedelta(minutes=t), result=res)

sop = c.post(f"/incidents/{jam.id}/sops", json={"kind": "sop"}).json()
c.post(f"/sops/{sop['id']}/status", json={"status": "in_review"})
sop = c.post(f"/sops/{sop['id']}/status", json={"status": "approved"}).json()
opl = c.post(f"/incidents/{jam.id}/sops", json={"kind": "opl", "title": "Worn chuck inserts: what to look for"}).json()
c.post(f"/sops/{opl['id']}/status", json={"status": "in_review"})
opl = c.post(f"/sops/{opl['id']}/status", json={"status": "approved"}).json()
draft = c.post(f"/incidents/{cups.id}/sops", json={"kind": "sop"}).json()

people = {}
for name, shift, role in (("Ana Ruiz", "day", "Maintenance technician"), ("Ben Okafor", "day", "Controls technician"),
                          ("Cy Patel", "night", "Maintenance technician"), ("Dee Morgan", "night", "Operator")):
    people[name] = c.post(f"/lines/{line.id}/people", json={"name": name, "shift": shift, "role": role}).json()
p = repo.people[UUID(people["Ana Ruiz"]["id"])][1]          # Ana uses the app: the incidents she fixed are evidence
repo.people[p.id] = (TENANT_A, p.__class__(**{**p.__dict__, "user_id": UUID(USER_A)}))
c.post(f"/sops/{sop['id']}/signoffs", json={"person_id": people["Cy Patel"]["id"],
                                            "trainer_person_id": people["Ana Ruiz"]["id"],
                                            "note": "Cleared a jam on nights with Ana watching"})
key = {"press": f"machine:{press.id}", "press_e415": f"fault:{press.id}:E-415", "robot": f"machine:{robot.id}",
       "robot_srvo": f"fault:{robot.id}:SRVO-050", "filler": f"machine:{filler.id}"}
for person, k, lv in (("Ana Ruiz", "press", 3), ("Ana Ruiz", "press_e415", 3), ("Ana Ruiz", "robot", 2),
                      ("Ben Okafor", "filler", 4), ("Ben Okafor", "press", 2), ("Ben Okafor", "robot", 3),
                      ("Ben Okafor", "robot_srvo", 2), ("Cy Patel", "press", 1), ("Cy Patel", "filler", 2),
                      ("Cy Patel", "robot", 2), ("Dee Morgan", "filler", 1), ("Dee Morgan", "press", 1)):
    r = c.put(f"/lines/{line.id}/skills/levels", json={"person_id": people[person]["id"], "skill_key": key[k],
                                                        "level": lv})
    assert r.status_code == 200, r.text
matrix = c.get(f"/lines/{line.id}/skills").json()
signoffs = c.get(f"/sops/{sop['id']}/signoffs").json()["items"]

IDS = {str(line.id): "line-a1", str(press.id): "mach-press", str(robot.id): "mach-robot", str(filler.id): "mach-filler",
       str(jam.id): "inc-capjam", str(cups.id): "inc-cups", str(USER_A): "user-demo", sop["id"]: "sop-capjam",
       opl["id"]: "opl-inserts", draft["id"]: "sop-cups"}
for n, pp in people.items():
    IDS[pp["id"]] = "person-" + n.split()[0].lower()


def rid_map(obj):
    text = json.dumps(obj, default=str)
    for k, v in IDS.items():
        text = text.replace(k, v)
    return json.loads(text)


with open(OUT, "w", encoding="utf-8", newline="\n") as f:
    f.write("/* Generated by demo-data.gen.py from the real API flow (rules.sop, api.routes.sops) on synthetic data.\n"
            " * Do not edit by hand. */\n")
    f.write('import type { Matrix, Signoff, Sop } from "./types";\n\n')
    for name, obj in (("DEMO_SOP_APPROVED", sop), ("DEMO_OPL_APPROVED", opl), ("DEMO_SOP_DRAFT", draft)):
        f.write(f"export const {name}: Sop = {json.dumps(rid_map(obj), indent=1, ensure_ascii=False)};\n\n")
    f.write(f"export const DEMO_SIGNOFFS: Signoff[] = {json.dumps(rid_map(signoffs), indent=1, ensure_ascii=False)};\n\n")
    f.write(f"export const DEMO_MATRIX: Matrix = {json.dumps(rid_map(matrix), indent=1, ensure_ascii=False)};\n")
mp.undo()
print("wrote", OUT)
