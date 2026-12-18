/**
 * Pure helpers for the weekly review meeting (brief 241): the timer, moving agenda items, which screen comes next, what a
 * decision or action needs, and how each fact reads. The rules themselves (what is on the agenda, what is late) are the
 * server's (rules.review_meeting); this file mirrors only what the form must check before it asks.
 */
import { minutesText, pointsText } from "../metric-source/format";
import type { Capture, CarriedState, ItemKind, Meeting, Scope } from "./meeting-types";

export function clock(seconds: number): string {
  const s = Math.round(Math.abs(seconds));
  return `${seconds < 0 ? "-" : ""}${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export interface Timer { text: string; over: boolean; ratio: number }

/** Time left in an item's plan, or how far over it ran. An item with no plan only shows the time spent. */
export function timerOf(planned: number, spent: number): Timer {
  if (planned <= 0) return { text: clock(spent), over: false, ratio: 0 };
  if (spent > planned) return { text: `${clock(spent - planned)} over`, over: true, ratio: 1 };
  return { text: `${clock(planned - spent)} left`, over: false, ratio: Math.round((spent / planned) * 100) / 100 };
}

export function moveItem(ids: string[], id: string, dir: -1 | 1): string[] {
  const i = ids.indexOf(id);
  const j = i + dir;
  if (i < 0 || j < 0 || j >= ids.length) return [...ids];
  const out = [...ids];
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

export type Screen = { key: "attendance" } | { key: "item"; id: string } | { key: "summary" };

/** Meeting mode: who is here, each item that is not hidden (in the owner's order), then the summary. */
export function screensOf(m: Pick<Meeting, "items">): Screen[] {
  return [{ key: "attendance" }, ...m.items.filter((i) => !i.hidden).map((i) => ({ key: "item" as const, id: i.id })), { key: "summary" }];
}

export function captureError(c: Capture, today: string): string {
  if (!c.text.trim()) return c.kind === "action" ? "Say what has to happen." : "Say what was decided.";
  if (c.kind === "action") {
    if (!c.ownerId) return "Pick an owner: every action needs one person accountable.";
    if (c.due_on && c.due_on < today) return "The due date is in the past.";
  }
  return "";
}

export const needsReason = (outcome: "done" | "late" | "dropped"): boolean => outcome !== "done";
export function outcomeError(outcome: "done" | "late" | "dropped", reason: string): string {
  return needsReason(outcome) && !reason.trim() ? "Say why: a late or dropped action keeps its reason." : "";
}

const STATE: Record<CarriedState, string> = { open: "Open", late: "Late", done: "Done", dropped: "Dropped" };
export const stateLabel = (s: string): string => STATE[s as CarriedState] ?? s;

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;
const HEALTH: Record<string, string> = { off_track: "off track", at_risk: "at risk", on_track: "on track" };
type Fact = Record<string, unknown>;
const num = (v: unknown): number => Number(v);

/** One readable line per fact; the page shows the same facts with their links. */
export function factLine(kind: ItemKind | string, f: Fact): string {
  switch (kind) {
    case "losses": return `${f.label}: ${minutesText(num(f.minutes))} in ${plural(num(f.stops), "stop")}`;
    case "tickets": return `${f.number} ${f.title} (${f.owner}), ${plural(num(f.days_overdue), "day")} overdue`;
    case "book": return `${f.ref} ${f.title}, waiting ${plural(num(f.waiting_days), "day")}`;
    case "projects": return `${f.title}: ${HEALTH[String(f.health)] ?? f.health}.${f.reason ? ` ${f.reason}` : ""}`;
    case "kpis": {
      const gap = f.gap_to_goal == null ? "" : `, ${pointsText(Math.abs(num(f.gap_to_goal))).replace(/^[+−-]/, "")} ${num(f.gap_to_goal) < 0 ? "under" : "over"} the goal of ${num(f.target).toFixed(1)}%`;
      return `${f.label} ${num(f.value).toFixed(1)}%: ${pointsText(num(f.vs_last_points))} vs last week${gap}`;
    }
    case "last_actions": return `${f.text} (${f.owner_name})${f.due_on ? `, due ${f.due_on}` : ""}: ${String(f.state)}`;
    default: return String(f.title ?? f.text ?? "");
  }
}

export function defaultDue(today: string): string {
  return new Date(Date.parse(`${today}T00:00:00Z`) + 7 * 86_400_000).toISOString().slice(0, 10);
}

export function scopeHref(scope: Pick<Scope, "kind" | "ref" | "plantId">, week?: string): string {
  const q: string[] = [];
  if (scope.kind === "department" && scope.plantId) q.push(`plant=${encodeURIComponent(scope.plantId)}`);
  if (week) q.push(`week=${week}`);
  const base = { line: "/lines", department: "/departments", plant: "/plant" }[scope.kind];
  return `${base}/${encodeURIComponent(scope.ref)}/review${q.length ? `?${q.join("&")}` : ""}`;
}
