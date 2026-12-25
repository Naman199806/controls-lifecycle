import { test } from "node:test";
import assert from "node:assert/strict";
import type { Layout, LayoutItem } from "../line-map/types";
import { beltPieces, belts, blocksSight, contrastOf, layoutSurrounds, lookOf, LOOKS, planSurrounds, shadowOf, surroundOf, surroundPieces, type Box } from "./surroundings";

const rect = (x: number, y: number, w: number, d: number): [number, number][] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];
const item = (kind: LayoutItem["kind"], label: string, footprint: [number, number][], height = 0): LayoutItem =>
  ({ id: label, kind, label, footprint, height_mm: height, rotation_deg: 0, z: 0, machine_id: null, machine_name: null, locked: false });
const layout = (items: LayoutItem[]) => ({ items }) as unknown as Layout;
const near = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-6, `${a} is not ${b}`);

test("surroundings: only a wall or an area says what it is, by its own name; nothing else is guessed", () => {
  assert.equal(surroundOf(item("wall", "North wall", [])), "wall");
  assert.equal(surroundOf(item("wall", "Robot guard", [])), "guard");
  assert.equal(surroundOf(item("zone", "Safety fencing", [])), "guard");
  assert.equal(surroundOf(item("zone", "Main aisle", [])), "aisle");
  assert.equal(surroundOf(item("zone", "Walkway", [])), "aisle");
  assert.equal(surroundOf(item("wall", "Door to stores", [])), "door");
  assert.equal(surroundOf(item("wall", "Column B4", [])), "column");
  assert.equal(surroundOf(item("zone", "Filling area", [])), null, "a plain area stays an area");
  assert.equal(surroundOf(item("zone", "Outdoor stock", [])), null, "a whole word, not part of one");
  assert.equal(surroundOf(item("machine", "Door station", [])), null);
  assert.equal(surroundOf(item("conveyor", "Aisle conveyor", [])), null);
});

test("surroundings from the layout: metres, the drawn height, and nothing when the layout has none", () => {
  assert.deepEqual(layoutSurrounds(layout([item("zone", "Filling area", rect(0, 0, 4000, 4000))])), []);
  const [wall, column] = layoutSurrounds(layout([item("wall", "Wall", rect(0, 0, 8000, 200), 3000), item("wall", "Column", rect(1000, 1000, 300, 300), 4000)]));
  assert.deepEqual([wall.kind, wall.closed, wall.height], ["wall", true, 3]);
  assert.deepEqual(wall.points[2], [8, 0.2]);
  assert.deepEqual([column.kind, column.height], ["column", 4]);
  // A guard drawn with the editor's 3 m wall default is a 1.4 m fence.
  assert.equal(layoutSurrounds(layout([item("wall", "Guard", rect(0, 0, 4000, 100), 3000)]))[0].height, 1.4);
});

test("surroundings from the floor plan: classed lines only, placed by the drawing's offset, scale and turn", () => {
  const svg = '<svg viewBox="0 0 100 50"><path class="wall" d="M0 0 100 0"/><path d="M5 5 6 6"/><path class="column" d="M10 10 12 10 12 12Z"/><path class="door" d="M20 0 20 9"/></svg>';
  const at = { x_mm: 1000, y_mm: 2000, rotation_deg: 0, mm_per_unit: 100 };
  const got = planSurrounds(svg, at);
  assert.deepEqual(got.map((s) => [s.kind, s.closed]), [["wall", false], ["column", true], ["door", false]]);
  assert.deepEqual(got[0].points, [[1, 2], [11, 2]]);
  const turned = planSurrounds(svg, { ...at, rotation_deg: 90 })[0].points[1];
  near(turned[0], 1);
  near(turned[1], 12);
  assert.deepEqual(planSurrounds("<svg><path class=\"wall\" d=\"M1 x\"/></svg>", at), []);
  // A huge drawing is cut off, so the frame budget holds.
  const many = `<svg>${'<path class="wall" d="M0 0 1 1"/>'.repeat(3000)}</svg>`;
  assert.equal(planSurrounds(many, at).length, 1500);
  const long = `<svg><path class="wall" d="M${"0 0 1 1 ".repeat(2000)}"/></svg>`;
  assert.equal(planSurrounds(long, at).length, 0, "one endless line cannot do it either");
});

test("pieces: a long wall is cut into lengths that can fade alone; a fence has posts, rails and mesh", () => {
  const wall = surroundPieces({ kind: "wall", closed: true, height: 3, points: [[0, 0], [10, 0], [10, 0.2], [0, 0.2]] });
  assert.equal(wall.length, 3);
  near(wall.reduce((s, p) => s + p.w, 0), 10);
  assert.ok(wall.every((p) => p.material === "wall" && p.h === 3 && p.y === 0 && Math.abs(p.d - 0.2) < 1e-6));
  assert.equal(surroundPieces({ kind: "wall", closed: false, height: 3, points: [[0, 0], [0, 3]] })[0].w, 3);
  const fence = surroundPieces({ kind: "guard", closed: false, height: 1.4, points: [[0, 0], [4, 0]] });
  assert.deepEqual([...new Set(fence.map((p) => p.material))].sort(), ["mesh", "post", "rail"]);
  assert.ok(fence.every((p) => p.y + p.h <= 1.4 + 1e-6));
  const column = surroundPieces({ kind: "column", closed: true, height: 3, points: [[1, 1], [1.4, 1], [1.4, 1.4], [1, 1.4]] });
  assert.equal(column.length, 1);
  near(column[0].w * column[0].d, 0.16);
  assert.ok(surroundPieces({ kind: "aisle", closed: true, height: 0, points: [[0, 0], [8, 0], [8, 2], [0, 2]] }).every((p) => p.material === "line" && p.h < 0.05));
  assert.equal(surroundPieces({ kind: "door", closed: false, height: 2.1, points: [[0, 0], [0, 0.9]] })[0].h, 2.1);
  // A door's swing arc is a line on the floor, not a panel.
  assert.ok(surroundPieces({ kind: "door", closed: false, height: 2.1, points: [[0, 0], [0.3, 0.1], [0.6, 0.3]] }).every((p) => p.material === "line"));
});

