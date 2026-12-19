/** Pilot proof shapes (brief 278). They mirror the pydantic models in packages/rules/src/rules/pilot_scorecard.py. */
export type ScorecardStatus = "ok" | "baseline_not_locked" | "baseline_too_short" | "too_few_baseline_stops" | "no_complete_week" | "too_few_clean_weeks";
export type Confidence = "none" | "low" | "moderate" | "good";
export type FlagKey = "volume" | "other_down" | "missing_end";

export interface WeekFlag { key: FlagKey; message: string }
export interface WeekRow { week: number; start: string; end: string; stops: number; minutes: number; recovered_minutes: number; flags: WeekFlag[]; clean: boolean }

export interface LineScorecard {
  line_id: string; name: string; status: ScorecardStatus; message: string;
  baseline_stops: number; baseline_minutes: number; baseline_weekly_minutes: number | null;
  weeks: WeekRow[]; clean_weeks: number; flagged_weeks: number;
  recovered_minutes: number | null; recovered_minutes_all_weeks: number | null;
  confidence: Confidence; confidence_words: string; explanation: string[]; digest: string;
  rule_version: string; source: string;
}

export interface Scorecard {
  go_live: string; as_of: string; baseline_start: string; baseline_end: string; locked_at: string; locked_by: string;
  lines: LineScorecard[]; rule_version: string; source: string;
}

/** The JSON input format shared with `rules.pilot_scorecard.compute_from_json`. */
export interface StopIn { start: string; end?: string | null; machine?: string | null; fault_code?: string | null; ref?: string }
export interface LineIn {
  line_id: string; name: string; stops?: StopIn[]; baseline_volume?: number | null;
  volume_by_day?: Record<string, number>; other_down?: Array<[string, string]>;
}
export interface ScorecardIn { baseline: [string, string]; go_live: string; as_of: string; locked_at: string; locked_by?: string; lines: LineIn[] }

export type Decision = "approve" | "dispute" | "comment";
export type LineState = "pending" | "approved" | "disputed";

export interface AuditEntry {
  seq: number; line_id: string; action: Decision; by: string; role: string; at: string; comment: string;
  digest: string; prev_hash: string; hash: string;
}
export interface Snapshot {
  line_id: string; name: string; digest: string; recovered_minutes: number; clean_weeks: number; flagged_weeks: number;
  baseline_weekly_minutes: number; first_week_start: string; last_week_end: string; confidence: Confidence;
  confidence_words: string; approved_by: string; approved_role: string; approved_at: string;
}
export interface SignOff { states: Record<string, LineState>; snapshots: Record<string, Snapshot>; audit: AuditEntry[] }
