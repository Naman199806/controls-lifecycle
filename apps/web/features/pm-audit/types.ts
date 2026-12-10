/**
 * PM audit API shapes (brief 156). They mirror PmAuditOut / PmAuditSummaryOut in services/api/src/api/routes/pm.py
 * and the PmAudit* models in packages/rules/src/rules/pm_audit.py. The generated names in lib/api/schema.d.ts
 * are PmAuditOut / PmAuditSummaryOut; these hand types match them field for field, like features/pm/types.ts.
 */
export type PmAuditKind = "failure_despite_pm" | "longer_than_oem" | "low_completion" | "never_finds";
export type PmAuditMachineStatus = "flagged" | "ok" | "no_pm";
export type PmAuditOemStatus = "longer_than_oem" | "within_oem" | "different_unit" | "not_found" | "no_interval";

export interface PmAuditEvidence {
  kind: "pm_done" | "stop" | "task" | "manual_page";
  ref: string;
  source?: string | null;
  label: string;
  at?: string | null;
  document_id?: string | null;
  page?: number | null;
  quote?: string | null;
}

export interface PmAuditFlag {
  id: string;
  rule_id: string;
  kind: PmAuditKind;
  rule: string;
  machine_id: string;
  machine_name: string;
  task_id?: string | null;
  task_title?: string | null;
  title: string;
  why: string;
  suggested_change: string;
  proposed_interval_days?: number | null;
  evidence: PmAuditEvidence[];
}

export interface PmAuditOemInterval { document_id: string; page: number; line: number; quote: string; days?: number | null; hours?: number | null }

export interface PmAuditOemCheck {
  task_id: string;
  task_title: string;
  status: PmAuditOemStatus;
  oem?: PmAuditOemInterval | null;
  message: string;
}

export interface PmAuditTaskCompletion { task_id: string; title: string; interval_days: number; due: number; done: number }

export interface PmAuditMachine {
  machine_id: string;
  machine_name: string;
  status: PmAuditMachineStatus;
  completion_pct: number | null;
  completion: PmAuditTaskCompletion[];
  flags: PmAuditFlag[];
  oem_checks: PmAuditOemCheck[];
  suggested_change: string | null;
  unmatched_pm_work_orders: number;
}

export interface PmAuditLine {
  as_of: string;
  completion_window_start: string;
  machines: PmAuditMachine[];
  counts: Record<string, number>;
  rules: Record<string, string>;
  policy_version: string;
  source: string;
}

export interface PmAudit {
  line_id: string;
  line_name: string;
  window_start: string;
  window_end: string;
  audit: PmAuditLine;
  manual_notes: string[];
  note: string;
}

export interface PmAuditSummary {
  ai_status: "ok" | "not_configured" | "failed" | "no_flags";
  text?: string | null;
  cites: { id: string; machine: string; rule: string }[];
  message?: string | null;
  model?: string | null;
  label: string;
}
