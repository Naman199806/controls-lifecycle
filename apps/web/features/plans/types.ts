/**
 * Plan, pilot criteria, quote and referral shapes. They mirror the pydantic models in
 * services/api/src/api/routes/plans.py. Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once
 * main.py registers the router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type PlanKind = "pilot" | "line" | "plant";
export type PaidKind = "line" | "plant";
export type PlanStatus = "proposed" | "active" | "ended" | "cancelled";
export type QuoteStatus = "issued" | "signed" | "declined" | "withdrawn";
export type ReferralStatus = "referred" | "pilot" | "customer" | "closed";

export interface PriceBook {
  first_line: number;
  extra_line: number;
  plant_cap: number;
  pilot_days: number;
  pilot_results_day: number;
  quote_valid_days: number;
  currency: string;
  status_note: string;
}

export interface PlanLineItem { label: string; quantity: number; unit_price: number; amount: number }

export interface PlanPrice {
  kind: PlanKind;
  lines: number;
  items: PlanLineItem[];
  list_amount: number;
  amount: number;
  cap_applied: boolean;
  currency: string;
}

export interface CriterionInfo {
  key: string;
  label: string;
  unit: string;
  direction: string;
  default_target: number;
  max_target: number;
  evidence_hint: string;
}

export interface Pricing {
  messaging: string[];
  book: PriceBook;
  lines: number;
  plans: PlanPrice[];
  recommended: PaidKind;
  criteria: CriterionInfo[];
  calculator_version: string;
  source: string;
}

export interface Plan {
  id: string;
  plant_id: string;
  line_id: string | null;
  kind: PlanKind;
  lines: number;
  start_date: string;
  end_date: string;
  status: PlanStatus;
  amount: number;
  currency: string;
  calculator_version: string;
  fiscal_year_start_month: number;
  created_at: string;
}

export interface Evidence { text: string; value?: number | null; ref?: string | null; added_at?: string | null }

export interface PlanCriterion {
  key: string;
  label: string;
  unit: string;
  direction: string;
  target: number;
  observed: number | null;
  /** Fixed comparison of observed with target (rules.pricing). A person confirms. */
  suggested_met: boolean | null;
  /** What a person confirmed; null until then. */
  met: boolean | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
  evidence: Evidence[];
  evidence_hint: string;
}

export interface PlanSummary {
  total: number;
  confirmed: number;
  met: number;
  all_confirmed: boolean;
  all_met: boolean;
  headline: string;
}

export interface Referral { integrator: string; code: string | null; status: ReferralStatus; created_at: string }

export interface PlanDetail {
  plan: Plan;
  plant_name: string;
  line_name: string | null;
  criteria: PlanCriterion[];
  summary: PlanSummary;
  results_due: string | null;
  referral: Referral | null;
}

export interface Quote {
  id: string;
  plant_id: string;
  plan_id: string | null;
  number: string;
  kind: PaidKind;
  lines: number;
  amount: number;
  currency: string;
  issued_on: string;
  start_date: string;
  end_date: string;
  valid_until: string;
  items: PlanLineItem[];
  notes: string[];
  price_note: string;
  pdf_ref: string | null;
  status: QuoteStatus;
  signed_by_name: string | null;
  signed_on: string | null;
  calculator_version: string;
}

export interface PlantPlan {
  plant_id: string;
  plant_name: string;
  lines: number;
  current: Plan | null;
  plans: Plan[];
  quotes: Quote[];
  referral: Referral | null;
  integrator_link: string;
  referral_link: string | null;
  security_link: string;
  messaging: string[];
  book: PriceBook;
  recommended: PaidKind;
  prices: PlanPrice[];
}

export interface CriterionPick { key: string; target?: number | null }
export interface PilotStartIn { line_id: string; start_date?: string | null; fiscal_year_start_month: number; criteria: CriterionPick[] }
export interface EvidenceIn { text: string; value?: number | null; ref?: string | null }
export interface QuoteIn { kind?: PaidKind | null; lines?: number | null; start_date?: string | null; fiscal_year_start_month?: number | null }
export interface SignIn { signed_by_name: string; signed_on: string }
export interface ReferralIn { integrator: string; code?: string | null }
