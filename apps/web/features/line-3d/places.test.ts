import { test } from "node:test";
import assert from "node:assert/strict";
import { frameOf } from "./shapes";
import { partList, sideWords, toLocal, toWorld } from "./places";

const frame = frameOf([[2, 1], [6, 1], [6, 3], [2, 3]], 0);

test("a tapped point is kept as shares of the machine's own box, so it stays put when the machine moves or turns", () => {
  const at = toLocal(frame, 2, [6, 1.5, 2]);
  assert.deepEqual([at.y, Math.round(Math.hypot(at.x, at.z) * 100) / 100], [0.75, 0.5]);
  const back = toWorld(frame, 2, at);
  [6, 1.5, 2].forEach((v, i) => assert.ok(Math.abs(back[i] - v) < 1e-9, `${back}`));
  const turned = frameOf([[10, 10], [12, 10], [12, 14], [10, 14]], 90);
  const moved = toWorld(turned, 2, at);
  assert.ok(moved[0] >= 10 - 1e-9 && moved[0] <= 12 + 1e-9 && moved[2] >= 10 - 1e-9 && moved[2] <= 14 + 1e-9);
});

test("a point outside the box is brought to its surface", () => {
  assert.deepEqual(toLocal(frame, 2, [99, 9, 2]).y, 1);
  assert.ok(Math.abs(toLocal(frame, 2, [99, 9, 2]).x) <= 0.5);
});

test("says in words where a place is", () => {
  assert.equal(sideWords({ x: 0, y: 1, z: 0 }), "on top");
  assert.equal(sideWords({ x: 0.5, y: 0.5, z: 0 }), "on the right side");
  assert.equal(sideWords({ x: -0.5, y: 0.1, z: 0 }), "on the left side, low down");
  assert.equal(sideWords({ x: 0, y: 0.9, z: 0.5 }), "on the front, high up");
  assert.equal(sideWords({ x: 0, y: 0.5, z: -0.5 }), "on the back");
});

test("a part has a place only if a person put it there; every other part is in the list", () => {
  const spares = [{ catalog_number: "1756-L83E", installed: 1, below_min: false }, { catalog_number: "1734-IB8", installed: 2, below_min: true }];
  const none = partList(spares, []);
  assert.equal(none.placed.length, 0);
  assert.equal(none.unplaced.length, 2);
  const place = { catalog_number: "1734-IB8", x: 0, y: 1, z: 0, placed_by: "Sample person", placed_at: "2026-12-27T10:00:00Z" };
  const one = partList(spares, [place, { ...place, catalog_number: "GONE-1" }]);
  assert.deepEqual(one.placed.map((p) => [p.catalog_number, p.spare?.installed ?? null]), [["1734-IB8", 2], ["GONE-1", null]]);
  assert.deepEqual(one.unplaced.map((s) => s.catalog_number), ["1756-L83E"]);
});
