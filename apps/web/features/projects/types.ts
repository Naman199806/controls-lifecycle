/** Engineering projects (brief 124). Shapes of services/api/src/api/routes/projects.py. */
import type { ImpactResult } from "@/features/impact/types";

export type Kind = "quick_fix" | "improvement" | "retrofit" | "capex" | "npi";
export type Status = "idea" | "planned" | "in_progress" | "done" | "dropped";
export type Kpi = "oee" | "availability" | "performance" | "quality";
export type LinkKind = "improvement_proposal" | "roadmap_scenario" | "workspace_item";
export type ImpactLabel = "improved" | "no_change" | "worse" | "not_enough_data";

export interface Project {
  id: string; line_id: string; line_name: string; title: string; description: string; kind: Kind;
  owner_name: string; sponsor: string | null; status: Status; start_date: string | null; due_date: string | null;
  overdue: boolean; budget: number | null; actual_cost: number | null; over_budget: boolean; kpi: Kpi;
  kpi_baseline: number | null; kpi_target: number | null; machine_ids: string[]; completed_on: string | null;
  result_headline: string | null; created_at: string; updated_at: string;
}
export interface Side {
  start: string; end: string; production_days: number; value: number | null;
  planned_production_minutes: number; planned_downtime_minutes: number; periods: number;
}
export interface Impact {
  kpi: string; kpi_label: string; label: ImpactLabel; headline: string; delta_points: number | null;
  threshold_points: number | null; confidence: "high" | "medium" | "low" | "none"; reason: string | null;
  before: Side; after: Side; shifts: string[]; warnings: string[]; target_reached: boolean | null;
  formula: Record<string, string>; data_sources: string[]; source: string; calculator_version: string;
}
export interface Payback {
  status: "ok" | "no_gain" | "needs_cost" | "needs_downtime_cost" | "needs_result"; message: string;
  actual_cost: number | null; downtime_cost_per_hour: number | null; minutes_gained_per_day: number | null;
  value_per_day: number | null; production_days_per_year: number | null; value_per_year: number | null;
  payback_months: number | null; formula: string;
}
/** `downtime`: rules.impact (brief 140) before vs after the change; null on results checked before it existed. */
export interface Result { impact: Impact; payback: Payback; downtime?: ImpactResult | null; label: string }
export interface Link { id: string; kind: LinkKind; ref_id: string; title: string | null; href: string | null }
export interface Milestone { id: string; title: string; due_date: string; done_on: string | null; overdue: boolean }
export interface Update { id: string; kind: string; body: string; ai_drafted: boolean; ai_model: string | null; created_at: string }
export interface ProjectDetail extends Project {
  links: Link[]; milestones: Milestone[]; updates: Update[]; result: Result | null; downtime_cost_per_hour: number | null;
}
export interface Totals { count: number; by_status: Record<string, number>; budget: number; actual_cost: number }
export interface ProjectList { items: Project[]; next_cursor: string | null; totals: Totals }
export interface Linkable { kind: LinkKind; id: string; title: string }
export interface ProjectIn {
  title: string; kind: Kind; owner_name: string; description?: string; sponsor?: string | null;
  status?: Exclude<Status, "done">; start_date?: string | null; due_date?: string | null; budget?: number | null;
  actual_cost?: number | null; kpi?: Kpi; kpi_baseline?: number | null; kpi_target?: number | null; machine_ids?: string[];
}
