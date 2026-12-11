/** Pure helpers for the KPI check page (brief 161): formatting, the answer sentence, scatter geometry. */
import type { KpiCheck, KpiCheckShift, KpiCheckTile, KpiCheckValue, KpiName } from "./types";

export const KPI_ORDER: KpiName[] = ["oee", "availability", "performance", "quality"];
export const KPI_LABEL: Record<KpiName, string> = { oee: "OEE", availability: "Availability", performance: "Performance", quality: "Quality" };

export function pct(x: number | null | undefined, digits = 1): string {
  return x == null ? "—" : `${(x * 100).toFixed(digits)}%`;
}

export function points(x: number | null | undefined): string {
  if (x == null) return "—";
  const r = Math.round(x * 10) / 10;
  return `${r > 0 ? "+" : ""}${r.toFixed(1)} pts`;
}

export function value(shift: KpiCheckShift, kpi: KpiName): KpiCheckValue | undefined {
  return shift.values.find((v) => v.kpi === kpi);
}

export function tile(check: KpiCheck, kpi: KpiName): KpiCheckTile | undefined {
  return check.tiles.find((t) => t.kpi === kpi);
}

/** "52 of 62 shifts within 2 points" or "No plant values to compare". */
export function tileText(t: KpiCheckTile | undefined, tolerance: number): string {
  if (!t || t.compared === 0) return "No plant values to compare";
  return `${t.within} of ${t.compared} shifts within ${tolerance} points`;
}

/** The page's answer, in one sentence, about the chosen KPI. */
export function answerText(check: KpiCheck, kpi: KpiName): string {
  if (check.shifts.length === 0) return "No production counts for this line in this range yet.";
  if (!check.has_plant_values) {
    return `This import has no plant-reported KPIs: showing Racklore's ${KPI_LABEL[kpi]} for ${check.shifts.length} shifts with formulas only.`;
  }
  const t = tile(check, kpi);
  if (!t || t.compared === 0) return `The plant did not report ${KPI_LABEL[kpi]} for these shifts.`;
  const share = Math.round(((t.share_within ?? 0) * 100));
  return `Racklore's ${KPI_LABEL[kpi]} is within ${check.tolerance_points} points of the plant's own number on ${t.within} of ${t.compared} shifts (${share}%).`;
}

export type AnswerTone = "good" | "warn" | "bad" | "neutral";
export function answerTone(check: KpiCheck, kpi: KpiName): AnswerTone {
  const t = tile(check, kpi);
  if (!check.has_plant_values || !t || t.compared === 0) return "neutral";
  const s = t.share_within ?? 0;
  return s >= 0.95 ? "good" : s >= 0.8 ? "warn" : "bad";
}

export interface ScatterPoint { key: string; label: string; x: number; y: number; miss: boolean; plant: number; racklore: number; warned: boolean }
export interface ScatterGeometry {
  lo: number; hi: number;
  points: ScatterPoint[];
  /** Points whose plant or Racklore value is missing: listed, not drawn. */
  skipped: number;
}

/** Points of plant (x) vs Racklore (y) for one KPI, on a square axis from lo to hi (0..1 values, padded to 5%). */
export function scatter(shifts: KpiCheckShift[], kpi: KpiName): ScatterGeometry {
  const pts: ScatterPoint[] = [];
  let skipped = 0;
  for (const s of shifts) {
    const v = value(s, kpi);
    if (!v || v.plant == null || v.racklore == null) { skipped += 1; continue; }
    pts.push({ key: s.key, label: s.label, x: v.plant, y: v.racklore, plant: v.plant, racklore: v.racklore,
      miss: v.within_tolerance === false, warned: s.coverage_warning != null });
  }
  if (!pts.length) return { lo: 0, hi: 1, points: [], skipped };
  const all = pts.flatMap((p) => [p.x, p.y]);
  const lo = Math.max(0, Math.floor(Math.min(...all) * 20) / 20 - 0.05);
  const hi = Math.ceil(Math.max(...all) * 20) / 20 + 0.0;
  return { lo, hi: Math.max(hi, lo + 0.1), points: pts, skipped };
}

/** Rows to show: misses first when asked, else in time order. */
export function sortedShifts(shifts: KpiCheckShift[], kpi: KpiName, missesFirst: boolean): KpiCheckShift[] {
  const out = [...shifts];
  if (missesFirst) {
    const d = (s: KpiCheckShift) => Math.abs(value(s, kpi)?.difference_points ?? 0);
    const m = (s: KpiCheckShift) => (value(s, kpi)?.within_tolerance === false ? 1 : 0);
    out.sort((a, b) => m(b) - m(a) || d(b) - d(a) || a.start.localeCompare(b.start));
  }
  return out;
}

export function basisText(basis: KpiCheck["ideal_cycle_basis"]): string {
  switch (basis) {
    case "derived": return "Ideal cycle derived from the plant's own run time";
    case "rated": return "Ideal cycle from the rated speed";
    case "mixed": return "Ideal cycle: rated on some shifts, derived on others";
    default: return "Ideal cycle source not given in the import";
  }
}

export function minutes(x: number): string {
  return `${Math.round(x * 10) / 10} min`;
}
