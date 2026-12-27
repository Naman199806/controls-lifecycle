"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/line-sim/demo-data.gen.py (from the repo root).

Builds the demo line's simulation model, its calibration and what-if runs for offline (mock) mode with the real
engine (rules.line_sim) and the real API mapping (api.routes.line_sim). The production and stop data are the
same synthetic story as apps/web/features/kpis/demo-data.gen.py (two weeks, three shifts); the what-ifs are the
demo proposals of apps/web/features/proposals/demo-data.ts. Synthetic sample data, not plant records."""
import json
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "services/api/src")
from rules.kpi import Period, Stop  # noqa: E402
from rules.line_sim import Change, build_model, calibrate, compare, model_version  # noqa: E402
from api.routes import line_sim as r  # noqa: E402

UTC = timezone.utc
END = datetime(2026, 12, 7, tzinfo=UTC)
LINE = "line-a1"
MACHINES = [("mach-filler", "Filler PLC cell"), ("mach-press", "Cap press"), ("mach-robot", "Palletizing robot")]
T0 = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)

# ---- the KPI demo's synthetic data (same formulas as features/kpis/demo-data.gen.py) ----
periods, stops = [], []
for d in range(14):
    day = END - timedelta(days=14 - d)
    for i, (label, h) in enumerate((("A", 6), ("B", 14), ("C", 22))):
        start = day + timedelta(hours=h)
        good = 7900 - (d % 5) * 120 - i * 260 + (300 if d >= 7 else 0)
        scrap = 90 + ((d * 7 + i * 3) % 11) * 12
        periods.append(Period(LINE, None, label, start, start + timedelta(hours=8), good, scrap, 3.0, f"demo row {d}{label}"))

    def st(mid, h, m, mins, code, text, planned=False):
        s0 = day + timedelta(hours=h, minutes=m)
        stops.append(Stop(LINE, mid, s0, s0 + timedelta(minutes=mins), planned, code, text, "demo"))
    st("mach-filler", 7, 10, 18 + (d % 4) * 6 - (6 if d >= 7 else 0), "JAM", "Bottle jam at infeed")
    st("mach-filler", 9, 0, 30, "CIP", "Clean in place", planned=True)
    if d % 2 == 0:
        st("mach-press", 11, 20, 14 + d % 3 * 4, "TRQ", "Cap torque fault")
    if d % 3 == 0:
        st("mach-robot", 16, 5, 25 - (d % 2) * 8, "GRP", "Gripper vacuum lost")
    if d % 4 == 1:
        st("mach-filler", 18, 40, 22, "MAT", "Waiting for preforms")
    st("mach-press", 23, 0, 12 + d % 3 * 4, "CAPJAM", "Cap jam")
for s0, mins in ((datetime(2026, 12, 2, 1, 35, tzinfo=UTC), 35), (datetime(2026, 12, 2, 4, 50, tzinfo=UTC), 48)):
    stops.append(Stop(LINE, "mach-press", s0, s0 + timedelta(minutes=mins), False, "CAPJAM", "Cap jam", "demo"))

# ---- model: built from 14 days, the engineer enters the buffers ----
model = build_model(MACHINES, periods, stops, start=END - timedelta(days=14), end=END, line_id=LINE,
                    name="Filler line 1")
model = model.model_copy(update={"buffers": [400, 1200],
                                 "missing": [x for x in model.missing if "buffer" not in x.lower()]})
mv = model_version(model)
cal = calibrate(model, replications=10, seed=1)


@dataclass(frozen=True)
class Stored:
    id: uuid.UUID
    line_id: str
    model: dict
    version: int
    model_version: str
    calibration: dict
    calibration_status: str
    updated_by: None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Run:
    id: uuid.UUID
    line_id: str
    kind: str
    proposal_id: object
    label: object
    seed: int
    replications: int
    horizon_minutes: float
    engine_version: str
    model_version: str
    line_model_version: int
    inputs: dict
    outputs: dict
    summary: str
    created_by: None
    created_at: datetime


LINE_UUID = uuid.UUID(int=0xA1)
stored = Stored(uuid.UUID(int=0x102), LINE_UUID, model.model_dump(mode="json"), 2, mv, cal.model_dump(mode="json"),
                cal.status, None, T0, T0)
model_out = r._model_out(LINE_UUID, stored).model_dump(mode="json")
model_out["line_id"] = LINE

props = open("apps/web/features/proposals/demo-data.ts", encoding="utf-8").read()
start = props.index("export const DEMO_PROPOSALS: Proposal[] = ") + len("export const DEMO_PROPOSALS: Proposal[] = ")
proposals = json.loads(props[start:props.index(";\n", start)])

runs = [Run(uuid.UUID(int=0x10200), LINE_UUID, "calibration", None, "Calibration", cal.seed, cal.replications,
            cal.horizon_minutes, cal.engine_version, cal.model_version, 2,
            {"model": stored.model, "changes": [], "tolerance_points": cal.tolerance_points},
            cal.model_dump(mode="json"), cal.message, None, T0 + timedelta(minutes=2))]


class P:  # what changes_for_proposal reads
    def __init__(self, d):
        self.machine_id = d["loss"]["machine_id"]
        self.loss_key = d["loss"]["key"]
        self.inputs = d["inputs"]
        self.title = d["title"]


seen = set()
for i, p in enumerate(proposals):
    if p["loss"]["machine_id"] is None or p["loss"]["key"] in seen:
        continue
    seen.add(p["loss"]["key"])
    try:
        changes = r.changes_for_proposal(P(p), model)
    except Exception:  # noqa: BLE001 - a loss the model does not have: no demo run for it
        continue
    res = compare(model, changes, horizon_minutes=model.planned_minutes_per_week, replications=30, seed=1)
    runs.append(Run(uuid.UUID(int=0x10201 + i), LINE_UUID, "what_if", p["id"], p["title"], 1, 30,
                    model.planned_minutes_per_week, res.engine_version, res.baseline.model_version, 2,
                    {"model": stored.model, "changes": [c.model_dump(mode="json") for c in changes],
                     "calibration_status": cal.status}, res.model_dump(mode="json"), res.summary, None,
                    T0 + timedelta(minutes=10 + i)))

# An engineer's own what-if: a bigger accumulation table before the robot and a faster capper cycle.
own = [Change(kind="buffer", buffer_index=1, capacity=3000, label="Accumulation table before the robot: 3000 bottles"),
       Change(kind="cycle", station="mach-press", cycle_seconds=round(model.stations[1].cycle_seconds * 0.9, 3),
              label="Cap press 10% faster (new torque heads)")]
res = compare(model, own, horizon_minutes=model.planned_minutes_per_week, replications=30, seed=1)
runs.append(Run(uuid.UUID(int=0x10299), LINE_UUID, "what_if", None, "Accumulation table + faster capper", 1, 30,
                model.planned_minutes_per_week, res.engine_version, res.baseline.model_version, 2,
                {"model": stored.model, "changes": [c.model_dump(mode="json") for c in own],
                 "calibration_status": cal.status}, res.model_dump(mode="json"), res.summary, None,
                T0 + timedelta(minutes=40)))

out = [r.run_out(x).model_dump(mode="json") for x in reversed(runs)]          # newest first, like the API
for x in out:
    x["line_id"] = LINE

ts = f'''/** Demo line simulation for offline (mock) mode. GENERATED by demo-data.gen.py with the real engine
 *  (rules.line_sim) and the API mapping: the model comes from the KPI demo's synthetic production and stop
 *  data, the what-ifs from the demo proposals. Synthetic sample data, not plant records. Regenerate rather than
 *  edit by hand. */
import type {{ LineModelOut, SimRun }} from "./types";

export const DEMO_SIM_MODEL: LineModelOut = {json.dumps(model_out, indent=1)};

export const DEMO_SIM_RUNS: SimRun[] = {json.dumps(out, indent=1)};
'''
open("apps/web/features/line-sim/demo-data.ts", "w", encoding="utf-8", newline="\n").write(ts)
print("model", mv, "calibration", cal.status, cal.deviation_points, "runs", len(out))
for x in out:
    if x["result"]:
        print(x["label"], x["result"]["summary"])

# ---- brief 347: sample tries, one per machine, stop and plain choice, made by the route's own function ----
tries = []
for i, st_ in enumerate(model.stations):
    for md in st_.stops[:2]:
        for kind in ("fewer_stops", "shorter_stop", "more_buffer"):
            if kind == "more_buffer" and i >= len(model.buffers):
                continue
            a, _, _ = r.answer_try(model, r.Ask(kind=kind, station=st_.key, reason=md.reason_code), periods, stops,
                                   saved_version=2, calibration=cal)
            d = a.model_dump(mode="json")
            d["run_id"] = f"try-{len(tries) + 1}" if d["ready"] else None
            tries.append(d)
with open("apps/web/features/line-sim/try-demo.ts", "w", encoding="utf-8", newline="\n") as f:
    f.write("/** Sample tries for offline mode. GENERATED by demo-data.gen.py with the real engine. Synthetic sample\n"
            " *  data, not plant records. */\n"
            'import type { TryOut } from "./try-types";\n\n'
            f"export const DEMO_TRIES: TryOut[] = {json.dumps(tries, indent=1)};\n")
for a in tries:
    e = a["estimate"]
    print(a["station_name"], a["reason"], a["kind"], e and (e["oee_points"], e["verdict"]), a["holds_next"],
          [n["code"] for n in a["missing"]])
