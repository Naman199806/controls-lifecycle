/**
 * Brief 195: work orders are tickets of kind "Work order". These names stay so the fix check (brief 185) keeps
 * compiling; the model lives in features/tickets/types.ts.
 */
export type { Activity, Order, OrderSource, OrderStatus, Person, Priority, SourceKind, Ticket } from "../tickets/types";
export { PRIORITIES, STATUSES, UNASSIGNED } from "../tickets/types";
