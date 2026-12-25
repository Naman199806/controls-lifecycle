import assert from "node:assert/strict";
import { test } from "node:test";
import { fitView, mmPerPx, nameRooms, pinchView, placeBar, shortName, machineNames, toMm, toPx, wheelAction, zoomAt } from "./view";
import { emptyDrawing } from "./logic";

const size = { w: 1000, h: 500 };
const view = { x: 0, y: 0, w: 10_000, h: 10_000 };

test("screen and floor positions convert both ways, with the drawing centred in a wider box", () => {
  assert.equal(mmPerPx(view, size), 20);
  assert.deepEqual(toMm(view, size, [250, 0]), [0, 0]);
  assert.deepEqual(toMm(view, size, [500, 250]), [5000, 5000]);
  assert.deepEqual(toPx(view, size, [5000, 5000]), [500, 250]);
});

test("zoom keeps the point under the pointer, within limits", () => {
  const z = zoomAt(view, [2500, 5000], 0.5);
  assert.deepEqual(z, { x: 1250, y: 2500, w: 5000, h: 5000 });
  assert.equal(zoomAt(view, [0, 0], 1e-9).w, 1000);
  assert.ok(zoomAt(view, [0, 0], 1e9).w <= 40_000_000);
});

test("the wheel scrolls the page unless Ctrl is held or the drawing is in use", () => {
  assert.equal(wheelAction({ ctrlKey: false, metaKey: false }, false), "scroll");
  assert.equal(wheelAction({ ctrlKey: true, metaKey: false }, false), "zoom");
  assert.equal(wheelAction({ ctrlKey: false, metaKey: true }, false), "zoom");
  assert.equal(wheelAction({ ctrlKey: false, metaKey: false }, true), "pan");
});

test("two fingers: spreading zooms in, moving both pans", () => {
  const spread = pinchView(view, size, [[400, 250], [600, 250]], [[300, 250], [700, 250]]);
  assert.equal(spread.w, 5000);
  assert.deepEqual(toMm(spread, size, [500, 250]), [5000, 5000]);
  const moved = pinchView(view, size, [[400, 250], [600, 250]], [[500, 250], [700, 250]]);
  assert.deepEqual([moved.w, moved.x, moved.y], [10_000, -2000, 0]);
});

test("fit shows the whole floor with a margin", () => {
  const v = fitView(emptyDrawing(30_000, 12_000));
  assert.ok(v.x < 0 && v.w > 30_000 && v.y < 0 && v.h > 12_000);
});

test("the bar sits above what is picked, else below, and stays inside the drawing", () => {
  const bar = { w: 200, h: 50 }, area = { w: 800, h: 600 };
  assert.deepEqual(placeBar({ left: 300, top: 200, right: 400, bottom: 300 }, bar, area), { left: 250, top: 142 });
  assert.deepEqual(placeBar({ left: 0, top: 20, right: 40, bottom: 80 }, bar, area), { left: 4, top: 88 });
  assert.deepEqual(placeBar({ left: 780, top: 10, right: 800, bottom: 590 }, bar, area), { left: 596, top: 4 });
});

test("a name too long for its box becomes its number, else keeps both ends; too little room shows none", () => {
  assert.equal(shortName("Cap press", 12), "Cap press");
  assert.equal(shortName("Sample machine 25", 11), "25");
  assert.equal(shortName("Sample machine line", 11), "Sampl…line");
  assert.equal(shortName("Sample machine 25", 11, false), "Sampl…ne 25", "another machine is 25 too");
  assert.equal(shortName("Sample machine line", 5), "");
});

test("a name gets the room up to the next name on its height, and all it wants when alone", () => {
  const box = (id: string, x: number, y: number, w = 10) => ({ id, x, y, w, h: 10 });
  const rooms = nameRooms([box("a", 0, 0), box("b", 30, 0), box("c", 100, 2), box("d", 0, 50)], 5);
  assert.equal(rooms.get("a"), 30);
  assert.equal(rooms.get("b"), 30);
  assert.equal(rooms.get("c"), 70);
  assert.equal(rooms.get("d"), Infinity);
});

test("when a full name does not fit but its last number does, the number is shown", () => {
  assert.equal(shortName("Sample machine 25", 5), "25");
  assert.equal(shortName("Sample machine 25", 2), "25");
  assert.equal(shortName("Sample machine 25", 1), "");
  assert.equal(shortName("Cap press", 4), "");
});

test("where numbers do not fit side by side they go in turn under and over", () => {
  const row = [1, 2, 3, 4].map((n) => ({ id: `m${n}`, name: `Sample machine ${n + 20}`, x: (n - 1) * 10, y: 0, w: 4, h: 4 }));
  const got = machineNames(row, 8, 5);
  assert.deepEqual([...got.values()].map((n) => n.text), ["21", "22", "23", "24"]);
  assert.deepEqual([...got.values()].map((n) => n.over), [false, true, false, true]);
  assert.equal(machineNames([row[0]], 8, 5).get("m1")!.text, "Sample machine 21", "alone, it has all the room");
});
