/** Pure display helpers for the cockpit. The server decides state, order and dollars; this only formats them. */
import type { HealthState, TodayKind, Trend } from "./types";

export const pct = (v: number | null | undefined): string => (v == null ? "—" : `${Math.round(v * 1000) / 10}%`);

export const money = (v: number): string => `$${Math.round(v).toLocaleString("en-US")}`;

export function minutesLabel(m: number): string {
  const n = Math.round(m);
  if (n < 60) return `${n} min`;
  const h = Math.floor(n / 60), r = n % 60;
  return r === 0 ? `${h} h` : `${h} h ${r} min`;
}

export const STATE_TEXT: Record<HealthState, string> = {
  green: "Green", amber: "Amber", red: "Red", unknown: "No data",
};
export const STATE_TONE: Record<HealthState, "success" | "accent" | "danger" | "neutral"> = {
  green: "success", amber: "accent", red: "danger", unknown: "neutral",
};
export const STATE_DOT: Record<HealthState, string> = {
  green: "bg-success", amber: "bg-accent", red: "bg-danger", unknown: "bg-status-unknown",
};

export const KIND_LABEL: Record<TodayKind, string> = {
  incident: "Incident", review_waiting: "Review", obsolete_no_spare: "Part risk", pm_due: "PM",
  milestone_due: "Milestone", meeting_action: "Meeting action",
};

export function trendLabel(trend: Trend, points: number | null): string {
  if (trend === "unknown" || points == null) return "No earlier week to compare";
  if (trend === "flat") return "Flat against last week";
  const p = Math.abs(Math.round(points * 10) / 10);
  return `${trend === "up" ? "Up" : "Down"} ${p} points against last week`;
}

export function dayLabel(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

/** "Do today" heading count: "7 of 9" when the cap hid some. */
export function todayCount(shown: number, total: number): string {
  return shown === total ? `${total}` : `${shown} of ${total}`;
}
