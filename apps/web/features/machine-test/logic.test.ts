import assert from "node:assert/strict";
import { test } from "node:test";
import { counterValue, phoneState, standing } from "./logic";

const tap = (kind: string, value: number | null = null) => ({ kind, value, at: "2026-12-01T08:00:00Z" }) as never;

test("an undo takes back the tap before it", () => {
  const taps = [tap("stopped"), tap("running"), tap("stopped"), tap("undo")];
  assert.equal(standing(taps).length, 2);
  assert.equal(phoneState(taps).stopped, false);
});

test("the phone knows what was last said", () => {
  const s = phoneState([tap("counter_start", 12), tap("stopped"), tap("cable_out")]);
  assert.deepEqual([s.stopped, s.start, s.end, s.cable], [true, 12, null, "out"]);
  assert.equal(phoneState([tap("cable_skip")]).cable, "skipped");
});

test("a counter is a whole number", () => {
  assert.equal(counterValue(" 1040 "), 1040);
  for (const bad of ["", "-1", "1.5", "12a"]) assert.equal(counterValue(bad), null);
});
