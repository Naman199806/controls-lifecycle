import assert from "node:assert/strict";
import { test } from "node:test";
import { PAPERS, scaleBar, scaleFor } from "./print-scale";

test("the scale is a round one, the largest drawing that fits the paper", () => {
  assert.equal(scaleFor(27_000, 12_000, PAPERS.a4), 100);
  assert.equal(scaleFor(30_000, 12_000, PAPERS.a4), 150);
  assert.equal(scaleFor(30_000, 12_000, PAPERS.a3), 75);
  for (const [w, d] of [[5000, 5000], [303_000, 12_000], [10_000_000, 10_000_000]]) {
    const s = scaleFor(w, d, PAPERS.a4);
    assert.ok(w / s <= PAPERS.a4.w && d / s <= PAPERS.a4.h, `${w}x${d} at 1:${s}`);
  }
});

test("the scale bar is a round length that fits 60 mm of paper, true at the scale", () => {
  assert.deepEqual(scaleBar(100, "m"), { floor_mm: 5000, paper_mm: 50, label: "5 m" });
  assert.deepEqual(scaleBar(200, "m"), { floor_mm: 10_000, paper_mm: 50, label: "10 m" });
  const ft = scaleBar(100, "ft");
  assert.equal(ft.label, "10′");
  assert.equal(ft.paper_mm, 30.48);
});
