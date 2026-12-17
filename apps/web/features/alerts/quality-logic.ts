/** Pure helpers for the alert health and tuning screens (brief 240). The server (rules.alert_quality) decides; this words and checks. */
import type { AlertHealth, LineSettingsBody, MuteIn, QuietWindow } from "./quality-types";

export const KIND_LABEL: Record<string, string> = {
  line_down: "Line down", oee_below_target: "OEE below target", unapproved_plc_change: "PLC change not approved",
  review_waiting: "Review waiting", critical_spare_below_min: "Critical spare below minimum",
};
export const KIND_UNIT: Record<string, string> = {
  line_down: "minutes", oee_below_target: "percent", unapproved_plc_change: "hours", review_waiting: "hours", critical_spare_below_min: "",
};
export const KINDS = ["line_down", "review_waiting", "unapproved_plc_change", "oee_below_target", "critical_spare_below_min"] as const;
export const MUTE_HOURS = [1, 2, 4, 8, 24, 72, 168] as const;
export const WINDOWS = [{ hours: 24, label: "Last 24 hours" }, { hours: 168, label: "Last 7 days" }, { hours: 720, label: "Last 30 days" }] as const;
export const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;

export function perHourLabel(n: number): string {
  return n >= 10 ? `${Math.round(n)} per hour` : `${(Math.round(n * 10) / 10).toString()} per hour`;
}

export function openFor(hours: number): string {
  if (hours < 48) return `${Math.round(hours)} h`;
  return `${Math.round(hours / 24)} days`;
}

export function muteHoursLabel(h: number): string {
  return h < 24 ? `${h} hour${h === 1 ? "" : "s"}` : `${h / 24} day${h === 24 ? "" : "s"}`;
}

/** The "tune this rule" link target, read back from the query string (kind and line are both optional). */
export function tuneTarget(search: { get(name: string): string | null }): { kind: string | null; line: string | null } {
  const kind = search.get("kind");
  return { kind: kind && kind in KIND_LABEL ? kind : null, line: search.get("line") };
}

export function validateMute(m: Pick<MuteIn, "reason" | "hours">): string | null {
  const r = m.reason.trim();
  if (r.length < 3) return "Say why you are muting this (at least 3 characters).";
  if (r.length > 200) return "The reason can be at most 200 characters.";
  if (!(m.hours > 0 && m.hours <= 24 * 30)) return "A mute lasts from 1 hour to 30 days.";
  return null;
}

export function validateSettings(s: LineSettingsBody): string | null {
  if (!(s.dedupe_window_minutes >= 1 && s.dedupe_window_minutes <= 1440)) return "Group repeats within 1 to 1440 minutes.";
  if (!(s.chatter_limit_per_hour >= 1 && s.chatter_limit_per_hour <= 600)) return "Chattering limit is 1 to 600 fires an hour.";
  if (!(s.manager_escalate_minutes >= 1 && s.manager_escalate_minutes <= 10080)) return "Escalate to the manager after 1 minute to 7 days.";
  for (const [k, v] of Object.entries(s.thresholds)) if (v != null && !(v >= 0 && v <= 100000)) return `${KIND_LABEL[k] ?? k}: threshold is 0 to 100000.`;
  if (s.quiet_windows.length > 6) return "At most 6 quiet windows.";
  for (const w of s.quiet_windows) {
    if (!w.shift.trim()) return "Name each quiet window by its shift.";
    if (!HHMM.test(w.start) || !HHMM.test(w.end)) return `${w.shift}: times are HH:MM, 24 hour.`;
  }
  return null;
}

/** A quiet window in words; a window that ends before it starts runs across midnight. */
export function windowLabel(w: QuietWindow): string {
  const across = w.start > w.end;
  return `${w.shift}: ${w.start} to ${w.end}${across ? " (past midnight)" : ""}`;
}

export function healthIsQuiet(h: AlertHealth): boolean {
  return h.people.length === 0 && h.noisiest.length === 0 && h.chattering.length === 0 && h.standing.length === 0;
}

export function untilLabel(iso: string): string {
  const d = new Date(iso);
  return `${d.toISOString().slice(0, 10)} ${d.toISOString().slice(11, 16)} UTC`;
}
