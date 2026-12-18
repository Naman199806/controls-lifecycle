/** Brief 260: apply at once, roll back on a refusal, keep overlapping changes apart. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "./client";
import { changeLog, errorMessage, optimistic } from "./optimistic";
import { readTestApi, shouldFail } from "./mock-latency";

test("applies before the server answers and keeps the change on success", async () => {
  let shown = "open";
  let release!: () => void;
  const gate = new Promise<void>((r) => { release = r; });
  const p = optimistic({ apply: () => { shown = "done"; }, rollback: () => { shown = "open"; }, commit: async () => { await gate; return 7; }, reconcile: (v) => { shown = `done:${v}`; } });
  assert.equal(shown, "done");            // visible while the call is still in flight
  release();
  const r = await p;
  assert.deepEqual(r.ok && r.value, 7);
  assert.equal(shown, "done:7");
});

test("a refusal puts the old value back and returns the server's words", async () => {
  let shown = "open";
  const r = await optimistic({
    apply: () => { shown = "done"; }, rollback: () => { shown = "open"; },
    commit: async () => { throw new ApiError("TICKET_LOCKED", "This ticket is locked.", 409, "r1"); },
    reconcile: () => { shown = "reconciled"; },
  });
  assert.equal(shown, "open");
  assert.equal(r.ok, false);
  if (!r.ok) assert.equal(r.error, "This ticket is locked.");
});

test("a network failure says nothing was changed", async () => {
  assert.equal(errorMessage("boom"), "That did not work. Nothing was changed.");
  assert.equal(errorMessage(new Error("offline")), "offline");
});

test("overlapping changes: only the latest one may roll its key back", () => {
  const log = changeLog();
  const first = log.begin("t1");
  const second = log.begin("t1");
  assert.equal(log.isLatest(first), false);   // its failure must not undo the second edit
  assert.equal(log.isLatest(second), true);
  assert.equal(log.isLatest(log.begin("t2")), true);   // other keys are independent
  log.done(second);
  assert.equal(log.isLatest(second), false);
});

test("the test hook is read safely", () => {
  assert.deepEqual(readTestApi(null), {});
  assert.deepEqual(readTestApi("not json"), {});
  const t = readTestApi('{"delay":1500,"fail":["pm.review"]}');
  assert.equal(t.delay, 1500);
  assert.equal(shouldFail(t, "pm.review"), true);
  assert.equal(shouldFail(t, "alert.ack"), false);
  assert.equal(shouldFail({ fail: ["*"] }, "anything"), true);
  assert.equal(readTestApi('{"delay":99999999}').delay, 30_000);
});
