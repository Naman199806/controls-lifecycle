/**
 * Offline queue for walkdowns. Every action is queued first (localStorage, wrapped in try/catch so
 * private mode or a full quota never breaks the walkdown), then synced in order when online.
 * Ids are made on the phone, and the API treats a repeated id as a duplicate, so a retry after a
 * lost response never stores anything twice.
 */
import { ApiError } from "../../lib/api/client";
import type { ObservationIn, RecordResult } from "./types";

export const QUEUE_KEY = "cl.walkdown-queue.v1";
export const BATCH = 200;

export type QueueOp =
  | { type: "start"; walkdownId: string; machineId: string }
  | { type: "observe"; walkdownId: string; observation: ObservationIn }
  | { type: "finish"; walkdownId: string };

export interface Transport {
  start(machineId: string, walkdownId: string): Promise<unknown>;
  record(walkdownId: string, observations: ObservationIn[]): Promise<RecordResult>;
  finish(walkdownId: string): Promise<unknown>;
}

export interface KV { getItem(k: string): string | null; setItem(k: string, v: string): void }

export function safeStorage(): KV | null {
  try { return typeof window !== "undefined" ? window.localStorage : null; } catch { return null; }
}

export function loadQueue(store: KV | null | undefined): QueueOp[] {
  try {
    const raw = store?.getItem(QUEUE_KEY);
    const v = raw ? JSON.parse(raw) : [];
    return Array.isArray(v) ? (v as QueueOp[]) : [];
  } catch {
    return [];
  }
}

export function saveQueue(store: KV | null | undefined, q: QueueOp[]): void {
  try { store?.setItem(QUEUE_KEY, JSON.stringify(q)); } catch { /* quota or private mode: keep in memory */ }
}

export function enqueue(store: KV | null | undefined, q: QueueOp[], ops: QueueOp[]): QueueOp[] {
  const next = [...q, ...ops];
  saveQueue(store, next);
  return next;
}

/** Work the user did that the server has not confirmed yet (observations and finishes). */
export function pendingCount(q: QueueOp[]): number {
  return q.filter((op) => op.type !== "start").length;
}

/** Network down, timeout, rate limit or server error: keep the op and try again later. */
export function isRetryable(e: unknown): boolean {
  if (!(e instanceof ApiError)) return true;
  return e.status === 0 || e.status === 408 || e.status === 429 || e.status >= 500;
}

export interface Rejected { ops: QueueOp[]; error: string; code?: string }

export interface SyncResult {
  remaining: QueueOp[];
  sent: number;
  duplicates: number;
  rejected: Rejected[];
  offline: boolean;
}

export async function syncQueue(queue: QueueOp[], t: Transport): Promise<SyncResult> {
  const out: SyncResult = { remaining: [], sent: 0, duplicates: 0, rejected: [], offline: false };
  const skip = new Set<string>(); // walkdowns whose start was refused: their ops cannot succeed
  let i = 0;
  while (i < queue.length) {
    const op = queue[i];
    let chunk: QueueOp[] = [op];
    if (op.type === "observe") {
      chunk = [];
      while (i + chunk.length < queue.length && chunk.length < BATCH) {
        const n = queue[i + chunk.length];
        if (n.type !== "observe" || n.walkdownId !== op.walkdownId) break;
        chunk.push(n);
      }
    }
    if (skip.has(op.walkdownId)) {
      out.rejected.at(-1)?.ops.push(...chunk);
      i += chunk.length;
      continue;
    }
    try {
      if (op.type === "start") await t.start(op.machineId, op.walkdownId);
      else if (op.type === "finish") await t.finish(op.walkdownId);
      else {
        const obs = chunk.map((c) => (c as Extract<QueueOp, { type: "observe" }>).observation);
        const r = await t.record(op.walkdownId, obs);
        out.sent += r.accepted.length;
        out.duplicates += r.duplicates.length;
      }
    } catch (e) {
      if (isRetryable(e)) {
        out.offline = true;
        out.remaining = queue.slice(i);
        return out;
      }
      const err = e as ApiError;
      out.rejected.push({ ops: [...chunk], error: err.message, code: err.code });
      if (op.type === "start") skip.add(op.walkdownId);
    }
    i += chunk.length;
  }
  return out;
}
