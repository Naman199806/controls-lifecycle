/** Pure helpers for the live KPI panel, the floor strip and the phone (unit-tested in kpi-logic.test.ts). No I/O. */
import type { ActNow, LiveKpis, Thresholds } from "./kpi-types";

export const KPI_REFRESH_MS = 10_000;
/** Numbers older than three refreshes are shown as old, never as current. */
export const STALE_FACTOR = 3;

export function ageSeconds(asOf: string, nowMs: number): number {
  return Math.max(0, Math.round((nowMs - Date.parse(asOf)) / 1000));
}
export function isOld(k: Pick<LiveKpis, "as_of" | "refresh_seconds" | "closed">, nowMs: number): boolean {
  return !k.closed && ageSeconds(k.as_of, nowMs) > k.refresh_seconds * STALE_FACTOR;
}
export function freshnessText(k: Pick<LiveKpis, "as_of" | "refresh_seconds" | "closed">, nowMs: number): string {
  if (k.closed) return "Shift closed: these are the end-of-shift numbers";
  const s = ageSeconds(k.as_of, nowMs);
  if (isOld(k, nowMs)) return `Numbers are ${s} s old: waiting for new data`;
  return `Live, updated every ${k.refresh_seconds} s`;
}

/** Ratio (0..1) to the percent the metric components take; null stays null. */
export const toPercent = (r: number | null): number | null => (r == null ? null : r * 100);

export function ticketHref(t: ActNow["ticket"]): string {
  const q = new URLSearchParams();
  if (t.machine_id) q.set("machine", t.machine_id);
  q.set("title", t.title);
  if (t.fault_code) q.set("fault", t.fault_code);
  q.set("line", t.line_id);
  return `/tickets/new?${q.toString()}`;
}

export function crewText(crew: string[]): string {
  if (!crew.length) return "Nobody is clocked on for this shift";
  return crew.length <= 3 ? crew.join(", ") : `${crew.slice(0, 3).join(", ")} and ${crew.length - 3} more`;
}

export function lastFixText(f: ActNow["last_fix"]): string {
  if (!f) return "No past fix on record for this fault";
  const mins = f.minutes != null ? `, ${f.minutes} min` : "";
  return `${f.what} (${f.fixed_by}${mins})`;
}

export function validateThresholds(t: Thresholds): string | null {
  if (!Number.isFinite(t.default_stop_minutes) || t.default_stop_minutes < 1 || t.default_stop_minutes > 1440) return "Stopped-for minutes must be between 1 and 1440.";
  if (!Number.isFinite(t.behind_plan_pct) || t.behind_plan_pct < 1 || t.behind_plan_pct > 100) return "Behind-plan percent must be between 1 and 100.";
  if (!Number.isInteger(t.min_history) || t.min_history < 2 || t.min_history > 20) return "Past fixes needed must be between 2 and 20.";
  return null;
}

/** Plain words for the data-health item (rules.live_kpi.reconcile_counts) and for "no counter mapped". */
export function reconcileText(r: LiveKpis["reconciliation"]): string {
  if (!r.checked) return "No PLC shift counter is mapped, so the count is not cross-checked.";
  if (r.ok) return `Count matches the PLC's own shift counter (${r.difference_pct?.toFixed(2) ?? "0"}% apart).`;
  return r.health_item?.detail ?? "Count differs from the PLC's shift counter by more than 1%.";
}

// ---- phone push: opt-in, quiet hours (258) ---------------------------------------------------------------------

export interface PushPrefs { enabled: boolean; quiet_start: string | null; quiet_end: string | null; utc_offset_minutes: number }
export const DEFAULT_PUSH: PushPrefs = { enabled: false, quiet_start: "22:00", quiet_end: "06:00", utc_offset_minutes: 0 };

const toMin = (hhmm: string) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; };

/** Is `now` inside the person's quiet hours (a window that ends before it starts runs across midnight)? */
export function inQuietHours(p: Pick<PushPrefs, "quiet_start" | "quiet_end" | "utc_offset_minutes">, now: Date): boolean {
  if (!p.quiet_start || !p.quiet_end) return false;
  const local = (((Math.floor(now.getTime() / 60_000) + p.utc_offset_minutes) % 1440) + 1440) % 1440;
  const a = toMin(p.quiet_start), b = toMin(p.quiet_end);
  if (a === b) return false;
  return a < b ? local >= a && local < b : local >= a || local < b;
}

/** Push only when the owner opted in, it is outside quiet hours, and this stop has not been pushed yet. */
export function shouldPush(card: ActNow | null, p: PushPrefs, now: Date, alreadyPushed: ReadonlySet<string>): boolean {
  if (!card || !p.enabled) return false;
  if (inQuietHours(p, now)) return false;
  return !alreadyPushed.has(cardKey(card));
}
export const cardKey = (c: ActNow): string => `${c.kind}:${c.machine_id ?? "line"}`;

export function validatePushPrefs(p: PushPrefs): string | null {
  if ((p.quiet_start == null) !== (p.quiet_end == null)) return "Set both quiet hours times, or neither.";
  for (const t of [p.quiet_start, p.quiet_end]) if (t != null && !/^([01]\d|2[0-3]):[0-5]\d$/.test(t)) return "Quiet hours are HH:MM, 24 hour.";
  return null;
}
