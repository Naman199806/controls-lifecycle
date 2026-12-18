/**
 * The pure half of bulk ticket edits (brief 261): which ticket actions a set of dialog values means, and the dry run of them
 * on a copy of the tickets, with the same rules the change uses. No server, no store: unit tested on its own.
 */
import { changeFor, type BulkAction } from "../tickets/bulk";
import { applyBulk, CLOSE_LABEL, PRIORITY_LABEL, STATUS_LABEL, WAIT_LABEL } from "../tickets/logic";
import { ME } from "../tickets/seed";
import { CLOSE_REASONS, PRIORITIES, WAIT_REASONS, type CloseReason, type Person, type Ticket, type WaitReason } from "../tickets/types";
import type { FieldDef } from "./edit-dialog";
import { mergePlans, type EditPlan, type RowPlan } from "./logic";

export const label = (t: Pick<Ticket, "number" | "title">) => `${t.number} ${t.title}`;

/** One status choice carries its reason: "waiting:parts", "done:fixed". */
export function statusChoices(): { value: string; label: string }[] {
  return [
    { value: "todo", label: "To do" }, { value: "in_progress", label: "Doing" },
    ...WAIT_REASONS.map((r) => ({ value: `waiting:${r}`, label: `Waiting for ${WAIT_LABEL[r].toLowerCase()}` })),
    ...CLOSE_REASONS.filter((r) => r !== "duplicate").map((r) => ({ value: `done:${r}`, label: `Closed: ${CLOSE_LABEL[r].toLowerCase()}` })),
  ];
}

export function ticketFields(people: Person[]): FieldDef[] {
  return [
    { key: "assignee", label: "Assignee", kind: "select", options: people.map((p) => ({ value: p.id, label: p.name })), clearLabel: "No assignee" },
    { key: "due", label: "Due date", kind: "date", clearLabel: "No due date" },
    { key: "status", label: "Status", kind: "select", options: statusChoices(), hint: "Closing and waiting carry their reason." },
    { key: "priority", label: "Priority", kind: "select", options: PRIORITIES.map((p) => ({ value: p, label: PRIORITY_LABEL[p] })) },
    { key: "label", label: "Tag", kind: "text", hint: "Added to each ticket; the ones it has stay." },
  ];
}

/** The dialog's values as the ticket actions they mean, in a fixed order (assign first: it moves New to To do). */
export function ticketActions(v: Record<string, unknown>, people: Person[]): BulkAction[] {
  const out: BulkAction[] = [];
  if ("assignee" in v) out.push({ action: "assign", assignee: v.assignee ? people.find((p) => p.id === v.assignee) ?? null : null });
  if ("due" in v) out.push({ action: "due", due_on: (v.due as string | null) ?? null });
  if ("priority" in v) out.push({ action: "priority", priority: v.priority as (typeof PRIORITIES)[number] });
  if ("label" in v) out.push({ action: "label", label: String(v.label) });
  if ("status" in v) {
    const [status, reason] = String(v.status).split(":");
    out.push(status === "waiting" ? { action: "status", status: "waiting", wait_reason: reason as WaitReason }
      : status === "done" ? { action: "status", status: "done", close_reason: reason as CloseReason }
      : { action: "status", status: status as "todo" | "in_progress" });
  }
  return out;
}

export const FIELD_OF: Record<BulkAction["action"], string> = { assign: "assignee", due: "due", status: "status", priority: "priority", label: "labels", project: "project" };

/** A ticket's value of the field an action changes, in words. */
function valueOf(a: BulkAction, t: Ticket): unknown {
  switch (a.action) {
    case "assign": return t.assignees.map((p) => p.name);
    case "due": return t.due_on;
    case "status": return STATUS_LABEL[t.status];
    case "priority": return PRIORITY_LABEL[t.priority];
    case "label": return t.labels;
    default: return null;
  }
}

const newId = () => `bulk-${Math.random().toString(36).slice(2, 10)}`;

/** Each action applied to a copy of the tickets, in order. Returns the plan and, per action, the tickets before and after. */
export function simulate(tickets: Ticket[], ids: string[], actions: BulkAction[]) {
  const set = new Set(ids);
  let cur = tickets;
  const plans: EditPlan[] = [];
  const steps: { action: BulkAction; before: Ticket[]; made: Ticket[]; skipped: { id: string; message: string }[] }[] = [];
  for (const a of actions) {
    const rows: RowPlan[] = [];
    const next = [...cur];
    const made: Ticket[] = [];
    const before: Ticket[] = [];
    const skipped: { id: string; message: string }[] = [];
    cur.forEach((t, i) => {
      if (!set.has(t.id)) return;
      before.push(t);
      const change = changeFor(a, t);
      if (!change) { rows.push({ id: t.id, label: label(t), changes: [] }); return; }
      const r = applyBulk([t], new Set([t.id]), change, ME, new Date().toISOString(), newId);
      if (r.skipped.length) { rows.push({ id: t.id, label: label(t), changes: [], skipped: r.skipped[0].message }); skipped.push({ id: t.id, message: r.skipped[0].message }); return; }
      const after = r.tickets[0];
      next[i] = after; made.push(after);
      rows.push({ id: t.id, label: label(t), changes: [{ field: FIELD_OF[a.action], before: valueOf(a, t), after: valueOf(a, after) }] });
    });
    plans.push(planFrom(rows));
    steps.push({ action: a, before, made, skipped });
    cur = next;
  }
  return { plan: mergePlans(plans), steps };
}

export function planFrom(rows: RowPlan[]): EditPlan {
  return {
    rows, blocked: {}, skipped: rows.filter((r) => r.skipped).map((r) => ({ id: r.id, label: r.label, message: r.skipped as string })),
    summary: { will_change: rows.filter((r) => !r.skipped && r.changes.length).length, already: rows.filter((r) => !r.skipped && !r.changes.length).length, skipped: rows.filter((r) => r.skipped).length },
  };
}

/** The dry run in the demo: the same pure rules the change uses, applied to a copy. */
export const planTickets = (tickets: Ticket[], ids: string[], actions: BulkAction[]): EditPlan => simulate(tickets, ids, actions).plan;

const ids_ = (v: unknown) => (Array.isArray(v) ? v.map((x) => (Array.isArray(x) ? String(x[1]) : String(x))) : v);
/** A server snapshot's field, in words, for the action it belongs to. */
export function snapValue(a: BulkAction, snap: Record<string, unknown>): unknown {
  switch (a.action) {
    case "assign": return ids_(snap.assignees);
    case "due": return snap.due_on;
    case "status": return STATUS_LABEL[snap.status as Ticket["status"]] ?? snap.status;
    case "priority": return PRIORITY_LABEL[snap.priority as Ticket["priority"]] ?? snap.priority;
    case "label": return snap.labels;
    default: return null;
  }
}

