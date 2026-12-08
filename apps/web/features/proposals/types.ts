/**
 * Improvement proposal API shapes. They mirror the pydantic models in services/api/src/api/routes/proposals.py
 * and rules/payback.py. Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once main.py
 * registers the router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type ProposalStatus = "draft" | "accepted" | "rejected" | "done";
export type Horizon = "short" | "long";
export type Category = "fix" | "spare" | "pm_change" | "poka_yoke" | "retrofit" | "automation" | "redesign";
export type SourceKind = "loss" | "work_order" | "part" | "drift" | "manual" | "machine";

export interface Range { low: number | null; high: number | null }

export interface ValuePerMinute {
  method: "margin" | "flat";
  margin_per_unit?: number | null;
  units_per_minute?: number | null;
  rate_per_minute?: number | null;
  note?: string | null;
}

export interface PaybackInputs {
  parts_cost?: Range | null;
  labour_hours?: Range | null;
  labour_rate_per_hour?: number;
  install_downtime_minutes?: Range | null;
  loss_minutes_per_week: number;
  expected_reduction: Range;
  value?: ValuePerMinute | null;
  labour_hours_freed_per_week?: Range;
  recurring_cost_per_year?: Range;
  weeks_per_year?: number;
  horizon_years?: number;
}

export interface PaybackResult {
  inputs: PaybackInputs;
  value_per_minute: number | null;
  one_time_cost: Range | null;
  recovered_minutes_per_week: Range;
  labour_hours_freed_per_year: Range;
  weekly_benefit: Range | null;
  annual_benefit: Range | null;
  payback_months: Range | null;
  net_3yr: Range | null;
  is_estimate: boolean;
  formula: Record<string, string>;
  warnings: string[];
  calculator_version: string;
  source: string;
}

export interface ProposalSource {
  id: string;
  kind: SourceKind;
  label: string;
  detail: string;
  href?: string | null;
}

export interface StatusChange {
  from_status: ProposalStatus | null;
  to_status: ProposalStatus;
  reason: string | null;
  changed_by: string | null;
  changed_at: string;
}

export interface LossRef {
  key: string;
  label: string;
  machine_id: string | null;
  machine_name: string | null;
  machine_href: string | null;
  minutes: number;
  events: number;
  window_days: number;
  minutes_per_week: number;
}

export interface Proposal {
  id: string;
  line_id: string;
  loss: LossRef;
  horizon: Horizon;
  category: Category;
  title: string;
  what: string;
  why: string;
  risks: string[];
  sources: ProposalSource[];
  status: ProposalStatus;
  origin: "ai" | "manual";
  label: string;
  model: string | null;
  inputs: PaybackInputs;
  payback: PaybackResult;
  calculator_version: string;
  work_order_id: string | null;
  work_order_external_id: string | null;
  created_at: string;
  updated_at: string;
  history?: StatusChange[] | null;
}

export interface ProposalPage {
  items: Proposal[];
  next_cursor?: string | null;
  calculator_version: string;
  source: string;
}

export interface LossResult {
  loss: LossRef;
  ai_status: "ok" | "not_configured" | "failed";
  message: string | null;
  proposals: number;
  dropped: string[];
}

export interface GenerateResult {
  items: Proposal[];
  losses: LossResult[];
  window_start: string;
  window_end: string;
  ai_status: "ok" | "not_configured" | "failed" | "no_losses";
}

export interface TopOpportunity { proposal: Proposal | null; href: string | null }
