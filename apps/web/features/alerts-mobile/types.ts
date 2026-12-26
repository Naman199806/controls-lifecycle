/** Line owner on the phone (brief 129): alert rules, my alert inbox, push. Mirrors services/api routes/alerts_rules.py. */
export type AlertKind = "line_down" | "oee_below_target" | "unapproved_plc_change" | "review_waiting" | "critical_spare_below_min";
export type Channel = "push" | "in_app";

export interface AlertRule {
  kind: AlertKind; label: string; unit: string; saved: boolean;
  threshold: number | null; enabled: boolean; channel: Channel;
  quiet_start: string | null; quiet_end: string | null; utc_offset_minutes: number;
  escalate_after_minutes: number; daily_cap: number;
  /** One approved area of the line (brief 346); absent = the whole line. */
  area_id?: string | null;
}
export interface AlertRules { line_id: string; role: string; rules: AlertRule[]; source: string }
export type AlertRuleBody = Omit<AlertRule, "label" | "unit" | "saved">;

export interface AlertEvent {
  id: string; line_id: string; line_name: string | null; kind: AlertKind; label: string; title: string; detail: string;
  deep_link: string; change_request_id: string | null; escalated: boolean; reason_note: string; rule: string;
  source: string; created_at: string; acknowledged_at: string | null;
  // brief 240: state, grouping and "why did this fire" (absent on an older server)
  state?: AlertState; occurrence_count?: number; last_fired_at?: string | null; chattering?: boolean;
  trip_value?: number | null; threshold_value?: number | null; why?: string; why_rule_id?: string; tune_link?: string;
  escalated_to_manager?: boolean;
}
export type AlertState = "open" | "acknowledged" | "resolved";
export interface AlertPage { items: AlertEvent[]; next_cursor: string | null; unread: number }
export type ReviewDecision = "approve" | "request_changes";
