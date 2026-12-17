/** The one way a KPI number is written, by the unit of its 224 definition. No imports, so any logic file can use it.
 *  Formatting only: nothing here computes a KPI.
 *  - %, h, weeks and per-hour rates: one decimal below 10, whole above;
 *  - minutes and counts: whole (stops keep one decimal when the number is a weekly average);
 *  - cost: whole dollars; $/min: cents below 10, whole above;
 *  - no unit (Cpk, Ppk): two decimals. */
export const NO_DATA = "No data yet";

const COUNT_UNITS = new Set(["min", "stops", "ppm", "faults", "holds", "complaints", "changes", "open items"]);
const SMALL_DECIMAL_UNITS = new Set(["%", "h", "weeks", "units/h", "alarms/h"]);

/** 0..1 (rules.kpi) to percent (the KPI library), without float noise such as 9.499999999999998. */
export const fromRatio = (ratio: number | null | undefined): number | null =>
  ratio == null ? null : Math.round(ratio * 1e8) / 1e6;

function fixed(value: number, decimals: number): string {
  const f = 10 ** decimals;
  const rounded = Math.round(Math.round(value * f * 1e6) / 1e6) / f;
  return (Object.is(rounded, -0) ? 0 : rounded).toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

const smallDecimal = (v: number) => fixed(v, Math.abs(Math.round(v * 10) / 10) < 10 ? 1 : 0);

export function formatMetric(value: number | null | undefined, unit: string): string {
  if (value == null || !Number.isFinite(value)) return NO_DATA;
  if (unit === "minutes") unit = "min";
  if (unit === "cost") return `${value < 0 ? "-" : ""}$${fixed(Math.abs(value), 0)}`;
  if (unit === "$/min") return `$${Math.abs(value) < 10 ? fixed(value, 2) : fixed(value, 0)}/min`;
  if (unit === "%") return `${smallDecimal(value)}%`;
  if (unit === "stops") {
    const tenths = Math.round(value * 10) / 10;
    return `${fixed(value, Number.isInteger(tenths) ? 0 : 1)} ${tenths === 1 ? "stop" : "stops"}`;
  }
  if (COUNT_UNITS.has(unit)) return `${fixed(value, 0)} ${unit}`;
  if (SMALL_DECIMAL_UNITS.has(unit)) return `${smallDecimal(value)} ${unit}`;
  const n = value.toLocaleString("en-US", { maximumFractionDigits: 2 });
  return unit ? `${n} ${unit}` : n;
}

/** A 0..1 ratio as the % string. */
export const ratioText = (ratio: number | null | undefined): string => formatMetric(fromRatio(ratio), "%");
export const minutesText = (minutes: number | null | undefined): string => formatMetric(minutes, "min");
export const costText = (cost: number | null | undefined): string => formatMetric(cost, "cost");

/** "+12 min", "−5 min", "0 min": a change, with a real minus sign. */
export function signedMetric(value: number, unit: string): string {
  const text = formatMetric(Math.abs(value), unit);
  if (/^\$?0(\.0+)?(%| |$)/.test(text)) return text;
  return `${value > 0 ? "+" : "−"}${text}`;
}

/** A change between two percentages, in points: "+1.2 pts". */
export const pointsText = (points: number): string => signedMetric(points, "%").replace("%", " pts");
