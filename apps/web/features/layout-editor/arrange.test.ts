import assert from "node:assert/strict";
import { test } from "node:test";
import {
  alignItems, copyItems, floorBox, groupBox, handlePoints, pasteClip, pickAll, pickBox, removeItems, resizeSide, setLocked, shiftItems, spaceEvenly, turnItems,
  moveItems, roomForHandles, type Side,
} from "./arrange";
import { addLink, addShape, bounds, commit, emptyDrawing, history, itemSize, placeMachine, removeItem, resizeItem, rotateItem, placeRect, undo } from "./logic";
import type { Drawing, Item, Point } from "./types";

let n = 0;
const id = () => `00000000-0000-4000-8000-${String(++n).padStart(12, "0")}`;
// A plain rectangle that is not a machine. Not drawn with addShape: a wall drawn there is a line with a thickness (352).
const wall = (d: Drawing, x: number, y: number, w = 1000, dp = 500): Drawing => ({
  ...d, items: [...d.items, { id: id(), kind: "wall", machine_id: null, label: `Wall ${d.items.filter((i) => i.kind === "wall").length + 1}`, height_mm: 3000, rotation_deg: 0, z: 0,
    footprint: [[x, y], [x + w, y], [x + w, y + dp], [x, y + dp]] }],
});
const box = (d: Drawing, i: number) => bounds(d.items[i].footprint);
const three = () => wall(wall(wall(emptyDrawing(), 1000, 1000), 4000, 2000, 2000, 1000), 10_000, 4000);
const ids = (d: Drawing) => d.items.map((i) => i.id);

test("several items move together and keep their places to each other, the group's corner on the grid", () => {
  const d = three(), m = moveItems(d, ids(d), 130, 260, 100);
  assert.deepEqual([box(m, 0).x, box(m, 0).y], [1100, 1300]);
  assert.deepEqual([box(m, 1).x - box(m, 0).x, box(m, 2).x - box(m, 0).x], [3000, 9000]);
  assert.equal(moveItems(d, [], 100, 0, 0), d);
});

test("a group stops at the floor's edge without squashing", () => {
  const d = three(), m = moveItems(d, ids(d), -99_999, 99_999, 0);
  assert.equal(box(m, 0).x, 0);
  assert.equal(groupBox(m, ids(m))!.y + groupBox(m, ids(m))!.d, d.depth_mm);
  assert.equal(box(m, 2).x - box(m, 0).x, 9000);
});

test("a belt's drawn path follows: both ends moved moves it all, one end moves that end", () => {
  let d = emptyDrawing();
  d = placeMachine(d, "a", { id: "m1", name: "Filler" }, [2000, 2000]);
  d = placeMachine(d, "b", { id: "m2", name: "Capper" }, [8000, 2000]);
  d = addLink(d, "l", "a", "b");
  d = { ...d, links: [{ ...d.links[0], path: [[3000, 3000], [6000, 5000], [9000, 3000]] }] };
  assert.deepEqual(shiftItems(d, ["a", "b"], 100, 50).links[0].path, [[3100, 3050], [6100, 5050], [9100, 3050]]);
  assert.deepEqual(shiftItems(d, ["a"], 100, 50).links[0].path, [[3100, 3050], [6000, 5000], [9000, 3000]]);
});

test("turning several turns them about their middle, and keeps them on the floor", () => {
  const d = wall(wall(emptyDrawing(), 0, 0, 3000, 500), 0, 1000, 3000, 500);
  const t = turnItems(d, ids(d), 90);
  assert.deepEqual(t.items.map((i) => i.rotation_deg), [90, 90]);
  const g = groupBox(t, ids(t))!;
  assert.deepEqual([g.w, g.d], [1500, 3000]);
  assert.ok(g.x >= 0 && g.y >= 0);
});

test("a turn that cannot fit on the floor does not happen", () => {
  const d = wall(emptyDrawing(30_000, 5000), 0, 0, 20_000, 500);
  assert.equal(turnItems(d, ids(d), 90), d);
});

test("removing several also removes their links", () => {
  let d = three();
  const [a, b, c] = ids(d);
  d = addLink(addLink(d, "l1", a, b), "l2", b, c);
  const r = removeItems(d, [a, b]);
  assert.deepEqual([ids(r), r.links.length], [[c], 0]);
});

