/** Alerts people trust (brief 240). Mirrors services/api routes/alerts_quality.py. The numbers come from
 *  rules.alert_quality on the server; nothing here decides what is chattering or standing. */
import type { AlertKind } from "@/features/alerts-mobile/types";

export type { AlertKind };

export interface PersonLoad { user_id: string; name: string; alerts: number; per_hour: number; over_target: boolean }
export interface NoisyRule { kind: AlertKind; label: string; line_id: string; line_name: string; count: number; tune_link: string }
export interface ChatteringRule { kind: AlertKind; label: string; line_id: string; line_name: string; fires_last_hour: number; tune_link: string }
export interface StandingAlert {
  id: string; kind: AlertKind; label: string; line_id: string; line_name: string; recipient: string; open_hours: number; tune_link: string;
}
export interface MuteRow {
  id: string; line_id: string; line_name: string | null; kind: AlertKind | null; label: string; reason: string;
  muted_by: string; muted_at: string; muted_until: string; text: string;
}
export interface AlertHealth {
  window_hours: number; target_per_hour: number; people: PersonLoad[]; noisiest: NoisyRule[]; chattering: ChatteringRule[];
  standing: StandingAlert[]; muted: MuteRow[]; source: string;
}
export interface MuteAudit {
  id: string; line_id: string; kind: string | null; action: "mute" | "unmute"; actor: string; reason: string;
  muted_until: string | null; at: string;
}
export interface QuietWindow { shift: string; start: string; end: string }
export interface LineSettingsBody {
  dedupe_window_minutes: number; chatter_limit_per_hour: number; manager_escalate_minutes: number; utc_offset_minutes: number;
  thresholds: Partial<Record<AlertKind, number>>; quiet_windows: QuietWindow[];
}
export interface LineSettings extends LineSettingsBody { line_id: string; saved: boolean; source: string }
export interface MuteIn { line_id: string; kind: AlertKind | null; reason: string; hours: number }
export interface LineChoice { id: string; name: string }
