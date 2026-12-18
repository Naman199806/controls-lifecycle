/**
 * Bulk actions on tickets (brief 237): assign, label, due date, move to project, close with a reason, and one undo for
 * the whole batch. Signed in the server runs the batch and its undo (store.ticket_views); the browser demo uses these
 * pure rules. Undo puts a ticket back only when nobody changed that field since.
 */
import type { Change } from "./logic";
import type { CloseReason, Person, Priority, Ticket, TicketStatus, WaitReason } from "./types";

export type BulkAction =
  | { action: "assign"; assignee: Person | null }
  | { action: "label"; label: string }
  | { action: "due"; due_on: string | null }
  | { action: "status"; status: TicketStatus; wait_reason?: WaitReason | null; close_reason?: CloseReason | null }
  | { action: "priority"; priority: Priority }
  | { action: "project"; project_id: string; title: string };

/** The one change an action makes to one ticket, or null when the ticket already is that way. */
export function changeFor(a: BulkAction, t: Ticket): Change | null {
  switch (a.action) {
    case "assign":
      return (a.assignee ? t.assignees.length === 1 && t.assignees[0].id === a.assignee.id : !t.assignees.length) ? null : { kind: "assign", to: a.assignee };
    case "label": {
      const name = a.label.trim().toLowerCase().slice(0, 30);
      return !name || t.labels.includes(name) ? null : { kind: "labels", to: [...t.labels, name] };
    }
    case "due": return t.due_on === a.due_on ? null : { kind: "due", to: a.due_on };
    case "status": return t.status === a.status ? null : { kind: "status", to: a.status, wait_reason: a.wait_reason, close_reason: a.close_reason };
    case "priority": return t.priority === a.priority ? null : { kind: "priority", to: a.priority };
    case "project": return null; // a project item, not a ticket change
  }
}

const ids = (ps: Person[]) => ps.map((p) => p.id).sort().join();
const field = (a: BulkAction, t: Ticket): string =>
  a.action === "assign" ? ids(t.assignees) : a.action === "label" ? [...t.labels].sort().join() : a.action === "due" ? t.due_on ?? "" : a.action === "priority" ? t.priority : t.status;

export interface Undo { changes: { id: string; change: Change }[]; skipped: { id: string; message: string }[] }

/** The changes that put a batch back. `before`: the tickets as they were; `after`: as the batch left them. */
export function undoPlan(a: BulkAction, before: Ticket[], after: Ticket[], current: Ticket[]): Undo {
  const out: Undo = { changes: [], skipped: [] };
  for (const was of before) {
    const made = after.find((t) => t.id === was.id);
    const now = current.find((t) => t.id === was.id);
    if (!made || field(a, made) === field(a, was)) continue; // the batch did not change it
    if (!now || field(a, now) !== field(a, made)) { out.skipped.push({ id: was.id, message: `${was.number} was changed since, so it was left as it is.` }); continue; }
    const push = (change: Change) => out.changes.push({ id: was.id, change });
    if (a.action === "assign") {
      push({ kind: "assignees", to: was.assignees });
      // Assigning moves New -> To do on its own, and unassigning moves it back, so status follows.
    } else if (a.action === "label") push({ kind: "labels", to: was.labels });
    else if (a.action === "due") push({ kind: "due", to: was.due_on });
    else if (a.action === "priority") push({ kind: "priority", to: was.priority });
    else if (a.action === "status") push({ kind: "status", to: was.status, wait_reason: was.wait_reason, close_reason: was.close_reason });
  }
  return out;
}