test("line up: left, centre, right, top, middle and bottom of the group", () => {
  const d = three(), all = ids(d);
  assert.deepEqual(alignItems(d, all, "left").items.map((i) => bounds(i.footprint).x), [1000, 1000, 1000]);
  assert.deepEqual(alignItems(d, all, "right").items.map((i) => { const b = bounds(i.footprint); return b.x + b.w; }), [11_000, 11_000, 11_000]);
  assert.deepEqual(alignItems(d, all, "centre").items.map((i) => { const b = bounds(i.footprint); return b.x + b.w / 2; }), [6000, 6000, 6000]);
  assert.deepEqual(alignItems(d, all, "top").items.map((i) => bounds(i.footprint).y), [1000, 1000, 1000]);
  assert.deepEqual(alignItems(d, all, "bottom").items.map((i) => { const b = bounds(i.footprint); return b.y + b.d; }), [4500, 4500, 4500]);
  assert.deepEqual(alignItems(d, all, "middle").items.map((i) => { const b = bounds(i.footprint); return b.y + b.d / 2; }), [2750, 2750, 2750]);
});

test("space evenly: equal gaps along the longer way, the ends holding still", () => {
  const d = three(), s = spaceEvenly(d, ids(d));
  assert.equal(box(s, 0).x, 1000);
  assert.equal(box(s, 2).x, 10_000);
  assert.equal(box(s, 1).x - (box(s, 0).x + box(s, 0).w), box(s, 2).x - (box(s, 1).x + box(s, 1).w));
  assert.equal(box(s, 1).y, 2000, "the other way is left alone");
  assert.equal(spaceEvenly(d, ids(d).slice(0, 2)), d);
});

test("copy and paste: walls, zones, labels and belts, with their own numbers; never a machine", () => {
  let d = three();
  d = placeMachine(d, "m", { id: "m1", name: "Filler" }, [20_000, 2000]);
  const clip = copyItems(d, ids(d));
  assert.equal(clip.items.length, 3);
  assert.deepEqual(clip.machines, ["Filler"]);
  const p = pasteClip(d, clip, 1, id);
  assert.equal(p.ids.length, 3);
  assert.equal(p.drawing.items.length, 7);
  assert.deepEqual(p.drawing.items.slice(4).map((i) => i.label), ["Wall 4", "Wall 5", "Wall 6"]);
  assert.deepEqual([box(p.drawing, 4).x - box(d, 0).x, box(p.drawing, 4).y - box(d, 0).y], [500, 500]);
  assert.deepEqual([box(pasteClip(d, clip, 2, id).drawing, 4).x], [2000]);
});

test("pasted belts keep their link, and copies of locked items come unlocked", () => {
  let d = wall(wall(emptyDrawing(), 1000, 1000), 4000, 1000);
  d = setLocked(addLink(d, "l", ...(ids(d) as [string, string])), ids(d), true);
  const p = pasteClip(d, copyItems(d, ids(d)), 1, id);
  assert.equal(p.drawing.links.length, 2);
  assert.ok(p.drawing.items.slice(2).every((i) => !i.locked));
});

test("a locked item cannot be moved, turned, sized, lined up or removed until unlocked", () => {
  const free = three(), [a, b, c] = ids(free), d = setLocked(free, [a], true);
  assert.equal(d.items[0].locked, true);
  assert.equal(moveItems(d, [a], 500, 500, 0), d);
  assert.equal(turnItems(d, [a], 90), d);
  assert.equal(removeItems(d, [a]), d);
  assert.equal(removeItem(d, a), d);
  assert.equal(rotateItem(d, a, 90), d);
  assert.equal(resizeItem(d, a, 5000, 5000), d);
  assert.equal(placeRect(d, a, 5000, 5000), d);
  assert.equal(resizeSide(d, a, [1, 0], [9000, 1000], 0), d);
  assert.deepEqual(moveItems(d, [a, b], 500, 0, 0).items.map((i) => bounds(i.footprint).x), [1000, 4500, 10_000]);
  assert.deepEqual(removeItems(d, [a, c]).items.map((i) => i.id), [a, b]);
  assert.deepEqual(alignItems(d, [a, b, c], "left").items.map((i) => bounds(i.footprint).x), [1000, 4000, 4000]);
  assert.equal(setLocked(d, [a], false).items[0].locked, false);
});

test("a box picks what it touches, a zone only when it holds all of it, and never a locked item", () => {
  let d = addShape(emptyDrawing(), "z", "zone", [500, 500], [20_000, 9000], 0);
  d = wall(d, 1000, 1000);
  d = wall(d, 4000, 1000);
  const [z, a, b] = ids(d);
  assert.deepEqual(pickBox(d, [800, 800], [1200, 1200]), [a]);
  assert.deepEqual(pickBox(d, [21_000, 9500], [0, 0]), [z, a, b]);
  assert.deepEqual(pickAll(d), [z, a, b]);
  assert.deepEqual(pickAll(setLocked(d, [a], true)), [z, b]);
});

