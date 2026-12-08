/** Pure helpers for the line KPI page and dashboard tiles (unit-tested, no React). */
import type { KpiChange, KpiLoss, KpiOee, LineKpis } from "./types";

export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;

export function formatPct(x: number | null | undefined, digits = 1): string {
  return x == null ? "—" : `${(x * 100).toFixed(digits)}%`;
}

export function formatMinutes(m: number | null | undefined): string {
  if (m == null) return "—";
  if (m < 60) return `${Number.isInteger(m) ? m : Number(m.toFixed(1))} min`;
  const h = Math.floor(m / 60);
  const rest = Math.round(m - h * 60);
  return rest ? `${h} h ${rest} min` : `${h} h`;
}

export function formatCount(n: number): string {
  return n.toLocaleString("en-US");
}

export function changeText(c: KpiChange): string {
  if (c.oee_points == null) return "No previous period to compare";
  if (c.direction === "flat") return "No change vs previous period";
  const sign = c.oee_points > 0 ? "+" : "−";
  return `${sign}${Math.abs(c.oee_points).toFixed(1)} pts vs previous period`;
}

export interface ParetoBar { loss: KpiLoss; width: number; cumulative: number }

/** Bar widths relative to the biggest loss (0..1), with the cumulative share for the 80/20 read. */
export function paretoBars(losses: KpiLoss[]): ParetoBar[] {
  const max = losses.reduce((m, l) => Math.max(m, l.minutes), 0);
  return losses.map((loss) => ({ loss, width: max ? loss.minutes / max : 0, cumulative: loss.cumulative_share }));
}

export interface TrendPoint { x: number; y: number | null; day: KpiOee }

/** OEE per day mapped to an SVG box (y = 0 at the top, 100% OEE). A day without counts has y null. */
export function trendPoints(days: KpiOee[], width: number, height: number): TrendPoint[] {
  const step = days.length > 1 ? width / (days.length - 1) : 0;
  return days.map((day, i) => ({
    x: days.length > 1 ? i * step : width / 2,
    y: day.oee == null ? null : height - Math.min(Math.max(day.oee, 0), 1) * height,
    day,
  }));
}

export function dayLabel(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

export function windowText(w: { start: string; end: string }): string {
  const end = new Date(new Date(w.end).getTime() - 1);
  return `${dayLabel(w.start)} – ${dayLabel(end.toISOString())}`;
}

const NO_INPUTS = {
  period_minutes: 0, planned_downtime_minutes: 0, planned_production_minutes: 0, unplanned_downtime_minutes: 0,
  run_minutes: 0, total_count: 0, good_count: 0, scrap_count: 0, ideal_output_minutes: 0, periods: 0,
};

function emptyOee(key: string, label: string): KpiOee {
  return { key, label, availability: null, performance: null, quality: null, oee: null, inputs: NO_INPUTS,
    formula: {}, warnings: ["no production counts in this period"], source: "" };
}

/** What a line with no imported MES data looks like (offline mock for lines other than the demo line). */
export function emptyLineKpis(id: string, name: string, endIso: string, days: number): LineKpis {
  const end = new Date(endIso);
  const start = new Date(end.getTime() - days * 86400000);
  const prev = new Date(start.getTime() - days * 86400000);
  return {
    line: { id, name }, window: { start: start.toISOString(), end: end.toISOString(), days },
    previous_window: { start: prev.toISOString(), end: start.toISOString(), days },
    current: emptyOee("current", "This period"), previous: emptyOee("previous", "Previous period"),
    change: { oee_points: null, availability_points: null, performance_points: null, quality_points: null, direction: "unknown" },
    trend: [], by_shift: [], by_machine: [], pareto_reason: [], pareto_machine: [], top_losses: [], reliability: [],
    planned_downtime_minutes: 0, data: { runs: 0, events: 0 }, source: "",
  };
}

export function fileProblem(f: { name: string; size: number }): string | null {
  const ext = f.name.toLowerCase().split(".").pop() ?? "";
  if (!["csv", "txt", "xlsx"].includes(ext)) return "Choose a .csv or .xlsx export (save legacy .xls files as .xlsx).";
  if (f.size > MAX_UPLOAD_BYTES) return "The file is over 5 MB; export a shorter date range.";
  return null;
}
