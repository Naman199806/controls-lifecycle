import { test } from "node:test";
import assert from "node:assert/strict";
import { EYE_M, type Pose } from "./scene";
import { inTheWay, solidsOf, walkClear } from "./walk";

const box = (x: number, y: number, w: number, d: number): [number, number][] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];
const item = (id: string, kind: string, footprint: [number, number][], part?: string) =>
  ({ id, kind, label: id, footprint, z: 0, machine_id: kind === "machine" ? id : null, machine_name: id, height_mm: 2000, rotation_deg: 0, locked: false, part });
const layout = {
  items: [
    item("m", "machine", box(4000, 0, 2000, 2000)),
    item("door", "wall", box(0, 5000, 2000, 200), "door"),
    item("wall", "wall", box(2000, 5000, 6000, 200)),
    item("floor", "zone", box(0, 0, 9000, 9000)),
    item("aisle", "zone", box(0, 3000, 9000, 1000), "aisle"),
    item("pillar", "zone", box(1000, 1000, 400, 400), "column"),
  ],
} as never;
const solids = solidsOf(layout);
const at = (x: number, z: number, tx: number, tz: number): Pose => ({ position: [x, EYE_M, z], target: [tx, EYE_M, tz] });

test("machines, walls and columns are in the way; floor zones, aisles and doors are not", () => {
  assert.equal(solids.length, 3);
  assert.ok(inTheWay([5, 1], solids) && inTheWay([4, 5.1], solids) && inTheWay([1.2, 1.2], solids));
  assert.ok(!inTheWay([1, 5.1], solids), "a door is walked through");
  assert.ok(!inTheWay([3, 3.5], solids));
});

test("a step stops short of a machine, however many are taken", () => {
  let pose = at(1, 0.5, 9, 0.5);
  for (let i = 0; i < 40; i++) pose = walkClear(pose, "ArrowUp", solids);
  assert.ok(pose.position[0] < 4 && pose.position[0] > 2.8, `${pose.position[0]}`);
  assert.equal(pose.position[1], EYE_M);
});

test("walking into a machine at an angle slides along its side", () => {
  let pose = at(3.3, 0.2, 5, 3);
  for (let i = 0; i < 3; i++) pose = walkClear(pose, "ArrowUp", solids);
  assert.ok(pose.position[0] < 3.7 && pose.position[2] > 0.8, JSON.stringify(pose.position));
});

test("backwards is checked too, turning is free, and someone already inside can walk out", () => {
  const back = walkClear(at(3.5, 1, 2, 1), "ArrowDown", solids);
  assert.ok(back.position[0] < 3.7);
  assert.notDeepEqual(walkClear(at(3.5, 1, 9, 1), "ArrowRight", solids).target, [9, EYE_M, 1]);
  assert.ok(walkClear(at(5, 1, 0, 1), "ArrowUp", solids).position[0] < 5);
});
