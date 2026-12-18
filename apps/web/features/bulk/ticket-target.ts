/**
 * Bulk edit of tickets (and work orders, which are tickets of that kind) on the shared edit dialog (brief 261).
 * Signed in, each chosen field runs the server's ticket batch (brief 237) and its dry run; in the demo the same pure ticket
 * rules plan and apply it (ticket-plan.ts). One Undo puts every field of the edit back (the server leaves a ticket alone when
 * someone changed it since).
 */
import { previewBatch, runBatch, undoBatch } from "../ticket-views/api";
import { changeFor, undoPlan, type BulkAction } from "../tickets/bulk";
import { SERVER_MODE, reload } from "../tickets/server-store";
import { ME, type TicketApi } from "../tickets/store";
import type { Person, Ticket } from "../tickets/types";
import type { EditTarget } from "./edit-dialog";
import { mergePlans, type EditPlan, type FieldChange, type RowPlan } from "./logic";
import { FIELD_OF, label, planFrom, planTickets, simulate, snapValue, ticketActions, ticketFields } from "./ticket-plan";

async function serverPlan(tickets: Ticket[], ids: string[], actions: BulkAction[]): Promise<EditPlan> {
  const byId = new Map(tickets.map((t) => [t.id, t]));
  const plans: EditPlan[] = [];
  for (const a of actions) {
    const got = await previewBatch(a, ids, ME.name);
    const moved = new Map(got.items.map((i) => [i.ticket_id, i]));
    const why = new Map(got.skipped.map((x) => [x.ticket_id, x.message]));
    plans.push(planFrom(ids.map((id): RowPlan => {
      const t = byId.get(id), it = moved.get(id);
      const name = it ? `#${it.number} ${it.title}` : t ? label(t) : id;
      if (why.has(id)) return { id, label: name, changes: [], skipped: why.get(id) };
      return { id, label: name, changes: it ? [{ field: FIELD_OF[a.action], before: snapValue(a, it.before), after: snapValue(a, it.after) } as FieldChange] : [] };
    })));
  }
  return mergePlans(plans);
}

export function buildTicketTarget(o: { tickets: Ticket[]; ids: string[]; people: Person[]; act: TicketApi["act"]; current: () => Ticket[] }): EditTarget {
  const { ids } = o;
  return {
    title: "Change tickets", noun: { one: "ticket", many: "tickets" }, count: ids.length, fields: ticketFields(o.people),
    preview: async (v) => {
      const actions = ticketActions(v, o.people);
      return SERVER_MODE ? serverPlan(o.current(), ids, actions) : planTickets(o.current(), ids, actions);
    },
    apply: async (v) => {
      const actions = ticketActions(v, o.people);
      if (SERVER_MODE) {
        const done = [];
        for (const a of actions) done.push(await runBatch(a, ids, ME.name));
        await reload(ME);
        const skipped = done.flatMap((d) => d.skipped).map((s) => ({ id: s.ticket_id, label: s.ticket_id, message: s.message }));
        const batches = done.filter((d) => d.changed).map((d) => d.batch_id);
        return {
          changed: Math.max(0, ...done.map((d) => d.changed)), skipped,
          undo: batches.length ? async () => {
            let changed = 0, left = 0;
            for (const b of [...batches].reverse()) { const u = await undoBatch(b, ME.name); changed = Math.max(changed, u.changed); left += u.skipped.length; }
            await reload(ME);
            return `Undone on ${changed} ${changed === 1 ? "ticket" : "tickets"}.${left ? ` ${left} changed since, so left as they are.` : ""}`;
          } : null,
        };
      }
      const { steps } = simulate(o.current(), ids, actions);
      const skipped: { id: string; label: string; message: string }[] = [];
      for (const st of steps) {
        for (const t of st.before) { const c = changeFor(st.action, t); if (c) o.act([t.id], c); }
        skipped.push(...st.skipped.map((x) => ({ ...x, label: x.id })));
      }
      const changed = new Set(steps.flatMap((st) => st.made.map((t) => t.id))).size;
      return {
        changed, skipped,
        undo: changed ? async () => {
          let back = 0, left = 0;
          for (const st of [...steps].reverse()) {
            const plan = undoPlan(st.action, st.before, st.made, o.current());
            for (const u of plan.changes) if (!o.act([u.id], u.change).skipped.length) back++;
            left += plan.skipped.length;
          }
          return `Undone on ${back} ${back === 1 ? "change" : "changes"}.${left ? ` ${left} changed since, so left as they are.` : ""}`;
        } : null,
      };
    },
  };
}
