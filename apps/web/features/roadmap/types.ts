/**
 * Capex roadmap API shapes. They mirror the pydantic models in services/api/src/api/routes/roadmaps.py and
 * packages/rules/src/rules/roadmap.py. Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once
 * main.py registers the router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export interface Range { low: number | null; high: number | null }

export type SuccessorKind = "drop_in" | "needs_program_change" | "needs_rewire" | "needs_migration" | "unknown";
export type ScenarioStatus = "draft" | "approved" | "rejected";
export type Decision = "approved" | "rejected" | "withdrawn";

export interface SuccessorOption {
  catalog_number: string;
  vendor: string | null;
  kind: SuccessorKind;
  source: string;
  lifecycle_status: string | null;
}

export interface Citation { rule_id: string; source_url: string; source_note: string; synthetic?: boolean }

export interface VerdictOut {
  result: string;
  reasons: string[];
  rule_ids: string[];
  citations: Citation[];
  label: string;
}

export interface PriceFact { amount: number; source: string }

export interface PartPlan {
  device_id: string | null;
  device_name: string;
  catalog_number: string;
  vendor: string;
  slot: number | null;
  is_controller: boolean;
  lifecycle_status: string;
  lifecycle_source: string | null;
  successor: SuccessorOption | null;
  verdict: VerdictOut | null;
  price: PriceFact | null;
  risk_before: number;
  risk_after: number;
}

export interface Package {
  key: string;
  label: string;
  machine_id: string;
  machine_name: string;
  family: string;
  rack: string;
  parts: PartPlan[];
  cost: Range | null;
  cost_basis: "entered" | "catalog" | "missing";
  cost_sources: string[];
  cost_missing: string[];
  downtime_hours: Range;
  downtime_basis: "entered" | "default";
  risk_before: number;
  risk_after: number;
  risk_reduction: number;
  failures: number;
  failure_downtime_minutes: number;
  prevents: string[];
  note: string | null;
  value: number | null;
}

export interface Packages {
  packages: Package[];
  other_risk: number;
  risk_now: number;
  weights_version: string;
  assumptions: string[];
  calculator_version: string;
}

export interface ScenarioIn {
  name: string;
  start_year: number;
  years: number;
  budgets: number[];
  must_do?: string[];
  excluded?: string[];
  carry_over?: boolean;
}

export interface Scheduled { key: string; label: string; year: number; cost: Range; risk_reduction: number; reason: string }
export interface Unscheduled { key: string; label: string; reason: string }
export interface YearPlan {
  year: number; budget: number; available: number; spend: Range; packages: string[]; over_budget: boolean; risk_end: number;
}
export interface RiskPoint { label: string; year: number | null; risk: number }

export interface Plan {
  name: string;
  start_year: number;
  years: YearPlan[];
  scheduled: Scheduled[];
  unfunded: Unscheduled[];
  needs_estimate: Unscheduled[];
  excluded: string[];
  risk_curve: RiskPoint[];
  risk_now: number;
  risk_end: number;
  total_spend: Range;
  assumptions: string[];
  calculator_version: string;
  source: string;
}

export interface Fact { id: string; label: string; value: string }
export interface Approval { decision: Decision; note: string | null; decided_by: string | null; decided_at: string }

export interface Scenario {
  id: string;
  line_id: string;
  name: string;
  status: ScenarioStatus;
  inputs: Required<ScenarioIn>;
  plan: Plan;
  calculator_version: string;
  stale: boolean;
  warnings: string[];
  summary: string | null;
  summary_model: string | null;
  summary_cites: Fact[];
  summary_label: string;
  approvals: Approval[] | null;
  created_at: string;
  updated_at: string;
}

export interface Estimate {
  package_key: string;
  cost: Range | null;
  extra_cost: Range | null;
  downtime_hours: Range | null;
  note: string | null;
  updated_at: string;
}

export interface EstimateIn { cost?: Range | null; extra_cost?: Range | null; downtime_hours?: Range | null; note?: string | null }

export interface LineRoadmap {
  line_id: string;
  line_name: string;
  plant_id: string | null;
  roadmap_id: string | null;
  as_of: string;
  default_start_year: number;
  packages: Packages;
  estimates: Estimate[];
  scenarios: Scenario[];
  calculator_version: string;
  source: string;
  label: string;
}

export interface CompareRow {
  name: string; total_spend: Range; risk_now: number; risk_end: number; risk_reduction: number; funded: number;
  unfunded: number; needs_estimate: number; first_year: number; last_year: number;
}
export interface CompareResult { rows: CompareRow[]; scenarios: Scenario[] }

export interface SummaryResult {
  ai_status: "ok" | "not_configured" | "failed";
  message: string | null;
  facts: Fact[];
  scenario: Scenario;
}

export interface RollupLine { line_id: string; line_name: string; scenario: string; risk_now: number; risk_end: number; total_spend: Range }
export interface RollupYear { year: number; spend: Range; risk_end: number }
export interface RollupPackage {
  line_id: string; line_name: string; key: string; label: string; year: number; cost: Range; risk_reduction: number;
}
export interface Rollup {
  lines: RollupLine[]; years: RollupYear[]; risk_now: number; risk_end: number; total_spend: Range;
  top_packages: RollupPackage[]; calculator_version: string;
}
export interface PlantLine {
  line_id: string; line_name: string; href: string; scenario_id: string | null; scenario_name: string | null;
  status: ScenarioStatus | null; scenarios: number;
}
export interface PlantRoadmap {
  plant_id: string; plant_name: string; lines: PlantLine[]; rollup: Rollup; calculator_version: string; source: string;
}
