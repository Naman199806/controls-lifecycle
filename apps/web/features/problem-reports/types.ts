/**
 * Problem-solving report API shapes. They mirror the pydantic models in services/api/src/api/routes/problem_reports.py
 * and packages/rules/src/rules/problem_solving.py. Swap these for `components["schemas"][...]` from lib/api/schema.d.ts
 * once main.py registers the router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type ReportKind = "3d" | "8d";
export type ReportStatus = "draft" | "in_review" | "approved";
export type DKey = "D0" | "D1" | "D2" | "D3" | "D4" | "D5" | "D6" | "D7" | "D8";
export type SixM = "man" | "machine" | "method" | "material" | "measurement" | "environment";
export type EvidenceKind = "incident" | "event" | "action" | "part" | "downtime" | "kpi" | "measurement" | "photo"
  | "manual" | "report" | "document" | "hypothesis";

export interface Evidence { kind: EvidenceKind; ref: string; label: string }
export interface TeamMember { name: string; role: string; user_id?: string | null }

export interface ReportAction {
  id: string;
  title: string;
  kind: "containment" | "corrective" | "preventive";
  term: "short" | "long";
  owner: string | null;
  due_on: string | null;
  status: "open" | "done" | "cancelled";
  incident_action_id?: string | null;
  proposal_id?: string | null;
  part_ids: string[];
  note: string;
}

export interface Discipline {
  text: Record<string, string>;
  team: TeamMember[];
  actions: ReportAction[];
  evidence: Evidence[];
}

export interface Why { text: string; evidence: Evidence[]; hypothesis: boolean }
export interface FiveWhy { problem: string; whys: Why[] }
export interface Cause {
  id: string;
  category: SixM;
  text: string;
  evidence: Evidence[];
  status: "suggested" | "accepted" | "rejected";
  origin: "person" | "ai" | "confirmed";
  note: string;
}
export interface Fishbone { effect: string; causes: Cause[] }
export interface IsIsNot { dimension: "what" | "where" | "when" | "how_much"; is_: string; is_not: string }
export interface RootCause { statement: string; category: SixM; kind: "occurrence" | "escape"; evidence: Evidence[] }
export interface Rca { five_why: FiveWhy | null; fishbone: Fishbone; is_is_not: IsIsNot[]; root_causes: RootCause[] }

export interface FieldSpec { key: string; label: string; required: boolean; hint: string }
export interface DisciplineSpec { key: DKey; title: string; fields: FieldSpec[]; help: string }

export interface Issue { code: string; message: string; discipline: string | null; field: string | null; blocking: boolean }
export interface CheckResult { ready: boolean; issues: Issue[]; policy_version: string; source: string }

export interface RecurrenceMatch { id: string; started_at: string; days_before: number; reason: string; title: string }
export interface Recurrence {
  recurring: boolean;
  matches: RecurrenceMatch[];
  suggest_kind: ReportKind | null;
  window_days: number;
  message: string;
  policy_version: string;
}

export interface DraftField { origin: "ai" | "record"; cites: string[]; text: string }
export interface DraftMeta {
  ai_status: "ok" | "not_configured" | "failed" | "no_evidence" | "skipped";
  message?: string | null;
  model?: string | null;
  label: string;
  fields: Record<string, DraftField>;
  dropped: { discipline: string; field: string; reason: string }[];
}

export interface HistoryEntry {
  version: number;
  from_status: ReportStatus | null;
  to_status: ReportStatus;
  reason: string | null;
  changed_by: string | null;
  changed_at: string;
}

export interface ProblemReport {
  id: string;
  incident_id: string;
  machine_id: string | null;
  machine_name: string | null;
  line_id: string | null;
  fault_code: string | null;
  started_at: string | null;
  kind: ReportKind;
  status: ReportStatus;
  title: string;
  disciplines: Record<string, Discipline>;
  rca: Rca;
  layout: DisciplineSpec[];
  check: CheckResult;
  recurrence: Recurrence | null;
  draft: DraftMeta;
  root_cause: string | null;
  root_cause_category: string | null;
  permanent_fixes: string[];
  version: number;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
  share_path: string;
  pdf_path: string;
  history?: HistoryEntry[] | null;
}

export interface ConfirmedCause {
  report_id: string;
  incident_id: string;
  kind: ReportKind;
  title: string;
  machine_id: string | null;
  machine_name: string | null;
  fault_code: string | null;
  root_cause: string;
  root_cause_category: string | null;
  permanent_fixes: string[];
  version: number;
  approved_at: string;
  match: "machine_and_fault_code" | "model_and_fault_code" | "machine" | "fault_code";
  href: string;
  label: string;
}

export interface Suggestion { id: string; category: SixM; text: string; status: "suggested"; origin: "ai"; evidence: Evidence[] }
export interface SuggestResult {
  confirmed: ConfirmedCause[];
  suggestions: Suggestion[];
  dropped: string[];
  ai_status: "ok" | "not_configured" | "failed" | "no_evidence";
  message?: string | null;
  label: string;
  note: string;
}

export interface LineProblemSolving {
  open_long_term_actions: {
    report_id: string; report_title: string; kind: ReportKind; report_href: string; id: string; title: string;
    action_kind: string; owner: string | null; due_on: string | null; proposal_id: string | null; part_ids: string[];
  }[];
  recurrences: { report_id: string; title: string; kind: ReportKind; message: string; suggest_kind: ReportKind | null; href: string }[];
  counts: Record<ReportStatus, number>;
}

/** What the report page needs to know about the incident (from brief 88's API, or the demo data offline). */
export interface DemoIncident {
  id: string;
  title: string;
  machine_id: string | null;
  machine_name: string | null;
  line_id: string | null;
  line_name: string | null;
  fault_code: string | null;
  started_at: string;
}
