/** Evidence-built case studies (brief 215): a verified fix or a project, with the shift records around it. */
import type { CaseStudyMetric } from "../types";

export type ShiftTrust = "trusted" | "check" | "not_enough_data";

/** One shift of one line: what the data-quality monitor (214) said about it and what was lost. */
export interface ShiftRecord {
  id: string;
  date: string; // YYYY-MM-DD
  pattern: string; // the shift pattern it belongs to, e.g. "Day 06:00-14:00"
  product: string | null;
  trust: ShiftTrust;
  reason_coverage_pct: number | null; // % of downtime minutes with a reason (211)
  downtime_minutes: number;
  stops: number;
  oee_pct: number | null;
}

export interface Involved { id: string; title: string; at?: string }

export interface EvidenceSource {
  kind: "fix" | "project";
  id: string;
  title: string;
  plant_name: string;
  line_name: string;
  machine_name: string | null;
  done_at: string; // YYYY-MM-DD: the first day of the "after" window
  cost_per_minute: number | null; // set by the plant, else null
  tickets: Involved[];
  line_book_changes: Involved[];
  shifts: ShiftRecord[];
}

export interface WindowShifts { shifts: ShiftRecord[]; start: string; end: string; span_days: number; excluded: number }

export type Selection =
  | { ok: true; pattern: string; product: string | null; product_matched: boolean; before: WindowShifts; after: WindowShifts }
  | { ok: false; refusals: string[] };

export interface WindowStats {
  shifts: number; minutes: number; stops: number; oee: number | null; coverage: number | null; trusted: number; excluded: number;
}

export interface EvidenceResult {
  pattern: string;
  product: string | null;
  product_matched: boolean;
  before: WindowStats & { start: string; end: string };
  after: WindowStats & { start: string; end: string };
  span_days: number;
  recovered_minutes: number;
  cost_per_minute: number | null;
  metrics: CaseStudyMetric[];
}

export type StudyStatus = "draft" | "awaiting_approval" | "approved";

export interface EvidenceApproval { approver_name: string; approver_role: string; approved_at: string; fingerprint: string; plant_name_approved: boolean; logo_approved: boolean }
export interface EvidenceLogo { name: string; data_url: string }

export interface EvidenceStudy {
  id: string;
  source_kind: "fix" | "project";
  source_id: string;
  source_title: string;
  status: StudyStatus;
  title: string;
  summary: string;
  anonymised: boolean;
  anon_label: string;
  plant_name: string;
  hidden_names: string[]; // line, machine: never shown in an anonymised study
  approver_name: string;
  logo: EvidenceLogo | null;
  result: EvidenceResult;
  tickets: number;
  line_book_changes: number;
  approval: EvidenceApproval | null;
  created_at: string;
}
