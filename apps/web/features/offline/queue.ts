/**
 * The offline queue (brief 294): work a person did with no signal waits on the device and is sent when the connection
 * is back, in the order it was made, once each. Pure logic and a storage interface, so it runs under node --test.
 *
 * - Order: oldest first. A failed item holds back later items for the same target (a status change must not jump
 *   ahead of the change before it); unrelated items still go.
 * - Once only: every item has a client id made on the device. Handlers send it as the idempotency key, and an item is
 *   removed from storage right after it was accepted, so a crash or a retry never sends it twice with a new key.
 * - Conflicts are never silent: when the server says the thing moved on (someone else closed the order), the item
 *   stays, marked "conflict", with a sentence a technician can read. Nothing is dropped without the person's tap.
 * Read-only toward plant systems: handlers only call Racklore's own API.
 */
import { ApiError } from "../../lib/api/client";
import { translator, type Translate } from "../../lib/i18n/index";

const EN = translator("en");

export type OfflineKind = "capture" | "work_order" | "round_entry" | "handover_signature" | "machine_help" | "repair_answer";
export type ItemStatus = "waiting" | "conflict" | "rejected";

export interface OfflineItem<P = unknown> {
  id: string;            // client id, also the idempotency key
  kind: OfflineKind;
  at: string;            // when the person did it (ISO)
  target: string;        // what it changes, e.g. "work_order:T-12": same target = same order
  label: string;         // plain words for the "waiting" list
  payload: P;
  status: ItemStatus;
  message?: string;      // why it is a conflict or was refused
}

/** Return "skip" when this handler is not the one for the item (several screens can handle one kind); the item then keeps waiting. */
export type Handler = (item: OfflineItem) => Promise<void | "skip">;
export type Handlers = Partial<Record<OfflineKind, Handler>>;

/** A handler throws this when the thing changed under the person (the server's rule, in the handler's own words). */
export class ConflictError extends Error {
  constructor(message: string) { super(message); this.name = "ConflictError"; }
}

export interface QueueStore {
  load(): Promise<OfflineItem[]>;
  save(q: OfflineItem[]): Promise<void>;
}

export function memoryQueueStore(initial: OfflineItem[] = []): QueueStore {
  let q = initial;
  return { async load() { return q; }, async save(next) { q = next; } };
}

export const KIND_LABEL: Record<OfflineKind, string> = {
  capture: "capture", work_order: "work order update", round_entry: "round entry", handover_signature: "handover signature", machine_help: "machine card entry", repair_answer: "lasting or temporary answer",
};

const uid = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;

export function makeItem<P>(o: { kind: OfflineKind; target: string; label: string; payload: P; at?: string; id?: string }): OfflineItem<P> {
  return { id: o.id ?? uid(), kind: o.kind, at: o.at ?? new Date().toISOString(), target: o.target, label: o.label, payload: o.payload, status: "waiting" };
}

export function parseQueue(raw: unknown): OfflineItem[] {
  if (!Array.isArray(raw)) return [];
  const kinds: string[] = ["capture", "work_order", "round_entry", "handover_signature", "machine_help", "repair_answer"];
  return raw.filter((x): x is OfflineItem => !!x && typeof x.id === "string" && typeof x.at === "string" && typeof x.target === "string"
    && kinds.includes(x.kind) && ["waiting", "conflict", "rejected"].includes(x.status));
}

/** Save first, then the caller shows "waiting": if storage refuses, the error reaches the caller instead of a false "saved". */
export async function enqueue(store: QueueStore, q: OfflineItem[], item: OfflineItem): Promise<OfflineItem[]> {
  if (q.some((x) => x.id === item.id)) return q;                 // the same tap twice is one item
  const next = [...q, item];
  await store.save(next);
  return next;
}

export async function dismiss(store: QueueStore, q: OfflineItem[], id: string): Promise<OfflineItem[]> {
  const next = q.filter((x) => x.id !== id);
  await store.save(next);
  return next;
}

export const waiting = (q: OfflineItem[]) => q.filter((x) => x.status === "waiting");
export const needsPerson = (q: OfflineItem[]) => q.filter((x) => x.status !== "waiting");

/** "2 waiting to send" / "1 needs a look" lines for the banner and the panel. Empty when nothing is queued. */
export function queueSummary(q: OfflineItem[], t: Translate = EN): string {
  const w = waiting(q).length, p = needsPerson(q).length;
  return [w ? t("offline.sum_waiting", { n: w }) : "", p ? t("offline.sum_look", { n: p }) : ""].filter(Boolean).join(" · ");
}

/** No connection, timeout, rate limit or server trouble: keep it and try later. Anything not from the API counts the same. */
export function isRetryable(e: unknown): boolean {
  if (e instanceof ConflictError) return false;
  if (!(e instanceof ApiError)) return true;
  return e.status === 0 || e.status === 408 || e.status === 429 || e.status >= 500;
}

export function isConflict(e: unknown): boolean {
  return e instanceof ConflictError || (e instanceof ApiError && (e.status === 409 || e.status === 412));
}

/** The sentence under a conflicted item. Handlers can give their own (ConflictError message); the API's wording is the fallback. */
export function conflictWords(item: OfflineItem, e: unknown, t: Translate = EN): string {
  const own = e instanceof ConflictError ? e.message : "";
  if (own) return own;
  const detail = e instanceof ApiError && e.message ? ` (${e.message})` : "";
  const key = item.kind === "work_order" ? "offline.c_order" : item.kind === "handover_signature" ? "offline.c_handover" : item.kind === "round_entry" ? "offline.c_round" : "offline.c_other";
  return t(key, { detail });
}

export interface FlushResult { items: OfflineItem[]; sent: number; conflicts: number; offline: boolean }

/**
 * Send what waits. Stops at the first connection problem (the rest stays queued, in order). A conflict or a refusal
 * marks that item and holds only later items for the same target. Each accepted item is saved out of the queue
 * before the next one is tried.
 */
export async function flush(queue: OfflineItem[], handlers: Handlers, store: QueueStore, t: Translate = EN): Promise<FlushResult> {
  let items = queue;
  const held = new Set<string>();
  let sent = 0, conflicts = 0, offline = false;
  const todo = items.map((x, i) => ({ x, i })).filter(({ x }) => x.status === "waiting")
    .sort((a, b) => a.x.at.localeCompare(b.x.at) || a.i - b.i).map(({ x }) => x);
  for (const it of todo) {
    if (held.has(it.target)) continue;
    const h = handlers[it.kind];
    if (!h) { held.add(it.target); continue; }                   // nobody can send this kind right now: it keeps waiting
    try {
      if ((await h(it)) === "skip") { held.add(it.target); continue; }
      items = items.filter((x) => x.id !== it.id);
      sent++;
      await store.save(items);
    } catch (e) {
      if (isRetryable(e)) { offline = true; break; }
      const conflict = isConflict(e);
      if (conflict) conflicts++;
      const message = conflict ? conflictWords(it, e, t) : (e instanceof Error ? e.message : t("offline.server_refused"));
      items = items.map((x) => (x.id === it.id ? { ...x, status: conflict ? "conflict" : "rejected", message } : x));
      held.add(it.target);
      await store.save(items);
    }
  }
  return { items, sent, conflicts, offline };
}
