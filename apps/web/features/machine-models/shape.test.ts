import assert from "node:assert/strict";
import { test } from "node:test";
import { SHAPE_LABELS, SHAPES, shapeDrawn, suggestShape } from "./shape";
import { createMockShapes } from "./shape-mock";

test("there are about 15 shapes, each with a name, and a plain block to choose", () => {
  assert.equal(SHAPES.length, 15);
  for (const s of SHAPES) assert.ok(SHAPE_LABELS[s], s);
  assert.equal(SHAPE_LABELS.block, "Plain block");
});

test("the name suggests the shape", () => {
  const cases: [string, string][] = [
    ["Filler 1", "filler"], ["Bottle capper", "press"], ["Stamping press", "press"], ["Label applicator 2", "labeller"],
    ["Date coder 1", "labeller"], ["Robot cell 4", "robot"], ["CNC lathe 2", "cnc"], ["Shrink tunnel", "oven"],
    ["Cure oven", "oven"], ["Buffer tank", "tank"], ["Mixer", "tank"], ["Air conveyor", "conveyor"],
    ["Infeed table", "table"], ["Accumulation table", "table"], ["Fill level check", "gate"], ["Reject gate 3", "gate"],
    ["Checkweigher", "gate"], ["Label check", "gate"], ["Vision system", "gate"], ["Case packer 1", "case_packer"],
    ["Case erector", "case_packer"], ["Palletizer 1", "palletizer"], ["Depalletiser", "palletizer"],
    ["Pallet wrapper", "wrapper"], ["Pallet labeler", "labeller"], ["MCC cabinet", "cabinet"],
    // The machine's own job comes before the controls bolted to it.
    ["Filler PLC cell", "filler"], ["Press line PLC", "press"],
  ];
  for (const [name, shape] of cases) assert.equal(suggestShape(name, null), shape, name);
});

test("the type decides when the name says nothing; unknown stays a plain block", () => {
  assert.equal(suggestShape("Station 4", "robot_cell"), "robot");
  assert.equal(suggestShape("M-12", "cnc_machine"), "cnc");
  assert.equal(suggestShape("M-13", "servo_press"), "press");
  assert.equal(suggestShape("M-14", "plc_cell"), "cabinet");
  assert.equal(suggestShape("M-15", "conveyor"), "conveyor");
  assert.equal(suggestShape("M-16", "compressor"), "generic");
  assert.equal(suggestShape("M-17", "other"), null);
  assert.equal(suggestShape("Sample machine 3", null), null);
  // Not fooled by a word inside another word.
  assert.equal(suggestShape("Air compressor", "compressor"), "generic");
  assert.equal(suggestShape("Recapture unit", null), null);
});

test("a person's choice wins over the rule, including a plain block", () => {
  assert.equal(shapeDrawn("Filler 1", null, "tank"), "tank");
  assert.equal(shapeDrawn("Filler 1", null, "block"), null);
  assert.equal(shapeDrawn("Filler 1", null, null), "filler");
});

test("sample data: a choice is kept with who and when, and going back to the suggestion keeps the record", async () => {
  const mock = createMockShapes(() => Date.parse("2026-12-20T10:00:00Z"));
  const [before] = await mock.list(["mach-press"]);
  assert.deepEqual([before.machine_id, before.shape, before.set_at], ["mach-press", null, null]);
  await mock.set("mach-press", "cnc");
  const [after] = await mock.list(["mach-press"]);
  assert.deepEqual([after.shape, after.set_by_name, after.set_at], ["cnc", "Sample user", "2026-12-20T10:00:00.000Z"]);
  await mock.set("mach-press", null);
  const [back] = await mock.list(["mach-press"]);
  assert.deepEqual([back.shape, back.set_by_name], [null, "Sample user"]);
});

test("sample data: the made-up lines of many machines are given every shape, so the offline view looks like a line", async () => {
  const rows = await createMockShapes().list(Array.from({ length: 30 }, (_, i) => `sample-${i + 1}`));
  assert.deepEqual(new Set(rows.map((r) => r.shape)), new Set([...SHAPES, "block"]));
});
