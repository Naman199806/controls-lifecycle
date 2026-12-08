import { test } from "node:test";
import assert from "node:assert/strict";
import { changeLabel, currentStep, hours, missingLabel, money, parseCost, progress, rowsLabel, suggestedResults } from "./pilot-logic";
import { DEMO_HEALTH, DEMO_ONBOARDING } from "./pilot-demo";

test("money matches the rules' format", () => {
  for (const [v, s] of [[25_000, "$25K"], [125_000, "$125K"], [87_500, "$87.5K"], [1_250_000, "$1.25M"], [950, "$950"],
    [0, "$0"], [2_000_000, "$2M"], [-195_000, "-$195K"]] as const) assert.equal(money(v), s);
  assert.equal(hours(4.5), "4.5");
  assert.equal(hours(5), "5");
  assert.equal(hours(null), "—");
});

test("checklist step follows what is done", () => {
  assert.equal(currentStep(null, false), "line");
  assert.equal(currentStep({ ...DEMO_ONBOARDING, pilot: null }, false), "line");
  assert.equal(currentStep({ ...DEMO_ONBOARDING, ready_for_report: false }, false), "files");
  assert.equal(currentStep(DEMO_ONBOARDING, false), "review");
  assert.equal(currentStep(DEMO_ONBOARDING, true), "tracker");
});

test("progress and missing inputs", () => {
  assert.deepEqual(progress(DEMO_ONBOARDING.cards), { done: 3, total: 5, label: "3 of 5 files in" });
  assert.equal(missingLabel(DEMO_ONBOARDING), "Robot / HMI backups, Manuals");
});

test("change labels: lower is better", () => {
  assert.deepEqual(changeLabel({ key: "downtime_hours", label: "", baseline: 10, now: 3.5, change: -6.5 }), { text: "Down 6.5", tone: "good" });
  assert.deepEqual(changeLabel({ key: "repeat_faults", label: "", baseline: 0, now: 1, change: 1 }), { text: "Up 1", tone: "bad" });
  assert.deepEqual(changeLabel({ key: "mttr_hours", label: "", baseline: null, now: 1, change: null }), { text: "No baseline", tone: "neutral" });
});

test("rows label names the cited rows", () => {
  assert.equal(rowsLabel(["work_order:a", "work_order:b"], { "work_order:a": "WO 1" }), "WO 1, work_order:b");
  assert.equal(rowsLabel(["a", "b", "c"], {}, 2), "a, b + 1 more");
});

test("suggested results come from the report and still need a person", () => {
  const s = suggestedResults(DEMO_HEALTH);
  assert.equal(s[0].kind, "parts_found");
  assert.equal(s[0].value, DEMO_HEALTH.obsolete.no_spare);
  assert.deepEqual(s[0].evidence_ids, DEMO_HEALTH.obsolete.no_spare_evidence);
  assert.match(s[1].summary, /repeat fault/);
});

test("cost parsing", () => {
  assert.equal(parseCost("$25,000"), 25000);
  assert.equal(parseCost("-1"), null);
  assert.equal(parseCost("lots"), null);
});
