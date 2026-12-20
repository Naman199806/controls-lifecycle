import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../lib/api/client";
import {
  ConflictError, dismiss, enqueue, flush, isRetryable, makeItem, memoryQueueStore, parseQueue, queueSummary,
  type Handlers, type OfflineItem,
} from "./queue";

const wo = (id: string, at: string, target = "work_order:T1"): OfflineItem => makeItem({ id, at, kind: "work_order", target, label: `Update ${id}`, payload: { to: "done" } });

test("enqueue saves before returning and ignores the same id twice", async () => {
  const store = memoryQueueStore();
  let q = await enqueue(store, [], wo("a", "2026-01-01T10:00:00Z"));
  q = await enqueue(store, q, wo("a", "2026-01-01T10:00:00Z"));
  assert.equal(q.length, 1);
  assert.equal((await store.load()).length, 1);
});

test("enqueue throws when storage refuses, so nobody is told it is saved", async () => {
  const store = { load: async () => [], save: async () => { throw new Error("quota"); } };
  await assert.rejects(() => enqueue(store, [], wo("a", "2026-01-01T10:00:00Z")), /quota/);
});

test("survives a reload: what was saved loads back as the same queue", async () => {
  const store = memoryQueueStore();
  await enqueue(store, [], wo("a", "2026-01-01T10:00:00Z"));
  const again = parseQueue(JSON.parse(JSON.stringify(await store.load())));
  assert.equal(again[0].id, "a");
  assert.equal(again[0].status, "waiting");
});

test("parseQueue drops junk", () => {
  assert.deepEqual(parseQueue("x"), []);
  assert.equal(parseQueue([{ id: 1 }, null, wo("ok", "2026-01-01T10:00:00Z")]).length, 1);
});

test("flush sends in the order made, once each, and empties the queue", async () => {
  const store = memoryQueueStore();
  const q = [wo("late", "2026-01-01T10:05:00Z", "work_order:T2"), wo("early", "2026-01-01T10:00:00Z", "work_order:T1")];
  const seen: string[] = [];
  const r = await flush(q, { work_order: async (i) => { seen.push(i.id); } }, store);
  assert.deepEqual(seen, ["early", "late"]);
  assert.equal(r.sent, 2);
  assert.equal(r.items.length, 0);
  assert.equal((await store.load()).length, 0);
});

test("a connection problem stops the run and keeps everything else queued in order", async () => {
  const store = memoryQueueStore();
  const q = [wo("1", "2026-01-01T10:00:00Z", "a"), wo("2", "2026-01-01T10:01:00Z", "b"), wo("3", "2026-01-01T10:02:00Z", "c")];
  let n = 0;
  const r = await flush(q, { work_order: async () => { if (++n === 2) throw new ApiError("CLIENT_NETWORK", "offline", 0, null); } }, store);
  assert.equal(r.offline, true);
  assert.equal(r.sent, 1);
  assert.deepEqual(r.items.map((x) => x.id), ["2", "3"]);
  assert.ok(r.items.every((x) => x.status === "waiting"));
});

test("a server error is retried later, a 4xx is not", () => {
  assert.equal(isRetryable(new ApiError("X", "m", 503, null)), true);
  assert.equal(isRetryable(new ApiError("X", "m", 429, null)), true);
  assert.equal(isRetryable(new TypeError("Failed to fetch")), true);
  assert.equal(isRetryable(new ApiError("X", "m", 422, null)), false);
  assert.equal(isRetryable(new ConflictError("closed")), false);
});

