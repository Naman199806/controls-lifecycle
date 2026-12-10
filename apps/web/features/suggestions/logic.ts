/** Pure helpers for the suggestions inbox (brief 154). The cards are decided on the server by fixed rules; this only
 *  groups, labels and guards what the browser shows. */
import type { Suggestion, SuggestionCounts, SuggestionKind } from "./types";

export const NO_COUNTS: SuggestionCounts = { all: 0, repeat_stop: 0, pm_change: 0, spare_at_risk: 0, week_change: 0 };
export const MIN_REASON = 3;
export const MAX_REASON = 500;
export const INBOX_HREF = "/review?kind=suggestions";

export const KIND_LABEL: Record<SuggestionKind, string> = {
  repeat_stop: "Repeat stops",
  pm_change: "PM to change",
  spare_at_risk: "Spare at risk",
  week_change: "What changed this week",
};

export const KIND_TONE: Record<SuggestionKind, "danger" | "accent" | "info" | "neutral"> = {
  repeat_stop: "danger",
  spare_at_risk: "accent",
  pm_change: "info",
  week_change: "neutral",
};

export interface LineGroup { lineId: string; lineName: string; items: Suggestion[] }

function newestFirst(a: Suggestion, b: Suggestion): number {
  return b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id);
}

/** Cards grouped by line; inside a line newest first; lines ordered by their newest card. */
export function groupByLine(items: Suggestion[]): LineGroup[] {
  const by = new Map<string, LineGroup>();
  for (const x of [...items].sort(newestFirst)) {
    const g = by.get(x.line_id) ?? { lineId: x.line_id, lineName: x.line_name?.trim() || "Unnamed line", items: [] };
    g.items.push(x);
    by.set(x.line_id, g);
  }
  return [...by.values()];
}

/** Only pages of this app: anything else (another site, "//host", "javascript:") goes back to the inbox. */
export function safeHref(href: string | null | undefined): string {
  const h = (href ?? "").trim();
  return h.startsWith("/") && !h.startsWith("//") && !h.includes("\\") ? h : INBOX_HREF;
}

/** Why a reject cannot be sent yet, or null when the reason is fine. */
export function reasonProblem(reason: string): string | null {
  const r = reason.trim();
  if (r.length < MIN_REASON) return "Say why, in a few words.";
  if (r.length > MAX_REASON) return `Keep it under ${MAX_REASON} characters.`;
  return null;
}

export function recordsLabel(n: number): string {
  return n === 0 ? "No records cited" : n === 1 ? "1 record" : `${n} records`;
}

/** "Today", "Yesterday", "3 days ago": when the run found it. `now` is passed in (no clock in render). */
export function foundLabel(iso: string, now: number): string {
  const t = Date.parse(iso);
  if (!Number.isFinite(t) || !now) return "";
  const days = Math.floor((now - t) / 86_400_000);
  if (days <= 0) return "Found today";
  if (days === 1) return "Found yesterday";
  return `Found ${days} days ago`;
}

/** The table part of a citation ref ("downtime_event:…" -> "Stop log"), so a person knows what kind of record it is. */
export function refKind(ref: string): string {
  const table = ref.split(":", 1)[0];
  const names: Record<string, string> = {
    downtime_event: "Stop log", work_order: "Work order", incident: "Incident", pm_recommendation: "PM recommendation",
    device: "Installed device", plc_change: "PLC change", change_request: "Approved change",
    parameter_event: "Parameter change",
  };
  return names[table] ?? "Record";
}

/** Counts after one card left the open list. */
export function countsWithout(c: SuggestionCounts, kind: SuggestionKind): SuggestionCounts {
  return { ...c, all: Math.max(0, c.all - 1), [kind]: Math.max(0, c[kind] - 1) };
}
