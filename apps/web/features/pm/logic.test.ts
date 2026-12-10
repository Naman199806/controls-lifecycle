import assert from "node:assert/strict";
import { test } from "node:test";
import { DEMO_PFMEA, DEMO_PM_OVERVIEW, DEMO_PM_RECOMMENDATIONS, DEMO_PM_TASKS } from "./demo-data";
import {
  changeCount, interval, intervalChange, lineTiles, parseRating, pmView, sortPfmea, sortRecommendations, tasksByStatus,
} from "./logic";
import type { PmRecommendation } from "./types";

const rec = (over: Partial<PmRecommendation>): PmRecommendation => ({ ...DEMO_PM_RECOMMENDATIONS[0], ...over });

test("views default to recommendations", () => {
  assert.equal(pmView(null), "recommendations");
  assert.equal(pmView("pfmea"), "pfmea");
  assert.equal(pmView("audit"), "audit");
  assert.equal(pmView("nope"), "recommendations");
});

test("changes and data-backed rows come first; keep and not-enough-data last", () => {
  const got = sortRecommendations([
    rec({ id: "k", action: "keep", data_status: "not_enough_data" }),
    rec({ id: "s", action: "shorten" }),
    rec({ id: "d", action: "shorten", status: "accepted" }),
    rec({ id: "a", action: "add" }),
  ]).map((r) => r.id);
  assert.deepEqual(got, ["s", "a", "k", "d"]);
  assert.equal(changeCount(DEMO_PM_RECOMMENDATIONS), 3);
});

test("intervals read like a planner says them", () => {
  assert.equal(interval(14), "every 2 wk");
  assert.equal(interval(60), "every 60 d");
  assert.equal(interval(null, 500), "every 500 op. h");
  assert.equal(interval(null), "no interval");
  assert.equal(intervalChange(rec({ action: "shorten", current_interval_days: 60, proposed_interval_days: 19 })),
    "every 60 d → every 19 d");
  assert.equal(intervalChange(rec({ action: "add", current_interval_days: null, proposed_interval_days: null })),
    "new, interval from the manual");
});

test("suggested tasks are separated for review", () => {
  const g = tasksByStatus(DEMO_PM_TASKS);
  assert.equal(g.suggested.length, 1);
  assert.equal(g.suggested[0].source, "manual_ai");
  assert.ok(g.suggested[0].citation?.quote);
  assert.equal(g.active.length, 4);
});

test("PFMEA: high priority first, unscored before low", () => {
  const order = sortPfmea(DEMO_PFMEA.items).map((i) => i.score.action_priority);
  assert.equal(order[0] === "H" || order[0] === "M" || order[0] === null, true);
  const ranks = order.map((a) => (a === "H" ? 0 : a === "M" ? 1 : a === null ? 1.5 : 2));
  assert.deepEqual(ranks, [...ranks].sort((a, b) => a - b));
});

test("line tiles and ratings", () => {
  const t = lineTiles(DEMO_PM_OVERVIEW);
  assert.equal(t[0].value, DEMO_PM_OVERVIEW.counts.proposed);
  assert.equal(parseRating(""), null);
  assert.equal(parseRating("7"), 7);
  assert.equal(parseRating("11"), "invalid");
  assert.equal(parseRating("2.5"), "invalid");
});
