/**
 * The weekly line review page: how figures are worded, which screen meeting mode shows next, how a changed figure is
 * named, and the ticket an action item becomes. Pure: unit-tested. Every number itself comes from the API (fixed rules).
 */
import type { NewTicket } from "../tickets/logic";
import type { Person } from "../tickets/types";
import type { KpiRow, LossItem, Review, SectionKey } from "./types";

export const SECTION_TITLE: Record<SectionKey, string> = {
  summary: "How did the line do?", losses: "Where did the minutes go?", fixes: "What did we fix, and did it hold?",
  tickets: "Tickets by team", projects: "Projects at risk", book: "Line book changes", actions: "What's next?",
};

export const pct = (v: number | null | undefined): string => (v == null ? "n/a" : `${(v * 100).toFixed(1)}%`);

/** "+1.2 pts" / "−3.0 pts" (a real minus sign); "n/a" when there is nothing to compare with. */
export function points(p: number | null | undefined): string {
  if (p == null) return "n/a";
  if (Math.abs(p) < 0.05) return "0.0 pts";
  return `${p > 0 ? "+" : "−"}${Math.abs(p).toFixed(1)} pts`;
}

/** Minutes with a sign for changes: "+12 min", "−5 min", "0 min". */
export function signedMinutes(m: number): string {
  if (m === 0) return "0 min";
  return `${m > 0 ? "+" : "−"}${Math.abs(m).toLocaleString("en-US")} min`;
}

export const minutes = (m: number): string => `${Math.round(m * 10) / 10} min`;

export type Tone = "success" | "danger" | "neutral";
/** All four KPIs are better when higher. Within half a point is flat. */
export function tone(p: number | null | undefined): Tone {
  if (p == null || Math.abs(p) < 0.5) return "neutral";
  return p > 0 ? "success" : "danger";
}

export function compareText(k: KpiRow): string {
  if (k.vs_last_points == null && k.vs_avg_points == null) return "No earlier weeks to compare with";
  const avg = k.vs_avg_points == null ? "no 4-week average yet"
    : `${points(k.vs_avg_points)} vs the ${k.avg_weeks}-week average (${pct(k.avg_4w)})`;
  const last = k.vs_last_points == null ? "no data last week" : `${points(k.vs_last_points)} vs last week (${pct(k.last_week)})`;
  return `${last} · ${avg}`;
}

export interface StatusBadge { key: string; label: string; tone: "info" | "danger" | "success" | "accent" | "neutral" }

/** The badges under the title: what the numbers are (sample, frozen or live) and whether to trust them yet. */
export function statusBadges(r: Review): StatusBadge[] {
  const out: StatusBadge[] = [];
  if (r.report.sample) out.push({ key: "sample", label: "Sample data", tone: "info" });
  if (r.report.trust.state === "not_yet_trusted") out.push({ key: "untrusted", label: "Not yet trusted", tone: "danger" });
  else out.push({ key: "trusted", label: "Trusted", tone: "success" });
  if (r.source === "snapshot") out.push({ key: "frozen", label: `Frozen ${r.frozen_at ? r.frozen_at.slice(0, 10) : ""}`.trim(), tone: "neutral" });
  else if (r.in_progress) out.push({ key: "progress", label: "Week in progress: numbers will move", tone: "accent" });
  else out.push({ key: "live", label: "Live numbers: not frozen yet", tone: "accent" });
  if (r.changed.length > 0) out.push({ key: "changed", label: `${r.changed.length} changed since snapshot`, tone: "accent" });
  return out;
}

/** Meeting mode keys. Returns the screen to show, or null when the key means nothing here. */
export function stepScreen(index: number, key: string, count: number): number | null {
  const last = count - 1;
  switch (key) {
    case "ArrowRight": case "ArrowDown": case "PageDown": case " ": return Math.min(index + 1, last);
    case "ArrowLeft": case "ArrowUp": case "PageUp": return Math.max(index - 1, 0);
    case "Home": return 0;
    case "End": return last;
    default: return null;
  }
}

/** Keys typed into a field are the person's, not navigation. */
export function typingTarget(el: { tagName?: string; isContentEditable?: boolean } | null | undefined): boolean {
  const t = el?.tagName?.toLowerCase();
  return t === "input" || t === "textarea" || t === "select" || !!el?.isContentEditable;
}

/** Plain name of a figure listed under "changed since snapshot" (keys from rules.weekly_review.figures). */
export function changedLabel(key: string): string {
  const [head, ...rest] = key.split(".");
  const tail = rest.join(".");
  switch (head) {
    case "kpi": return tail === "oee" ? "OEE" : tail.charAt(0).toUpperCase() + tail.slice(1);
    case "downtime": return "Unplanned downtime (min)";
    case "loss": return `Loss: ${tail}`;
    case "fixes": return tail === "week" ? "Minutes recovered this week" : "Minutes recovered this month";
    case "projects": return "Projects at risk";
    case "book": return "Line book changes published";
    case "tickets": {
      const i = tail.lastIndexOf(".");
      return `${tail.slice(0, i)}: tickets ${tail.slice(i + 1)}`;
    }
    default: return key;
  }
}

export function changedValue(key: string, v: number | null): string {
  if (v == null) return "none";
  if (key.startsWith("kpi.")) return pct(v);
  if (key.startsWith("downtime.") || key.startsWith("loss.") || key.startsWith("fixes.")) return minutes(v);
  return String(v);
}

/** Bar widths for the Pareto, relative to the biggest loss (never 0 for a loss that exists, so it stays visible). */
export function barWidths(items: Pick<LossItem, "minutes">[]): number[] {
  const max = Math.max(0, ...items.map((i) => i.minutes));
  return items.map((i) => (max <= 0 ? 0 : Math.max(2, Math.round((i.minutes / max) * 100))));
}

export const reviewHref = (lineId: string, monday?: string) =>
  `/lines/${encodeURIComponent(lineId)}/review${monday ? `?week=${monday}` : ""}`;

/** The week before / after in the list the API sent (newest first), or null at its ends. */
export function neighbour(weeks: { monday: string }[], monday: string, dir: -1 | 1): string | null {
  const i = weeks.findIndex((w) => w.monday === monday);
  if (i < 0) return null;
  const j = i - dir;            // newest first: older is a higher index
  return weeks[j]?.monday ?? null;
}

export interface ActionDraft { title: string; owner: Person | null; due_on: string; note?: string }

export function validateAction(d: ActionDraft): string {
  if (!d.title.trim()) return "Say what has to happen.";
  if (!d.owner) return "Pick an owner: every action needs one person accountable.";
  return "";
}

/** An action item from the meeting, as the ticket it becomes (same ticket as any other: it has an owner and a due date). */
export function actionTicket(r: Review, d: ActionDraft): NewTicket {
  const label = `Weekly line review ${r.report.week.label}`;
  return {
    title: d.title.trim().slice(0, 200),
    description: [d.note?.trim(), `Raised in the ${label} meeting for ${r.report.line_name}.`].filter(Boolean).join("\n\n"),
    kind: "follow_up", priority: "normal", owner: d.owner, line_id: r.line_id, line_name: r.line_name,
    due_on: d.due_on || null,
    source: { kind: "manual", id: null, label, href: reviewHref(r.line_id, r.report.week.monday) },
  };
}
