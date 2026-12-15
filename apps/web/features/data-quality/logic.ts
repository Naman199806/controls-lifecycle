/** Data quality (brief 214): wording and ordering for trust badges and the data health page. Pure. Times are UTC. */
import type { DataQuality, Finding, KpiKey, SignalHealth, Trust } from "./types";

export const KPI_ORDER: KpiKey[] = ["oee", "availability", "performance", "quality"];
export const KPI_LABEL: Record<KpiKey, string> = { oee: "OEE", availability: "Availability", performance: "Performance", quality: "Quality" };
export const MAX_HOURS = 168;

type Tone = "success" | "accent" | "neutral";
export const TRUST_TONE: Record<Trust["status"], Tone> = { trusted: "success", check: "accent", not_enough_data: "neutral" };
export const TRUST_LABEL: Record<Trust["status"], string> = { trusted: "Trusted", check: "Check this", not_enough_data: "Not enough data" };

/** The hours a KPI period of `days` covers, kept inside what the API reads. */
export const windowHours = (days: number) => Math.max(1, Math.min(MAX_HOURS, Math.round(days * 24)));

export function hhmm(iso: string): string {
  const d = new Date(iso);
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}

export function minutesText(m: number): string {
  if (m < 1) return "under a minute";
  if (m < 90) return `${Math.round(m)} min`;
  const h = m / 60;
  return `${h >= 10 ? Math.round(h) : Math.round(h * 10) / 10} h`;
}

/** "Gap 10:02 to 10:14 UTC (12 min): shown, not filled in". */
export function gapText(g: { start: string; end: string; minutes: number }): string {
  return `Gap ${hhmm(g.start)} to ${hhmm(g.end)} UTC (${minutesText(g.minutes)}): shown, not filled in`;
}

/** One line for the badge's tooltip and screen readers. */
export function trustSummary(t: Trust): string {
  if (t.status === "trusted") return "Trusted: no data problems in this period.";
  const why = t.reasons.length ? t.reasons.join("; ") : "";
  if (t.status === "not_enough_data") return `Not enough data: ${why}`;
  const gaps = t.gaps.map(gapText).join("; ");
  return `Check this (${minutesText(t.minutes_affected)} affected): ${[why, gaps].filter(Boolean).join("; ")}`;
}

export function sinceText(f: Pick<Finding, "since" | "end" | "ongoing" | "minutes">): string {
  if (f.ongoing) return `since ${hhmm(f.since)} UTC, still going on`;
  if (f.end && f.minutes >= 1) return `${hhmm(f.since)} to ${hhmm(f.end)} UTC`;
  return `at ${hhmm(f.since)} UTC`;
}

export function fixText(fix: Finding["fix"]): string | null {
  return fix === "connection" ? "Check the connection" : fix === "mapping" ? "Check the mapping" : null;
}

export const problemsFirst = (items: Finding[]): Finding[] =>
  [...items].sort((a, b) => Number(a.severity !== "problem") - Number(b.severity !== "problem") || Date.parse(b.since) - Date.parse(a.since));

export const signalsWithProblems = (d: DataQuality): SignalHealth[] => d.signals.filter((s) => s.status === "problem");

/** The answer line on top of the page. */
export function answerText(d: DataQuality): { tone: "good" | "bad" | "neutral"; text: string } {
  if (!d.monitored) return { tone: "neutral", text: d.summary };
  const bad = signalsWithProblems(d).length;
  return { tone: bad ? "bad" : "good", text: d.summary };
}

export function affectedText(t: Trust, hours: number): string {
  return t.minutes_affected > 0 ? `${minutesText(t.minutes_affected)} of the last ${hours} h` : "none";
}
