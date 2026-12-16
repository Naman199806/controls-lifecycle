import assert from "node:assert/strict";
import test from "node:test";
import { lineList, minutesText, pctText, pctValue, signedMinutes } from "./logic";

test("no data is a dash, never 0%", () => {
  assert.equal(pctText(null), "—");
  assert.equal(pctValue(undefined), null);
  assert.equal(pctText(0), "0.0%");
  assert.equal(pctText(0.7456), "74.6%");
});

test("minutes carry their unit and a gain its sign", () => {
  assert.equal(minutesText(1234.4), "1,234 min");
  assert.equal(signedMinutes(64), "+64 min");
  assert.equal(signedMinutes(-5), "-5 min");
});

test("a loss names its lines, largest first, and counts the rest", () => {
  const l = ["A", "B", "C", "D"].map((n, i) => ({ line_name: n, minutes: 40 - i }));
  assert.equal(lineList(l, 2), "A (40 min), B (39 min) and 2 more");
});