test("sizing from a side or corner holds the opposite one still, also on a turned item", () => {
  const d = wall(emptyDrawing(), 5000, 5000, 2000, 1000), [w] = ids(d);
  assert.deepEqual(box(resizeSide(d, w, [-1, 0], [4000, 0], 0), 0), { x: 4000, y: 5000, w: 3000, d: 1000 });
  assert.deepEqual(box(resizeSide(d, w, [1, 1], [8000, 7000], 0), 0), { x: 5000, y: 5000, w: 3000, d: 2000 });
  assert.deepEqual(box(resizeSide(d, w, [0, -1], [9999, 4060], 100), 0), { x: 5000, y: 4100, w: 2000, d: 1900 });
  assert.deepEqual(box(resizeSide(d, w, [1, 0], [-9999, 0], 0), 0), { x: 5000, y: 5000, w: 100, d: 1000 });
  const turned = rotateItem(d, w, 30);
  for (const side of [[-1, -1], [1, 0], [0, 1], [-1, 1]] as Side[]) {
    const opposite = (dd: Drawing) => handlePoints(dd.items[0], 0).find((h) => h.side[0] === -side[0] && h.side[1] === -side[1])!.at;
    const from = handlePoints(turned.items[0], 0).find((h) => h.side[0] === side[0] && h.side[1] === side[1])!.at;
    const out = resizeSide(turned, w, side, [from[0] + side[0] * 700, from[1] + side[1] * 700], 0);
    const near = (a: Point, b: Point) => Math.hypot(a[0] - b[0], a[1] - b[1]) < 0.05;
    assert.ok(near(opposite(out), opposite(turned)), `side ${side}`);
    assert.notDeepEqual(itemSize(out.items[0]), itemSize(turned.items[0]));
    assert.equal(out.items[0].rotation_deg, 30);
  }
});

/* ---------- properties, over many seeded random drawings ---------- */

function random(seed: number) {
  let s = seed >>> 0 || 1;
  return () => { s ^= s << 13; s >>>= 0; s ^= s >> 17; s ^= s << 5; s >>>= 0; return s / 0x1_0000_0000; };
}

function scene(r: () => number): Drawing {
  let d = emptyDrawing(20_000 + Math.floor(r() * 20_000), 10_000 + Math.floor(r() * 5000));
  const count = 1 + Math.floor(r() * 8);
  for (let i = 0; i < count; i++) {
    d = wall(d, Math.floor(r() * (d.width_mm - 3000)), Math.floor(r() * (d.depth_mm - 3000)), 200 + Math.floor(r() * 2800), 200 + Math.floor(r() * 2800));
    if (r() < 0.4) d = turnItems(d, [d.items[i].id], Math.floor(r() * 360));
    if (r() < 0.2) d = setLocked(d, [d.items[i].id], true);
  }
  return d;
}

const onFloor = (d: Drawing) => d.items.every((i: Item) => { const b = bounds(i.footprint), f = floorBox(d); return b.x >= -0.01 && b.y >= -0.01 && b.x + b.w <= f.w + 0.01 && b.y + b.d <= f.d + 0.01; });

test("property: any move, turn, line up, spacing, sizing or paste keeps everything on the floor, and undo gives the same drawing", () => {
  const r = random(350);
  for (let round = 0; round < 600; round++) {
    const d = scene(r), before = structuredClone(d);
    assert.ok(onFloor(d), `round ${round}: the scene itself`);
    const some = d.items.filter(() => r() < 0.6).map((i) => i.id);
    const grid = [0, 100, 500, 1000][Math.floor(r() * 4)];
    const far = () => Math.floor((r() - 0.5) * 80_000);
    const one = d.items[Math.floor(r() * d.items.length)];
    const ops: [string, () => Drawing][] = [
      ["move", () => moveItems(d, some, far(), far(), grid)],
      ["turn", () => turnItems(d, some, Math.floor(r() * 360))],
      ["line up", () => alignItems(d, some, (["left", "centre", "right", "top", "middle", "bottom"] as const)[Math.floor(r() * 6)])],
      ["space", () => spaceEvenly(d, some)],
      ["size", () => resizeSide(d, one.id, ([[-1, 0], [1, 1], [0, -1], [-1, 1]] as Side[])[Math.floor(r() * 4)], [far(), far()], grid)],
      ["paste", () => pasteClip(d, copyItems(d, some), 1 + Math.floor(r() * 50), id).drawing],
    ];
    const [name, op] = ops[round % ops.length];
    const h = commit(history(d), op());
    assert.ok(onFloor(h.present), `round ${round}: ${name} left the floor`);
    assert.deepEqual(undo(h).present, before, `round ${round}: ${name} then undo`);
  }
});

test("an item under 48 px on screen has no handles around it: the bar sizes it", () => {
  const item: Point[] = [[0, 0], [2000, 0], [2000, 800], [0, 800]];
  assert.equal(roomForHandles(item, 2000 / 48), true);    // the longer side is 48 px
  assert.equal(roomForHandles(item, 2000 / 47), false);
});
