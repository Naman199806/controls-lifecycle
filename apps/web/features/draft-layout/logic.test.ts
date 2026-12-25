import assert from "node:assert/strict";
import { test } from "node:test";
import { describeRow, moveRow, setPlace, sizeText, tidyOrder } from "./logic";

const rows = (...p: string[]) => p.map((place, i) => ({ machine_id: `m${i + 1}`, place: place as "next" | "beside" | "branch" }));
const ids = (o: { machine_id: string }[]) => o.map((e) => e.machine_id).join(" ");
const places = (o: { place: string }[]) => o.map((e) => e.place).join(" ");

test("a row dragged to another place keeps the others in order", () => {
  const o = rows("next", "next", "next");
  assert.equal(ids(moveRow(o, 2, 0)), "m3 m1 m2");
  assert.equal(ids(moveRow(o, 0, 9)), "m2 m3 m1");
  assert.equal(moveRow(o, 1, 1), o);
});

test("the first row always starts the line, and nothing stands beside a branch", () => {
  assert.equal(places(tidyOrder(rows("beside", "branch", "next"))), "next branch next");
  assert.equal(places(tidyOrder(rows("next", "branch", "beside"))), "next branch branch");
  assert.equal(places(moveRow(rows("next", "beside", "next"), 1, 0)), "next next next");
  assert.equal(places(setPlace(rows("next", "next"), 1, "beside")), "next beside");
  assert.equal(places(setPlace(rows("next", "next"), 0, "beside")), "next next");
});

test("each row says where it stands, in words", () => {
  const o = rows("next", "beside", "next", "branch", "branch", "next");
  const name = (id: string) => `Sample ${id}`;
  assert.deepEqual(o.map((_, i) => describeRow(o, i, name)), [
    "Start of the line", "Side by side with Sample m1", "After Sample m1 and Sample m2", "Side branch off Sample m3",
    "Side branch, after Sample m4", "After Sample m3",
  ]);
});

test("a size is shown in metres", () => {
  assert.equal(sizeText({ width_mm: 2500, depth_mm: 1400, height_mm: 1800 }), "2.5 × 1.4 m, 1.8 m high");
});
