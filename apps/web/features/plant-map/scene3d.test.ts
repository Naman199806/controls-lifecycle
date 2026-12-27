import { test } from "node:test";
import assert from "node:assert/strict";
import { bigSampleMap } from "./mock";
import { plantScene } from "./scene3d";

test("ten lines and 600 machines: every line has its place and its own machines, none overlapping", () => {
  const scene = plantScene(bigSampleMap(600));
  assert.equal(scene.lines.length, 10);
  assert.equal(scene.lines.reduce((n, l) => n + l.machines.length, 0), 600);
  assert.ok(scene.planned);
  for (const line of scene.lines) {
    for (const m of line.machines) {
      assert.ok(m.x >= line.x - line.w / 2 - 0.01 && m.x <= line.x + line.w / 2 + 0.01, "a machine stays on its line");
      assert.ok(m.z >= line.z - line.d / 2 - 0.01 && m.z <= line.z + line.d / 2 + 0.01);
    }
  }
  for (const a of scene.lines) {
    for (const b of scene.lines) {
      if (a !== b) assert.ok(Math.abs(a.x - b.x) >= (a.w + b.w) / 2 - 0.01 || Math.abs(a.z - b.z) >= (a.d + b.d) / 2 - 0.01, `${a.name} on ${b.name}`);
    }
  }
});

test("without a plan, or for a line that is not on it, lines stand side by side and the page says so", () => {
  const map = bigSampleMap(120);
  const bare = plantScene({ ...map, plan: null, lines: map.lines.map((l) => ({ ...l, footprint: null })) });
  assert.equal(bare.planned, false);
  assert.equal(bare.lines.length, 2);
  assert.ok(bare.width > 0 && bare.depth > 0);
  const some = plantScene({ ...map, lines: map.lines.map((l, i) => (i ? { ...l, footprint: null } : l)) });
  assert.equal(some.planned, false);
  assert.ok(some.lines[1].z > some.lines[0].z + some.lines[0].d / 2, "the line with no place is set below the plan");
});

test("a line with no published drawing is an empty plate, never made-up machines", () => {
  const map = bigSampleMap(60);
  assert.deepEqual(plantScene({ ...map, lines: [{ ...map.lines[0], drawing: null }] }).lines[0].machines, []);
});
