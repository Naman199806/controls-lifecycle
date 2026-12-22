import assert from "node:assert/strict";
import { test } from "node:test";
import { bounds, moveItem } from "./logic";
import { mockLayouts, sampleDrawing, sampleIssues } from "./mock";

const machines = [{ id: "m1", name: "Filler" }, { id: "m2", name: "Capper" }];

test("the sample drawing has the line's machines, belts and links, and passes its own checks", () => {
  const d = sampleDrawing(machines);
  assert.deepEqual(d.items.filter((i) => i.kind === "machine").map((i) => i.machine_id), ["m1", "m2"]);
  assert.equal(d.links.length, 1);
  assert.equal(d.items.filter((i) => i.kind === "conveyor").length, 1);
  assert.deepEqual(sampleIssues(d), []);
});

test("overlapping machines are an issue", () => {
  const d = sampleDrawing(machines);
  const [a, b] = d.items.filter((i) => i.kind === "machine");
  const on = moveItem(d, b.id, bounds(a.footprint).x - bounds(b.footprint).x, 0, 0);
  assert.equal(sampleIssues(on)[0].code, "overlap");
  const out = { ...d, width_mm: 3000 };
  assert.ok(sampleIssues(out).some((i) => i.code === "out_of_bounds"));
});

test("versions: save a draft, publish it, restore the first", () => {
  assert.equal(mockLayouts.versions("line-x", machines).length, 1);
  const draft = mockLayouts.save("line-x", { ...sampleDrawing(machines), note: "moved" });
  assert.deepEqual([draft.layout.version, draft.layout.status, draft.layout.current], [2, "draft", false]);
  assert.equal(mockLayouts.publish("line-x", 2).current, true);
  const back = mockLayouts.restore("line-x", 1);
  assert.deepEqual([back.layout.version, back.layout.restored_from, back.layout.status], [3, 1, "draft"]);
  assert.equal(mockLayouts.get("line-x", 2).layout.current, true);
  assert.throws(() => mockLayouts.get("line-x", 9), /not found/);
  assert.deepEqual(mockLayouts.versions("line-empty", []), []);
});

test("sample data refuses a save over a draft that moved on, like the server", () => {
  const line = "clash-line";
  const d = sampleDrawing([{ id: "m1", name: "Filler" }]);
  const v1 = mockLayouts.save(line, d, { version: 0, revision: 0 });
  assert.equal(v1.layout.revision, 1);
  assert.throws(() => mockLayouts.save(line, d, { version: 0, revision: 0 }), { code: "STORE_DRAFT_CHANGED" });
  assert.equal(mockLayouts.update(line, 1, d, 1).layout.revision, 2);
  assert.throws(() => mockLayouts.update(line, 1, d, 1), { code: "STORE_DRAFT_CHANGED" });
});
