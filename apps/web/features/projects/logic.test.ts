import assert from "node:assert/strict";
import test from "node:test";
import { budgetLine, dueLabel, groupLinks, money, milestoneState, parseAmount, paybackLine, points, targetLine, timelinePositions } from "./logic";
import type { Milestone, Payback } from "./types";

const ms = (id: string, due: string, done: string | null = null, overdue = false): Milestone => ({ id, title: id, due_date: due, done_on: done, overdue });

test("budget line says over budget in words", () => {
  assert.equal(budgetLine({ budget: 22000, actual_cost: 18500, over_budget: false }), "$18,500 spent of $22,000");
  assert.equal(budgetLine({ budget: 1000, actual_cost: 1200, over_budget: true }), "$1,200 spent of $1,000 (over budget)");
  assert.equal(budgetLine({ budget: null, actual_cost: null, over_budget: false }), "No budget set");
  assert.equal(budgetLine({ budget: 500, actual_cost: null, over_budget: false }), "nothing spent yet of $500");
});

test("target, due, points and money formatting", () => {
  assert.equal(targetLine({ kpi: "oee", kpi_baseline: 70, kpi_target: 73 }), "OEE 70.0% to 73.0%");
  assert.equal(targetLine({ kpi: "quality", kpi_baseline: null, kpi_target: null }), "Quality, no target");
  assert.equal(dueLabel({ due_date: "2026-12-01", overdue: true, status: "in_progress" }), "2026-12-01 (overdue)");
  assert.equal(dueLabel({ due_date: null, overdue: false, status: "idea" }), "No due date");
  assert.equal(points(3.1), "+3.1");
  assert.equal(points(-0.44), "-0.4");
  assert.equal(points(null), "n/a");
  assert.equal(money(null), "n/a");
});

test("payback line reads the API's status", () => {
  const base: Payback = { status: "ok", message: "m", actual_cost: 1, downtime_cost_per_hour: 1, minutes_gained_per_day: 1, value_per_day: 1, production_days_per_year: 1, value_per_year: 1, payback_months: 6.24, formula: "" };
  assert.equal(paybackLine(base), "Pays back in 6.2 months");
  assert.equal(paybackLine({ ...base, status: "no_gain", message: "No measured gain, so there is no payback." }), "No measured gain, so there is no payback.");
});

test("timeline positions are ordered by date and spread over the span", () => {
  const got = timelinePositions([ms("c", "2026-12-31"), ms("a", "2026-12-01"), ms("b", "2026-12-16")]);
  assert.deepEqual(got.map((g) => g.id), ["a", "b", "c"]);
  assert.deepEqual(got.map((g) => g.at), [0, 50, 100]);
  assert.deepEqual(timelinePositions([ms("x", "2026-12-01")]), [{ id: "x", at: 0 }]);
  assert.deepEqual(timelinePositions([]), []);
  assert.equal(milestoneState(ms("a", "2026-12-01", "2026-12-02")), "done 2026-12-02");
  assert.equal(milestoneState(ms("a", "2026-12-01", null, true)), "overdue");
});

test("links group by kind and amounts parse strictly", () => {
  const g = groupLinks([{ id: "1", kind: "roadmap_scenario", ref_id: "r", title: "Plan", href: null }]);
  assert.equal(g.roadmap_scenario.length, 1);
  assert.equal(g.improvement_proposal.length, 0);
  assert.equal(parseAmount("$22,000"), 22000);
  assert.equal(parseAmount(" "), null);
  assert.equal(parseAmount("-5"), undefined);
  assert.equal(parseAmount("abc"), undefined);
});
