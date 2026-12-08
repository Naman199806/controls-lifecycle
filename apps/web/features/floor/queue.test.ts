import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../lib/api/client";
import { makeLog } from "./logic";
import { BATCH, editQueued, enqueue, memoryStore, pendingCount, syncQueue, type QueuedLog, type Transport } from "./queue";
import type { FloorLogIn, FloorLogOut, SyncResponse } from "./types";

const NOW = new Date("2026-12-08T09:30:00Z");

function out(l: FloorLogIn, id: string, conflictOf: string | null = null): FloorLogOut {
  return {
    id, client_id: l.client_id, machine_id: l.machine_id, conflict_of: conflictOf, tag_id: null, note: l.note ?? null,
    voice_text: l.voice_text ?? null, photo_url: l.photo_ref ? `/floor/logs/${id}/photo` : null,
    photo_caption: l.photo_caption ?? null, parts_used: [], minutes: l.minutes ?? null, started_at: null,
    logged_at: l.logged_at, stock_status: "none", stock_note: null, stock_decided_at: null, logged_by: null,
    created_at: l.logged_at,
  };
}

/** A server like the API: duplicates by (client_id, content), conflicts kept as a second entry. */
function fakeServer() {
  const stored: { l: FloorLogIn; id: string; key: string }[] = [];
  const photos = new Map<string, Blob>();
  const calls: string[] = [];
  let online = true;
  let failWith: ApiError | null = null;
  const t: Transport = {
    async uploadPhoto(photoId, blob) {
      calls.push(`photo ${photoId}`);
      if (!online) throw new TypeError("Failed to fetch");
      photos.set(photoId, blob);
      return { photo_ref: `floor-photo-${photoId}.jpg`, media_type: "image/jpeg" };
    },
    async sync(logs): Promise<SyncResponse> {
      calls.push(`sync ${logs.length}`);
      if (!online) throw new TypeError("Failed to fetch");
      if (failWith) throw failWith;
      const r: SyncResponse = { accepted: [], duplicates: [], conflicts: [] };
      for (const l of logs) {
        const key = JSON.stringify({ ...l, client_id: undefined });
        const same = stored.filter((x) => x.l.client_id === l.client_id);
        if (same.some((x) => x.key === key)) { r.duplicates.push(l.client_id); continue; }
        const row = { l, id: `srv-${stored.length + 1}`, key };
        stored.push(row);
        if (same.length) r.conflicts.push(out(l, row.id, same[0].id));
        else r.accepted.push(out(l, row.id));
      }
      return r;
    },
  };
  return { t, stored, photos, calls, setOnline: (v: boolean) => { online = v; }, failWith: (e: ApiError | null) => { failWith = e; } };
}

const q = (l: FloorLogIn, photoId?: string): QueuedLog => ({ log: l, photoId, queuedAt: NOW.toISOString(), status: "waiting" });

test("offline: logs stay queued and count as waiting to send", async () => {
  const s = fakeServer();
  s.setOnline(false);
  const store = memoryStore();
  let queue = await enqueue(store, [], q(makeLog({ machineId: "m1", note: "A" }, NOW)));
  queue = await enqueue(store, queue, q(makeLog({ machineId: "m1", minutes: 5 }, NOW)));
  assert.equal(pendingCount(queue), 2);
  const r = await syncQueue(queue, s.t, store);
  assert.equal(r.offline, true);
  assert.equal(r.remaining.length, 2);
  assert.equal(s.stored.length, 0);
  assert.deepEqual(await store.load(), queue); // persisted
});

