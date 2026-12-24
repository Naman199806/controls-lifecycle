/**
 * PM optimiser and PFMEA API shapes. They mirror the pydantic models in services/api/src/api/routes/pm.py,
 * packages/rules/src/rules/reliability.py and packages/rules/src/rules/pfmea.py. Swap these for
 * `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the router and
 * contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type TaskKind = "inspection" | "lubrication" | "cleaning" | "adjustment" | "calibration" | "condition_check"
  | "replacement" | "overhaul" | "other";
export type TaskStatus = "active" | "suggested" | "rejected" | "retired";
export type TaskSource = "cmms" | "csv" | "manual_ai" | "person";
export type PmAction = "keep" | "extend" | "shorten" | "add" | "remove";
export type RecStatus = "proposed" | "accepted" | "rejected" | "superseded";
export type DataStatus = "ok" | "not_enough_data";
export type Pattern = "early_life" | "random" | "wear_out" | "unknown";
export type AP = "H" | "M" | "L";
export type PfmeaStatus = "proposed" | "draft" | "approved";

export interface Citation { document_id?: string | null; page?: number | null; line?: number | null; quote?: string | null }

export interface PmTask {
  id: string;
  machine_id: string;
  machine_name: string | null;
  line_id: string | null;
  title: string;
  kind: TaskKind;
  interval_days: number | null;
  interval_hours: number | null;
  failure_mode: string | null;
  fault_codes: string[];
  source: TaskSource;
  external_id: string | null;
  status: TaskStatus;
  citation: Citation | null;
  last_done_at: string | null;
  review_reason: string | null;
  reviewed_at: string | null;
  label?: string | null;
  /** Who looks after the task (brief 261). Null: nobody named yet. Racklore's own record; the CMMS is never written. */
  owner?: { user_id: string; name: string } | null;
  created_at: string;
}

export interface ReliabilityStats {
  failures: number;
  window_days: number;
  operating_hours: number;
  mtbf_hours: number | null;
  mttr_minutes: number | null;
  intervals_days: number[];
  data_status: DataStatus;
  message: string;
}

export interface WeibullFit {
  status: "ok" | "not_enough_data" | "invalid";
  n: number;
  beta: number | null;
  eta_days: number | null;
  r_squared: number | null;
  pattern: Pattern;
  message: string;
}

export interface Evidence {
  kind: "failure_interval" | "failure" | "weibull" | "mtbf" | "drift" | "pm_done" | "task";
  ref: string;
  label: string;
}

export interface PmRecommendation {
  id: string;
  machine_id: string;
  machine_name: string | null;
  line_id: string | null;
  pm_task_id: string | null;
  cmms_task_id: string | null;
  title: string;
  fault_code: string | null;
  action: PmAction;
  current_interval_days: number | null;
  proposed_interval_days: number | null;
  data_status: DataStatus;
  rule_id: string;
  rule: string;
  reasons: string[];
  assumptions: string[];
  evidence: Evidence[];
  stats: ReliabilityStats | null;
  fit: WeibullFit | null;
  policy_version: string;
  source: string;
  window_start: string;
  window_end: string;
  status: RecStatus;
  decision_reason: string | null;
  decided_at: string | null;
  exported_at: string | null;
  created_at: string;
}

export interface MachineReliability {
  machine_id: string;
  machine_name: string;
  stats: ReliabilityStats;
  fit: WeibullFit;
  tasks: number;
  suggested_tasks: number;
  open_recommendations: number;
  href: string;
}

export interface LinePm {
  line_id: string;
  window_start: string;
  window_end: string;
  machines: MachineReliability[];
  counts: Record<string, number>;
  pfmea_by_priority: Record<string, number>;
  policy_version: string;
  source: string;
  note: string;
}

export interface AnalyseResult {
  window_start: string;
  window_end: string;
  machines: number;
  recommendations: PmRecommendation[];
  counts: Record<string, number>;
  note: string;
}

export interface TaskImportResult {
  created: number;
  updated: number;
  rejected: { row: number; reason: string; unknown_machine?: string | null }[];
  tasks: PmTask[];
}

export interface ManualSuggestResult {
  ai_status: "ok" | "not_configured" | "failed" | "no_schedule";
  message?: string | null;
  model?: string | null;
  label: string;
  suggested: PmTask[];
  dropped: { reason: string; page?: number | null; title?: string | null }[];
  assumptions: string[];
}

export type ControlKind = "pm_task" | "procedure" | "design" | "training" | "error_proofing" | "automatic_stop"
  | "automatic_alarm" | "gauge_check" | "visual_inspection" | "audit" | "none" | "other";
export interface Control { kind: ControlKind; text: string }
export interface RowAction { text: string; owner: string; due_on: string | null; status: "open" | "done" | "cancelled" }

export interface PfmeaRow {
  process_step: string;
  function: string;
  failure_mode: string;
  effect: string;
  severity: number | null;
  cause: string;
  prevention_controls: Control[];
  occurrence: number | null;
  detection_controls: Control[];
  detection: number | null;
  actions: RowAction[];
  justification: string;
}

export interface RowScore { rpn: number | null; action_priority: AP | null; complete: boolean }
export interface Issue { code: string; field: string; message: string }
export interface CheckResult { ok: boolean; issues: Issue[] }
export interface OccurrenceBasis {
  rating: number | null; status: DataStatus; failures: number; window_days: number;
  failures_per_year: number | null; message: string;
}
export interface DetectionBasis { rating: number | null; status: DataStatus; control: string | null; message: string }
export interface RowBasis { occurrence: OccurrenceBasis; detection: DetectionBasis; severity_note: string }

export interface PfmeaItem {
  id: string;
  line_id: string;
  machine_id: string | null;
  machine_name: string | null;
  fault_code: string | null;
  row: PfmeaRow;
  score: RowScore;
  check: CheckResult;
  basis: RowBasis | null;
  data_note?: string | null;
  origin: "data" | "person";
  status: PfmeaStatus;
  version: number;
  incident_ids: string[];
  incident_hrefs: string[];
  problem_report_id: string | null;
  problem_report_href: string | null;
  approved_at: string | null;
  updated_at: string;
}

export interface PfmeaPage { items: PfmeaItem[]; next_cursor?: string | null; policy_version: string; source: string }
export interface ProposeResult { created: number; refreshed: number; items: PfmeaItem[] }
