/** Display helpers for pilot focus (brief 141). Formatting only: every number comes from the server's fixed rule. */
import type { FocusNumber, FocusSetting } from "./types";

const DASH = "—";

function trim(v: number): string {
  const r = Math.round(v * 10) / 10;
  return Number.isInteger(r) ? r.toLocaleString("en-US") : r.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

/** "212 min", "3.5 stops", "1 stop", or a dash when there is no value (no closed stop for MTTR). */
export function formatValue(value: number | null, unit: string): string {
  if (value == null || !Number.isFinite(value)) return DASH;
  if (unit === "minutes") return `${trim(value)} min`;
  if (unit === "stops") return `${trim(value)} ${value === 1 ? "stop" : "stops"}`;
  return `${trim(value)} ${unit}`;
}

/** "174.4 min less than the baseline week", "1 stop more ...", "Same as the baseline week", "No baseline yet". */
export function changeLabel(n: FocusNumber, base = "baseline week"): string {
  if (n.baseline_week == null || n.this_week == null || n.change == null) return "No baseline to compare yet";
  if (n.change === 0) return `Same as the ${base}`;
  const amount = formatValue(Math.abs(n.change), n.unit);
  return `${amount} ${n.change < 0 ? "less" : "more"} than the ${base}`;
}

export type Tone = "success" | "danger" | "neutral";

/** Lower is better for all three numbers. */
export function changeTone(n: FocusNumber): Tone {
  if (n.better == null) return "neutral";
  return n.better ? "success" : "danger";
}

/** Percent change against the baseline, rounded: -45 for 45% lower. Null without a baseline above zero. */
export function percentChange(n: FocusNumber): number | null {
  if (n.this_week == null || n.baseline_week == null || n.baseline_week <= 0) return null;
  return Math.round(((n.this_week - n.baseline_week) / n.baseline_week) * 100);
}

/** What the settings card says about where the current value came from. */
export function sourceLabel(s: Pick<FocusSetting, "enabled" | "source" | "pilot_line_name">): string {
  if (s.source === "admin") return s.enabled ? "On, chosen by an owner or admin" : "Off, chosen by an owner or admin";
  if (s.source === "pilot") return `On because your company is in a pilot${s.pilot_line_name ? ` on ${s.pilot_line_name}` : ""}`;
  return "Off: your company has no pilot running";
}

export const SEVERITY_LABEL: Record<number, string> = { 1: "Line down", 2: "Machine down", 3: "Degraded", 4: "Minor" };

export function severityLabel(sev: number): string {
  return SEVERITY_LABEL[sev] ?? `Severity ${sev}`;
}

/** "Dec 3" (UTC) from an ISO date or timestamp. */
export function dayLabel(iso: string): string {
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

/** A 7-day window is "this week"; anything else (the pilot against its baseline) is named by its dates. */
export const isWeek = (w: { days: number }) => w.days === 7;

/** "Dec 3 – Dec 9" for a window. */
export function windowLabel(w: { since: string; until: string }): string {
  return `${dayLabel(w.since)} – ${dayLabel(w.until)}`;
}
