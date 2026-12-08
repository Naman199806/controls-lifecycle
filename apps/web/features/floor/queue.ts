/**
 * Offline queue of the floor app. Every log is queued first (IndexedDB in the browser, with its photo as a Blob),
 * then sent when there is a connection: each photo is uploaded first (its id is made on the phone, so a retry
 * stores it once), then the logs go in batches. The API answers a repeat of the same entry as a duplicate and
 * keeps an edited entry (same client_id, other content) as a second entry, so nothing is lost or overwritten.
 * A batch the API refuses (4xx) stays on the phone as "rejected" with the reason, so the person can see it.
 */
import { ApiError } from "../../lib/api/client";
import type { FloorLogIn, FloorLogOut, PhotoOut, SyncResponse } from "./types";

export const BATCH = 100;

export interface QueuedLog {
  log: FloorLogIn;
  photoId?: string;              // a photo waiting on the phone (uploaded once photo_ref is set)
  queuedAt: string;
  status: "waiting" | "rejected";
  error?: string;
  code?: string;
}

export interface Transport {
  uploadPhoto(photoId: string, blob: Blob): Promise<PhotoOut>;
  sync(logs: FloorLogIn[]): Promise<SyncResponse>;
}

/** Where the queue and its photos live. IndexedDB in the browser (idb.ts), memory in tests. */
export interface FloorStore {
  load(): Promise<QueuedLog[]>;
  save(q: QueuedLog[]): Promise<void>;
  putPhoto(id: string, blob: Blob): Promise<void>;
  getPhoto(id: string): Promise<Blob | null>;
  deletePhoto(id: string): Promise<void>;
}

export function memoryStore(): FloorStore {
  let q: QueuedLog[] = [];
  const photos = new Map<string, Blob>();
  return {
    async load() { return q; },
    async save(next) { q = next; },
    async putPhoto(id, blob) { photos.set(id, blob); },
    async getPhoto(id) { return photos.get(id) ?? null; },
    async deletePhoto(id) { photos.delete(id); },
  };
}

async function persist(store: FloorStore, q: QueuedLog[]): Promise<void> {
  try { await store.save(q); } catch { /* quota or private mode: keep in memory */ }
}

export async function enqueue(store: FloorStore, q: QueuedLog[], item: QueuedLog): Promise<QueuedLog[]> {
  const next = [...q, item];
  await persist(store, next);
  return next;
}

/** Change an entry still on the phone. Same client_id: if the first version already reached the server, the
 *  server keeps both (a conflict), never one over the other. */
export function editQueued(q: QueuedLog[], clientId: string, patch: Partial<FloorLogIn>): QueuedLog[] {
  return q.map((x) => (x.log.client_id === clientId ? { ...x, log: { ...x.log, ...patch, client_id: clientId }, status: "waiting", error: undefined } : x));
}

export function discard(q: QueuedLog[], clientId: string): QueuedLog[] {
  return q.filter((x) => x.log.client_id !== clientId);
}

/** Entries waiting to send (rejected ones need the person, not the network). */
export function pendingCount(q: QueuedLog[]): number {
  return q.filter((x) => x.status === "waiting").length;
}

/** Network down, timeout, rate limit or server error: keep it and try again later. */
export function isRetryable(e: unknown): boolean {
  if (!(e instanceof ApiError)) return true;
  return e.status === 0 || e.status === 408 || e.status === 429 || e.status >= 500;
}

export interface SyncResult {
  remaining: QueuedLog[];
  sent: number;
  duplicates: number;
  conflicts: FloorLogOut[];
  offline: boolean;
}

function reject(x: QueuedLog, e: unknown): QueuedLog {
  const err = e as ApiError;
  return { ...x, status: "rejected", error: err?.message ?? String(e), code: err?.code };
}

export async function syncQueue(queue: QueuedLog[], t: Transport, store: FloorStore): Promise<SyncResult> {
  const out: SyncResult = { remaining: [], sent: 0, duplicates: 0, conflicts: [], offline: false };
  const work = queue.map((x) => ({ ...x, log: { ...x.log } }));
  const done = new Set<number>();
  const save = async () => persist(store, work.filter((_, i) => !done.has(i)));

  // 1. Photos first: a log only goes once its photo is on the server.
  for (let i = 0; i < work.length; i++) {
    const x = work[i];
    if (x.status !== "waiting" || !x.photoId || x.log.photo_ref) continue;
    const blob = await store.getPhoto(x.photoId).catch(() => null);
    if (!blob) {
      work[i] = { ...x, status: "rejected", error: "The photo is no longer on this device." };
      continue;
    }
    try {
      const p = await t.uploadPhoto(x.photoId, blob);
      work[i] = { ...x, log: { ...x.log, photo_ref: p.photo_ref } };
      await save();
    } catch (e) {
      if (isRetryable(e)) {
        out.offline = true;
        out.remaining = work;
        return out;
      }
      work[i] = reject(x, e);
    }
  }

  // 2. Logs in batches, in the order they were made.
  const ready = work.map((x, i) => ({ x, i })).filter(({ x }) => x.status === "waiting" && (!x.photoId || x.log.photo_ref));
  for (let k = 0; k < ready.length; k += BATCH) {
    const chunk = ready.slice(k, k + BATCH);
    try {
      const r = await t.sync(chunk.map(({ x }) => x.log));
      out.sent += r.accepted.length + r.conflicts.length;
      out.duplicates += r.duplicates.length;
      out.conflicts.push(...r.conflicts);
      for (const { x, i } of chunk) {
        done.add(i);
        if (x.photoId) await store.deletePhoto(x.photoId).catch(() => undefined);
      }
      await save();
    } catch (e) {
      if (isRetryable(e)) {
        out.offline = true;
        break;
      }
      for (const { x, i } of chunk) work[i] = reject(x, e);
    }
  }
  out.remaining = work.filter((_, i) => !done.has(i));
  await persist(store, out.remaining);
  return out;
}
