import assert from "node:assert/strict";
import { test } from "node:test";
import {
  addLink, addShape, beltLinks, bounds, emptyDrawing, freeSpot, liveChecks, moveItem, overlapArea, placeMachine, rotateItem,
  snap, updateLink, type MachineRef,
} from "./logic";
import type { Drawing, Point } from "./types";

const ids = (() => { let n = 0; return () => `00000000-0000-4000-9000-${String(++n).padStart(12, "0")}`; })();
const NAMES = ["Sample filler", "Sample capper", "Sample labeler", "Sample packer", "Sample wrapper"];
const machines = (n: number): MachineRef[] => NAMES.slice(0, n).map((name, i) => ({ id: `m${i + 1}`, name }));

/** Machines in a row, 5 m apart, joined in order where `links` says so (pairs of positions). */
function line(n: number, links: [number, number][] = []): Drawing {
  let d = emptyDrawing(60_000);
  for (const [i, m] of machines(n).entries()) d = placeMachine(d, ids(), m, [2000 + i * 5000, 4000]);
  for (const [a, b] of links) d = addLink(d, ids(), d.items[a].id, d.items[b].id);
  return d;
}
const codes = (d: Drawing, n: number) => liveChecks(d, machines(n)).map((c) => c.code);
const box = (x: number, y: number, w: number, h: number): Point[] => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];

test("a connected line with every machine placed has nothing to say", () => {
  assert.deepEqual(liveChecks(line(3, [[0, 1], [1, 2]]), machines(3)), []);
});

test("shared area matches the server's measure, for turned and notched shapes", () => {
  assert.equal(overlapArea(box(0, 0, 10, 10), box(5, 0, 10, 10)), 50);
  const ell: Point[] = [[0, 0], [40, 0], [40, 10], [10, 10], [10, 40], [0, 40]];
  assert.equal(overlapArea(ell, box(10, 10, 20, 20)), 0);
  const diamond: Point[] = [[5, -5], [15, 5], [5, 15], [-5, 5]];
  assert.ok(Math.abs(overlapArea(diamond, box(0, 0, 10, 10)) - 100) < 1e-6);
});

test("overlapping machines stop publishing, over 5% of the smaller one only", () => {
  const d = line(2, [[0, 1]]);
  const [a, b] = d.items;
  const onto = (share: number) => moveItem(d, b.id, bounds(a.footprint).x + 2000 * (1 - share) - bounds(b.footprint).x, 0, 0);
  assert.deepEqual(liveChecks(onto(0.04), machines(2)), []);
  const [hit] = liveChecks(onto(0.2), machines(2));
  assert.deepEqual([hit.code, hit.blocks, hit.item_ids], ["overlap", true, [a.id, b.id]]);
  assert.match(hit.message, /Sample filler and Sample capper overlap/);
});

test("anything outside the floor stops publishing and is named", () => {
  const d = rotateItem({ ...line(2, [[0, 1]]), width_mm: 8000 }, "nothing", 0);
  const [out] = liveChecks(d, machines(2));
  assert.deepEqual([out.code, out.blocks, out.item_ids], ["out_of_bounds", true, [d.items[1].id]]);
  assert.match(out.message, /Sample capper reaches outside the floor/);
  const wall = addShape(line(1), ids(), "wall", [1000, 1000], [3000, 1500], 100);
  assert.ok(liveChecks({ ...wall, width_mm: 2500 }, machines(1)).some((c) => c.message.startsWith("Wall 1 reaches")));
});

test("a belt path outside the floor stops publishing and picks a machine of it", () => {
  let d = line(2, [[0, 1]]);
  d = updateLink(d, d.links[0].id, { path: [[1000, 1000], [70_000, 1000]] });
  const [c] = liveChecks(d, machines(2));
  assert.deepEqual([c.code, c.blocks, c.item_ids], ["out_of_bounds", true, [d.items[0].id]]);
});

test("a machine with no link is advice, not a stop", () => {
  const d = line(3, [[0, 1]]);
  const [c] = liveChecks(d, machines(3));
  assert.deepEqual([c.code, c.blocks, c.item_ids], ["not_connected", false, [d.items[2].id]]);
  assert.equal(c.message, "Sample labeler is not connected");
  assert.deepEqual(codes(line(1), 1), [], "one machine has nothing to connect to");
});

test("a line in two parts names the machine where it breaks", () => {
  const d = line(4, [[0, 1], [2, 3]]);
  const [c] = liveChecks(d, machines(4));
  assert.deepEqual([c.code, c.blocks, c.item_ids], ["two_parts", false, [d.items[1].id]]);
  assert.equal(c.message, "The line is in two parts. It breaks after Sample capper.");
});

test("a chain through conveyors is one line, and a utility link is not product flow", () => {
  let d = line(2);
  d = addShape(d, ids(), "conveyor", [4000, 5000], [7000, 5000], 100);
  const [a, b, belt] = d.items;
  d = addLink(addLink(d, ids(), a.id, belt.id), ids(), belt.id, b.id);
  assert.deepEqual(codes(d, 2), []);
  let u = line(3, [[0, 1], [1, 2]]);
  u = updateLink(u, u.links[1].id, { kind: "utility" });
  assert.deepEqual(codes(u, 3), [], "a service machine is not a break in the line");
});

test("machines not on the floor: named one by one when few, counted when many", () => {
  const few = liveChecks(line(1), machines(3));
  assert.deepEqual(few.map((c) => [c.code, c.machine_id, c.blocks]), [["not_placed", "m2", false], ["not_placed", "m3", false]]);
  const many = liveChecks(line(1), machines(5));
  assert.equal(many.length, 1);
  assert.equal(many[0].message, "4 machines are not on the floor yet, starting with Sample capper");
  assert.equal(many[0].machine_id, "m2");
});

test("a new machine lands clear of the others, on the floor", () => {
  const d = line(2);
  const at = freeSpot(d, [bounds(d.items[0].footprint).x, 4000]);
  const after = placeMachine(d, ids(), { id: "new", name: "New" }, at);
  assert.deepEqual(liveChecks(after, [...machines(2), { id: "new", name: "New" }]).filter((c) => c.blocks), []);
});

test("a belt's settings are found by picking the conveyor under it", () => {
  let d = line(2, [[0, 1]]);
  d = addShape(d, ids(), "conveyor", [4000, 5000], [7000, 5000], 100);
  d = addShape(d, ids(), "conveyor", [4000, 9000], [7000, 9000], 100);
  assert.deepEqual(beltLinks(d, d.items[2].id).map((l) => l.id), [d.links[0].id]);
  assert.deepEqual(beltLinks(d, d.items[3].id), []);
  assert.deepEqual(beltLinks(d, d.items[0].id), [], "a machine is not a belt");
});

test("snapping to inches leaves clean millimetres", () => {
  assert.equal(snap(610, 304.8), 609.6);
  assert.equal(snap(230, 76.2), 228.6);
});
