import assert from "node:assert/strict";
import { test } from "node:test";
import { byUrgency, criterionText, needsAttention, planBody } from "./logic";

test("a criterion reads as used of every", () => {
  assert.equal(criterionText({ kind: "run_hours", used: 455, every: 500 }), "455 of 500 run hours");
});

test("due plans come first, then the fewest days left", () => {
  const p = (title: string, state: "ok" | "warning" | "due", days_left: number | null) => ({ title, state, days_left });
  assert.deepEqual(byUrgency([p("d", "ok", null), p("c", "ok", 4), p("b", "warning", 3), p("a", "due", 0)]).map((x) => x.title), ["a", "b", "c", "d"]);
  assert.equal(needsAttention(p("x", "ok", 6)), true);
  assert.equal(needsAttention(p("x", "ok", null)), false);
});

test("the form needs a title, a name and at least one whole interval", () => {
  const f = { title: "Grease", run_hours: "", cycles: "", parts: "", days: "", last_done: "", name: "Mia" };
  assert.match(planBody(f) as string, /every how many/);
  assert.match(planBody({ ...f, cycles: "1.5" }) as string, /whole number/);
  assert.deepEqual(planBody({ ...f, run_hours: "500", days: "90" }), { title: "Grease", your_name: "Mia", every_run_hours: 500, every_days: 90 });
});
