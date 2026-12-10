/** Downtime cost and ROI calculator (brief 134). Mirrors `api.routes.roi` (RoiIn, RoiResult, RoiBenchmarks), whose
 *  numbers come from `rules.roi`. An estimate for planning: the Racklore effects are assumptions, never results. */

export type RoiIndustry = "industrial" | "fmcg" | "automotive" | "custom";

export interface RoiInputs {
  industry: RoiIndustry;
  cost_per_hour: number | null;
  stops_per_month: number;
  minutes_to_fix: number;
  repeat_share_pct: number;
  lines: number;
  fix_time_reduction_pct: number;
  repeat_reduction_pct: number;
}

export interface RoiCostSource { source_id: string; citation: string; url: string | null }
export interface RoiSource { source_id: string; publisher: string; title: string; year: number | null; url: string }
export interface RoiAssumption { key: string; name: string; value: number; unit: "percent"; label: string }
export interface RoiFormula { key: string; label: string; formula: string; filled: string }
export interface RoiSensitivity {
  fix_time_reduction_pct: number; repeat_reduction_pct: number; saving_per_year: number; payback_weeks: number | null;
  text: string;
}

export interface RoiResult {
  industry: string;
  cost_per_hour: number;
  cost_source: RoiCostSource;
  lines: number;
  stops_per_year: number;
  downtime_hours_today: number;
  downtime_cost_today: number;
  stops_after: number;
  minutes_to_fix_after: number;
  downtime_hours_after: number;
  hours_saved: number;
  saving_per_year: number;
  price_plan: "line";
  price_per_year: number;
  price_note: string;
  payback_weeks: number | null;
  payback_text: string;
  sensitivity: RoiSensitivity;
  assumptions: RoiAssumption[];
  formulas: RoiFormula[];
  notes: string[];
  sources: RoiSource[];
  calculator_version: string;
}

/** Where the prefilled numbers came from: the line's own downtime events and its cost per hour setting. */
export interface RoiBaseline {
  line_id: string;
  line_name: string;
  days: number;
  events: number;
  downtime_minutes: number;
  stops_per_month: number;
  minutes_to_fix: number;
  repeat_share_pct: number;
  cost_per_hour: number | null;
  cost_source: string;
  basis: string;
}