test("back online: photo first, then one batch; the queue empties", async () => {
  const s = fakeServer();
  const store = memoryStore();
  await store.putPhoto("p1", new Blob(["jpeg"], { type: "image/jpeg" }));
  const queue = [q(makeLog({ machineId: "m1", photoId: "p1", caption: "Tip worn" }, NOW), "p1"), q(makeLog({ machineId: "m1", note: "B" }, NOW))];
  const r = await syncQueue(queue, s.t, store);
  assert.deepEqual(s.calls, ["photo p1", "sync 2"]);
  assert.equal(r.offline, false);
  assert.equal(r.remaining.length, 0);
  assert.equal(r.sent, 2);
  assert.equal(s.stored[0].l.photo_ref, "floor-photo-p1.jpg");
  assert.equal(await store.getPhoto("p1"), null); // uploaded photos are removed from the phone
});

test("a photo uploaded before the connection dropped is not sent twice", async () => {
  const s = fakeServer();
  const store = memoryStore();
  await store.putPhoto("p1", new Blob(["jpeg"]));
  const first = [q(makeLog({ machineId: "m1", photoId: "p1" }, NOW), "p1")];
  // Photo goes up, then the network drops before the batch.
  const t2: Transport = { ...s.t, sync: async () => { throw new TypeError("Failed to fetch"); } };
  const r1 = await syncQueue(first, t2, store);
  assert.equal(r1.offline, true);
  assert.equal(r1.remaining[0].log.photo_ref, "floor-photo-p1.jpg");
  const r2 = await syncQueue(r1.remaining, s.t, store);
  assert.deepEqual(s.calls, ["photo p1", "sync 1"]);
  assert.equal(r2.remaining.length, 0);
});

test("a retry after a lost response is a duplicate; an edited entry is kept as a conflict", async () => {
  const s = fakeServer();
  const store = memoryStore();
  const a = makeLog({ machineId: "m1", note: "Test welds OK" }, NOW);
  await syncQueue([q(a)], s.t, store);                    // reached the server, but the phone never heard back
  let queue = [q(a)];
  queue = editQueued(queue, a.client_id, { note: "Test welds OK, 20 checked" });
  const r = await syncQueue([q(a), ...queue], s.t, store);
  assert.equal(r.duplicates, 1);
  assert.equal(r.conflicts.length, 1);
  assert.equal(r.conflicts[0].conflict_of, "srv-1");
  assert.equal(s.stored.length, 2);                        // both versions on the server
  assert.equal(r.remaining.length, 0);
});

test("a refused batch is kept as rejected with its error, not retried forever", async () => {
  const s = fakeServer();
  s.failWith(new ApiError("STORE_NOT_FOUND", "machine not found", 404, "req-1"));
  const store = memoryStore();
  const r = await syncQueue([q(makeLog({ machineId: "gone", note: "x" }, NOW))], s.t, store);
  assert.equal(r.offline, false);
  assert.equal(r.remaining.length, 1);
  assert.equal(r.remaining[0].status, "rejected");
  assert.match(r.remaining[0].error ?? "", /machine not found/);
  assert.equal(pendingCount(r.remaining), 0);
  // A server error is retryable: stays waiting.
  s.failWith(new ApiError("HTTP_503", "down", 503, "req-2"));
  const r2 = await syncQueue([q(makeLog({ machineId: "m1", note: "y" }, NOW))], s.t, store);
  assert.equal(r2.offline, true);
  assert.equal(r2.remaining[0].status, "waiting");
});

test("big queues go in batches", async () => {
  const s = fakeServer();
  const store = memoryStore();
  const queue = Array.from({ length: BATCH + 5 }, (_, i) => q(makeLog({ machineId: "m1", note: `n${i}` }, NOW)));
  const r = await syncQueue(queue, s.t, store);
  assert.deepEqual(s.calls, [`sync ${BATCH}`, "sync 5"]);
  assert.equal(r.sent, BATCH + 5);
});

test("storage that throws never breaks logging", async () => {
  const broken = memoryStore();
  broken.save = async () => { throw new Error("quota"); };
  const queue = await enqueue(broken, [], q(makeLog({ machineId: "m1", note: "kept in memory" }, NOW)));
  assert.equal(queue.length, 1);
});
