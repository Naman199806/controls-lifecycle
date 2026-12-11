import { test } from "node:test";
import assert from "node:assert/strict";
import { answerText, answerTone, pct, points, scatter, sortedShifts, tileText } from "./logic";
import { sampleKpiCheck } from "./sample";

const check = sampleKpiCheck("line-a1", "Filler line 1");

test("formatting", () => {
  assert.equal(pct(0.8174), "81.7%");
  assert.equal(pct(null), "—");
  assert.equal(points(2.46), "+2.5 pts");
  assert.equal(points(-0.04), "0.0 pts");
  assert.equal(points(null), "—");
});

test("the sample follows the rules: misses and the coverage warning are real", () => {
  const warned = check.shifts.filter((s) => s.coverage_warning);
  assert.equal(warned.length, 1);
  assert.ok(warned[0].misses.includes("availability"));
  for (const s of check.shifts) {
    for (const v of s.values) {
      assert.equal(v.within_tolerance, Math.abs(v.difference_points!) <= 2);
    }
    assert.deepEqual(s.misses, s.values.filter((v) => v.within_tolerance === false).map((v) => v.kpi));
  }
  const oee = check.tiles.find((t) => t.kpi === "oee")!;
  assert.equal(oee.compared, check.shifts.length);
  assert.equal(oee.within, check.shifts.filter((s) => !s.misses.includes("oee")).length);
});

test("answer sentence and tone", () => {
  const t = check.tiles.find((x) => x.kpi === "availability")!;
  assert.match(answerText(check, "availability"), new RegExp(`within 2 points of the plant's own number on ${t.within} of ${t.compared} shifts`));
  assert.equal(tileText(t, 2), `${t.within} of ${t.compared} shifts within 2 points`);
  const none = sampleKpiCheck("x", "Line 2", false);
  assert.match(answerText(none, "oee"), /no plant-reported KPIs/);
  assert.equal(answerTone(none, "oee"), "neutral");
  assert.equal(tileText(none.tiles[0], 2), "No plant values to compare");
});

test("scatter: misses flagged, axis covers every point, missing values skipped", () => {
  const g = scatter(check.shifts, "availability");
  assert.equal(g.points.length, check.shifts.length);
  assert.ok(g.points.some((p) => p.miss && p.warned));
  for (const p of g.points) assert.ok(p.x >= g.lo && p.x <= g.hi && p.y >= g.lo && p.y <= g.hi);
  const none = scatter(sampleKpiCheck("x", "y", false).shifts, "oee");
  assert.equal(none.points.length, 0);
  assert.equal(none.skipped, 10);
});

test("misses first puts the biggest miss on top", () => {
  const rows = sortedShifts(check.shifts, "availability", true);
  assert.ok(rows[0].misses.includes("availability"));
  assert.equal(sortedShifts(check.shifts, "availability", false)[0].key, check.shifts[0].key);
});
