/** Shapes of GET /lines/{id}/live-alerts (brief 290). Mirrors services/api routes/live_alerts.py. */
export type LiveAlertState = "open" | "acknowledged" | "resolved";
export type LiveAlertAction = "acknowledge" | "snooze" | "not_useful";

export interface LiveAlert {
  id: string;
  kind: string;
  label: string;
  title: string;
  state: LiveAlertState;
  count: number;
  first_at: string;
  last_at: string;
  value: number;
  threshold: number;
  unit: string;
  why: string;
  source_id: string;
  source: string;
  link: string;
  department: string;
  sent_to: string[];
  snoozed_until: string | null;
}

export interface LiveAlerts {
  line_id: string;
  as_of: string;
  shift: string | null;
  alerts: LiveAlert[];
  quiet_note: string;
  nobody_on_shift: string[];
  sample: boolean;
}

export interface LiveWeekly { handled: number; acknowledged: number; snoozed: number; not_useful: number; line: string; useful_pct: number }
