import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_LINE_KPIS, DEMO_SUMMARY } from "./demo-data";
import { changeText, emptyLineKpis, fileProblem, formatMinutes, formatPct, paretoBars, trendPoints } from "./logic";

test("percent and points formatting", () => {
  assert.equal(formatPct(0.8174), "81.7%");
  assert.equal(formatPct(null), "—");
  assert.equal(changeText({ oee_points: 2.46, availability_points: null, performance_points: null, quality_points: null, direction: "up" }),
    "+2.5 pts vs previous period");
  assert.equal(changeText({ oee_points: -0.01, availability_points: null, performance_points: null, quality_points: null, direction: "flat" }),
    "No change vs previous period");
  assert.equal(changeText({ oee_points: null, availability_points: null, performance_points: null, quality_points: null, direction: "unknown" }),
    "No previous period to compare");
});

test("minutes read as hours past an hour", () => {
  assert.equal(formatMinutes(25), "25 min");
  assert.equal(formatMinutes(144), "2 h 24 min");
  assert.equal(formatMinutes(120), "2 h");
  assert.equal(formatMinutes(7.5), "7.5 min");
  assert.equal(formatMinutes(null), "—");
});

test("pareto bars scale to the biggest loss and keep the cumulative line", () => {
  const bars = paretoBars(DEMO_LINE_KPIS.pareto_reason);
  assert.equal(bars[0].width, 1);
  assert.ok(bars.every((b, i) => i === 0 || b.width <= bars[i - 1].width));
  assert.ok(Math.abs(bars[bars.length - 1].cumulative - 1) < 1e-9);
  assert.deepEqual(paretoBars([]), []);
});

test("trend points: one per day with OEE, gaps for days without counts", () => {
  const pts = trendPoints(DEMO_LINE_KPIS.trend, 300, 100);
  assert.equal(pts.length, DEMO_LINE_KPIS.trend.length);
  assert.ok(pts.every((p) => p.x >= 0 && p.x <= 300 && p.y !== null && p.y >= 0 && p.y <= 100));
  const gap = trendPoints([{ ...DEMO_LINE_KPIS.trend[0], oee: null }], 300, 100);
  assert.equal(gap[0].y, null);
});

test("demo data is consistent: OEE = A x P x Q and the summary matches the line", () => {
  const c = DEMO_LINE_KPIS.current;
  assert.ok(Math.abs((c.oee ?? 0) - (c.availability ?? 0) * (c.performance ?? 0) * (c.quality ?? 0)) < 1e-9);
  assert.equal(DEMO_SUMMARY.current.oee, c.oee);
  assert.equal(DEMO_SUMMARY.top_loss?.machine_id, DEMO_LINE_KPIS.top_losses[0].machine_id);
});

test("empty line report for lines without imports", () => {
  const e = emptyLineKpis("l1", "Line 1", "2026-12-07T00:00:00Z", 7);
  assert.equal(e.current.oee, null);
  assert.equal(e.top_losses.length, 0);
  assert.equal(e.window.days, 7);
});

test("file problems before upload", () => {
  assert.equal(fileProblem({ name: "stops.csv", size: 10 }), null);
  assert.equal(fileProblem({ name: "stops.xlsx", size: 10 }), null);
  assert.match(fileProblem({ name: "stops.xls", size: 10 }) ?? "", /xlsx/);
  assert.match(fileProblem({ name: "big.csv", size: 6 * 1024 * 1024 }) ?? "", /5 MB/);
});
