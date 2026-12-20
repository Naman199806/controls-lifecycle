/** Alarm views for the live line page (brief 282). Hand-mirrored until the API route exists
 *  (GET /lines/{id}/alarms, see PR integration notes); then these become aliases of the generated types.
 *  Alarm text comes from the HMI. A suggested reason is a proposal that a person confirms; it never decides. */

export type RateBand = "acceptable" | "manageable" | "over_capacity" | "no_data";

export interface AlarmCountRow { key: string; text: string; count: number; share: number }
export interface StandingAlarm { key: string; text: string; hours: number }

export interface AlarmKpiView {
  window_hours: number;
  activations: number;
  rate_per_hour: number;
  rate_per_10min: number;
  rate_band: RateBand;
  peak_10min: number;
  flood_count: number;
  flood_minutes: number;
  standing: StandingAlarm[];
  chattering: AlarmCountRow[];
  top: AlarmCountRow[];
}

export type SuggestionState = "pending" | "confirmed" | "dismissed";

export interface StopSuggestion {
  stop_id: string;
  machine_name: string;
  stop_started_at: string;
  alarm_text: string;
  alarm_raised_at: string;
  suggested_reason: string | null;   // from confirmed pairs; null when nothing is trained yet
  state: SuggestionState;
}

export interface LineAlarms {
  as_of: string;
  source_label: string;              // e.g. "Ignition alarm journal"
  kpis: AlarmKpiView;
  suggestions: StopSuggestion[];
}
