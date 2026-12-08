import { test } from "node:test";
import assert from "node:assert/strict";
import { hasOwnScore, MOCK_KEY_PARTS, mockEquipmentRisk, ownLifecycle } from "./machine-risk";
import type { Machine } from "../../lib/types";

const machine = (o: Partial<Machine> = {}): Machine => ({
  id: "m1", line_id: "l1", name: "Main air compressor", criticality: 3, downtime_cost_per_hour: null,
  category: "compressor", oem: "Atlas Copco", model: "GA37", ...o,
});

test("which machines get their own score: a model, or a category other than PLC cell / other", () => {
  assert.equal(hasOwnScore(machine()), true);
  assert.equal(hasOwnScore(machine({ model: null, category: "cnc_machine" })), true);
  assert.equal(hasOwnScore(machine({ model: null, category: "plc_cell" })), false);
  assert.equal(hasOwnScore(machine({ model: null, category: "other" })), false);
  assert.equal(hasOwnScore(machine({ model: "Modulfill", category: "plc_cell" })), true);
  assert.equal(hasOwnScore(machine({ model: " ", category: undefined })), false);
});

test("mock score: factors sum to the score and follow the default weights", () => {
  // GA37 sample: active mature (10) + key parts: filter active on shelf (0), separator discontinued none (10),
  // valve end of life none (10) + 3 failures (10) + 15 h failure downtime (5) = 45
  const r = mockEquipmentRisk(machine())!;
  assert.equal(r.lifecycle_status, "active_mature");
  const f = Object.fromEntries(r.factors.map((x) => [x.name, x.points]));
  assert.equal(f.lifecycle, 10);
  assert.equal(f.key_parts, 20);
  assert.equal(f.failure_frequency, 10);
  assert.equal(f.failure_downtime, 5);
  assert.equal(r.score, 45);
  assert.equal(r.band, "medium");
  assert.equal(r.failures, 3);
  assert.equal(r.factors.reduce((s, x) => s + x.points, 0), r.score);
  assert.equal(r.key_parts?.length, MOCK_KEY_PARTS["GA37"].length);
});

test("mock score: criticality multiplies and downtime adds", () => {
  const hi = mockEquipmentRisk(machine({ criticality: 5, downtime_cost_per_hour: 60000 }))!;
  // (45 + 10) x 1.4 = 77
  assert.equal(hi.score, 77);
  assert.equal(hi.band, "critical");
  const crit = hi.factors.find((x) => x.name === "criticality")!;
  assert.equal(crit.points, 22);
  const unknown = mockEquipmentRisk(machine({ model: null, category: "servo_press", criticality: 3 }))!;
  assert.equal(unknown.lifecycle_status, "unknown");
  assert.equal(unknown.score, 15);
  assert.match(unknown.factors[0].reason, /not known/);
});

test("mock score: none for a PLC cell, deterministic otherwise", () => {
  assert.equal(mockEquipmentRisk(machine({ model: null, category: "plc_cell" })), null);
  assert.deepEqual(mockEquipmentRisk(machine()), mockEquipmentRisk(machine()));
});

test("own lifecycle reads the saved score first, then nothing", () => {
  const saved = mockEquipmentRisk(machine())!;
  assert.equal(ownLifecycle(saved), "active_mature");
  assert.equal(ownLifecycle(null), "unknown");
  assert.equal(ownLifecycle({ ...saved, lifecycle_status: "weird" }), "unknown");
});
