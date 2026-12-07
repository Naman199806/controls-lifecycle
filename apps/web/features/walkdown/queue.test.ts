import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../lib/api/client";
import { makeObservation } from "./logic";
import {
  QUEUE_KEY, enqueue, loadQueue, pendingCount, safeStorage, saveQueue, syncQueue, type QueueOp, type Transport,
} from "./queue";

function memStore() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), m };
}

function fakeServer() {
  const walks = new Set<string>();
  const stored = new Map<string, string>(); // obs id -> walkdown id
  const finished = new Set<string>();
  const calls: string[] = [];
  let online = true;
  const t: Transport = {
    async start(machineId, id) { calls.push(`start ${id}`); if (!online) throw new TypeError("Failed to fetch"); walks.add(id); },
    async record(wid, obs) {
      calls.push(`record ${obs.length}`);
      if (!online) throw new TypeError("Failed to fetch");
      const accepted: string[] = [], duplicates: string[] = [];
      for (const o of obs) {
        (stored.has(o.id) ? duplicates : accepted).push(o.id);
        stored.set(o.id, wid);
      }
      return { accepted, duplicates };
    },
    async finish(wid) { calls.push(`finish ${wid}`); if (!online) throw new TypeError("Failed to fetch"); finished.add(wid); },
  };
  return { t, walks, stored, finished, calls, setOnline: (v: boolean) => { online = v; } };
}

const ops = (wid: string, n: number): QueueOp[] => [
  { type: "start", walkdownId: wid, machineId: "m1" },
  ...Array.from({ length: n }, () => ({ type: "observe" as const, walkdownId: wid, observation: makeObservation("confirm", { device_id: "d1" }) })),
];

test("storage that throws never breaks the queue", () => {
  const broken = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("quota"); } };
  assert.deepEqual(loadQueue(broken), []);
  assert.doesNotThrow(() => saveQueue(broken, ops("w", 1)));
  assert.deepEqual(loadQueue(null), []);
  const s = memStore();
  s.setItem(QUEUE_KEY, "{not json");
  assert.deepEqual(loadQueue(s), []);
  assert.equal(typeof safeStorage(), "object"); // null-safe outside the browser
});

test("enqueue persists and counts pending observations", () => {
  const s = memStore();
  let q = enqueue(s, [], ops("w1", 2));
  q = enqueue(s, q, [{ type: "finish", walkdownId: "w1" }]);
  assert.equal(loadQueue(s).length, 4);
  assert.equal(pendingCount(q), 3); // observations + finish; start is not user work
});

test("sync sends start, batched observations, then finish, and empties the queue", async () => {
  const srv = fakeServer();
  const q = [...ops("w1", 3), { type: "finish" as const, walkdownId: "w1" }];
  const r = await syncQueue(q, srv.t);
  assert.deepEqual(r.remaining, []);
  assert.equal(r.sent, 3);
  assert.deepEqual(srv.calls, ["start w1", "record 3", "finish w1"]);
  assert.ok(srv.finished.has("w1"));
});

test("offline keeps everything queued; retry after reconnect sends no duplicates", async () => {
  const srv = fakeServer();
  const q = ops("w1", 2);
  srv.setOnline(false);
  const off = await syncQueue(q, srv.t);
  assert.equal(off.remaining.length, 3);
  assert.equal(off.offline, true);
  srv.setOnline(true);
  const first = await syncQueue(off.remaining, srv.t);
  assert.deepEqual(first.remaining, []);
  // Same ops again (e.g. the response was lost): the server reports duplicates, nothing new stored.
  const again = await syncQueue(off.remaining, srv.t);
  assert.equal(again.duplicates, 2);
  assert.equal(srv.stored.size, 2);
});

test("batches are capped at 200", async () => {
  const srv = fakeServer();
  await syncQueue(ops("w1", 450), srv.t);
  assert.deepEqual(srv.calls, ["start w1", "record 200", "record 200", "record 50"]);
});

test("a rejected batch is set aside with its error; the rest still syncs", async () => {
  const srv = fakeServer();
  const bad: Transport = {
    ...srv.t,
    async record(wid, obs) {
      if (wid === "w-bad") throw new ApiError("STORE_INVALID_INPUT", "device is not on this machine", 422, "req-1");
      return srv.t.record(wid, obs);
    },
  };
  const r = await syncQueue([...ops("w-bad", 1), ...ops("w2", 1)], bad);
  assert.deepEqual(r.remaining, []);
  assert.equal(r.rejected.length, 1);
  assert.match(r.rejected[0].error, /not on this machine/);
  assert.equal(srv.stored.size, 1);
});

test("server outage (5xx) stops and keeps the queue in order", async () => {
  const srv = fakeServer();
  const down: Transport = { ...srv.t, async start() { throw new ApiError("SERVICE_UNAVAILABLE", "down", 503, null); } };
  const q = ops("w1", 1);
  const r = await syncQueue(q, down);
  assert.deepEqual(r.remaining, q);
  assert.equal(r.offline, true);
});
