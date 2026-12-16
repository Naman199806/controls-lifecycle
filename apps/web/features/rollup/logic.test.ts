import assert from "node:assert/strict";
import test from "node:test";
import { lineList } from "./logic";

test("a loss names its lines, largest first, and counts the rest", () => {
  const l = ["A", "B", "C", "D"].map((n, i) => ({ line_name: n, minutes: 40 - i }));
  assert.equal(lineList(l, 2), "A (40 min), B (39 min) and 2 more");
});
