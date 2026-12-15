import { test } from "node:test";
import assert from "node:assert/strict";
import { againstPlan, applyOps, applyResults, parseSteps, projectPrefill, stepsText, tickedMinutes, trend, type Queued } from "./logic";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Floor, Overview } from "./types";

const overview = JSON.parse(readFileSync(join(process.cwd(), "features/changeovers/sample.json"), "utf8")) as Overview;
const floor: Floor = { line_id: "l1", line_name: "Line", products: ["A", "B"], open_runs: [],
  templates: [{ from_product: "", to_product: "", planned_minutes: 30, steps: [{ id: "a", name: "Drain", kind: "internal" }, { id: "b", name: "Guides", kind: "internal" }] }] };
const op = (o: Partial<Queued>): Queued => ({ client_id: Math.random().toString(36).slice(2, 12), op: "start", run_id: "r1", line_id: "l1", at: "2026-12-14T08:00:00.000Z", from_product: "A", to_product: "B", ...o });

test("queued taps show on the phone before they are sent, and undo and finish apply in order", () => {
  const q = [op({}), op({ op: "step", step_id: "a", at: "2026-12-14T08:06:00.000Z" }), op({ op: "step", step_id: "b", at: "2026-12-14T08:10:00.000Z" })];
  const [run] = applyOps(floor, q);
  assert.equal(run.planned_minutes, 30);
  assert.deepEqual(tickedMinutes(run), { a: 6, b: 4 });
  assert.deepEqual(tickedMinutes(applyOps(floor, [...q, op({ op: "undo", step_id: "a", at: "2026-12-14T08:11:00.000Z" })])[0]), { b: 10 });
  assert.equal(applyOps(floor, [...q, op({ op: "finish", at: "2026-12-14T08:20:00.000Z" })]).length, 0);
  assert.equal(applyOps(floor, [op({ line_id: "other" })]).length, 0);
});

test("a rejected tap stays with its reason; saved and duplicate ones leave", () => {
  const q = [op({ client_id: "c1" }), op({ client_id: "c2" }), op({ client_id: "c3" })];
  const left = applyResults(q, [{ client_id: "c1", status: "saved" }, { client_id: "c2", status: "duplicate" }, { client_id: "c3", status: "rejected", message: "No such line" }]);
  assert.deepEqual(left.map((x) => [x.client_id, x.error]), [["c3", "No such line"]]);
});

test("step lines parse, round-trip, and a bad line is named", () => {
  const got = parseSteps("Drain | internal | 6\nStage labels | external");
  assert.deepEqual(got.steps.map((s) => [s.id, s.kind, s.target_minutes]), [["drain", "internal", 6], ["stage-labels", "external", null]]);
  assert.equal(parseSteps(stepsText(got.steps)).steps.length, 2);
  assert.match(parseSteps("Drain | sideways").error, /Line 1/);
});

test("trend, plan difference and the project prefill come from the sample", () => {
  const pair = overview.pairs.find((p) => p.from_product === "500 ml" && p.to_product === "1 L")!;
  const t = trend(overview.log, pair);
  assert.equal(t.length, pair.timed);
  assert.ok(Date.parse(t[0].start) < Date.parse(t.at(-1)!.start));
  assert.equal(againstPlan({ minutes: 44, planned_minutes: 35 }), "9 min over plan");
  assert.equal(againstPlan({ minutes: null, planned_minutes: 35 }), "");
  const p = projectPrefill(pair);
  assert.equal(p.title, "SMED: shorten changeover 500 ml → 1 L");
  assert.match(p.description, /Steps that vary most: /);
});
