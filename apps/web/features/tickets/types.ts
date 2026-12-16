/**
 * Tickets (brief 195): one shared record per problem that everyone on the plant can open. Work orders are tickets of
 * kind "Work order". The model is documented in docs/tickets.md so briefs 200 (routing) and 201 (projects) can build on it.
 *
 * `Order` is the older work-order shape (brief 179). The fix check (brief 185) still reads it, so a Ticket extends it:
 * every Ticket is an Order. `assignee` is the first of `assignees`, kept in sync by `applyChange`.
 */
export const TICKET_KINDS = ["work_order", "quality_hold", "rework", "controls_check", "follow_up", "improvement"] as const;
export type TicketKind = (typeof TICKET_KINDS)[number];

/** New → To do → In progress → Waiting → Done → Verified. */
export const STATUSES = ["new", "todo", "in_progress", "waiting", "done", "verified"] as const;
export type TicketStatus = (typeof STATUSES)[number];
/** Statuses older orders were saved with; they are migrated on read (see `migrateOrder`). */
export type LegacyStatus = "open" | "assigned" | "waiting_parts";
export type OrderStatus = TicketStatus | LegacyStatus;

export const PRIORITIES = ["urgent", "high", "normal", "low"] as const;
export type Priority = (typeof PRIORITIES)[number];

/** What a ticket in Waiting is waiting for: pick one. */
export const WAIT_REASONS = ["parts", "vendor", "approval"] as const;
export type WaitReason = (typeof WAIT_REASONS)[number];

export const CLOSE_REASONS = ["fixed", "not_a_problem", "duplicate", "wont_fix"] as const;
export type CloseReason = (typeof CLOSE_REASONS)[number];

export const LINK_KINDS = ["blocks", "caused_by", "duplicate_of", "related"] as const;
export type LinkKind = (typeof LINK_KINDS)[number];
export type LinkTarget = "ticket" | "stop" | "alarm" | "work_order" | "plc_change";

export type SourceKind = "stop" | "fault" | "machine" | "manual" | "alarm" | "fix_check" | "ask_the_line" | "round";

/** Where the problem was seen. `href` is the page to go back to. */
export interface OrderSource {
  kind: SourceKind;
  id: string | null;
  label: string;
  href: string | null;
}

export interface Person { id: string; name: string }

export type EntryType = "created" | "comment" | "status" | "assign" | "owner" | "field" | "link" | "attachment" | "system";

/** One line of the timeline: a comment or an event, in time order. */
export interface Activity {
  id: string;
  at: string;
  by: Person;
  /** "Assigned to Maria Gomez", "Status: In progress → Done", "Comment". */
  text: string;
  /** The comment text (plain text with simple formatting) or a note. */
  note?: string | null;
  type?: EntryType;
  /** Set when a comment was edited: it then shows "edited". */
  edited_at?: string | null;
  /** A comment older than 15 minutes cannot be deleted: it is struck through, the text stays in the record. */
  struck_at?: string | null;
  attachment_ids?: string[];
}

export interface Attachment {
  id: string;
  name: string;
  mime: string;
  size: number;
  at: string;
  by: Person;
  /** Image thumbnail or resized copy (data URL) kept in this browser in the demo; never a public link. */
  preview: string | null;
  /** Demo files are labelled sample. */
  sample: boolean;
  /** Signed in (brief 203): the bytes are on the server and opened through a short-lived link, never kept here. */
  remote?: boolean;
  /** A file just picked, waiting to be sent. Never stored. */
  file?: Blob;
}

export interface TicketLink {
  id: string;
  kind: LinkKind;
  target: LinkTarget;
  /** The other ticket's id, or the stop/alarm/work order id. */
  ref: string;
  label: string;
  href: string | null;
}

export interface Order {
  id: string;
  /** "#1042". */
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

export interface Ticket extends Order {
  status: TicketStatus;
  kind: TicketKind;
  description: string;
  /** Accountable. Required: a ticket cannot be made or saved without one. */
  owner: Person;
  /** Doing the work. Empty is fine, several is fine. */
  assignees: Person[];
  /** Text for now; brief 200 makes it routed. */
  team: string;
  labels: string[];
  links: TicketLink[];
  attachments: Attachment[];
  /** Only owner, assignees and admins can open it (HR or a safety incident). */
  restricted: boolean;
  wait_reason: WaitReason | null;
  close_reason: CloseReason | null;
  /** Ticket the closed duplicate points to. */
  duplicate_of: string | null;
  followers: Person[];
  /** Brief 201 fills these in. */
  project: string | null;
  parts_note: string;
  /** Brief 200: why it landed on this team and person, who accepted it, sign-offs. Absent on older tickets. */
  routing?: import("../action-routing/types").TicketRouting | null;
}

export interface Filters {
  q: string;
  status: string;
  kind: string;
  owner: string;
  assignee: string;
  team: string;
  label: string;
  priority: string;
  line: string;
  machine: string;
  overdue: boolean;
  mine: boolean;
  following: boolean;
}

export const NO_FILTERS: Filters = {
  q: "", status: "", kind: "", owner: "", assignee: "", team: "", label: "", priority: "", line: "", machine: "",
  overdue: false, mine: false, following: false,
};
export const UNASSIGNED = "__unassigned";

export interface SavedView { id: string; name: string; filters: Filters }

export type SortKey = "smart" | "newest" | "oldest" | "updated" | "priority" | "due";

/** The person looking. Admins see restricted tickets. */
export interface Viewer { id: string; name: string; admin: boolean }
