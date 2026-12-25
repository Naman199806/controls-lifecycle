import assert from "node:assert/strict";
import { test } from "node:test";
import { SHAPES } from "../machine-models/shape";
import { frameOf, PARTS, placeShape } from "./shapes";

const near = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-6, `${a} is not ${b}`);

test("every shape is a few simple parts that stay inside the footprint and height", () => {
  for (const shape of SHAPES) {
    const parts = PARTS[shape];
    assert.ok(parts.length >= 1 && parts.length <= 14, shape);
    for (const { at, size, tilt = 0, solid } of parts) {
      assert.ok(solid === "box" || solid === "drum" || solid === "roll", shape);
      const c = Math.abs(Math.cos(tilt)), s = Math.abs(Math.sin(tilt));
      const half = [(size[0] * c + size[1] * s) / 2, (size[0] * s + size[1] * c) / 2, size[2] / 2];
      assert.ok(Math.abs(at[0]) + half[0] <= 0.501, `${shape} sticks out sideways`);
      assert.ok(at[1] - half[1] >= -0.001 && at[1] + half[1] <= 1.001, `${shape} sticks out of its height`);
      assert.ok(Math.abs(at[2]) + half[2] <= 0.501, `${shape} sticks out front or back`);
    }
  }
});

test("shapes look different from one another", () => {
  assert.equal(new Set(SHAPES.map((s) => JSON.stringify(PARTS[s]))).size, SHAPES.length);
});

test("a machine's frame: the footprint in its own turned axes", () => {
  // 4 m wide, 2 m deep, centred on (10, 5).
  const flat: [number, number][] = [[8, 4], [12, 4], [12, 6], [8, 6]];
  const straight = frameOf(flat, 0);
  near(straight.width, 4); near(straight.depth, 2); near(straight.centre[0], 10); near(straight.centre[1], 5);
  near(straight.yaw, 0);
  // The same box turned a quarter in the drawing: its footprint arrives already turned.
  const quarter = frameOf([[9, 3], [11, 3], [11, 7], [9, 7]], 90);
  near(quarter.width, 4); near(quarter.depth, 2); near(quarter.centre[0], 10); near(quarter.centre[1], 5);
  near(quarter.yaw, -Math.PI / 2);
  // Any angle: corners of a 4 by 2 box turned 30 degrees clockwise seen from above.
  const a = Math.PI / 6;
  const ring = [[-2, -1], [2, -1], [2, 1], [-2, 1]].map(([x, z]) =>
    [10 + x * Math.cos(a) - z * Math.sin(a), 5 + x * Math.sin(a) + z * Math.cos(a)] as [number, number]);
  const turned = frameOf(ring, 30);
  near(turned.width, 4); near(turned.depth, 2); near(turned.centre[0], 10); near(turned.centre[1], 5);
});

test("placing: round shapes stay round, long ones run along the longer side, the rest fill the footprint", () => {
  const frame = { centre: [0, 0] as [number, number], width: 2, depth: 4, yaw: 0 };
  assert.deepEqual(placeShape("filler", frame), { width: 2, depth: 4, yaw: 0 });
  assert.deepEqual(placeShape("tank", frame), { width: 2, depth: 2, yaw: 0 });
  assert.deepEqual(placeShape("conveyor", frame), { width: 4, depth: 2, yaw: Math.PI / 2 });
  assert.deepEqual(placeShape("oven", frame), { width: 4, depth: 2, yaw: Math.PI / 2 });
  assert.deepEqual(placeShape("conveyor", { ...frame, width: 6 }), { width: 6, depth: 4, yaw: 0 });
});
