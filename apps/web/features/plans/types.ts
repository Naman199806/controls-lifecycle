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

/* ---- Brief 116: the pilot clock and the IT review (services/api/src/api/routes/it_review.py) ---- */
export type PilotStage = "proposed" | "it_review" | "active" | "results" | "decision" | "cancelled";
export type ReviewStatus = "not_started" | "pack_sent" | "questions" | "approved" | "declined";
export interface PilotClock {
  plan_id: string;
  stage: PilotStage;
  stage_label: string;
  stages: PilotStage[];
  review_status: ReviewStatus | null;
  clock_started: boolean;
  start: string | null;
  end: string | null;
  results_due: string | null;
  day: number | null;
  days_left: number | null;
  pilot_days: number;
  budget_year_start: string | null;
  message: string;
}
export interface ItQuestion {
  id: string;
  question: string;
  asked_by_name: string;
  asked_at: string;
  answer: string | null;
  answered_by: string | null;
  answered_at: string | null;
  doc_links: string[];
}
export interface ItQuestionAdmin extends ItQuestion { asked_by_email: string | null }
export interface ItReview {
  id: string;
  plan_id: string;
  status: ReviewStatus;
  reviewer_name: string | null;
  reviewer_email: string | null;
  approved_on: string | null;
  clock_start: string | null;
  not_needed: boolean;
  notes: string | null;
  pack_sent_at: string | null;
  decided_at: string | null;
  link_expires_at: string | null;
}
export interface ItReviewAdmin {
  review: ItReview | null;
  questions: ItQuestionAdmin[];
  open_questions: number;
  /** The reviewer's link (a path on this web app) while it is valid. */
  link: string | null;
  clock: PilotClock;
}
export interface PackSection { key: string; title: string; points: string[]; doc: string }
export interface Permission { source: string; we_ask_for: string; we_never: string[]; proof: string }
export interface ChecklistItem { key: string; label: string }
export interface ItReviewPublic {
  plant_name: string;
  line_name: string | null;
  status: ReviewStatus;
  reviewer_name: string | null;
  link_expires_at: string | null;
  pilot_days: number;
  clock_message: string;
  pack: PackSection[];
  permissions: Permission[];
  checklist: ChecklistItem[];
  questions: ItQuestion[];
  security_page: string;
}
export interface ItSendIn { reviewer_name?: string | null; reviewer_email?: string | null; expires_in_days?: number }
export interface ItNotNeededIn { by_name: string; notes?: string | null }
export interface ItAnswerIn { answer: string; answered_by?: string | null; doc_links?: string[] }
export interface ItAskIn { question: string; name: string; email?: string | null }
export interface ItDecisionIn { decision: "approved" | "declined"; name: string; email?: string | null; notes?: string | null; checklist: string[] }
