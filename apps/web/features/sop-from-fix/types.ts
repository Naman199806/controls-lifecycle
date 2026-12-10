/** SOP-from-a-fix shapes, as services/api/src/api/routes/sop_from_fix.py returns them (brief 158).
 *  The router is not in contracts/openapi.json until it is registered in api.main (see the PR's integration notes);
 *  these mirror its pydantic models field for field. */

export type FixSource = "incident" | "work_order";
export type Way = "part" | "summary";
export type DraftAiStatus = "ok" | "not_configured" | "failed" | "no_evidence" | "skipped";

export interface CandidateFix {
  id: string;                 // what a draft cites: inc:<uuid> or wo:<uuid>
  source: FixSource;
  title: string;
  fixed_at: string;
  minutes: number | null;
  parts: string[];
  href: string | null;
}

export interface Candidate {
  machine_id: string;
  machine_name: string | null;
  line_id: string | null;
  fault_code: string;
  way: Way;
  way_value: string;
  count: number;
  first_at: string;
  last_at: string;
  median_minutes: number | null;
  reason: string;
  has_loto: boolean;
  rule_id: string;
  rule_source: string;
  fixes: CandidateFix[];
}

export interface CandidateList {
  items: Candidate[];
  rule_id: string;
  rule_source: string;
  min_fixes: number;
  window_days: number;
}

export interface DraftOut {
  sop_id: string;
  line_id: string;
  machine_id: string;
  fault_code: string;
  title: string;
  status: "draft";
  href: string;
  ai_status: DraftAiStatus;
  message: string | null;
  label: string;
  steps: number;
  cited_fixes: number;
  dropped: number;
  has_loto: boolean;
  manual_pages: number;
}
