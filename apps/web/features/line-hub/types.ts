/** Line Hub (brief 121) API shapes, mirrored from services/api/src/api/routes/line_hub.py until the lead regenerates
 *  contracts/openapi.json with the router registered (see PR integration notes). */

export type HubKind = "troubleshooting" | "sop" | "drawing" | "fmea" | "settings" | "contacts" | "pm_note"
  | "machine_knowledge" | "loto" | "note";
export type StewardRole = "owner" | "backup" | "reviewer";
export type Visibility = "private" | "shared";
export type ItemStatus = "draft" | "in_review" | "published";
export type CrStatus = "open" | "approved" | "changes_requested" | "merged" | "closed";
export type Decision = "approve" | "request_changes" | "comment";

export interface StewardIn {
  user_id: string; role: StewardRole; display_name: string; safety_reviewer: boolean;
  away_from: string | null; away_until: string | null;
}
export interface Steward extends StewardIn { away_today: boolean }

export interface Stewards {
  line_id: string; stewards: Steward[]; warnings: string[];
  covering: Steward | null; ask: Steward | null; source: string;
}

export interface Routing {
  state: "routed" | "unrouted"; primary: string | null; primary_name: string | null;
  covering: string | null; covering_name: string | null; approvers: string[]; safety: boolean; rule: string;
  reasons: string[]; warnings: string[]; source: string;
}

export interface MainRevision {
  revision_id: string; label: string; approver_name: string | null; change_note: string | null;
  released_at: string | null; status: string;
}

export interface MainItem {
  id: string; line_id: string; machine_id: string | null; machine_name: string | null; kind: HubKind; title: string;
  tags: string[]; body: string | null; file_ref: string | null; filename: string | null; revision_id: string;
  label: string; approver_name: string | null; change_note: string | null; released_at: string | null;
  history: MainRevision[]; trust: string;
}

export interface Activity {
  change_request_id: string; title: string; reason: string; author_name: string; approver_name: string | null;
  covering_for: string | null; source: string; items: number; item_titles: string[]; merged_at: string;
}

export interface Hub {
  line_id: string; stewards: Stewards; main_count: number; main_more: boolean; open_change_requests: number;
  waiting_on_me: number; activity: Activity[]; covering_note: string | null;
}

export interface WorkItem {
  id: string; owner_id: string; mine: boolean; line_id: string | null; machine_id: string | null;
  project_id: string | null; kind: HubKind; title: string; body: string | null; file_ref: string | null;
  filename: string | null; tags: string[]; visibility: Visibility; shared_with: string[]; status: ItemStatus;
  library_item_id: string | null; source: string; open_change_request_id: string | null; created_at: string;
  updated_at: string; label: "draft";
}

export interface WorkItemIn {
  kind: HubKind; title: string; body: string; line_id: string | null; machine_id?: string | null;
  project_id?: string | null; visibility: Visibility; shared_with: string[];
}

export interface Project {
  id: string; owner_id: string; line_id: string | null; title: string; horizon: "short" | "long";
  visibility: Visibility; shared_with: string[]; item_count: number; created_at: string;
}

export interface DiffLine { op: "+" | "-" | " "; text: string }

export interface CrItem {
  id: string; workspace_item_id: string | null; library_item_id: string | null; machine_id: string | null;
  kind: HubKind; title: string; body: string | null; filename: string | null; before_body: string | null;
  diff: DiffLine[]; revision_id: string | null; is_new: boolean;
}

export interface Review {
  id: string; reviewer_id: string | null; reviewer_name: string; decision: Decision; comment: string | null;
  covering_for: string | null; created_at: string;
}

export interface ChangeRequest {
  id: string; line_id: string; author_id: string | null; author_name: string; title: string; reason: string;
  target: string; source: "workspace" | "floor_suggestion"; status: CrStatus; safety: boolean;
  safety_matched: string[]; diff_summary: { items: number; new: number; added: number; removed: number };
  approver_name: string | null; covering_for: string | null; merged_at: string | null; closed_reason: string | null;
  created_at: string; updated_at: string; items: CrItem[]; reviews: Review[]; routing: Routing | null;
  can_approve: boolean; mine: boolean;
}

export interface Owned {
  kind: "workspace_item" | "workspace_project" | "change_request" | "stewardship";
  id: string; title: string; line_id: string | null; detail: string | null;
}
export interface OwnedList { user_id: string; items: Owned[]; handover_required: boolean }

export interface Handover {
  id: string; from_user: string; to_user: string | null; to_name: string | null; line_id: string | null;
  skipped: boolean; reason: string | null; items_moved: Record<string, string[]>; at: string;
}

export interface AnswerSource {
  label: "line main" | "draft"; title: string; text: string | null; kind: HubKind;
  library_item_id: string | null; revision_label: string | null; workspace_item_id: string | null;
}

export interface Person { user_id: string; name: string; role: string }
