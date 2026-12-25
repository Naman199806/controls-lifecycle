import assert from "node:assert/strict";
import { test } from "node:test";
import { SHAPES } from "../machine-models/shape";
import { topView } from "./art";

test("each of the 15 shapes has its own look from above, inside its footprint", () => {
  const looks = SHAPES.map((s) => topView(s));
  assert.equal(new Set(looks.map((l) => JSON.stringify(l))).size, SHAPES.length);
  for (const shape of looks.flat()) {
    assert.ok(shape.x >= -0.01 && shape.y >= -0.01 && shape.x + shape.w <= 1.01 && shape.y + shape.h <= 1.01, JSON.stringify(shape));
  }
  assert.deepEqual(topView(null), []);
});
