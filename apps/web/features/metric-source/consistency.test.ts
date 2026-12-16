/** One line, one week: every page's own payload shape must read as the same strings, and no page may bring back its
 *  own KPI formatter. The browser half is tests/browser/specs/one-number.spec.ts. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { changeOf, goalLine, statusLabel, statusOf, tooltipText } from "./reading";
import { goalFor, lastWeeks } from "./context";
import { formatMetric, fromRatio, minutesText, ratioText } from "./format";

/** The seeded line: OEE 70.6% and 412.4 minutes down, as each API words it. */
const RATIO = 0.706;
const DOWN = 412.4;

test("OEE reads the same whether a page holds a ratio (rules.kpi) or a percent (KPI library)", () => {
  const pages = {
    rollup: formatMetric(fromRatio(RATIO), "%"),          // plant overview and plant hub
    weeklyReview: ratioText(RATIO),
    lineKpis: ratioText(RATIO),
    machine: formatMetric(fromRatio(RATIO), "%"),
    myLines: formatMetric(70.6, "%"),                     // already a percent
    meHub: formatMetric(70.6, "%"),
    kpiLibrary: formatMetric(70.60000000000001, "%"),
  };
  assert.deepEqual([...new Set(Object.values(pages))], ["71%"]);
});

test("downtime reads the same everywhere", () => {
  const pages = { rollup: minutesText(DOWN), weeklyReview: minutesText(DOWN), myLines: formatMetric(DOWN, "min"), focus: formatMetric(DOWN, "minutes") };
  assert.deepEqual([...new Set(Object.values(pages))], ["412 min"]);
});

test("good or bad follows the definition's direction", () => {
  assert.deepEqual(changeOf("oee", 72, 70), { text: "+2.0 pts vs last period", tone: "success" });
  assert.deepEqual(changeOf("downtime_minutes", 72, 60), { text: "+12 min vs last period", tone: "danger" });
  assert.equal(changeOf("downtime_minutes", 60, 60)?.tone, "neutral");
  assert.equal(changeOf("oee", null, 60), null);
});

test("status, tooltip and goal wording", () => {
  assert.equal(statusOf(null, "live"), "no_data");
  assert.equal(statusLabel("partial", 79.6), "Partial, 80% coverage");
  const tip = tooltipText({ kpi: "oee", owner: { id: "l1", name: "Line 2" }, period: "2026-W50", status: "live" });
  for (const part of ["OEE · Line 2", "Formula: ", "Source: ISO 22400-2", "Period: 2026-W50", "Data: Live"]) assert.ok(tip.includes(part), part);
  assert.equal(goalLine("oee", 85), "Goal 85%");
  assert.equal(goalLine("oee", null), "No goal set");
});

test("goal and four-week trend are picked from the server's rows", () => {
  const g = (target: number, due: string, status = "on_track") => ({ kpi_key: "oee", owner_id: "l1", target, due, status });
  assert.equal(goalFor([g(70, "2026-03-31"), g(75, "2026-12-31"), g(90, "2027-03-31", "proposed")], "oee", "l1"), 75);
  assert.equal(goalFor([], "oee", "l1"), null);
  const weeks = [5, 1, 4, 2, 3].map((n) => ({ period_start: `2026-11-0${n}`, value: n }));
  assert.deepEqual(lastWeeks(weeks), [2, 3, 4, 5]);
});

/** Pages whose numbers these components own (brief 236). */
const MIGRATED = ["cockpit", "connections", "contribution", "focus", "goals", "home", "kpi-library", "kpis", "line-sim",
  "lines", "live", "loss-tree", "machines", "me-hub", "my-lines", "personas", "plant-hub", "rollup", "scorecard", "weekly-review"];
const OLD_HELPER = /(function|const)\s+(formatPct|pct|pctText|formatMinutes|minutesLabel|minutesText|signedMinutes|kpiText|percent|minutes)\b\s*(=\s*\(|\()/;

test("no migrated page formats a KPI with a helper of its own", () => {
  const root = fileURLToPath(new URL("..", import.meta.url));
  const own: string[] = [];
  for (const feature of MIGRATED) {
    for (const file of readdirSync(`${root}/${feature}`)) {
      if (!/\.tsx?$/.test(file) || file.includes(".test.") || file.includes("demo-data") || file.includes("mock")) continue;
      if (OLD_HELPER.test(readFileSync(`${root}/${feature}/${file}`, "utf8"))) own.push(`${feature}/${file}`);
    }
  }
  assert.deepEqual(own, []);
});
