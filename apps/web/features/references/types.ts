/**
 * Reference story, reference call and design-partner program shapes. They mirror the pydantic models in
 * services/api/src/api/routes/references.py. Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once
 * main.py registers the router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type StoryStatus = "draft" | "plant_review" | "approved" | "withdrawn";
export type CallStatus = "active" | "paused" | "withdrawn";
export type AiStatus = "ok" | "not_configured" | "failed" | "skipped";

export interface Program {
  title: string;
  you_get: string[];
  we_ask: string[];
  promises: string[];
}

export interface StoryMetric {
  key: string;
  label: string;
  value: number;
  unit?: string | null;
  target?: number | null;
  met?: boolean | null;
  source: string;
  evidence: string[];
  confirmed_at?: string | null;
}

export interface Story {
  id: string;
  plan_id: string;
  status: StoryStatus;
  anonymised: boolean;
  anonymised_label: string | null;
  display_name: string | null;
  who: string | null;
  title: string;
  problem: string;
  found: string;
  quote: string | null;
  quote_by: string | null;
  metrics: StoryMetric[];
  ai_model: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  withdrawn_at: string | null;
  created_at: string;
  updated_at: string;
  public: boolean;
  label: string;
}

export interface StoryDraft {
  story: Story;
  ai_status: AiStatus;
  ai_message: string | null;
}

export interface StoryPatch {
  title?: string;
  problem?: string;
  found?: string;
  quote?: string | null;
  quote_by?: string | null;
  anonymised?: boolean;
  anonymised_label?: string | null;
  display_name?: string | null;
}

export interface ReferenceCall {
  id: string;
  story_id: string | null;
  contact_name: string;
  contact_role: string;
  contact_email: string | null;
  consent_by_name: string;
  consented_at: string;
  availability: string;
  max_calls_per_quarter: number;
  status: CallStatus;
  updated_at: string;
}

export interface ReferenceCallIn {
  contact_name: string;
  contact_role: string;
  contact_email: string | null;
  consent: true;
  consent_by_name: string;
  availability: string;
  max_calls_per_quarter: number;
  story_id: string | null;
}

export interface EndedPilot {
  plan_id: string;
  plant_id: string;
  start_date: string;
  end_date: string;
  stories: number;
}

export interface References {
  program: Program;
  stories: Story[];
  call: ReferenceCall | null;
  ended_pilots: EndedPilot[];
}
