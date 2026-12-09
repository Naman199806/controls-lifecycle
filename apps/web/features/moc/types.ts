/** Management of change (brief 125) API shapes, mirrored from services/api/src/api/routes/moc.py until the lead
 *  regenerates contracts/openapi.json with the router registered (see the PR integration notes). */

export type MocKind = "plc" | "parameter" | "mechanical" | "part_substitution" | "procedure";
export type MocStatus = "draft" | "review" | "approved" | "rejected" | "implemented" | "verified";
export type MocDecision = "approve" | "reject" | "comment";
export type SlotKey = "line_owner" | "safety_reviewer" | "controls_engineer";

export interface MocSlot {
  key: SlotKey; label: string; rule: string; source: string; candidates: string[]; candidate_names: string[];
  covering: string | null; satisfied_by: string | null; satisfied_by_name: string | null;
}
export interface MocRouting {
  state: "routed" | "unrouted"; approval: "pending" | "approved" | "rejected" | "blocked"; safety: boolean;
  safety_matched: string[]; slots: MocSlot[]; pending: SlotKey[]; rules: string[]; reasons: string[];
  warnings: string[]; can_decide: boolean; source: string;
}
export interface MocApproval {
  id: string; approver_id: string | null; approver_name: string; decision: MocDecision; comment: string | null;
  covering_for: string | null; created_at: string;
}
export interface MocLink {
  id: string; plc_change_id: string | null; parameter_id: string | null; project_id: string | null;
  library_revision_id: string | null; retroactive: boolean; note: string | null; created_at: string; href: string | null;
}
export interface MocFmeaRow {
  id: string; fmea_id: string; fmea_title: string; item: string; failure_mode: string; severity: number | null;
  occurrence: number | null; detection: number | null; rpn: number | null; ap: "H" | "M" | "L" | null;
}
export interface MocKpiCheck {
  label: "improved" | "worse" | "no_change" | "not_enough_data"; oee_points: number | null;
  before_oee: number | null; after_oee: number | null; before_window: { start: string; end: string };
  after_window: { start: string; end: string }; source: string; note: string;
}
export interface Moc {
  id: string; line_id: string; ref: string; kind: MocKind; title: string; reason: string; machine_ids: string[];
  machine_names: string[]; risk_notes: string | null; fmea_rows: MocFmeaRow[]; max_rpn: number | null;
  rollback_plan: string | null; status: MocStatus; safety: boolean; safety_matched: string[];
  requested_by: string | null; requester_name: string; mine: boolean; submitted_at: string | null;
  approved_at: string | null; rejected_reason: string | null; implemented_at: string | null;
  verified_at: string | null; verify_note: string | null; kpi_check: MocKpiCheck | null;
  approvals: MocApproval[]; links: MocLink[]; routing: MocRouting | null; next_step: string;
  created_at: string; updated_at: string;
}
export interface MocRef { id: string; ref: string; title: string }
export interface Unapproved {
  change_id: string; machine_id: string; machine_name: string; detected_at: string; label: string;
  summary: Record<string, unknown>; candidates: MocRef[]; pending: MocRef[]; href: string;
}
export interface UnapprovedList { line_id: string; count: number; items: Unapproved[]; note: string }

export interface MocForm {
  kind: MocKind; title: string; reason: string; machine_ids: string[]; risk_notes: string; fmea_row_ids: string[];
  rollback_plan: string; safety: boolean; your_name: string; submit: boolean;
}
export interface MocMachine { id: string; name: string }
export interface MocFmeaOption extends MocFmeaRow { machine_id: string | null }
export interface Person { user_id: string; name: string; role: string }
