import assert from "node:assert/strict";
import { test } from "node:test";
import { bounds, emptyDrawing, itemSize, placeMachine, resizeItem, rotateItem } from "./logic";
import {
  addPart, clearChecks, confirmSize, guesses, guessText, markSized, placeAll, placeSized, sizeLine, type MachineSize,
} from "./sizes";
import type { Drawing, SizeSource } from "./types";

const ids = (() => { let n = 0; return () => `00000000-0000-4000-8000-${String(++n).padStart(12, "0")}`; })();
const size = (source: MachineSize["source"], w = 3000, d = 1500, extra: Partial<MachineSize> = {}): MachineSize =>
  ({ machine_id: "m1", name: "Filler", model: "", shape: "filler", width_mm: w, depth_mm: d, height_mm: 2400, source, note: "Sample note", clear_mm: null, ...extra });
const machine = (n: number) => ({ id: `m${n}`, name: `Station ${n}` });

test("a machine lands at its best known size, with the source on it", () => {
  for (const source of ["model", "data_sheet", "same_model", "guess"] as const) {
    const d = placeSized(emptyDrawing(), ids(), machine(1), [1000, 1000], size(source, 3000, 1500));
    const [it] = d.items;
    assert.deepEqual(itemSize(it), { w: 3000, d: 1500 });
    assert.deepEqual([it.size_source, it.size_note, it.height_mm, it.clear_mm ?? 0], [source, "Sample note", 2400, 0]);
  }
  assert.equal(sizeLine(size("guess"), "m"), "3 m × 1.5 m · guess");
  assert.match(sizeLine(size("data_sheet"), "m"), /data sheet$/);
  const once = placeSized(emptyDrawing(), ids(), machine(1), [0, 0], size("guess"));
  assert.equal(placeSized(once, ids(), machine(1), [0, 0], size("guess")), once, "a machine is on the floor once");
  const edge = placeSized(emptyDrawing(), ids(), machine(1), [1e9, 1e9], size("guess"));
  assert.deepEqual(bounds(edge.items[0].footprint), { x: 27000, y: 10500, w: 3000, d: 1500 });
});

test("a guess stays a guess through moving and turning, until a person sizes or confirms it", () => {
  const d = placeSized(emptyDrawing(), ids(), machine(1), [5000, 5000], size("guess"));
  const id = d.items[0].id;
  const turned = rotateItem(d, id, 90);
  assert.equal(markSized(d, turned), turned);
  assert.equal(markSized(d, resizeItem(d, id, 3500, 1500)).items[0].size_source, "set");
  assert.equal(confirmSize(d, id).items[0].size_source, "confirmed");
  assert.equal(guesses(confirmSize(d, id)).length, 0);
  const box = placeMachine(emptyDrawing(), ids(), machine(2), [0, 0]);
  assert.equal(guesses(box).length, 0, "a drawing from before says nothing about its sizes");
});

test("sixty guesses are counted and said in words", () => {
  let d = emptyDrawing();
  d = placeAll(d, Array.from({ length: 60 }, (_, n) => machine(n + 1)), new Map(), ids, (m) => size("guess", 3000, 1500, { machine_id: m.id }));
  assert.equal(guesses(d).length, 60);
  assert.equal(guessText(60), "60 sizes are guesses");
  assert.equal(guessText(1), "1 size is a guess");
});

test("Place all sets them in a row in flow order, wrapping and growing the floor, clear of what is there", () => {
  const before = placeSized(emptyDrawing(12_000, 6000), ids(), machine(99), [1000, 1000], size("guess", 2000, 2000));
  const d = placeAll(before, [machine(1), machine(2), machine(3), machine(4)], new Map(), ids, () => size("guess", 4000, 3000));
  const boxes = d.items.slice(1).map((i) => bounds(i.footprint));
  assert.deepEqual(d.items.slice(1).map((i) => i.machine_id), ["m1", "m2", "m3", "m4"]);
  assert.ok(boxes.every((b) => b.y >= 3000 && b.x + b.w <= d.width_mm && b.y + b.d <= d.depth_mm));
  assert.ok(boxes.slice(1).every((b, n) => b.y > boxes[n].y || b.x >= boxes[n].x + boxes[n].w + 500));
});

test("floor parts land as a wall or an area with their name and height", () => {
  let d: Drawing = addPart(emptyDrawing(), ids(), "column", [100, 100]);
  d = addPart(d, ids(), "column", [2000, 100]);
  d = addPart(d, ids(), "aisle", [0, 5000]);
  assert.deepEqual(d.items.map((i) => [i.kind, i.part, i.label]), [["wall", "column", "Column 1"], ["wall", "column", "Column 2"], ["zone", "aisle", "Aisle 1"]]);
  assert.equal(d.items[0].height_mm, 4000);
});

test("a clear space is off by default and an overlap in it is advice, not a stop", () => {
  let d = placeSized(emptyDrawing(), ids(), machine(1), [2000, 2000], size("data_sheet", 2000, 2000, { clear_mm: 800 }));
  d = placeSized(d, ids(), machine(2), [4500, 2000], size("guess", 2000, 2000));
  assert.deepEqual(clearChecks(d), []);
  const on = { ...d, items: d.items.map((i, n) => (n === 0 ? { ...i, clear_mm: 800 } : i)) };
  assert.deepEqual(clearChecks(on).map((c) => [c.code, c.blocks, c.item_ids.length]), [["clearance", false, 2]]);
  assert.match(clearChecks(on)[0].message, /Station 2 is in the service space of Station 1/);
  assert.deepEqual(clearChecks({ ...on, items: on.items.map((i, n) => (n === 0 ? { ...i, clear_mm: 400 } : i)) }), []);
});

test("a size source outlives a rename: it is on the drawing, keyed by the machine", () => {
  const source: SizeSource = "confirmed";
  const d = confirmSize(placeSized(emptyDrawing(), ids(), machine(1), [0, 0], size("guess")), "nothing");
  assert.equal(confirmSize(d, d.items[0].id).items[0].size_source, source);
});
