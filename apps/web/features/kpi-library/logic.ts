/** Display rules of the KPI library. A number is shown only when the server computed one; there is no fallback value. */
import type { CustomIn, DataStatus, KpiDef } from "./types";

export const STATUS_LABEL: Record<DataStatus, string> = { live: "Live", partial: "Partial", no_data: "No data yet" };

export function statusText(status: DataStatus, coveragePct: number): string {
  return status === "partial" ? `Partial, ${Math.round(coveragePct)}% coverage` : STATUS_LABEL[status];
}

export function formatValue(value: number | null, unit: string): string {
  if (value === null) return "No data yet";
  const n = value.toLocaleString("en-US", { maximumFractionDigits: Math.abs(value) >= 100 ? 0 : 2 });
  if (!unit || unit === "cost") return n;
  return unit === "%" ? `${n}%` : `${n} ${unit}`;
}

/** "2 live, 1 partial, 3 no data yet" across the owners of one KPI. */
export function countsText(c: KpiDef["counts"]): string {
  const got = (["live", "partial", "no_data"] as const).filter((k) => (c?.[k] ?? 0) > 0).map((k) => `${c![k]} ${STATUS_LABEL[k].toLowerCase()}`);
  return got.length ? got.join(", ") : "No data yet";
}

export const goodText = (direction: "up" | "down"): string => (direction === "up" ? "Higher is better" : "Lower is better");

/** What still stops a custom KPI from being saved or previewed (the server checks again). */
export function customProblem(c: CustomIn): string | null {
  if (!c.name.trim()) return "Give the KPI a name.";
  if (c.definition.trim().length < 10) return "Write what this KPI means (at least 10 characters).";
  const need = c.op === "ratio" ? 2 : 1;
  const picked = c.measures.filter(Boolean).length;
  if (c.op === "sum" ? picked < 1 : picked !== need) return need === 2 ? "Pick two measures." : "Pick a measure.";
  return null;
}
