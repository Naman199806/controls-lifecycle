/** Wording around a KPI number: its data status, tooltip, goal and change. All values come from the server; nothing
 *  here computes a KPI (a change is the difference of two values the rules already gave). */
import { definitionOf } from "./definitions";
import { NO_DATA, formatMetric, pointsText, signedMetric } from "./format";

export type MetricStatus = "live" | "partial" | "no_data";
export interface MetricOwner { id: string; name: string }

export const statusOf = (value: number | null | undefined, status?: MetricStatus | null): MetricStatus =>
  value == null ? "no_data" : status ?? "live";

export function statusLabel(status: MetricStatus, coverage?: number | null): string {
  if (status === "no_data") return NO_DATA;
  if (status === "partial") return coverage == null ? "Partial" : `Partial, ${Math.round(coverage)}% coverage`;
  return "Live";
}

/** The tooltip: formula, source, period and data status. */
export function tooltipText(o: { kpi: string; owner?: MetricOwner; period?: string; status: MetricStatus; coverage?: number | null; hint?: string }): string {
  const d = definitionOf(o.kpi);
  return [
    `${d.name}${o.owner ? ` · ${o.owner.name}` : ""}`,
    `Formula: ${d.formula}`,
    `Source: ${d.source}`,
    o.period ? `Period: ${o.period}` : null,
    `Data: ${statusLabel(o.status, o.coverage)}${o.hint ? `. ${o.hint}` : ""}`,
  ].filter(Boolean).join("\n");
}

export interface Change { text: string; tone: "success" | "danger" | "neutral" }

/** Against the last period, good or bad by the definition's direction. Null when there is nothing to compare. */
export function changeOf(kpi: string, value: number | null | undefined, previous: number | null | undefined): Change | null {
  if (value == null || previous == null) return null;
  const d = definitionOf(kpi);
  const diff = value - previous;
  const text = d.unit === "%" ? pointsText(diff) : signedMetric(diff, d.unit);
  const flat = !/^[+−]/.test(text);
  if (flat) return { text: "No change vs last period", tone: "neutral" };
  return { text: `${text} vs last period`, tone: (diff > 0) === (d.direction === "up") ? "success" : "danger" };
}

export const goalLine = (kpi: string, goal: number | null | undefined, unit?: string): string =>
  goal == null ? "No goal set" : `Goal ${formatMetric(goal, unit ?? definitionOf(kpi).unit)}`;
