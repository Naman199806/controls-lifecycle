/** Pure helpers for the live alerts panel (brief 290). The server decides what fires; this words it. */
import type { LiveAlert, LiveAlertState } from "./live-types";

export const STATE_LABEL: Record<LiveAlertState, string> = { open: "Open", acknowledged: "Acknowledged", resolved: "Resolved" };
export const SNOOZE_CHOICES = [{ hours: 1, label: "1 hour" }, { hours: 4, label: "4 hours" }, { hours: 12, label: "Rest of shift" }] as const;

/** "5 times in the last hour" or nothing when it fired once: the count is what makes it one alert, not many. */
export function countLabel(a: Pick<LiveAlert, "count">): string | null {
  return a.count > 1 ? `${a.count} times in the hour` : null;
}

export function unitLabel(unit: string, n: number): string {
  const word = unit === "percent" ? "%" : unit === "minute" ? " min" : unit === "time" ? (n === 1 ? " time" : " times") : ` ${unit}`;
  return `${Math.round(n * 10) / 10}${word}`;
}

/** The sentence under the title: the number, what it was compared with, and where that threshold comes from. */
export function whyLine(a: Pick<LiveAlert, "value" | "threshold" | "unit">): string {
  return `${unitLabel(a.unit, a.value)} against ${unitLabel(a.unit, a.threshold)}`;
}

export function needsAction(a: Pick<LiveAlert, "state">): boolean {
  return a.state === "open";
}

/** Open ones first, then acknowledged, then resolved; newest first inside each group. */
export function ordered(items: LiveAlert[]): LiveAlert[] {
  const rank: Record<LiveAlertState, number> = { open: 0, acknowledged: 1, resolved: 2 };
  return [...items].sort((a, b) => rank[a.state] - rank[b.state] || b.last_at.localeCompare(a.last_at));
}

export function departmentNote(missing: string[]): string | null {
  if (missing.length === 0) return null;
  return `Nobody on shift in ${missing.join(" and ")}: those alerts wait for the next shift.`;
}
