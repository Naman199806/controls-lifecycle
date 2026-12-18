/** "Explain this number" (brief 262). Everything here is deterministic arithmetic on values the server's rules already
 *  gave: nothing is estimated and no model is involved. Pure, so it is unit-tested with synthetic data. */
import { definitionOf } from "./definitions";
import { formatMetric } from "./format";

export interface Contributor { label: string; minutes: number; sharePct: number }
export interface Contributions { top: Contributor[]; otherMinutes: number; totalMinutes: number }
export interface Input { label: string; value: string }
export interface Reading { kpi: string; ownerId: string; value: number; period: string; scope?: string; page?: string }
export interface Disagreement { other: Reading; why: string }

const r1 = (x: number) => Math.round(x * 10) / 10;

/** The biggest `n` losses by minutes, with their share of all minutes. Same label twice adds up; ties go by label so
 *  the order never flips between renders. Null when there are no minutes to share out. */
export function contributions(items: { label: string; minutes: number }[], n = 3): Contributions | null {
  const sums = new Map<string, number>();
  for (const i of items) if (Number.isFinite(i.minutes) && i.minutes > 0) sums.set(i.label, (sums.get(i.label) ?? 0) + i.minutes);
  const all = [...sums].map(([label, minutes]) => ({ label, minutes })).sort((a, b) => b.minutes - a.minutes || a.label.localeCompare(b.label));
  const total = all.reduce((s, c) => s + c.minutes, 0);
  if (!total) return null;
  const top = all.slice(0, n).map((c) => ({ ...c, sharePct: r1((100 * c.minutes) / total) }));
  return { top, otherMinutes: r1(total - top.reduce((s, c) => s + c.minutes, 0)), totalMinutes: r1(total) };
}

const INPUT_NAMES: Record<string, string> = {
  unplanned_downtime_minutes: "Unplanned downtime (min)", planned_downtime_minutes: "Planned downtime (min)",
  run_minutes: "Run time (min)", planned_production_minutes: "Planned production time (min)", ideal_output_minutes: "Ideal output time (min)",
  good_count: "Good count", total_count: "Total count", scrap_count: "Scrap count",
};
const INPUTS_OF: Record<string, string[]> = {
  downtime_minutes: ["unplanned_downtime_minutes"], availability: ["run_minutes", "planned_production_minutes"],
  performance: ["ideal_output_minutes", "run_minutes"], quality: ["good_count", "total_count"], quality_rate: ["good_count", "total_count"],
  scrap_pct: ["scrap_count", "total_count"],
  oee: ["run_minutes", "planned_production_minutes", "ideal_output_minutes", "good_count", "total_count"],
};

/** The inputs of a KPI from the server's input totals ({run_minutes: 1980, ...}). Empty when this KPI has none to show. */
export function inputsFromTotals(kpi: string, totals: Record<string, number> | null | undefined): Input[] {
  if (!totals) return [];
  return (INPUTS_OF[kpi] ?? []).filter((k) => totals[k] != null).map((k) => ({ label: INPUT_NAMES[k] ?? k, value: formatMetric(totals[k], "") }));
}

/** The library's inputs line ("run minutes 1980, planned production minutes 2400") as label/value pairs. A part that
 *  does not look like "words number" stays as it is, with no value. */
export function parseInputs(line: string | null | undefined): Input[] {
  return (line ?? "").split(",").map((p) => p.trim()).filter(Boolean).map((p) => {
    const m = /^(.*?)\s+(-?\d[\d.,]*)$/.exec(p);
    return m ? { label: m[1].replace(/^./, (c) => c.toUpperCase()), value: m[2] } : { label: p, value: "" };
  });
}

/** Weeks for the trend: oldest first, at most `n`, missing values kept as gaps. */
export function lastNWeeks(series: { period_start: string; value: number | null }[], n = 8): (number | null)[] {
  return [...series].sort((a, b) => a.period_start.localeCompare(b.period_start)).slice(-n).map((w) => w.value);
}

