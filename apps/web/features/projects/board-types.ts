/** Project board (brief 201): items, views, fields and status posts inside an engineering project (brief 124).
 *  Shapes of services/api/src/api/routes/project_board.py. Ticket fields are read live from the ticket (brief 195). */

export interface StatusDef { key: string; label: string; wip: number | null; done: boolean }
export const FIELD_TYPES = ["text", "number", "select", "date", "cost"] as const;
export type FieldType = (typeof FIELD_TYPES)[number];
export interface FieldDef { id: string; name: string; type: FieldType; options: string[] }
export interface Window { start: string; end: string; label: string }
export type Scope = "line" | "plant";

export interface BoardConfig {
  statuses: StatusDef[];
  fields: FieldDef[];
  template: string;
  scope: Scope;
  /** Plant-wide projects: the lines the work touches. Empty = every line. */
  line_ids: string[];
  /** Shutdown windows, shaded on the timeline. */
  windows: Window[];
}

export type Priority = "urgent" | "high" | "normal" | "low";
export type CustomValue = string | number | null;

/** One piece of work in a project: a ticket (ticket_id) or a draft that can become a ticket. */
export interface Item {
  id: string;
  project_id: string;
  ticket_id: string | null;
  title: string;
  /** Status key INSIDE the project (not the ticket's own status). */
  status: string;
  owner_name: string | null;
  assignee_name: string | null;
  team: string;
  kind: string;
  priority: Priority;
  line_id: string | null;
  machine_id: string | null;
  start_on: string | null;
  due_on: string | null;
  milestone_id: string | null;
  estimate_h: number | null;
  cost: number | null;
  custom: Record<string, CustomValue>;
  position: number;
}

export type Layout = "board" | "table" | "timeline";
export type BoardBy = "status" | "team" | "owner" | "machine";
export type GroupBy = "" | "status" | "owner" | "assignee" | "team" | "kind" | "priority" | "machine";
export type SortKey = "manual" | "due" | "start" | "title" | "priority" | "status";
export type Scale = "week" | "month";

/** The same filters as the ticket list (status here is the project status). */
export interface ItemFilters {
  q: string; status: string; kind: string; owner: string; assignee: string; team: string; priority: string;
  line: string; machine: string; overdue: boolean; mine: boolean;
}
export const NO_FILTERS: ItemFilters = {
  q: "", status: "", kind: "", owner: "", assignee: "", team: "", priority: "", line: "", machine: "", overdue: false, mine: false,
};

export interface ViewConfig {
  filters: ItemFilters;
  board_by: BoardBy;
  group_by: GroupBy;
  sort: SortKey;
  scale: Scale;
}
export const DEFAULT_VIEW: ViewConfig = { filters: NO_FILTERS, board_by: "status", group_by: "", sort: "manual", scale: "week" };

export interface View { id: string; name: string; layout: Layout; config: ViewConfig; position: number }

export const HEALTH_VALUES = ["on_track", "at_risk", "off_track"] as const;
export type Health = (typeof HEALTH_VALUES)[number];
export interface StatusPost { id: string; health: Health; note: string; author_name: string; created_at: string }

/** Everything the screens need about one project's board. */
export interface BoardData {
  project_id: string;
  goal: string;
  board: BoardConfig;
  items: Item[];
  views: View[];
  posts: StatusPost[];
}

/** An item joined with its ticket (when it has one): what a card, a row or a bar shows. */
export interface Row {
  id: string;
  item: Item;
  ticket_id: string | null;
  /** "#1042" for a ticket, null for a draft. */
  number: string | null;
  title: string;
  owner: string | null;
  assignee: string | null;
  owner_id: string | null;
  assignee_ids: string[];
  team: string;
  kind: string;
  priority: Priority;
  line_id: string | null;
  machine_id: string | null;
  machine_name: string | null;
  start_on: string | null;
  due_on: string | null;
  status: string;
  done: boolean;
  comments: number;
  attachments: number;
  estimate_h: number | null;
  cost: number | null;
  custom: Record<string, CustomValue>;
  milestone_id: string | null;
  /** The ticket's own status label, when it has a ticket. */
  ticket_status: string | null;
}

export interface MilestoneLite { id: string; title: string; due_date: string; done_on: string | null }
