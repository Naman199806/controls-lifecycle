/**
 * The fixes list: work orders made from a biggest loss ("Act on this"), when each was marked done, and which belong
 * to this month. Pure: unit-tested.
 */
import type { Order } from "../work-orders/orders-types";

/** A fix is an order whose source is a fault, with the fault named. */
export const isFix = (o: Order) => o.source.kind === "fault" && !!o.fault_code && !!o.machine_id;

/** When the order was last marked Done (the activity log is the record), or null while it is not done. */
export function doneAt(o: Order): string | null {
  if (o.status !== "done") return null;
  const hit = [...o.activity].reverse().find((a) => /→ Done$/.test(a.text));
  return hit?.at ?? o.updated_at;
}

const ym = (iso: string) => iso.slice(0, 7);

/** Fixes started or finished in the month of `now`, newest first; limited to a line or machine when given. */
export function fixesThisMonth(orders: Order[], now: string | Date, scope: { lineId?: string; machineId?: string } = {}): Order[] {
  const month = new Date(now).toISOString().slice(0, 7);
  return orders
    .filter((o) => isFix(o) && (!scope.lineId || o.line_id === scope.lineId) && (!scope.machineId || o.machine_id === scope.machineId))
    .filter((o) => ym(o.created_at) === month || (doneAt(o) != null && ym(doneAt(o)!) === month))
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
}
