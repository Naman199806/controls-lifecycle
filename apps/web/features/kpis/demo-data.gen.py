"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/kpis/demo-data.gen.py (from the repo root).

Build the demo line KPI mock with the real rules engine (deterministic, synthetic data)."""
import json, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, "services/api/src")
from rules.kpi import Period, Stop, line_report, oee, oee_by, pareto, compare, KPI_SOURCE, Window
from api.routes import kpis as r

UTC = timezone.utc
END = datetime(2026, 12, 7, tzinfo=UTC)
LINE = "line-a1"
NAMES = {"mach-filler": "Filler PLC cell", "mach-press": "Cap press", "mach-robot": "Palletizing robot"}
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
    if d % 2 == 0: st("mach-press", 11, 20, 14 + d % 3 * 4, "TRQ", "Cap torque fault")
    if d % 3 == 0: st("mach-robot", 16, 5, 25 - (d % 2) * 8, "GRP", "Gripper vacuum lost")
    if d % 4 == 1: st("mach-filler", 18, 40, 22, "MAT", "Waiting for preforms")
    st("mach-press", 23, 0, 12 + d % 3 * 4, "CAPJAM", "Cap jam")
# The drift night of the shared demo story (apps/web/features/demo/line.ts DEMO_DRIFT_NIGHT_JAMS): cap torque
# runs out of spec and the capper jams twice; the palletizing robot is starved both times.
for s0, mins in ((datetime(2026, 12, 2, 1, 35, tzinfo=UTC), 35), (datetime(2026, 12, 2, 4, 50, tzinfo=UTC), 48)):
    stops.append(Stop(LINE, "mach-press", s0, s0 + timedelta(minutes=mins), False, "CAPJAM", "Cap jam", "demo"))
start = END - timedelta(days=7)
iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
capper_jams = sorted(({"start": iso(x.start), "minutes": round((x.end - x.start).total_seconds() / 60)}
  for x in stops if x.machine_id == "mach-press" and x.reason_code == "CAPJAM" and x.start >= start), key=lambda j: j["start"])
rep = line_report(periods, stops, start=start, end=END, line_id=LINE)
risk = {"mach-filler": 78, "mach-press": 41, "mach-robot": 63}
o = r._oee_out
line = {
  "line": {"id": LINE, "name": "Filler line 1"}, "window": r._w(rep.window).model_dump(mode="json"),
  "previous_window": r._w(rep.previous_window).model_dump(mode="json"),
  "current": o(rep.current, "This period").model_dump(mode="json"), "previous": o(rep.previous, "Previous period").model_dump(mode="json"),
  "change": rep.change.model_dump(mode="json"),
  "trend": [o(x).model_dump(mode="json") for x in rep.trend],
  "by_shift": [o(x, f"Shift {x.key}").model_dump(mode="json") for x in rep.by_shift],
  "by_machine": [],
  "pareto_reason": [r._loss(p, NAMES, {}).model_dump(mode="json") for p in rep.pareto_reason],
  "pareto_machine": [r._loss(p, NAMES, risk).model_dump(mode="json") for p in rep.pareto_machine],
  "top_losses": [r._loss(p, NAMES, risk).model_dump(mode="json") for p in rep.top_losses],
  "reliability": [dict(x.model_dump(mode="json"), machine_name=NAMES[x.machine_id]) for x in rep.reliability],
  "planned_downtime_minutes": rep.planned_downtime_minutes,
  "data": {"runs": len([p for p in periods if p.start >= start]), "events": len([s for s in stops if s.start >= start])},
  "source": KPI_SOURCE,
}
top = dict(line["top_losses"][0], line_id=LINE, line_name="Filler line 1")
summary = {"has_data": True, "window": line["window"], "current": line["current"], "previous": line["previous"],
  "change": line["change"], "top_loss": top,
  "lines": [{"id": LINE, "name": "Filler line 1", "href": f"/lines/{LINE}/kpis", **{k: line["current"][k] for k in ("oee","availability","performance","quality")}}],
  "source": KPI_SOURCE}
out = ("/** Demo line KPIs for offline (mock) mode. GENERATED from rules.kpi with synthetic shifts and stops for\n"
       " *  \"Filler line 1\" (14 days, 3 shifts a day); regenerate with demo-data.gen.py rather than edit by hand. Sample data, not plant records. */\n"
       "import type { KpiSummary, LineKpis } from \"./types\";\n\n"
       f"export const DEMO_LINE_ID = \"{LINE}\";\n\n"
       f"export const DEMO_LINE_KPIS: LineKpis = {json.dumps(line, indent=1)};\n\n"
       f"export const DEMO_SUMMARY: KpiSummary = {json.dumps(summary, indent=1)};\n\n"
       "/** The capper's \"Cap jam\" stops in this window (UTC), so the shared demo story (features/demo) lines up with them. */\n"
       f"export const DEMO_CAPPER_JAMS: {{ start: string; minutes: number }}[] = {json.dumps(capper_jams, indent=1)};\n")
open("apps/web/features/kpis/demo-data.ts", "w", encoding="utf-8", newline="\n").write(out)
c = rep.current
print(round(c.oee,3), round(c.availability,3), round(c.performance,3), round(c.quality,3), rep.change.oee_points, [ (p.label,p.minutes) for p in rep.top_losses])
