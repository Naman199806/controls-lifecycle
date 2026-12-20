import type { Overall, SiteStatus } from "./types";

export const SITE_LABEL: Record<SiteStatus, string> = { up: "Up", degraded: "Degraded", down: "Down" };
export const SITE_TONE: Record<SiteStatus, "success" | "info" | "danger"> = { up: "success", degraded: "info", down: "danger" };
export const OVERALL_LABEL: Record<Overall, string> = { ok: "All clear", warn: "Needs a look", bad: "Act now" };

export const ALERT_LABEL: Record<string, string> = {
  site_silent: "Site silent", buffer_high: "Buffer filling", clock_drift: "Clock drift",
  slo_availability_burn: "Errors burning the budget", slo_latency_burn: "Slow requests burning the budget",
};

/** "12 s", "4 min", "3 h", "2 d": how old a value is, for data freshness. null is "no data yet". */
export function age(seconds: number | null): string {
  if (seconds === null) return "no data yet";
  if (seconds < 90) return `${Math.round(seconds)} s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  if (seconds < 129_600) return `${Math.round(seconds / 3600)} h`;
  return `${Math.round(seconds / 86_400)} d`;
}

export const percent = (fraction: number | null, digits = 0) => (fraction === null ? "no data" : `${(fraction * 100).toFixed(digits)}%`);

/** Budget left is 1 when untouched, 0 when spent, negative when overspent: show it as a floor of 0 and say "overspent". */
export function budgetLeft(left: number | null): string {
  if (left === null) return "no traffic yet";
  return left < 0 ? "overspent" : `${Math.round(left * 100)}% left`;
}

export const budgetTone = (left: number | null): "danger" | undefined => (left !== null && left <= 0 ? "danger" : undefined);

export const p95Label = (p95: number | null, over: boolean) => (over ? "over 10 s" : p95 === null ? "no data" : `${Math.round(p95 * 1000)} ms`);

export const clockLabel = (offset: number | null) => (offset === null ? "not measured" : `${offset >= 0 ? "+" : "−"}${Math.abs(offset).toFixed(1)} s`);

/** The one sentence the public status page shows under the word. */
export const PUBLIC_LINE: Record<SiteStatus, string> = {
  up: "Live data is flowing normally.",
  degraded: "Live data is flowing, but something needs attention. We are looking at it.",
  down: "Live data is not arriving. We have been alerted and are looking into it.",
};
