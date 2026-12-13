import { test } from "node:test";
import assert from "node:assert/strict";
import { easeSummary, funnel, funnelBy, shouldRecord, stuckAt, validScore } from "./logic";
import { sampleEvents } from "./mock";
import type { FunnelEvent, StepKey } from "./types";

const NOW = new Date("2026-12-13T12:00:00Z");
const ev = (account: string, step: StepKey, daysAgo: number, role = "maintenance", plant = "North", line = "Line 1"): FunnelEvent =>
  ({ step, tenant: "t1", account, role, plant, line, at: new Date(NOW.getTime() - daysAgo * 86_400_000).toISOString() });

const EVENTS = [
  ev("a1", "invited", 20), ev("a1", "first_login", 19), ev("a1", "first_upload", 18),
  ev("a2", "invited", 20), ev("a2", "first_login", 19),
  ev("a3", "invited", 20),
  ev("a3", "invited", 5),                       // a repeat counts once
  ev("a4", "invited", 60), ev("a4", "first_login", 59), // outside 30 days
  ev("a5", "invited", 10, "operator", "South", "Line 9"),
];

test("counts distinct accounts per step and drop-off from the previous step", () => {
  const f = funnel(EVENTS, { now: NOW });
  assert.deepEqual(f.map((s) => s.count), [4, 2, 1, 0, 0, 0]);
  assert.equal(f[0].kept, null);
  assert.equal(f[1].kept, 0.5);
  assert.equal(f[1].dropped, 2);
  assert.equal(f[2].dropped, 1);
  assert.equal(f[3].kept, 0);
});

test("a step with nobody before it has no drop-off rate and never goes negative", () => {
  const f = funnel([ev("x", "first_upload", 1)], { now: NOW });
  assert.equal(f[2].count, 1);
  assert.equal(f[2].dropped, 0);
  assert.equal(f[2].kept, null);
  assert.deepEqual(funnel([], { now: NOW }).map((s) => s.count), [0, 0, 0, 0, 0, 0]);
});

test("filters by plant, role and the window", () => {
  assert.equal(funnel(EVENTS, { now: NOW, plant: "South" })[0].count, 1);
  assert.equal(funnel(EVENTS, { now: NOW, role: "operator" })[0].count, 1);
  assert.equal(funnel(EVENTS, { now: NOW, days: 7 })[0].count, 1);
  assert.equal(funnel(EVENTS, { now: NOW, days: 90 })[0].count, 5);
});

test("per plant and per role breakdowns", () => {
  const byPlant = funnelBy(EVENTS, "plant", { now: NOW });
  assert.deepEqual(byPlant.map((g) => [g.key, g.counts[0]]), [["North", 3], ["South", 1]]);
  const byRole = funnelBy(EVENTS, "role", { now: NOW });
  assert.deepEqual(byRole.map((g) => g.key), ["maintenance", "operator"]);
});

test("stuck accounts: reached the step, not the next, shown by role and line only", () => {
  const login = stuckAt(EVENTS, "first_login", { now: NOW });
  assert.deepEqual(login.map((a) => a.account), ["a2"]);
  const invited = stuckAt(EVENTS, "invited", { now: NOW });
  assert.deepEqual(invited.map((a) => a.account).sort(), ["a3", "a5"]);
  assert.equal(invited.find((a) => a.account === "a5")?.line, "Line 9");
  assert.deepEqual(stuckAt(EVENTS, "first_result_viewed", { now: NOW }), []);
  for (const a of invited) assert.deepEqual(Object.keys(a).sort(), ["account", "lastAt", "line", "plant", "role"]);
});

test("off means nothing is recorded; on records once per account and step", () => {
  assert.equal(shouldRecord(false, EVENTS, ev("a1", "first_login", 0)), false);
  assert.equal(shouldRecord(true, EVENTS, ev("a1", "first_login", 0)), false);
  assert.equal(shouldRecord(true, EVENTS, ev("a1", "first_stop_viewed", 0)), true);
});

test("ease answers: 1 to 5 only, summary per trigger", () => {
  assert.equal(validScore(3), true);
  assert.equal(validScore(0), false);
  assert.equal(validScore(6), false);
  assert.equal(validScore(2.5), false);
  const s = easeSummary([
    { trigger: "first_upload", tenant: "t1", score: 4, comment: "", at: "x" },
    { trigger: "first_upload", tenant: "t1", score: 2, comment: "slow", at: "x" },
    { trigger: "first_fix_logged", tenant: "t1", score: 5, comment: "", at: "x" },
  ]);
  assert.deepEqual(s.first_upload, { count: 2, average: 3, comments: 1 });
  assert.deepEqual(s.first_fix_logged, { count: 1, average: 5, comments: 0 });
});

test("sample events are synthetic and carry no personal data", () => {
  const e = sampleEvents(NOW);
  assert.ok(e.length > 30);
  assert.ok(funnel(e, { now: NOW })[0].count > funnel(e, { now: NOW })[5].count);
  for (const x of e) assert.match(x.account, /^acct-/);
  assert.ok(!JSON.stringify(e).includes("@"));
});
