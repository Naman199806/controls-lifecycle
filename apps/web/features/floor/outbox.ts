/**
 * Offline outbox for tickets (brief 205): a new ticket, a comment or a field change made with no signal waits on the
 * phone and is sent when the connection is back. Pure logic here; floor-outbox.tsx wires it to the ticket store.
 *
 * Conflict rule: last write wins per field. If someone else changed the same field after this phone made its change,
 * their value stays and the phone's value is written into the history as a note; otherwise the phone's value is
 * applied and the history says what it replaced. Nothing is lost silently, and a comment is never in conflict.
 */
import type { Attachment, Priority, TicketKind } from "../tickets/types";

export const OUTBOX_KEY = "racklore.floor.outbox.v1";
export const FIELDS = ["priority", "title", "description"] as const;
export type FieldName = (typeof FIELDS)[number];

interface Base { id: string; at: string }
export interface QueuedTicket extends Base {
  kind: "ticket";
  title: string;
  description: string;
  ticket_kind: TicketKind;
  priority: Priority;
  machine_id: string | null;
  machine_name: string | null;
  line_id: string | null;
  line_name: string | null;
  photo: Attachment | null;
}
export interface QueuedComment extends Base { kind: "comment"; ticketId: string; text: string; photo: Attachment | null }
export interface QueuedField extends Base { kind: "field"; ticketId: string; field: FieldName; value: string }
export type OutboxItem = QueuedTicket | QueuedComment | QueuedField;

export function parseOutbox(raw: string | null | undefined): OutboxItem[] {
  try {
    const v = JSON.parse(raw ?? "[]");
    if (!Array.isArray(v)) return [];
    return v.filter((x): x is OutboxItem => !!x && typeof x.id === "string" && typeof x.at === "string" && (x.kind === "ticket" || x.kind === "comment" || x.kind === "field"));
  } catch { return []; }
}

export const waitingCount = (q: OutboxItem[]) => q.length;

/** "3 waiting to send" / "1 waiting to send"; empty when nothing waits. */
export function waitingLabel(n: number): string {
  return n > 0 ? `${n} waiting to send` : "";
}

export interface FieldDecision { apply: boolean; note: string }

/** Last write wins on a field. `remoteAt` is when the ticket was last changed by anyone else (null: never). */
export function resolveField(opts: { field: FieldName; localValue: string; localAt: string; current: string; remoteAt: string | null }): FieldDecision {
  const { field, localValue, localAt, current, remoteAt } = opts;
  if (current === localValue) return { apply: false, note: "" };           // already the same: nothing to say
  const newer = remoteAt !== null && Date.parse(remoteAt) > Date.parse(localAt);
  if (newer) {
    return { apply: false, note: `Offline change not applied: ${field} was set to "${localValue}" on a phone at ${localAt}, but a newer edit ("${current}") already stood.` };
  }
  return { apply: true, note: `Offline change applied: ${field} changed from "${current}" to "${localValue}" (made on a phone at ${localAt}).` };
}

export function removeItem(q: OutboxItem[], id: string): OutboxItem[] {
  return q.filter((x) => x.id !== id);
}

/** Send everything in the order it was made. One failure stays queued (and stops the run, to keep the order). */
export async function drain(q: OutboxItem[], send: (x: OutboxItem) => Promise<void> | void): Promise<{ left: OutboxItem[]; sent: number }> {
  let left = q;
  let sent = 0;
  for (const x of [...q].sort((a, b) => a.at.localeCompare(b.at))) {
    try { await send(x); } catch { break; }
    left = removeItem(left, x.id);
    sent++;
  }
  return { left, sent };
}
