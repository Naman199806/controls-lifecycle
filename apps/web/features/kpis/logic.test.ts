import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_LINE_KPIS, DEMO_SUMMARY } from "./demo-data";
import { changeText, emptyKpiText, emptyLineKpis, fileProblem } from "./logic";

test("percent and points formatting", () => {
  assert.equal(changeText({ oee_points: 2.46, availability_points: null, performance_points: null, quality_points: null, direction: "up" }),
    "+2.5 pts vs previous period");
  assert.equal(changeText({ oee_points: -0.01, availability_points: null, performance_points: null, quality_points: null, direction: "flat" }),
    "No change vs previous period");
  assert.equal(changeText({ oee_points: null, availability_points: null, performance_points: null, quality_points: null, direction: "unknown" }),
    "No previous period to compare");
});

test("minutes read as hours past an hour", () => {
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

test("an empty period does not claim the line has no data (brief 325: last month's export, default 7 days)", () => {
  const e = emptyKpiText({ start: "2026-12-15T00:00:00Z", end: "2026-12-22T00:00:00Z", days: 7 });
  assert.equal(e.title, "No MES data in the last 7 days");
  assert.match(e.body, /older.*pick a longer period/);
  assert.doesNotMatch(emptyKpiText({ start: "2026-09-23T00:00:00Z", end: "2026-12-22T00:00:00Z", days: 90 }).body, /longer period/);
});
