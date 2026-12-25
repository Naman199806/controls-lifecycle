import assert from "node:assert/strict";
import { test } from "node:test";
import { dragTo, lineUps, type Box } from "./guides";

const floor = { w: 30_000, d: 12_000 };
const box = (x: number, y: number, w = 2000, d = 2000): Box => ({ x, y, w, d });
const opts = { grid: 500, within: 100, guides: true, floor };

test("an edge or centre near a neighbour's snaps to it, and guides win over the grid", () => {
  const got = dragTo(box(2000, 2000), [box(8030, 2040)], 5980, 20, opts);
  assert.deepEqual([2000 + got.dx, 2000 + got.dy], [8030, 2040]);
  assert.ok(got.lines.some((l) => l.axis === "x" && l.at === 8030) && got.lines.some((l) => l.axis === "y" && l.at === 2040));
});

test("with nothing near, or guides off, the corner lands on the grid", () => {
  const far = dragTo(box(2000, 2000), [box(20_000, 8000)], 1130, 760, opts);
  assert.deepEqual([far.dx, far.dy, far.lines.length], [1000, 1000, 0]);
  const off = dragTo(box(2000, 2000), [box(8030, 2040)], 5980, 20, { ...opts, guides: false });
  assert.deepEqual([off.dx, off.dy, off.lines.length, off.gaps.length], [6000, 0, 0, 0]);
});

test("the distance to the nearest neighbour is given on each side", () => {
  const near = [box(1000, 5000), box(12_000, 5000), box(16_000, 5000), box(6000, 1000), box(6000, 9000)];
  const got = dragTo(box(6000, 5000), near, 0, 0, opts);
  assert.deepEqual(Object.fromEntries(got.gaps.map((g) => [g.side, g.mm])), { left: 3000, right: 4000, above: 2000, below: 2000 });
});

test("a guide never takes it off the floor", () => {
  const got = dragTo(box(100, 100), [box(29_000, 0, 2000, 2000)], 99_999, -99_999, opts);
  assert.deepEqual([100 + got.dx, 100 + got.dy], [28_000, 0]);
});

test("what it lines up with is named by edge or centre", () => {
  assert.deepEqual(lineUps(box(2000, 2000), [{ ...box(2000, 8000), name: "Filler" }]), ["Left edge lines up with Filler"]);
  assert.deepEqual(lineUps(box(2000, 2000), [{ ...box(9000, 2000), name: "Capper" }]), ["Top edge lines up with Capper"]);
  assert.deepEqual(lineUps(box(2000, 2000), [{ ...box(9000, 2500, 1000, 1000), name: "Capper" }]), ["Middle lines up with Capper"]);
  assert.deepEqual(lineUps(box(2000, 2000), [{ ...box(9000, 7000), name: "Capper" }]), []);
});
