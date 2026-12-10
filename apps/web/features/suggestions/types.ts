/**
 * Suggestions inbox (brief 154). These mirror the pydantic models in services/api/src/api/routes/suggestions.py.
 * Swap them for `components["schemas"]["Suggestion…"]` from lib/api/schema.d.ts once main.py registers the router
 * and contracts/openapi.json is regenerated.
 */
export type SuggestionKind = "repeat_stop" | "pm_change" | "spare_at_risk" | "week_change";
export type SuggestionStatus = "open" | "accepted" | "rejected" | "expired";

export interface SuggestionCitation { ref: string; label: string }
export interface SuggestionAction { label: string; href: string }

export interface Suggestion {
  id: string;
  line_id: string;
  line_name: string | null;
  kind: SuggestionKind;
  kind_label: string;
  title: string;
  why: string;
  citations: SuggestionCitation[];
  action: SuggestionAction;
  rule: string;
  status: SuggestionStatus;
  reject_reason: string | null;
  expired_reason: string | null;
  decided_at: string | null;
  expires_at: string;
  last_seen_at: string;
  created_at: string;
}

export interface SuggestionCounts {
  all: number;
  repeat_stop: number;
  pm_change: number;
  spare_at_risk: number;
  week_change: number;
}

export interface SuggestionPage {
  items: Suggestion[];
  next_cursor: string | null;
  counts: SuggestionCounts;
}

export interface SuggestionAcceptResult { item: Suggestion; href: string }
