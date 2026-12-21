import assert from "node:assert/strict";
import { test } from "node:test";
import {
  addLink, addShape, bounds, canRedo, canUndo, commit, conveyorFootprint, drawingFrom, emptyDrawing, history, itemSize, moveItem,
  openVersion, placeMachine, placeRect, redo, removeItem, removeLink, resizeItem, resizeTo, rotateItem, rotateTo, setMachine,
  snap, undo, updateItem, updateLink, frame, linkPoints,
} from "./logic";
import type { Drawing, Layout, Version } from "./types";

const ids = (() => { let n = 0; return () => `00000000-0000-4000-8000-${String(++n).padStart(12, "0")}`; })();
const two = (): Drawing => {
  let d = emptyDrawing();
  d = placeMachine(d, ids(), { id: "m1", name: "Filler" }, [2000, 2000]);
  d = placeMachine(d, ids(), { id: "m2", name: "Capper" }, [8000, 2000]);
  return d;
};

test("snap rounds to the grid, and to whole millimetres when off", () => {
  assert.equal(snap(1234, 100), 1200);
  assert.equal(snap(1260, 100), 1300);
  assert.equal(snap(1234.4, 0), 1234);
});

test("moving snaps the footprint's corner to the grid and keeps it inside the drawing", () => {
  const d = two();
  const id = d.items[0].id;
  assert.deepEqual(bounds(moveItem(d, id, 130, 20, 100).items[0].footprint), { x: 2100, y: 2000, w: 2000, d: 2000 });
  assert.equal(bounds(moveItem(d, id, -9999, -9999, 100).items[0].footprint).x, 0);
  assert.equal(bounds(moveItem(d, id, 1e9, 0, 100).items[0].footprint).x, d.width_mm - 2000);
  assert.equal(d.items[0].footprint[0][0], 2000, "the input is not changed");
});

test("rotating turns about the centre, records the angle and keeps the size in the item's own frame", () => {
  const d = two();
  const id = d.items[0].id;
  const r = rotateItem(resizeItem(d, id, 3000, 1000), id, 90);
  assert.equal(r.items[0].rotation_deg, 90);
  assert.deepEqual(itemSize(r.items[0]), { w: 3000, d: 1000 });
  assert.deepEqual(bounds(r.items[0].footprint), { x: 3000, y: 1000, w: 1000, d: 3000 });
  assert.equal(rotateItem(r, id, -180).items[0].rotation_deg, 270);
});

test("resizing a turned item scales along its own sides, from its first corner, with a minimum", () => {
  const d = two();
  const id = d.items[0].id;
  const turned = rotateItem(d, id, 30);
  const bigger = resizeItem(turned, id, 4000, 2000);
  assert.deepEqual(itemSize(bigger.items[0]), { w: 4000, d: 2000 });
  assert.deepEqual(bigger.items[0].footprint[0], turned.items[0].footprint[0]);
  assert.deepEqual(itemSize(resizeItem(d, id, 1, 1).items[0]), { w: 100, d: 100 });
});

test("a conveyor drawn between two points is a rectangle along that line", () => {
  const c = conveyorFootprint([1000, 1000], [1000, 4000], 500);
  assert.equal(c.rotation_deg, 90);
  assert.deepEqual(bounds(c.footprint), { x: 750, y: 1000, w: 500, d: 3000 });
});

test("drawing shapes: a zone sits under, a conveyor needs length, a tiny drag draws nothing", () => {
  let d = addShape(emptyDrawing(), ids(), "zone", [5000, 4000], [1000, 1000], 100);
  assert.equal(d.items[0].z, -10);
  assert.deepEqual(bounds(d.items[0].footprint), { x: 1000, y: 1000, w: 4000, d: 3000 });
  d = addShape(d, ids(), "conveyor", [1000, 5000], [4020, 5010], 100);
  assert.equal(d.items[1].kind, "conveyor");
  assert.equal(d.items[1].label, "Conveyor 1");
  assert.equal(addShape(d, ids(), "zone", [0, 0], [40, 40], 100), d);
});

test("linking joins two different items once; moving an item drags its end of the path", () => {
  let d = two();
  const [a, b] = d.items.map((i) => i.id);
  d = addLink(d, ids(), a, b);
  assert.equal(d.links.length, 1);
  assert.equal(addLink(d, ids(), a, b), d);
  assert.equal(addLink(d, ids(), a, a), d);
  d = { ...d, links: [{ ...d.links[0], path: [[4000, 3000], [8000, 3000]] }] };
  assert.deepEqual(moveItem(d, b, 0, 500, 100).links[0].path, [[4000, 3000], [8000, 3500]]);
  assert.equal(removeItem(d, b).links.length, 0);
});

test("a machine is placed once; reassigning an imported item makes it a machine", () => {
  let d = two();
  assert.equal(placeMachine(d, ids(), { id: "m1", name: "Filler" }, [0, 0]), d);
  d = addShape(d, ids(), "zone", [1000, 6000], [3000, 8000], 100);
  const zone = d.items[2].id;
  d = setMachine(d, zone, { id: "m3", name: "Labeler" });
  assert.deepEqual([d.items[2].kind, d.items[2].machine_id, d.items[2].label], ["machine", "m3", "Labeler"]);
  d = setMachine(d, d.items[0].id, { id: "m3", name: "Labeler" });
  assert.equal(d.items[2].machine_id, null, "the machine moves; the old box stays as a plain zone");
  assert.equal(d.items[2].kind, "zone");
  assert.equal(setMachine(d, d.items[0].id, null).items[0].kind, "zone");
});

