import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DEMO_DRIFT, DEMO_DRIFT_NIGHT_JAMS, DEMO_FAULT, DEMO_FIX_PART, DEMO_LAST_TIME, DEMO_LINE, DEMO_MACHINES, DEMO_PLANT,
  DEMO_ROBOT_STARVED, DEMO_TOP_LOSS, driftSampleTime,
} from "./line";
import { seedDb } from "../plants/mock-db";
import { DEMO_CAPPER_JAMS, DEMO_LINE_ID, DEMO_LINE_KPIS, DEMO_SUMMARY } from "../kpis/demo-data";
import { MOCK_LIBRARY, mockAnswer } from "../troubleshoot/mock";
import { mockProcess, seedProcessDb } from "../process/mock";
import { SAMPLE_ROBOT } from "../robots/mock";
import { seedRecommendations } from "../spares/mock";

const ms = (iso: string) => Date.parse(iso);
const inWindow = (iso: string) => ms(iso) >= ms(DEMO_LINE_KPIS.window.start) && ms(iso) < ms(DEMO_LINE_KPIS.window.end);

test("plant, line and machine names match the plant mock", () => {
  const db = seedDb();
  assert.equal(db.plants.find((p) => p.id === DEMO_PLANT.id)?.name, DEMO_PLANT.name);
  assert.equal(db.lines.find((l) => l.id === DEMO_LINE.id)?.name, DEMO_LINE.name);
  for (const m of Object.values(DEMO_MACHINES)) {
    const found = db.machines.find((x) => x.id === m.id);
    assert.equal(found?.name, m.name, m.id);
    assert.equal(found?.line_id, DEMO_LINE.id, m.id);
  }
});

test("KPIs: cap jam on the capper is the line's top loss, and the KPI mock has the drift-night jams", () => {
  assert.equal(DEMO_LINE_ID, DEMO_LINE.id);
  assert.equal(DEMO_LINE_KPIS.line.name, DEMO_LINE.name);
  const top = DEMO_LINE_KPIS.top_losses[0];
  assert.equal(top.machine_id, DEMO_TOP_LOSS.machineId);
  assert.equal(top.machine_name, DEMO_MACHINES.capper.name);
  assert.equal(top.reason_code, DEMO_TOP_LOSS.reasonCode);
  assert.equal(top.reason_text, DEMO_TOP_LOSS.reasonText);
  assert.equal(DEMO_LINE_KPIS.pareto_reason[0].reason_code, DEMO_TOP_LOSS.reasonCode);
  assert.equal(DEMO_SUMMARY.top_loss?.machine_id, DEMO_TOP_LOSS.machineId);
  for (const j of DEMO_DRIFT_NIGHT_JAMS) {
    assert.ok(DEMO_CAPPER_JAMS.some((s) => s.start === j.start && s.minutes === j.minutes), `KPI mock lacks jam at ${j.start}`);
  }
  assert.ok(DEMO_CAPPER_JAMS.every((s) => inWindow(s.start)));
});

test("process: cap torque drifts (Nelson rule cited) before it leaves spec, and leaves spec before the first jam", () => {
  const db = seedProcessDb();
  const p = mockProcess.list(db, DEMO_MACHINES.capper.id).find((x) => x.id === DEMO_DRIFT.parameterId)!;
  assert.equal(p.name, DEMO_DRIFT.name);
  assert.equal(p.unit, DEMO_DRIFT.unit);
  assert.equal(p.status, "out_of_spec");
  assert.equal(p.first_ts, driftSampleTime(0));
  assert.equal(p.last_ts, driftSampleTime(DEMO_DRIFT.samples - 1));
  const chart = mockProcess.chart(db, p.id);
  const flag = chart.flags[0];
  assert.match(flag.source, /Nelson/);
  assert.ok(ms(flag.start_ts) >= ms(driftSampleTime(DEMO_DRIFT.driftFrom - 6)), "no flags before the drift");
  const breach = chart.spec_events[0];
  assert.equal(breach.kind, "above_usl");
  assert.ok(flag.start_ts < breach.start_ts, "SPC warns before the spec breaks");
  assert.ok(ms(breach.start_ts) < ms(DEMO_DRIFT_NIGHT_JAMS[0].start), "torque out of spec before the first jam");
  for (const j of DEMO_DRIFT_NIGHT_JAMS) assert.ok(ms(j.start) <= ms(p.last_ts!), "jams fall inside the samples");
});

test("troubleshoot: the jam fault cites its manual page, last time and the fix part", () => {
  const f = MOCK_LIBRARY.find((x) => x.code === DEMO_FAULT.code)!;
  assert.equal(f.page, DEMO_FAULT.page);
  const a = mockAnswer(DEMO_MACHINES.capper.id, DEMO_FAULT.code, "");
  assert.ok(!a.refused && !a.not_covered);
  assert.ok(a.citations.some((c) => c.kind === "fault_code" && c.page === DEMO_FAULT.page));
  assert.ok(a.citations.some((c) => c.kind === "manual" && c.page === DEMO_FAULT.fixPage));
  assert.equal(a.last_time[0].work_order, DEMO_LAST_TIME.workOrder);
  assert.equal(a.last_time[0].failure_code, DEMO_FAULT.code);
  assert.ok(ms(a.last_time[0].opened_at!) < ms(DEMO_LINE_KPIS.window.start), "last time is before this week");
  assert.equal(a.parts[0].catalog_number, DEMO_FIX_PART.catalogNumber);
  assert.equal(a.parts[0].qty_on_shelf, DEMO_FIX_PART.qtyOnShelf);
  assert.equal(a.safety[0].key, "loto");
  assert.match(a.label, /person decides/);
});

test("spares: the fix part has the same lifecycle and shelf count on the spares page", () => {
  const row = seedRecommendations().items.find((r) => r.catalog_number === DEMO_FIX_PART.catalogNumber)!;
  assert.ok(row, "fix part is on the spares list");
  assert.equal(row.on_shelf, DEMO_FIX_PART.qtyOnShelf);
  assert.equal(row.lifecycle_status, DEMO_FIX_PART.lifecycleStatus);
  assert.equal(row.vendor, DEMO_FIX_PART.manufacturer);
  assert.equal(row.description, DEMO_FIX_PART.description);
  assert.ok(row.shortfall > 0);
});

test("robots: the palletizer's starved alarms line up with the capper jams", () => {
  for (const s of DEMO_ROBOT_STARVED) {
    const alarm = SAMPLE_ROBOT.last_alarms.find((a) => a.occurred_at === s.occurred_at);
    assert.ok(alarm, `robot alarm at ${s.occurred_at}`);
    const jam = DEMO_CAPPER_JAMS.find((j) => ms(s.occurred_at) >= ms(j.start) && ms(s.occurred_at) <= ms(j.start) + j.minutes * 60_000);
    assert.ok(jam, `alarm ${s.occurred_at} falls inside a capper jam`);
  }
  assert.ok(SAMPLE_ROBOT.last_alarms.every((a) => inWindow(a.occurred_at!)), "robot alarms are in the KPI week");
  assert.equal(SAMPLE_ROBOT.controllers[0].vendor, "FANUC");
});
