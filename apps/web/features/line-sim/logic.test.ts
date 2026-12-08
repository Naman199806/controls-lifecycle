import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_SIM_MODEL, DEMO_SIM_RUNS } from "./demo-data";
import {
  calibrationTone, changeText, emptyForm, formToChange, headline, minutesRange, modelProblems, moveStation, oeeAxis,
  pct, rangePositions, rangeText, runTitle, signed, stationBars,
} from "./logic";
import type { LineModel, Stat } from "./types";

const model: LineModel = DEMO_SIM_MODEL.model;
const stat = (p10: number, p50: number, p90: number): Stat => ({ p10, p50, p90, mean: p50 });

test("numbers read plainly", () => {
  assert.equal(pct(0.8213), "82.1%");
  assert.equal(pct(null), "n/a");
  assert.equal(signed(1.24), "+1.2");
  assert.equal(signed(-0.04), "0.0");
  assert.equal(signed(-0.5), "-0.5");
  assert.equal(rangeText(stat(0.2, 0.6, 1.1), 1, " pts"), "+0.2 to +1.1 pts");
  assert.equal(rangeText(stat(0, 0, 0)), "0.0");
  assert.equal(minutesRange(stat(-3, 20, 41.6)), "0 to 42 min");
});

test("calibration status has a tone and is never colour alone", () => {
  assert.equal(calibrationTone("calibrated"), "success");
  assert.equal(calibrationTone("not_calibrated"), "danger");
  assert.equal(calibrationTone(null), "neutral");
});

test("form to change: each kind, and what it refuses", () => {
  const f = emptyForm(model);
  const filler = model.stations[0].key;
  assert.deepEqual(formToChange({ ...f, station: filler, reason: "JAM", percent: "60" }, model),
    { kind: "reduce_stop", station: filler, reason_code: "JAM", reduction: 0.6, target: "frequency" });
  assert.equal(formToChange({ ...f, percent: "140" }, model), "Reduction must be 0 to 100%");
  assert.deepEqual(formToChange({ ...f, kind: "cycle", cycle: "2.8" }, model),
    { kind: "cycle", station: filler, cycle_seconds: 2.8 });
  assert.equal(formToChange({ ...f, kind: "cycle", cycle: "0" }, model), "Cycle time must be above 0 s");
  assert.deepEqual(formToChange({ ...f, kind: "buffer", bufferIndex: "1", capacity: "3000" }, model),
    { kind: "buffer", buffer_index: 1, capacity: 3000 });
  assert.equal(formToChange({ ...f, kind: "buffer", bufferIndex: "7", capacity: "5" }, model), "Pick a buffer");
  assert.deepEqual(formToChange({ ...f, kind: "add_machine", count: "1" }, model),
    { kind: "add_machine", station: filler, count: 1 });
  assert.deepEqual(formToChange({ ...f, kind: "scrap", scrapPercent: "0.5" }, model),
    { kind: "scrap", station: filler, scrap_rate: 0.005 });
  assert.equal(formToChange({ ...f, station: "nope" }, model), "Pick a station");
});

test("change text names stations and buffers", () => {
  const filler = model.stations[0];
  assert.equal(changeText({ kind: "reduce_stop", station: filler.key, reason_code: "JAM", reduction: 0.6 }, model),
    `${filler.name}: 60% fewer JAM stops`);
  assert.equal(changeText({ kind: "buffer", buffer_index: 0, capacity: 800 }, model),
    `Buffer ${model.stations[0].name} → ${model.stations[1].name}: 800 parts`);
  assert.equal(changeText({ kind: "add_machine", station: filler.key, label: "Second filler" }, model), "Second filler");
});

test("model checks and reordering", () => {
  assert.deepEqual(modelProblems(model), []);
  const bad = { ...model, buffers: [1.5], stations: model.stations.map((s, i) => i ? s : { ...s, cycle_seconds: 0 }) };
  const probs = modelProblems(bad);
  assert.ok(probs.some((p) => p.includes("One buffer size")));
  assert.ok(probs.some((p) => p.includes("cycle time")));
  const moved = moveStation(model, 0, 1);
  assert.equal(moved.stations[0].key, model.stations[1].key);
  assert.deepEqual(moved.buffers, model.buffers);
  assert.equal(moveStation(model, 0, -1), model);
});

test("station bars and range positions stay inside the track", () => {
  const run = DEMO_SIM_RUNS.find((r) => r.kind === "what_if")!;
  const res = run.result!;
  const bars = stationBars(res.scenario.stations, res.scenario.bottleneck.key);
  assert.equal(bars.length, model.stations.length);
  assert.equal(bars.filter((b) => b.bottleneck).length, 1);
  for (const b of bars) {
    const total = b.working + b.down + b.starved + b.blocked;
    assert.ok(Math.abs(total - 1) < 1e-6, `${b.name} sums to ${total}`);
  }
  const [lo, hi] = oeeAxis(res.baseline.oee, res.scenario.oee);
  assert.ok(lo <= res.baseline.oee.p10 && hi >= res.scenario.oee.p90);
  const pos = rangePositions(res.scenario.oee, lo, hi);
  assert.ok(pos.left <= pos.mid && pos.mid <= pos.right && pos.left >= 0 && pos.right <= 100);
  assert.deepEqual(rangePositions(stat(5, 5, 5), 0, 0), { left: 100, mid: 100, right: 100 });
});

test("demo runs: newest first, calibration kept, headline from outputs", () => {
  assert.equal(DEMO_SIM_RUNS.at(-1)!.kind, "calibration");
  assert.equal(runTitle(DEMO_SIM_RUNS.at(-1)!), "Calibration");
  assert.equal(DEMO_SIM_MODEL.calibration_status, "calibrated");
  const r = DEMO_SIM_RUNS[0];
  assert.match(headline(r)!, /^OEE \d+\.\d% → \d+\.\d%$/);
  assert.ok(DEMO_SIM_RUNS.some((x) => x.proposal_id), "a demo proposal was simulated");
});
