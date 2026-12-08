"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/proposals/demo-data.gen.py (from the repo root).

Builds the demo line's improvement proposals for offline (mock) mode. The losses are the demo line's top losses
(apps/web/features/kpis/demo-data.ts); the money is computed by the real rules.payback, and each proposal is
shaped by the real API mapping (api.routes.proposals.proposal_out). Option text is synthetic sample data."""
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "services/api/src")
from rules.payback import Range, ValuePerMinute, calculate, default_inputs, weekly_minutes  # noqa: E402
from store.proposals import Proposal  # noqa: E402
from api.routes import proposals as r  # noqa: E402

KPI_TS = "apps/web/features/kpis/demo-data.ts"
t = open(KPI_TS, encoding="utf-8").read()
start = t.index("export const DEMO_LINE_KPIS: LineKpis = ") + len("export const DEMO_LINE_KPIS: LineKpis = ")
kpis = json.loads(t[start:t.index(";\n\nexport const DEMO_SUMMARY")])
losses = {l["key"]: l for l in kpis["top_losses"]}
DAYS = kpis["window"]["days"]

LINE = "line-a1"
IDS = {"line-a1": uuid.UUID(int=0xA1), "mach-filler": uuid.UUID(int=0xF1), "mach-press": uuid.UUID(int=0xF2)}
BACK = {str(v): k for k, v in IDS.items()}
T0 = datetime(2026, 12, 7, 8, 30, tzinfo=timezone.utc)
VALUE = ValuePerMinute(method="margin", margin_per_unit=0.35, units_per_minute=20,
                       note="Contribution margin per bottle (finance, FY26) x 20 bottles per minute (3 s ideal cycle)")


def src(id_, kind, label, detail="", href=None):
    return {"id": id_, "kind": kind, "label": label, "detail": detail, "href": href}


def loss_src(l):
    return src("loss", "loss", f"Loss data: {l['machine_name']} · {l['reason_code']} · {l['reason_text']}",
               f"{l['minutes']:g} min of unplanned stops in {l['events']} stops over {DAYS:g} days, "
               f"{l['share'] * 100:.0f}% of the line's unplanned downtime", f"/lines/{LINE}/kpis")


WO_JAM = src("wo:WO-24871", "work_order", "Work order WO-24871 (2026-10-14)",
             "Infeed guide rail bent after a fallen bottle; replaced rail and star wheel guide; 95 min down; corrective",
             "/machines/mach-filler")
WO_JAM2 = src("wo:WO-25102", "work_order", "Work order WO-25102 (2026-11-19)",
              "Bottle jam at infeed, operator cleared, guide rails re-set to 330 ml format; failure code JAM",
              "/machines/mach-filler")
MAN_JAM = src("manual:fc-e21", "manual", "Filler OEM manual.pdf p84: E-21",
              "Infeed jam: bottle fallen or guide rails set for the wrong format. Check rail gap per format table 7-2.",
              "/machines/mach-filler")
PART_EYE = src("part:42KL-D1LB-F4", "part", "Rockwell Automation 42KL-D1LB-F4 photoelectric sensor",
               "lifecycle active; 2 on the shelf", "/machines/mach-filler")
DRIFT = src("drift:infeed-speed", "drift", "Process Infeed conveyor speed: drifting",
            "Cpk 0.84; 3 SPC flags; last value 41.8 m/min", "/machines/mach-filler")
WO_CAP = src("wo:WO-25033", "work_order", "Work order WO-25033 (2026-11-08)",
             "Cap chute blocked by deformed caps; cleaned chute; 40 min down", "/machines/mach-press")
WO_TRQ = src("wo:WO-24990", "work_order", "Work order WO-24990 (2026-11-03)",
             "Cap torque fault: torque head clutch worn, replaced from stores; 2 h waiting for part", "/machines/mach-press")
PART_CLUTCH = src("part:TH-CL-38", "part", "Torque head clutch TH-CL-38", "lifecycle active; 0 on the shelf",
                  "/machines/mach-press")

P = [
    dict(loss="mach-filler|JAM", category="poka_yoke", title="Add a fallen-bottle sensor before the star wheel",
         what="Mount a photo eye at the infeed that stops the infeed conveyor when a bottle lies flat, before it "
              "reaches the star wheel. Wire it to the existing infeed stop input; no program change to the filler.",
         why="Bottle jams at the infeed are the line's biggest loss (7 stops this week). WO-24871 shows a fallen "
             "bottle bent the guide rail; the manual's E-21 names a fallen bottle as the first cause.",
         risks=["Nuisance stops from wet or reflective bottles: test the sensor on every format",
                "Needs a free input on the infeed stop circuit: check the drawings first"],
         sources=["loss", WO_JAM, MAN_JAM, PART_EYE], status="accepted", wo="PROP-0000000001",
         effort=((6, 10), (60, 90)),
         edit=dict(parts_cost=Range(low=1800, high=2600), labour_rate_per_hour=65)),
    dict(loss="mach-filler|JAM", category="fix", title="Re-set the infeed guide rails to each bottle format",
         what="Mark the rail positions for each format from the OEM table, add a go/no-go gauge at the infeed and "
              "check the gap at every format change.",
         why="WO-25102 re-set the rails to the 330 ml format after a jam; jams cluster after format changes.",
         risks=["Only helps if every shift uses the gauge"], sources=["loss", WO_JAM2, MAN_JAM],
         status="draft", effort=((2, 4), (20, 30)),
         edit=dict(parts_cost=Range(low=80, high=150), labour_rate_per_hour=65)),
    dict(loss="mach-filler|JAM", category="automation", title="Servo infeed with automatic format change",
         what="Replace the mechanical infeed screw and guide rails with a servo infeed whose format is set from the "
              "HMI recipe, so rails and timing change with the product.",
         why="Jams repeat across formats and the infeed conveyor speed is drifting (Cpk 0.84): a fixed mechanical "
             "infeed cannot hold the gap for every format.",
         risks=["12 to 16 week lead time and a planned shutdown to install",
                "Needs OEM engineering; validate with the OEM before ordering"],
         sources=["loss", DRIFT, WO_JAM], status="draft", effort=((60, 90), (960, 1440)),
         edit=dict(parts_cost=Range(low=38000, high=52000), labour_rate_per_hour=65,
                   recurring_cost_per_year=Range(low=800, high=800))),
    dict(loss="mach-press|JAM", category="pm_change", title="Clean and check the cap chute at every shift start",
         what="Add a 5-minute cap chute check to the shift start checklist: remove deformed caps, check the chute "
              "rails for wear.",
         why="Cap feeder jams happen every night shift; WO-25033 found deformed caps blocking the chute.",
         risks=["Adds 5 minutes of operator time per shift"], sources=["loss", WO_CAP], status="draft",
         effort=((1, 2), None),
         edit=dict(parts_cost=Range(low=0, high=0), labour_rate_per_hour=65,
                   recurring_cost_per_year=Range(low=4000, high=5500))),
    dict(loss="mach-press|JAM", category="redesign", title="Redesign the cap feeder chute with a reject gate",
         what="Fit a chute with an inline gate that rejects deformed caps before they reach the press.",
         why="Deformed caps cause the chute jams (WO-25033); a gate removes them before they jam.",
         risks=["Needs a mechanical design and a cap sample from each supplier"], sources=["loss", WO_CAP],
         status="rejected", reason="Cap press is replaced with the line upgrade in 2027", effort=((24, 40), (480, 480)),
         edit=dict(parts_cost=Range(low=6000, high=9000), labour_rate_per_hour=65)),
    dict(loss="mach-press|TRQ", category="spare", title="Keep a spare torque head clutch on the shelf",
         what="Stock one torque head clutch TH-CL-38 and add it to the storeroom min/max list.",
         why="WO-24990 waited 2 hours for this clutch; none is on the shelf now.",
         risks=["Check the clutch revision against the press's head before ordering"],
         sources=["loss", WO_TRQ, PART_CLUTCH], status="draft", effort=((1, 1), None), edit={}),
]

items, history, n = [], {}, 0
for spec in P:
    n += 1
    l = losses[spec["loss"]]
    machine = l["machine_id"]
    lh, dt = spec["effort"]
    inputs = default_inputs(spec["category"], loss_minutes_per_week=weekly_minutes(l["minutes"], DAYS), value=VALUE,
                            labour_hours=Range(low=lh[0], high=lh[1]) if lh else None,
                            install_downtime_minutes=Range(low=dt[0], high=dt[1]) if dt else None)
    inputs = inputs.model_copy(update=spec["edit"])
    result = calculate(inputs)
    pid = uuid.UUID(int=0x7800 + n)
    created = T0 - timedelta(days=2, minutes=n)
    sources = [loss_src(l) if s == "loss" else s for s in spec["sources"]]
    p = Proposal(
        id=pid, line_id=IDS[LINE], machine_id=IDS[machine], machine_name=l["machine_name"], loss_key=l["key"],
        loss_label=l["label"], loss_minutes=l["minutes"], loss_events=l["events"], loss_window_days=DAYS,
        horizon="short" if spec["category"] in ("fix", "spare", "pm_change", "poka_yoke") else "long",
        category=spec["category"], title=spec["title"], what=spec["what"], why=spec["why"], risks=spec["risks"],
        sources=sources, status=spec["status"], origin="ai", model="claude-sonnet-5-5",
        inputs=inputs.model_dump(mode="json"), result=result.model_dump(mode="json"),
        calculator_version=result.calculator_version, work_order_id=uuid.UUID(int=0x9900 + n) if spec.get("wo") else None,
        work_order_external_id=spec.get("wo"), created_by=None, created_at=created, updated_at=T0 - timedelta(hours=n))
    out = r.proposal_out(p).model_dump(mode="json")
    out.pop("history")
    items.append(out)
    h = [{"from_status": None, "to_status": "draft", "reason": None, "changed_by": None,
          "changed_at": created.isoformat().replace("+00:00", "Z")}]
    if spec["status"] != "draft":
        h.append({"from_status": "draft", "to_status": spec["status"], "reason": spec.get("reason"), "changed_by": None,
                  "changed_at": (T0 - timedelta(hours=n)).isoformat().replace("+00:00", "Z")})
    history[str(pid)] = h

text = json.dumps(items, indent=1, ensure_ascii=False)
for u, k in BACK.items():
    text = text.replace(u, k)
top = max((x for x in items if x["status"] in ("draft", "accepted") and x["payback"]["net_3yr"]),
          key=lambda x: x["payback"]["net_3yr"]["low"])
out = ("/** Demo improvement proposals for offline (mock) mode. GENERATED by demo-data.gen.py: the losses are the demo\n"
       " *  line's top losses, every money number comes from rules.payback, the shape from the API mapping. Option text\n"
       " *  is synthetic sample data, not plant records. Regenerate rather than edit by hand. */\n"
       "import type { Proposal, StatusChange } from \"./types\";\n\n"
       f"export const DEMO_PROPOSALS: Proposal[] = {text};\n\n"
       f"export const DEMO_HISTORY: Record<string, StatusChange[]> = {json.dumps(history, indent=1)};\n\n"
       f"export const DEMO_TOP_ID = \"{top['id']}\";\n")
open("apps/web/features/proposals/demo-data.ts", "w", encoding="utf-8", newline="\n").write(out)
for x in items:
    print(x["status"], x["title"][:40], x["payback"]["payback_months"], x["payback"]["net_3yr"])