test("conveyors: the centre line and width of the drawn footprint, along its real path and height", () => {
  const [across] = belts(layout([item("conveyor", "a", rect(2000, 1000, 4000, 600), 900)]));
  assert.deepEqual([across.path, across.width, across.height], [[[2, 1.3], [6, 1.3]], 0.6, 0.9]);
  const [down] = belts(layout([item("conveyor", "b", rect(2000, 1000, 600, 4000))]));
  assert.deepEqual([down.path, down.height], [[[2.3, 1], [2.3, 5]], 0.9]);
  // A banded polyline from the floor plan import: out along one side, back along the other.
  const [bent] = belts(layout([item("conveyor", "c", [[0, 0], [5000, 0], [5000, 5000], [4400, 5000], [4400, 600], [0, 600]], 750)]));
  assert.deepEqual(bent.path, [[0, 0.3], [4.7, 0.3], [4.7, 5]]);
  assert.equal(bent.height, 0.75);
});

test("conveyors: a belt, a rail each side and legs that reach the floor", () => {
  const pieces = beltPieces({ path: [[0, 0], [6, 0]], width: 0.6, height: 0.9 });
  const of = (m: string) => pieces.filter((p) => p.material === m);
  assert.equal(of("belt").length, 1);
  assert.equal(of("rail").length, 2);
  const legs = of("leg");
  assert.ok(legs.length >= 8, "a pair at most every 1.5 m");
  assert.ok(legs.every((p) => p.y === 0 && p.h < 0.9));
  assert.ok(pieces.every((p) => p.y + p.h <= 0.99));
});

test("shadows: the footprint swept along the light, longer for a taller thing", () => {
  const box: Box = { x: 0, y: 0, z: 0, w: 2, h: 2, d: 2, yaw: 0 };
  const xs = shadowOf(box).map((p) => p[0]), zs = shadowOf(box).map((p) => p[1]);
  near(Math.max(...xs), 1);
  assert.ok(Math.min(...xs) < -1 && Math.min(...zs) < -1);
  assert.ok(Math.min(...shadowOf({ ...box, h: 4 }).map((p) => p[0])) < Math.min(...xs));
});

test("fading: only what stands between the camera and the thing looked at", () => {
  const wall: Box = { x: 0, y: 0, z: 5, w: 4, h: 3, d: 0.2, yaw: 0 };
  assert.equal(blocksSight([0, 2, 10], [0, 1, 0], wall), true);
  assert.equal(blocksSight([0, 2, 10], [6, 1, 5], wall), false, "beside it");
  assert.equal(blocksSight([0, 2, 10], [0, 1, 6], wall), false, "in front of it");
  assert.equal(blocksSight([0, 30, 10], [0, 1, 0], wall), false, "over it");
  assert.equal(blocksSight([10, 2, 5.05], [-10, 2, 5.05], { ...wall, yaw: Math.PI / 2 }), true);
  assert.equal(blocksSight([0, 2, 10], [0, 1, 5], wall), false, "what is looked at is not in its own way");
  assert.equal(blocksSight([3, 1, 10], [3, 1, 0], wall), false);
  assert.equal(blocksSight([3, 1, 10], [3, 1, 0], { ...wall, yaw: Math.PI / 2 }), false);
});

test("look: the address wins, then the person's choice, then the device", () => {
  assert.equal(lookOf(null, null, false), "light");
  assert.equal(lookOf(null, null, true), "dark");
  assert.equal(lookOf(null, "light", true), "light");
  assert.equal(lookOf("contrast", "light", false), "contrast");
  assert.equal(lookOf("neon", "nonsense", true), "dark");
});

test("high contrast: machines, belts and walls stand out from the floor", () => {
  const c = LOOKS.contrast;
  for (const part of [c.body, c.wall, c.rail, c.line]) assert.ok(contrastOf(part, c.floor) >= 7, part.toString(16));
});

test("surroundings: a floor part says what it is without its name, and each is drawn", () => {
  const part = (p: LayoutItem["part"], kind: LayoutItem["kind"] = "zone") => ({ ...item(kind, "Sample", rect(0, 0, 2000, 1000)), part: p });
  for (const [p, drawn] of [["column", "column"], ["door", "door"], ["aisle", "aisle"], ["guard", "guard"], ["workplace", "workplace"], ["cabinet", "cabinet"], ["storage", "storage"]] as const) {
    const [s] = layoutSurrounds(layout([part(p, p === "column" || p === "door" || p === "cabinet" ? "wall" : "zone")]));
    assert.equal(s.kind, drawn);
    const pieces = surroundPieces(s);
    assert.ok(pieces.length > 0 && pieces.every((q) => q.w > 0 && q.h > 0 && q.d > 0), p!);
  }
});
