import assert from "node:assert/strict";
import { test } from "node:test";
import { freshState, PERSONAS, sampleOverview, type SampleState } from "./fake";
import { flow, itemsFromText, mailtoHref, setupCounts, smsHref, stepsFor } from "./logic";
import type { DepartmentKey } from "./types";

const DEPARTMENTS = Object.keys(PERSONAS) as DepartmentKey[];
const view = (as: DepartmentKey, s: Partial<SampleState> = {}, o: { noData?: boolean; noGoals?: boolean } = {}) =>
  sampleOverview({ as, noData: !!o.noData, noGoals: !!o.noGoals }, { ...freshState(), ...s });
const status = (v: ReturnType<typeof view>) => v.steps.map((x) => `${x.key}:${x.status}`);

test("all eight departments: the same order, their own action, at most five steps", () => {
  assert.equal(DEPARTMENTS.length, 8);
  for (const d of DEPARTMENTS) {
    assert.deepEqual(view(d).steps.map((s) => s.key), ["sign_in", "patch", "action", "numbers", "goals"]);
    assert.equal(view(d).action!.title, PERSONAS[d].action.title);
  }
  assert.equal(new Set(DEPARTMENTS.map((d) => PERSONAS[d].action.title)).size, 8);
});

test("no proposed goals: the step is not there at all", () => {
  const v = view("quality", {}, { noGoals: true });
  assert.ok(!v.steps.some((s) => s.key === "goals"));
  assert.equal(v.goals.length, 0);
  assert.deepEqual(stepsFor(null), ["sign_in", "patch", "numbers"]);
});

test("skip moves on; resuming lands on the first open step", () => {
  assert.equal(view("production").current, "patch");
  assert.equal(view("production", { skipped: ["patch", "action"] }).current, "numbers");
  assert.deepEqual(status(view("production", { skipped: ["patch"], step3: true })).slice(1, 3), ["patch:skipped", "action:done"]);
  assert.equal(flow(["sign_in", "patch"], ["sign_in", "patch"], ["patch"])[1].status, "done");
});

test("a change request leaves the patch as it is", () => {
  assert.deepEqual(view("production", { requests: 1 }).patch, view("production").patch);
});

test("a plant with no data gets the labelled sample line, never its own numbers", () => {
  const v = view("production", {}, { noData: true });
  assert.ok(v.action!.sample);
  assert.equal(v.action!.href, "/try");
  assert.match(v.action!.detail, /Sample line/);
  assert.ok(v.numbers.every((n) => n.value === null && n.feed_hint));
});

test("invite links, counts and template lines", () => {
  assert.match(mailtoHref("a@x.example", "Maria added you", "https://x/invite/t"), /^mailto:a%40x\.example\?subject=.*invite%2Ft/);
  assert.match(smsHref("Maria added you", "https://x/invite/t"), /^sms:\?&body=Maria%20added/);
  assert.deepEqual(setupCounts([{ invited: true, signed_in: true, step3: false }, { invited: true, signed_in: false, step3: false }]),
    { total: 2, invited: 2, signedIn: 1, step3: 0 });
  assert.deepEqual(itemsFromText("a\n\n b \n"), ["a", "b"]);
});
