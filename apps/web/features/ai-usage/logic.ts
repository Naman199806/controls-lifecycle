/** Pure helpers for the AI usage page (brief 130). Every number comes from the server; these only format it. */
import type { BudgetState } from "./types";

export function usd(x: number | null | undefined): string {
  if (x == null) return "—";
  if (x === 0) return "$0.00";
  return x < 0.01 ? "<$0.01" : `$${x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function pct(x: number | null | undefined): string {
  return x == null ? "—" : `${Math.round(x * 100)}%`;
}

/** 850 -> "850 ms", 4200 -> "4.2 s". */
export function ms(x: number | null | undefined): string {
  if (x == null) return "—";
  return x < 1000 ? `${x} ms` : `${(x / 1000).toFixed(1)} s`;
}

export function monthLabel(month: string): string {
  const d = new Date(`${month}-01T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? month : d.toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
}

/** Feature keys are snake_case ("fault_trace"); show them as words. */
export function featureLabel(feature: string): string {
  const s = feature.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export const BUDGET_LABEL: Record<BudgetState, string> = {
  unlimited: "No cap",
  ok: "Within budget",
  warn: "Near the cap",
  exhausted: "Budget used up",
};

export const BUDGET_TONE: Record<BudgetState, "neutral" | "success" | "accent" | "danger"> = {
  unlimited: "neutral",
  ok: "success",
  warn: "accent",
  exhausted: "danger",
};

/** Bar width in percent, clamped; no cap means an empty bar. */
export function barWidth(p: number | null | undefined): number {
  return p == null ? 0 : Math.max(0, Math.min(100, Math.round(p)));
}

/** Parses the cap field: a non-negative number of dollars, or null when it is not one. */
export function parseCap(input: string): number | null {
  const t = input.trim().replace(/^\$/, "").replace(/,/g, "");
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null;
  const n = Number(t);
  return n <= 10_000_000 ? n : null;
}