test("x and y can be typed", () => {
  const d = two();
  assert.deepEqual(bounds(placeRect(d, d.items[0].id, 1500, 700).items[0].footprint), { x: 1500, y: 700, w: 2000, d: 2000 });
  assert.equal(updateItem(d, d.items[0].id, { label: "Filler 2" }).items[0].label, "Filler 2");
});

test("undo and redo walk the history; a no-op is not recorded", () => {
  let h = history(two());
  assert.equal(canUndo(h), false);
  assert.equal(commit(h, h.present), h);
  h = commit(h, moveItem(h.present, h.present.items[0].id, 500, 0, 100));
  h = undo(h);
  assert.equal(bounds(h.present.items[0].footprint).x, 2000);
  assert.equal(canRedo(h), true);
  h = redo(h);
  assert.equal(bounds(h.present.items[0].footprint).x, 2500);
  assert.equal(commit(undo(h), moveItem(two(), "nope", 1, 1, 0)).future.length, 0);
  assert.equal(undo(history(two())).past.length, 0);
  assert.equal(redo(h), h);
});

const v = (version: number, status: "draft" | "published", current = false) => ({ version, status, current }) as Version;

test("the editor opens a draft newer than the published layout, else the published one", () => {
  assert.equal(openVersion([]), null);
  assert.equal(openVersion([v(3, "draft"), v(2, "published", true)]), 3);
  assert.equal(openVersion([v(3, "published", true), v(2, "draft")]), 3);
  assert.equal(openVersion([v(3, "draft"), v(2, "draft")]), 3);
  assert.equal(openVersion([v(4, "published"), v(3, "published", true)]), 3);
});

test("a loaded layout keeps everything it will save back, and drops the read-only fields", () => {
  const got = drawingFrom({
    units: "mm", width_mm: 1000, depth_mm: 900, origin_x_mm: 5, origin_y_mm: 6, rotation_deg: 90, note: "n",
    background: { document_id: "doc", x_mm: 1, y_mm: 2, rotation_deg: 0, mm_per_unit: 3 },
    items: [{ id: "a", kind: "wall", machine_id: null, machine_name: null, label: "w", footprint: [[0, 0], [1, 0], [1, 1]], height_mm: 2, rotation_deg: 0, z: 3 }],
    links: [], version: 2,
  } as unknown as Layout);
  assert.equal(got.background?.document_id, "doc");
  assert.equal(got.rotation_deg, 90);
  assert.equal("machine_name" in got.items[0], false);
  assert.equal("version" in got, false);
});

test("handles: the corner follows the pointer, and the rotate handle turns in 15 degree steps", () => {
  const d = two();
  const id = d.items[0].id;
  assert.deepEqual(itemSize(resizeTo(d, id, [5020, 3490], 100).items[0]), { w: 3000, d: 1500 });
  const turned = rotateItem(d, id, 90);
  const far = frame(turned.items[0]).far;
  const bigger = resizeTo(turned, id, [far[0] - 500, far[1]], 100);
  assert.deepEqual(itemSize(bigger.items[0]), { w: 2000, d: 2500 });
  assert.deepEqual(frame(bigger.items[0]).origin, frame(turned.items[0]).origin);
  assert.equal(rotateTo(d, id, [3000, 1000], [5000, 3000], 100).items[0].rotation_deg, 90);
  assert.equal(rotateTo(d, id, [3000, 1000], [3300, 1010], 100).items[0].rotation_deg, 15);
});

test("a polygon whose first corner is not the frame's corner still resizes from it (imported shapes)", () => {
  const d = two();
  const id = d.items[0].id;
  const odd = updateItem(d, id, { footprint: [[4000, 4000], [2000, 4000], [2000, 2000], [4000, 2000]] });
  assert.deepEqual(bounds(resizeItem(odd, id, 3000, 1000).items[0].footprint), { x: 2000, y: 2000, w: 3000, d: 1000 });
});

test("links can be changed and removed", () => {
  let d = two();
  d = addLink(d, ids(), d.items[0].id, d.items[1].id);
  d = updateLink(d, d.links[0].id, { kind: "scrap", buffer_units: 20 });
  assert.deepEqual([d.links[0].kind, d.links[0].buffer_units], ["scrap", 20]);
  assert.equal(removeLink(d, d.links[0].id).links.length, 0);
});

test("a link with no path runs from edge to edge; a saved path is kept", () => {
  let d = two();
  d = addLink(d, ids(), d.items[0].id, d.items[1].id);
  const [a, b] = d.items;
  assert.deepEqual(linkPoints(d.links[0], a, b), [[4000, 3000], [8000, 3000]]);
  assert.deepEqual(linkPoints({ ...d.links[0], path: [[1, 2], [3, 4]] }, a, b), [[1, 2], [3, 4]]);
});
