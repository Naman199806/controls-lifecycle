import assert from "node:assert/strict";
import { test } from "node:test";
import { applyResults, coversMachine, dueList, enqueue, isAbnormal, parseQueue, periodNow, problem, rowsToContent, rowProblem, contentToRows, emptyRow } from "./logic";
import type { Checkpoint, Round } from "./types";

const cp = (x: Partial<Checkpoint>): Checkpoint => ({ id: "c1", label: "Check", type: "ok", machine_id: null, machine_name: "", area: "", unit: "", min: null, max: null, choices: [], normal: [], good_photo: null, ...x });
const period = (start: string, end: string, late: string, done: string | null = null) => ({ start, end, late_until: late, finished_at: done });
const round = (x: Partial<Round>): Round => ({ section_id: "s1", title: "Round", version: 1, page_kind: "line", line_id: "l1", line_name: "Line", machine_ids: [], schedule: { frequency: "daily", team_id: null, tz: "UTC" }, checkpoints: [], periods: [], ...x });
const now = new Date("2026-12-15T15:00:00Z");

test("limits are inclusive and a choice outside the normal ones is abnormal", () => {
  const p = cp({ type: "reading", min: 5, max: 7 });
  assert.equal(isAbnormal(p, { value: 5 }), false);
  assert.equal(isAbnormal(p, { value: 7.1 }), true);
  assert.equal(isAbnormal(cp({ type: "choice", choices: ["Full", "Low"], normal: ["Full"] }), { choice: "Low" }), true);
  assert.equal(isAbnormal(cp({}), { result: "not_ok" }), true);
});

test("an answer is missing, needs a photo, or needs a note or photo when abnormal", () => {
  assert.equal(problem(cp({}), undefined, false), "Not answered yet");
  assert.equal(problem(cp({ type: "reading" }), {}, false), "Not answered yet");
  assert.equal(problem(cp({ type: "photo" }), { result: "ok" }, false), "Take the photo");
  assert.equal(problem(cp({}), { result: "not_ok" }, false), "Add a note or a photo of what is wrong");
  assert.equal(problem(cp({}), { result: "not_ok", note: " " }, false), "Add a note or a photo of what is wrong");
  assert.equal(problem(cp({}), { result: "not_ok" }, true), null);
});

test("the period that counts now is the oldest unfinished one that has started and not run out", () => {
  const ps = [period("2026-12-15T06:00:00Z", "2026-12-15T14:00:00Z", "2026-12-15T16:00:00Z"), period("2026-12-15T14:00:00Z", "2026-12-15T22:00:00Z", "2026-12-16T00:00:00Z")];
  assert.deepEqual(periodNow(round({ periods: ps }), now), { period: ps[0], status: "overdue" });
  const done = [{ ...ps[0], finished_at: "2026-12-15T13:00:00Z" }, ps[1]];
  assert.equal(periodNow(round({ periods: done }), now)?.status, "due");
  assert.equal(periodNow(round({ periods: [done[0]] }), now)?.status, "done");
  assert.equal(periodNow(round({ periods: [] }), now), null);
});

test("the due list puts late work first and skips nothing; a queued run counts as done on the phone", () => {
  const a = round({ section_id: "a", periods: [period("2026-12-15T00:00:00Z", "2026-12-16T00:00:00Z", "2026-12-16T04:00:00Z")] });
  const b = round({ section_id: "b", periods: [period("2026-12-15T06:00:00Z", "2026-12-15T14:00:00Z", "2026-12-15T16:00:00Z")] });
  const c = round({ section_id: "c", schedule: null });
  assert.deepEqual(dueList([c, a, b], now, []).map((x) => [x.round.section_id, x.status]), [["b", "overdue"], ["a", "due"], ["c", "unscheduled"]]);
  const queued = [{ run: { section_id: "a", period_start: "2026-12-15T00:00:00Z" } }] as never[];
  assert.equal(dueList([a], now, queued)[0].status, "done");
});

test("a scanned machine finds the rounds with a checkpoint there", () => {
  assert.equal(coversMachine(round({ machine_ids: ["m1"] }), "m1", "l1"), true);
  assert.equal(coversMachine(round({ machine_ids: ["m1"] }), "m2", "l1"), false);
  assert.equal(coversMachine(round({ machine_ids: [] }), "m2", "l1"), true);
  assert.equal(coversMachine(round({ machine_ids: [] }), "m2", "l2"), false);
});

test("the outbox keeps one copy of a run and takes the server's answer", () => {
  const item = { run: { client_id: "r1" }, title: "T", photos: {}, status: "waiting" } as never;
  const q = enqueue(enqueue([], item), item);
  assert.equal(q.length, 1);
  assert.equal(parseQueue(JSON.stringify(q)).length, 1);
  assert.deepEqual(parseQueue("{oops"), []);
  assert.equal(applyResults(q, [{ client_id: "r1", status: "duplicate", tickets: [] }]).length, 0);
  assert.equal(applyResults(q, [{ client_id: "r1", status: "rejected", error: "no", tickets: [] }])[0].error, "no");
});

test("template rows become the controlled table and back; a bad row says why", () => {
  const rows = [{ ...emptyRow(), check: "Air", type: "reading" as const, min: "5", max: "7", unit: "bar" }, emptyRow()];
  const content = rowsToContent(rows);
  assert.equal(content.rows.length, 1);
  assert.deepEqual(contentToRows(content)[0].check, "Air");
  assert.equal(rowProblem(rows[0]), null);
  assert.match(rowProblem({ ...rows[0], min: "9" }) ?? "", /lower limit/);
  assert.match(rowProblem({ ...rows[0], min: "", max: "" }) ?? "", /limit/);
  assert.match(rowProblem({ ...emptyRow(), check: "Oil", type: "choice", choices: "Full" }) ?? "", /two choices/);
});
