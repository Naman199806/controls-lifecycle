import { test } from "node:test";
import assert from "node:assert/strict";
import { DWELL_MS, JUMP_MS, tvStart, tvStep } from "./tv";

const step = (s: ReturnType<typeof tvStart>, now: number, stopped: string[], views = 3) => tvStep(s, now, { views, stopped });

test("turns between the chosen views, one after the other and round again", () => {
  let s = step(tvStart(0), 0, []);
  const seen = [s.index];
  for (let t = 1; t <= 3; t++) seen.push((s = step(s, t * DWELL_MS, [])).index);
  assert.deepEqual(seen, [0, 1, 2, 0]);
  assert.equal(step(s, 3 * DWELL_MS + 100, []).index, 0);
});

test("a stop that was already there when the screen opened is not a new stop", () => {
  const s = step(tvStart(0), 0, ["a"]);
  assert.equal(s.jump, null);
  assert.equal(step(s, 1000, ["a"]).jump, null);
});

test("jumps to a new stop, stays, then goes on turning", () => {
  let s = step(tvStart(0), 0, []);
  s = step(s, 1000, ["b"]);
  assert.equal(s.jump, "b");
  assert.equal(step(s, 1000 + JUMP_MS - 1, ["b"]).jump, "b");
  s = step(s, 1000 + JUMP_MS, ["b"]);
  assert.equal(s.jump, null);
  assert.equal(step(s, 1000 + JUMP_MS + 500, ["b"]).jump, null, "the same stop does not take the screen again");
});

test("running again ends the jump; stopping again is a new stop; the newest of two wins", () => {
  let s = step(step(tvStart(0), 0, []), 100, ["a"]);
  s = step(s, 200, []);
  assert.equal(s.jump, null);
  assert.equal(step(s, 300, ["a"]).jump, "a");
  assert.equal(step(step(s, 300, ["a"]), 400, ["a", "c"]).jump, "c");
});

test("one view or none: nothing to turn", () => {
  assert.equal(step(step(tvStart(0), 0, [], 1), 5 * DWELL_MS, [], 1).index, 0);
  assert.equal(step(step(tvStart(0), 0, [], 0), DWELL_MS, [], 0).index, 0);
});
