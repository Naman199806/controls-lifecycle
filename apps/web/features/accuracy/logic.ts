/** Pure helpers for the accuracy panel (brief 120). Every number comes from the server (rules.answer_checks). */
import type { AccuracyWeek, LineAccuracy } from "./types";

export function pct(x: number | null | undefined): string {
  return x == null ? "—" : `${Math.round(x * 100)}%`;
}

export const DIRECTION_LABEL: Record<LineAccuracy["direction"], string> = {
  up: "Improving week on week",
  down: "Worse than last week",
  flat: "About the same as last week",
  not_enough_data: "Needs two rated weeks for a trend",
};

/** Short week label: "Dec 7". */
export function weekLabel(period: string): string {
  const d = new Date(`${period}T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? period : d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

/** Bar width in percent (0-100); a week with nothing to measure is an empty bar, not a zero. */
export function barWidth(x: number | null): number {
  return x == null ? 0 : Math.max(0, Math.min(100, Math.round(x * 100)));
}

export function weekSummary(w: AccuracyWeek): string {
  const parts = [`${w.answers} answer${w.answers === 1 ? "" : "s"}`];
  parts.push(w.rated ? `${pct(w.share_right)} marked right of ${w.rated} rated` : "none rated");
  parts.push(`${pct(w.share_verified)} fully verified`);
  return parts.join(" · ");
}

/** What the pilot criterion "cited answers verified" shows as evidence. */
export function pilotEvidenceLine(a: LineAccuracy): string {
  return a.pilot_evidence.value == null ? "No cited answers yet: the pilot criterion has no evidence."
    : `Pilot evidence: ${a.pilot_evidence.text}`;
}
