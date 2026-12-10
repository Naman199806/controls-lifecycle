/**
 * Case study shapes (brief 136). They mirror the pydantic models in services/api/src/api/routes/case_studies.py.
 * Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the router and
 * contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type CaseStudyStatus = "draft" | "sent_for_approval" | "approved" | "published" | "withdrawn";

export interface CaseStudyWindow {
  start: string;
  end: string;
}

export interface CaseStudyMetric {
  key: string;
  label: string;
  value: number;
  unit: string;
  before?: number | null;
  after?: number | null;
  window?: CaseStudyWindow | null;
  before_window?: CaseStudyWindow | null;
  source?: string | null;
  evidence?: string[];
  note?: string;
}

export interface CaseStudyExcluded {
  key: string;
  label: string;
  reason: string;
}

export interface CaseStudyApproval {
  approver_name: string;
  approver_role: string;
  approved_at: string;
  plant_name_approved: boolean;
  shown_as: string;
  quote_given: boolean;
}

export interface CaseStudy {
  id: string;
  plan_id: string;
  status: CaseStudyStatus;
  title: string;
  summary: string;
  anonymized: boolean;
  anonymized_label: string;
  plant_display_name: string | null;
  who: string;
  metrics: CaseStudyMetric[];
  excluded: CaseStudyExcluded[];
  rule_version: string;
  quote_text: string | null;
  quote_by: string | null;
  quote_approved_at: string | null;
  contact_name: string | null;
  contact_email: string | null;
  sent_at: string | null;
  link_expires_at: string | null;
  change_request: string | null;
  approval: CaseStudyApproval | null;
  approved_at: string | null;
  published_at: string | null;
  withdrawn_at: string | null;
  demo_data: boolean;
  public: boolean;
  created_at: string;
  updated_at: string;
  notice: string;
}

export interface CaseStudyPilot {
  plan_id: string;
  plant_id: string;
  start_date: string;
  end_date: string;
  studies: number;
}

export interface CaseStudies {
  studies: CaseStudy[];
  ended_pilots: CaseStudyPilot[];
  demo_data: boolean;
  source: string;
}

export interface CaseStudyPreview {
  plan_id: string;
  shown: CaseStudyMetric[];
  excluded: CaseStudyExcluded[];
  rule_version: string;
  source: string;
}

export interface CaseStudyCreate {
  title: string;
  summary: string;
  anonymized_label: string | null;
}

export interface CaseStudyPatch {
  title?: string;
  summary?: string;
  anonymized?: boolean;
  anonymized_label?: string;
  plant_display_name?: string | null;
}

export interface CaseStudySent {
  study: CaseStudy;
  token: string;
  approval_path: string;
}

export interface CaseStudyApprovalView {
  id: string;
  who: string;
  title: string;
  summary: string;
  anonymized: boolean;
  plant_display_name: string | null;
  metrics: CaseStudyMetric[];
  contact_name: string | null;
  link_expires_at: string | null;
  notice: string;
}

export interface CaseStudyApprove {
  approver_name: string;
  approver_role: string;
  quote_text: string | null;
  plant_name_approved: boolean;
}

export interface CaseStudyAnswer {
  status: CaseStudyStatus;
  message: string;
}
