/** Pure helpers for the line KPI page and dashboard tiles (unit-tested, no React). */
import { pointsText } from "../metric-source/format";
import type { KpiChange, KpiOee, LineKpis } from "./types";

export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;

export function formatCount(n: number): string {
  return n.toLocaleString("en-US");
}

export function changeText(c: KpiChange): string {
  if (c.oee_points == null) return "No previous period to compare";
  if (c.direction === "flat") return "No change vs previous period";
  return `${pointsText(c.oee_points)} vs previous period`;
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

/** Words for a period with no rows. The line may well have older data, so never say it has none. */
export function emptyKpiText(w: { start: string; end: string; days: number }): { title: string; body: string } {
  const older = w.days < 90 ? " If your export is older than that, pick a longer period above." : "";
  return {
    title: `No MES data in the last ${w.days} days`,
    body: `Import a downtime log and production counts per shift from your MES or line logs below. OEE, top losses and MTBF / MTTR appear here once rows match this line's machines.${older}`,
  };
}
