import assert from "node:assert/strict";
import { test } from "node:test";
import { addBelt } from "./belts";
import { compare, summaryLines } from "./compare";
import { addShape, emptyDrawing, moveItem, placeMachine, removeItem, rotateItem, updateLink } from "./logic";
import type { Drawing } from "./types";

let n = 0;
const newId = () => `00000000-0000-4000-8000-${String(++n).padStart(12, "0")}`;

/** Sample line: three machines joined by two belts. */
function line(): Drawing {
  let d = emptyDrawing(60_000, 12_000);
  for (const [i, name] of ["Filler", "Capper", "Labeller"].entries()) d = placeMachine(d, newId(), { id: `m${i + 1}`, name }, [2000 + i * 6000, 4000]);
  const [a, b, c] = d.items;
  d = addBelt(d, a.id, b.id, newId);
  return addBelt(d, b.id, c.id, newId);
}
const texts = (before: Drawing, after: Drawing, approved: { id: string; name: string; machine_ids: string[] }[] = []) =>
  summaryLines(compare(before, after, { unit: "m", approved }));

test("nothing changed says so", () => {
  const d = line();
  const c = compare(d, d, { unit: "m" });
  assert.equal(c.changed, false);
  assert.deepEqual(summaryLines(c), []);
});

test("a move says how far, in the person's unit, and a small wobble is not a move", () => {
  const d = line();
  const moved = moveItem(d, d.items[0].id, 0, 1200, 0);
  assert.ok(texts(d, moved).some((t) => t === "Filler moved 1.2 m"));
  assert.ok(compare(d, moved, { unit: "ft" }).moved[0].text.includes("′"));
  assert.equal(compare(d, moveItem(d, d.items[0].id, 0, 5, 0), { unit: "m" }).moved.length, 0);
});

test("added, removed and turned are named; a removed machine takes its belts", () => {
  const d = line();
  const with_wall = addShape(d, newId(), "wall", [1000, 1000], [5000, 1000], 100);
  assert.ok(texts(d, with_wall).some((t) => t.endsWith("added")));
  const gone = removeItem(d, d.items.find((i) => i.label === "Capper")!.id);
  const out = texts(d, gone);
  assert.ok(out.includes("Capper removed"));
  assert.ok(out.includes("Belt Filler to Capper removed"));
  assert.ok(out.includes("Belt Capper to Labeller removed"));
  assert.ok(texts(d, rotateItem(d, d.items[0].id, 90)).some((t) => t.startsWith("Filler turned 90°")));
});

test("a machine taken off and put back is a move, not a removal and an addition", () => {
  const d = line();
  const old = d.items[0];
  const again = placeMachine(removeItem(d, old.id), newId(), { id: "m1", name: "Filler" }, [2000, 7000]);
  const c = compare(d, again, { unit: "m" });
  assert.equal(c.added.length, 0);
  assert.equal(c.removed.length, 0);
  assert.equal(c.moved.length, 1);
});

test("a belt's flow settings are a belt change", () => {
  const d = line();
  const c = compare(d, updateLink(d, d.links[0].id, { buffer_units: 12 }), { unit: "m" });
  assert.deepEqual(c.belts.map((b) => b.text), ["Belt Filler to Capper changed"]);
});

test("what this touches: the constraint, the flow and an approved area pointing at a removed machine", () => {
  const d = line();
  const gone = removeItem(d, d.items.find((i) => i.label === "Capper")!.id);
  const approved = [{ id: "a1", name: "Wet end", machine_ids: ["m1", "m2"] }];
  const touches = compare(d, gone, { unit: "m", approved }).touches;
  assert.ok(touches.includes("The constraint is worked out again."));
  assert.ok(touches.includes("The saved area Wet end points at a machine you removed (Capper)."), touches.join(" | "));
  const onlyWall = addShape(d, newId(), "wall", [1000, 1000], [5000, 1000], 100);
  assert.ok(!compare(d, onlyWall, { unit: "m" }).touches.includes("The constraint is worked out again."));
});

test("areas of a long line that change are said, with who moves where", () => {
  let d = emptyDrawing(200_000, 12_000);
  for (let i = 0; i < 14; i++) d = placeMachine(d, newId(), { id: `x${i}`, name: `Sample ${i + 1}` }, [2000 + i * 6000, 4000]);
  const approved = [{ id: "a1", name: "Front", machine_ids: d.items.slice(0, 7).map((i) => i.machine_id!) }, { id: "a2", name: "Back", machine_ids: d.items.slice(7).map((i) => i.machine_id!) }];
  const gone = removeItem(d, d.items[13].id);
  const c = compare(d, gone, { unit: "m", approved });
  assert.ok(c.areas.some((a) => a.text.includes("Back")), c.areas.map((a) => a.text).join(" | "));
});
