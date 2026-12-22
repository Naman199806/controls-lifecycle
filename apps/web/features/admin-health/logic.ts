import type { Level, SlowPage } from "./types";

export const LEVEL_LABEL: Record<Level, string> = { ok: "Healthy", warn: "Needs a look", bad: "Act now", unknown: "Not set up" };
export const LEVEL_TONE: Record<Level, "success" | "info" | "danger" | "neutral"> = {
  ok: "success", warn: "info", bad: "danger", unknown: "neutral",
};

/** "3 min ago", "2 h ago", "never": the age of the last contact, from a fixed `now` so it is testable. */
export function ago(iso: string | null, now: number): string {
  if (!iso) return "never";
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129_600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86_400)} d ago`;
}

/** The oldest raw reading held against the company's setting: "12 of 30 days". */
export function oldestLine(r: { raw_days: number | null; oldest_reading: string | null }, now: number): string {
  if (r.raw_days === null) return "not read";
  if (!r.oldest_reading) return "none held";
  return `${Math.max(0, Math.floor((now - Date.parse(r.oldest_reading)) / 86_400_000))} of ${r.raw_days} days`;
}

export const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
export const percent = (rate: number) => `${(rate * 100).toFixed(rate && rate < 0.1 ? 1 : 0)}%`;
export const slowestLine = (s: SlowPage[]) => (s.length ? `${s[0].route} ${seconds(s[0].p95_ms)}` : "No data yet");
