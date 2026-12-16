import assert from "node:assert/strict";
import { test } from "node:test";
import { buildTree, sampleCascade, statusBadge, targetLine, trendLine } from "./logic";
import { sample, sampleGoals } from "./mock";

test("the tree runs company, plant, department, team, person", () => {
  const rows = buildTree(sampleGoals());
  assert.deepEqual(rows.slice(0, 4).map((r) => [r.goal.owner_kind, r.depth]), [["company", 0], ["plant", 1], ["department", 2], ["team", 3]]);
  assert.equal(rows.length, sampleGoals().length);
});

test("a goal whose parent is hidden starts its own branch", () => {
  const rows = buildTree(sampleGoals().filter((g) => g.owner_kind === "person"));
  assert.ok(rows.length > 0 && rows.every((r) => r.depth === 0));
});

test("status words", () => {
  assert.equal(statusBadge({ status: "proposed", agreement: "sent_back", has_data: true }).label, "Sent back");
  assert.equal(statusBadge({ status: "proposed", agreement: "proposed", has_data: true }).label, "Waiting to be agreed");
  assert.equal(statusBadge({ status: "at_risk", agreement: "accepted", has_data: false }).label, "No data yet");
  assert.equal(statusBadge({ status: "off_track", agreement: "accepted", has_data: true }).label, "Off track");
});

test("target and trend lines", () => {
  const g = sampleGoals()[0];
  assert.match(targetLine(g), /1,000 min to 900 min by/);
  assert.match(trendLine(g), /Trend reaches/);
  assert.equal(trendLine({ ...g, has_data: false }), "No data yet");
});

test("children of an amount must add up", () => {
  const all = sampleGoals();
  const team = all.find((g) => g.owner_kind === "team")!;
  const check = sampleCascade(team, all.filter((g) => g.parent_goal_id === team.id));
  assert.equal(check.rule, "sum");
  assert.equal(check.gap, 20);
});

test("the sample agrees a proposal and keeps history", () => {
  sample.respond("g-ben", true, "");
  const d = sample.detail("g-ben");
  assert.equal(d.goal.agreement, "accepted");
  assert.equal(d.history.at(-1)?.action, "accepted");
});
