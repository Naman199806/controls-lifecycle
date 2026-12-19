import { test } from "node:test";
import assert from "node:assert/strict";
import {
  acceptAll, reviewProblems, reviewRows, statusOf, summary, toMapItems, toSignalMapToml, type ReviewRow,
} from "./program-logic";
import { programSuggestionsMock } from "./program-mock";
import type { MachineChecks } from "./types";

const s = programSuggestionsMock();

test("one row per machine and role with a candidate; the best is picked but nothing is accepted yet", () => {
  const rows = reviewRows(s);
  assert.equal(rows.length, 7);
  assert.ok(rows.every((r) => !r.include && r.choice === r.candidates[0].address));
  assert.deepEqual(summary(rows), { suggested: 7, included: 0, machines: 2 });
});

test("accept all ticks everything except rows a live check flagged", () => {
  const rows = reviewRows(s);
  const checks: MachineChecks = { Filler: { status: "flagged", roles: { run_state: { status: "flagged", reasons: ["stuck on"] } } } };
  const got = acceptAll(rows, checks);
  assert.equal(got.filter((r) => r.include).length, 6);
  assert.equal(got.find((r) => r.machine === "Filler" && r.role === "run_state")!.include, false);
  assert.equal(statusOf(checks, { machine: "Filler", role: "run_state" }), "flagged");
  assert.equal(statusOf(null, { machine: "Filler", role: "run_state" }), null);
});

test("saving needs an installed-base machine, an ideal cycle for counts, and no flagged or duplicate tag", () => {
  let rows = acceptAll(reviewRows(s));
  const msgs = reviewProblems(rows);
  assert.ok(msgs.some((m) => /tie Capper to a machine/.test(m)));
  assert.ok(msgs.some((m) => /Filler part count: enter the ideal cycle/.test(m)));
  rows = rows.map((r) => ({ ...r, machine_id: r.machine_id || "m2", ideal_cycle_seconds: r.role === "good_count" ? "2" : "" }));
  assert.deepEqual(reviewProblems(rows), []);
  const flagged: MachineChecks = { Filler: { status: "flagged", roles: { good_count: { status: "flagged", reasons: ["went down"] } } } };
  assert.match(reviewProblems(rows, flagged)[0], /contradict/);
  const good = rows.find((x) => x.machine === "Filler" && x.role === "good_count")!;
  const dup: ReviewRow[] = rows.map((r) => (r.role === "fault_code" && r.machine === "Filler" ? { ...r, candidates: good.candidates, choice: good.choice } : r));
  assert.ok(reviewProblems(dup).some((m) => /already used/.test(m)));
  assert.deepEqual(reviewProblems(rows.map((r) => ({ ...r, include: false }))), ["Tick at least one row, or press Accept all."]);
});

test("the API gets only the roles it stores; the collector file gets all five", () => {
  const rows = acceptAll(reviewRows(s)).map((r) => ({ ...r, machine_id: "m1", ideal_cycle_seconds: "2.5" }));
  const items = toMapItems(rows);
  assert.ok(items.every((i) => ["run_state", "good_count", "fault_code"].includes(i.role)));
  assert.equal(items.find((i) => i.role === "good_count")!.params.ideal_cycle_seconds, 2.5);
  const toml = toSignalMapToml(rows);
  assert.equal((toml.match(/\[\[signal\]\]/g) ?? []).length, 7);
  assert.match(toml, /role = "e_stop"\npolarity = "true_means_stopped"/);
  assert.match(toml, /role = "cycle_complete"/);
  assert.ok(!/write|value =/i.test(toml.replace("nothing here writes", "")));
});

test("toml quoting survives quotes, backslashes and newlines in an address", () => {
  const rows = acceptAll(reviewRows(s)).slice(0, 1);
  rows[0].candidates[0] = { ...rows[0].candidates[0], address: 'a"b\\c\nd' };
  rows[0].choice = 'a"b\\c\nd';
  assert.match(toSignalMapToml(rows), /address = "a\\"b\\\\c d"/);
});
