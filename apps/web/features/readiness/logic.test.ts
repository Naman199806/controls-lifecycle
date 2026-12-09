import { test } from "node:test";
import assert from "node:assert/strict";
import { band, canCount, partCount, partPercent, unlocksLabel } from "./logic";
import { mockReadiness } from "./mock";

test("bands", () => {
  assert.equal(band(0), "low");
  assert.equal(band(39), "low");
  assert.equal(band(40), "partial");
  assert.equal(band(75), "good");
});

test("part wording", () => {
  const p = { key: "manuals", label: "", weight: 20, have: 1, total: 3, points: 6.7 };
  assert.equal(partCount(p), "1 of 3");
  assert.equal(partPercent(p), 33);
  assert.equal(partCount({ ...p, key: "kpi", have: 0, total: 1 }), "Not connected");
  assert.equal(partCount({ ...p, key: "stewards", have: 1, total: 2 }), "Owner or backup only");
  assert.equal(partCount({ ...p, key: "fault_history", have: 3, total: 6 }), "3 of 6 months");
  assert.equal(partPercent({ ...p, total: 0, have: 0 }), 0);
});

test("unlocks label", () => {
  assert.equal(unlocksLabel(14), "Unlocks 14 answers");
  assert.equal(unlocksLabel(1), "Unlocks 1 answer");
  assert.match(unlocksLabel(0), /raises the score/);
});

test("sample line is messy: low score, ten fixes, weights add to 100", () => {
  const r = mockReadiness("line-1");
  assert.equal(band(r.score), "low");
  assert.equal(r.fixes.length, 10);
  assert.equal(r.parts.reduce((a, p) => a + p.weight, 0), 100);
  assert.equal(r.fixes[0].text, "Upload the manual for Line 2 labeller: 14 past faults would get a cited answer.");
  assert.ok(canCount(r).cannot > canCount(r).can);
});
