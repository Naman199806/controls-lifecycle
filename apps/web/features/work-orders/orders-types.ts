/**
 * Racklore's own work orders (brief 179). These are separate from the imported CMMS records in ./types: the plant's
 * CMMS is read-only to us, so an order made here is ours, and the CSV export is the hand-off.
 */
export const STATUSES = ["open", "assigned", "in_progress", "waiting_parts", "done"] as const;
export type OrderStatus = (typeof STATUSES)[number];
export const PRIORITIES = ["urgent", "high", "normal", "low"] as const;
export type Priority = (typeof PRIORITIES)[number];

export type SourceKind = "stop" | "fault" | "machine" | "manual";

/** Where the problem was seen. `href` is the page to go back to. */
export interface OrderSource {
  kind: SourceKind;
  id: string | null;
  label: string;
  href: string | null;
}

export interface Person { id: string; name: string }

export interface Activity {
  id: string;
  at: string;
  by: Person;
  /** "Assigned to Maria Gomez", "Status: Open → In progress", "Note". */
  text: string;
  note?: string | null;
}

export interface Order {
  id: string;
  number: string;
  title: string;
  machine_id: string | null;
  machine_name: string | null;
  line_id: string | null;
  line_name: string | null;
  status: OrderStatus;
  priority: Priority;
  assignee: Person | null;
  /** YYYY-MM-DD, local plant day. */
  due_on: string | null;
  created_at: string;
  created_by: Person;
  updated_at: string;
  source: OrderSource;
  fault_code: string | null;
  stop_minutes: number | null;
  /** A cause that was cited on the stop (never invented here). */
  cause: string | null;
  cause_source: string | null;
  activity: Activity[];
}

export interface Filters {
  line: string;
  machine: string;
  status: string;
  assignee: string;
  priority: string;
  overdue: boolean;
}

export const NO_FILTERS: Filters = { line: "", machine: "", status: "", assignee: "", priority: "", overdue: false };
export const UNASSIGNED = "__unassigned";

export interface SavedView { id: string; name: string; filters: Filters }

export type ViewMode = "list" | "board";