/** The latest ISO time among signals, or null: how fresh the data behind a line's numbers is. */
export function latestSeen(times: (string | null | undefined)[]): string | null {
  const ok = times.filter((t): t is string => !!t && !Number.isNaN(Date.parse(t)));
  return ok.length ? ok.reduce((a, b) => (Date.parse(a) >= Date.parse(b) ? a : b)) : null;
}

export function freshnessText(lastSeen: string | null, now: number): string {
  if (!lastSeen) return "No signal seen yet";
  const min = Math.max(0, Math.round((now - Date.parse(lastSeen)) / 60000));
  if (min < 2) return "Updated just now";
  if (min < 90) return `Updated ${min} min ago`;
  if (min < 48 * 60) return `Updated ${Math.round(min / 60)} h ago`;
  return `Updated ${Math.round(min / 1440)} days ago`;
}

/** Other readings of the same KPI for the same owner whose written value differs from this one, each with the reason:
 *  a different period, a different scope, or (same period and scope) a different source or time of reading. */
export function disagreements(current: Reading, seen: Reading[]): Disagreement[] {
  const unit = definitionOf(current.kpi).unit;
  const mine = formatMetric(current.value, unit);
  const out: Disagreement[] = [];
  const keys = new Set<string>();
  for (const o of seen) {
    if (o.kpi !== current.kpi || o.ownerId !== current.ownerId || formatMetric(o.value, unit) === mine) continue;
    const key = `${o.period}|${o.scope ?? ""}|${formatMetric(o.value, unit)}`;
    if (keys.has(key)) continue;
    keys.add(key);
    const why = o.period !== current.period ? `Different period: ${o.period}, not ${current.period}.`
      : (o.scope ?? "") !== (current.scope ?? "") ? `Different scope: ${o.scope || "whole line"}, not ${current.scope || "whole line"}.`
      : "Same period and scope, read from a different source or at a different time.";
    out.push({ other: o, why });
  }
  return out.slice(0, 4);
}

export interface Explanation {
  kpi: string; value: number | null | undefined; owner?: string; period?: string; unit?: string; status: string;
  inputs: Input[]; contributions: Contributions | null; trend: (number | null)[]; freshness?: string; disagreements: Disagreement[];
}

/** The explanation as plain text for an email, in the same order as the popover. */
export function explanationText(e: Explanation): string {
  const d = definitionOf(e.kpi);
  const u = e.unit ?? d.unit;
  const lines = [
    `${d.name}${e.owner ? `, ${e.owner}` : ""}${e.period ? `, ${e.period}` : ""}: ${formatMetric(e.value, u)}`,
    `Formula: ${d.formula}`,
    `Definition source: ${d.source}`,
  ];
  if (e.inputs.length) lines.push("Inputs:", ...e.inputs.map((i) => `- ${i.label}${i.value ? `: ${i.value}` : ""}`));
  lines.push(`Data: ${e.status}${e.freshness ? `. ${e.freshness}` : ""}`);
  const t = e.trend.filter((v) => v != null);
  if (t.length > 1) lines.push(`Last ${e.trend.length} weeks: ${e.trend.map((v) => formatMetric(v, u)).join(", ")}`);
  if (e.contributions) {
    lines.push("What moved it (minutes):", ...e.contributions.top.map((c, i) => `${i + 1}. ${c.label}: ${formatMetric(c.minutes, "min")} (${c.sharePct}%)`));
    if (e.contributions.otherMinutes > 0) lines.push(`Everything else: ${formatMetric(e.contributions.otherMinutes, "min")}`);
  }
  for (const x of e.disagreements) lines.push(`Also shown elsewhere: ${formatMetric(x.other.value, u)} (${x.other.period}${x.other.scope ? `, ${x.other.scope}` : ""}). ${x.why}`);
  return lines.join("\n");
}
