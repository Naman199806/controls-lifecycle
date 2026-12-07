import { test } from "node:test";
import assert from "node:assert/strict";
import { makeObservation } from "./logic";
import { emptyWalkDb, walkOps } from "./mock-walkdowns";
import { syncQueue, type QueueOp } from "./queue";

test("mock API: start is idempotent, retries are duplicates, finish locks new observations", () => {
  const db = emptyWalkDb();
  walkOps.start(db, "m1", "w1");
  walkOps.start(db, "m1", "w1");
  assert.equal(db.walks.length, 1);
  const a = makeObservation("wrong_part", { device_id: "d1", seen_catalog_number: "1756-ib16/b" });
  assert.deepEqual(walkOps.record(db, "w1", [a, a]), { accepted: [a.id], duplicates: [] });
  assert.deepEqual(walkOps.record(db, "w1", [a]), { accepted: [], duplicates: [a.id] });
  assert.equal(db.obs[0].seen_catalog_base, "1756-IB16");
  assert.equal(walkOps.finish(db, "w1").status, "finished");
  assert.throws(() => walkOps.record(db, "w1", [makeObservation("confirm", { device_id: "d1" })]), /finished/);
  assert.deepEqual(walkOps.record(db, "w1", [a]).duplicates, [a.id]);
  assert.equal(walkOps.list(db, "m1")[0].observation_count, 1);
  assert.equal(walkOps.forDevice(db, "d1").length, 1);
});

test("mock mode works end to end through the offline queue", async () => {
  const db = emptyWalkDb();
  const t = {
    start: async (m: string, id: string) => walkOps.start(db, m, id),
    record: async (w: string, o: Parameters<typeof walkOps.record>[2]) => walkOps.record(db, w, o),
    finish: async (w: string) => walkOps.finish(db, w),
  };
  const q: QueueOp[] = [
    { type: "start", walkdownId: "w1", machineId: "m1" },
    { type: "observe", walkdownId: "w1", observation: makeObservation("confirm", { device_id: "d1" }) },
    { type: "finish", walkdownId: "w1" },
  ];
  const r = await syncQueue(q, t);
  assert.deepEqual(r.remaining, []);
  assert.equal(db.walks[0].status, "finished");
});
