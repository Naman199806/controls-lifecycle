import { test } from "node:test";
import assert from "node:assert/strict";
import { allowedEdits, editDistance, foldPhrases, isNear, synonymsOf } from "./fuzzy";

test("edit distance counts a swapped pair as one slip", () => {
  assert.equal(editDistance("conveyor", "conveyor", 2), 0);
  assert.equal(editDistance("convayor", "conveyor", 2), 1);
  assert.equal(editDistance("convyeor", "conveyor", 2), 1, "transposition");
  assert.equal(editDistance("sensr", "sensor", 2), 1);
  assert.ok(editDistance("filler", "capper", 2) > 2, "stops once it is certain");
});

test("short words get no slack and long words get two", () => {
  assert.deepEqual([2, 3, 4, 7, 8, 12].map(allowedEdits), [0, 0, 1, 1, 2, 2]);
  assert.equal(isNear("pm", "pd"), false);
  assert.equal(isNear("e41", "e42"), false);
});

test("a typo, or a word still being typed, is near", () => {
  assert.equal(isNear("convayor", "conveyor"), true);
  assert.equal(isNear("presss", "press"), true);
  assert.equal(isNear("hydrulic", "hydraulic"), true);
  assert.equal(isNear("conve", "conveyor"), true, "a prefix");
  assert.equal(isNear("filler", "capper"), false);
});

test("abbreviations and synonyms", () => {
  assert.ok(synonymsOf("VFD").includes("drive"));
  assert.ok(synonymsOf("drive").includes("vfd"));
  assert.ok(synonymsOf("e-stop").includes("emergencystop"));
  assert.ok(synonymsOf("estop").includes("emergencystop"));
  assert.deepEqual(synonymsOf("banana"), []);
});

test("two-word spellings fold to one word", () => {
  assert.equal(foldPhrases("E stop on line 2"), "estop on line 2");
  assert.equal(foldPhrases("Emergency-Stop reset"), "estop reset");
  assert.equal(foldPhrases("e-stop"), "estop");
});
