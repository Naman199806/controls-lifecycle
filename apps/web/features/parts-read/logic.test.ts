import assert from "node:assert/strict";
import test from "node:test";
import { partsReadTranslator } from "../../lib/i18n/partsread-catalog";
import { notReadLines, withNotRead, type PartsNotRead } from "./logic";

const t = partsReadTranslator("en");
const stretch = (good: number, at_least = false) => ({ start: "2026-12-08T17:00:00Z", end: "2026-12-08T17:12:00Z", good, reject: 0, at_least });
const value = (over: Partial<PartsNotRead> = {}): PartsNotRead => ({ good: 40, reject: 0, at_least: false, stretches: [stretch(40)], across: [], ...over });

test("parts inside the time are part of its number", () => {
  assert.equal(withNotRead(764, value()), 804);
  assert.deepEqual(notReadLines(value(), 764, 14, t), ["804 good parts, of which 40 while not read (17:00 to 17:12 UTC)."]);
});

test("a stretch across the edge is named and added to neither side", () => {
  const got = notReadLines(value({ good: 0, stretches: [], across: [stretch(25)] }), 764, 0, t);
  assert.equal(got.length, 1);
  assert.match(got[0], /^25 good parts made while not read \(17:00 to 17:12 UTC\) cross the edge/);
});

test("a reset says at least", () => {
  const got = notReadLines(value({ good: 7, at_least: true, stretches: [stretch(7, true)] }), 100, 0, t);
  assert.match(got[0], /^At least 107 good parts, of which at least 7/);
  assert.match(got[1], /reset while not read/);
});

test("nothing to say", () => assert.deepEqual(notReadLines(null, 5, 0, t), []));
