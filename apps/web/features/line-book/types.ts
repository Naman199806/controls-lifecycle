/**
 * Line book shapes (brief 202). They mirror the pydantic models in services/api/src/api/routes/line_book.py, so the
 * browser demo (./mock) and the API (./api) return the same objects and every screen works on either.
 */
export type ContentKind = "rich_text" | "table" | "checklist" | "gallery" | "contacts" | "links";
export type PageKind = "plant" | "line" | "machine" | "free";

export interface PathItem { kind: "plant" | "line" | "machine"; id: string; name: string }

export interface Column { key: string; label: string; unit: string }
export interface Row { id: string; cells: Record<string, string> }
export interface RichText { text: string }
export interface Table { columns: Column[]; rows: Row[] }
export interface CheckItem { id: string; text: string; done: boolean }
export interface GalleryItem { id: string; name: string; url: string; caption: string }
export interface Contact { id: string; name: string; role: string; phone: string; email: string; shift: string }
export interface LinkItem { id: string; label: string; kind: string; ref: string; url: string }
export type Content = Record<string, unknown>;

export interface PageSummary {
  id: string; plant_id: string; line_id: string | null; machine_id: string | null; kind: PageKind; title: string;
  owner_id: string | null; owner_name: string | null; restricted: boolean; archived: boolean; path: PathItem[];
  created_by_name: string | null; created_at: string; updated_at: string; unacknowledged: number; section_count?: number | null;
}

export interface Section {
  id: string; page_id: string; position: number; type: string; title: string; content_kind: ContentKind; content: Content;
  version: number; controlled: boolean; ack: boolean; team_names: string[]; updated_by_name: string | null;
  updated_at: string; open_changes: number;
}

export interface Page extends PageSummary { viewers: string[]; sections: Section[] }

export type ChangeStatus = "draft" | "in_review" | "approved" | "published" | "rejected" | "changes_requested" | "withdrawn";
export type TeamDecision = "pending" | "approved" | "rejected" | "changes";
export interface TeamState { team_id: string; name: string; state: TeamDecision; by_name: string | null; comment: string | null; at: string | null; mine: boolean }
export interface Impact { lines?: string[]; machines?: string[]; shifts?: string[] }
export interface Attachment { name: string; caption?: string; url?: string }

export interface ChangeSummary {
  id: string; plant_id: string; ref: string; kind: "edit" | "make_general"; section_id: string | null; page_id: string | null;
  page_title: string | null; section_title: string | null; section_type: string; section_label: string; status: ChangeStatus;
  title: string; reason: string; base_version: number; current_version: number | null; effective_on: string | null;
  impact: Impact; ticket_id: string | null; project_id: string | null; moc_id: string | null; moc_ref: string | null;
  moc_status: string | null; attachments: Attachment[]; round: number; requested_by: string | null; requested_by_name: string;
  created_at: string; submitted_at: string | null; decided_at: string | null; published_at: string | null;
  published_version: number | null; closed_reason: string | null; updated_at: string; teams: TeamState[]; approval: string;
  pending: string[]; waiting_for_me: boolean; mine: boolean;
}

export interface ChangeEvent { id: string; kind: "comment" | "state"; body: string; by_id: string | null; by_name: string; created_at: string }

export interface DiffCell { old: string | null; new: string | null; changed: boolean }
export interface DiffRow { id: string; status: "same" | "changed" | "added" | "removed"; cells: Record<string, DiffCell> }
export interface DiffLine { op: "same" | "add" | "del"; text: string }
export interface Diff {
  kind: string; changed: boolean; summary: string; lines: DiffLine[]; columns: Column[]; rows: DiffRow[];
  from_version?: number | null; to_version?: number | null;
}

export interface ChangeDetail extends ChangeSummary {
  events: ChangeEvent[]; proposed_content: Content | null; proposed_title: string | null; content_kind: ContentKind | null;
  approved_content: Content | null; diff: Diff | null; stale: boolean;
}

export interface Recent { section_id: string; page_id: string; page_title: string; section_title: string; version: number; summary: string; by_name: string; created_at: string }
export interface Announcement { section_id: string; page_id: string; page_title: string; text: string; updated_at: string; by_name: string | null }
export interface Ack { id: string; page_id: string; section_id: string; line_id: string | null; version: number; change_id: string | null; headline: string; required: boolean; created_at: string; seen_at: string | null; acked_at: string | null }
export interface Reminder { change_id: string; ref: string; title: string; level: "remind" | "escalate"; waiting_teams: string[]; remind: string[]; escalate_to: string[]; submitted_at: string | null }

export interface Overview {
  plant_id: string; pages: PageSummary[]; recent: Recent[]; announcements: Announcement[]; waiting_for_you: ChangeSummary[];
  my_acks: Ack[]; reminders: Reminder[];
}

export interface Version { version: number; title: string; summary: string; by_name: string; created_at: string; change_id: string | null; reverted_to: number | null }
export interface Fact { key: string; label: string; value: string | null }
export interface KeyFacts { page_id: string; title: string; facts: Fact[]; updated_at: string; unacknowledged: number; open_changes: number }
export interface Unacknowledged { count: number; people: string[]; items: { user_id: string; user_name: string; headline: string; since: string }[] }

export interface TypeRule { key: string; label: string; content_kind: ContentKind; controlled: boolean; team_ids: string[]; team_names: string[]; ack: boolean; hint: string }
export interface Settings { plant_id: string; source: string; teams: { id: string; name: string }[]; types: TypeRule[] }
export interface SearchHit { type: "page" | "section"; page_id: string; section_id: string | null; page_title: string; section_title: string | null; snippet: string }

export interface ChangeIn {
  content: Content; title?: string | null; reason: string; impact?: Impact; effective_on?: string | null; ticket_id?: string | null;
  project_id?: string | null; attachments?: Attachment[]; submit?: boolean;
}
