/** Reports that send themselves (brief 244): the shapes of /report-schedules. */
export type PackKey = "line_owner_weekly" | "department_weekly" | "plant_monthly" | "pilot_weekly";
export type Channel = "email" | "teams" | "slack";
export type SubStatus = "active" | "paused" | "unsubscribed";
export type SendStatus = "pending" | "sent" | "failed";

export interface PackInfo {
  key: PackKey; title: string; audience: string; cadence: "weekly" | "monthly"; description: string;
  allowed: boolean; why: string | null; default_weekday: number; default_month_day: number; default_time: string;
}
export interface Subscription {
  id: string; pack_key: PackKey; channel: Channel; weekday: number | null; month_day: number | null; time: string; tz: string;
  status: SubStatus; source: "self" | "default"; next_text: string;
}
export interface Schedules {
  packs: PackInfo[]; subscriptions: Subscription[]; channels: Record<Channel, boolean>; tz: string; is_admin: boolean; departments: string[];
}
export interface NewSubscription { pack_key: PackKey; channel: Channel; weekday?: number | null; month_day?: number | null; time: string; tz: string }

export interface Send {
  id: string; user_id: string; pack_key: PackKey; channel: Channel; period_key: string; status: SendStatus; attempts: number;
  error: string | null; subject: string; size_bytes: number | null; scheduled_for: string; sent_at: string | null;
}
export interface DefaultSub { id: string; role_key: string; pack_key: PackKey; channel: Channel; weekday: number | null; month_day: number | null; time: string }
export interface NewDefault extends NewSubscription { role_key: string }

/** One figure of a pack: the raw value and unit the page holds, plus the string the server wrote with the same rules. */
export interface PackCell {
  label: string; kpi: string | null; value: number | null; unit: string; display: string; status: "live" | "partial" | "no_data";
  goal: number | null; goal_display: string | null; normal?: number; normal_display?: string; note?: string; line_id?: string;
}
export interface PackRow { label: string; cells: PackCell[]; line_id?: string; person_id?: string; href?: string; detail?: string }
export interface PackSection { key: string; title: string; note: string | null; cells: PackCell[]; rows: PackRow[]; more: number; empty: string }
export interface PackDoc {
  key: PackKey; title: string; cadence: string; period: { key: string; label: string; start: string; end: string };
  recipient: { user_id: string; name: string; department: string | null }; sections: PackSection[]; footer: string; as_of: string;
}
export interface LinkInfo { action: "pause" | "unsubscribe"; pack_title: string; channel: Channel; done: boolean }