test("a conflict is kept, said in plain words, and holds later items for the same order only", async () => {
  const store = memoryQueueStore();
  const q = [wo("1", "2026-01-01T10:00:00Z", "work_order:T1"), wo("2", "2026-01-01T10:01:00Z", "work_order:T1"), wo("3", "2026-01-01T10:02:00Z", "work_order:T9")];
  const sent: string[] = [];
  const handlers: Handlers = { work_order: async (i) => { if (i.id === "1") throw new ConflictError("Someone else closed this order at 10:30."); sent.push(i.id); } };
  const r = await flush(q, handlers, store);
  assert.deepEqual(sent, ["3"]);
  assert.equal(r.conflicts, 1);
  const one = r.items.find((x) => x.id === "1")!;
  assert.equal(one.status, "conflict");
  assert.equal(one.message, "Someone else closed this order at 10:30.");
  assert.equal(r.items.find((x) => x.id === "2")!.status, "waiting");
  assert.equal(queueSummary(r.items), "1 waiting to send · 1 needs a look");
});

test("a 409 from the API becomes a conflict with the kind's own sentence", async () => {
  const r = await flush([wo("1", "2026-01-01T10:00:00Z")], { work_order: async () => { throw new ApiError("CONFLICT", "order closed", 409, null); } }, memoryQueueStore());
  assert.equal(r.items[0].status, "conflict");
  assert.match(r.items[0].message ?? "", /Someone else changed this order/);
});

test("a refusal (422) is marked rejected with the reason and not retried", async () => {
  const r = await flush([wo("1", "2026-01-01T10:00:00Z")], { work_order: async () => { throw new ApiError("BAD", "Reason is required", 422, null); } }, memoryQueueStore());
  assert.equal(r.items[0].status, "rejected");
  assert.equal(r.items[0].message, "Reason is required");
  const again = await flush(r.items, { work_order: async () => { throw new Error("must not be called"); } }, memoryQueueStore());
  assert.equal(again.sent, 0);
});

test("a kind with no handler yet keeps waiting, and later items of the same target stay behind it", async () => {
  const q = [makeItem({ id: "h", kind: "handover_signature", target: "t", label: "sign", payload: {}, at: "2026-01-01T10:00:00Z" }), wo("w", "2026-01-01T10:01:00Z", "t")];
  const r = await flush(q, { work_order: async () => { throw new Error("no"); } }, memoryQueueStore());
  assert.equal(r.items.length, 2);
});

test("an accepted item is gone from storage before the next one is tried (a crash cannot resend it)", async () => {
  const store = memoryQueueStore();
  const q = [wo("1", "2026-01-01T10:00:00Z", "a"), wo("2", "2026-01-01T10:01:00Z", "b")];
  await store.save(q);
  let storedWhenSecond = -1;
  await flush(q, { work_order: async (i) => { if (i.id === "2") storedWhenSecond = (await store.load()).length; } }, store);
  assert.equal(storedWhenSecond, 1);
});

test("the item's id is the idempotency key and does not change between tries", async () => {
  const q = [wo("fixed-id", "2026-01-01T10:00:00Z")];
  const keys: string[] = [];
  const first = await flush(q, { work_order: async (i) => { keys.push(i.id); throw new ApiError("N", "x", 0, null); } }, memoryQueueStore());
  await flush(first.items, { work_order: async (i) => { keys.push(i.id); } }, memoryQueueStore());
  assert.deepEqual(keys, ["fixed-id", "fixed-id"]);
});

test("dismiss removes only that item", async () => {
  const store = memoryQueueStore();
  const q = await dismiss(store, [wo("1", "2026-01-01T10:00:00Z"), wo("2", "2026-01-01T10:01:00Z")], "1");
  assert.deepEqual(q.map((x) => x.id), ["2"]);
});

test('a handler that answers "skip" leaves the item waiting for the screen that can send it', async () => {
  const q = [makeItem({ id: "s", kind: "handover_signature", target: "h", label: "sign", payload: {}, at: "2026-01-01T10:00:00Z" })];
  const r = await flush(q, { handover_signature: async () => "skip" }, memoryQueueStore());
  assert.equal(r.sent, 0);
  assert.equal(r.items.length, 1);
  assert.equal(r.items[0].status, "waiting");
});
