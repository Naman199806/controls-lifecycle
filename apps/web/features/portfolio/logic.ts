/** Display rules and filters of the portfolio (brief 301). Pure; unit-tested. The comparison itself is the API's. */
import type { Filters, Freshness, Portfolio, PortfolioLine, PortfolioPlant } from "./types";

export const DEFAULT_FILTERS: Filters = { weeks: 13, plant: null, show: "all" };
export const FRESHNESS_LABEL: Record<Freshness, string> = { fresh: "Fresh", stale: "Stale", none: "No data" };
export const FOOTER = "Lines and plants are compared, never people.";

/** Read the filters out of an address; anything unknown falls back to the default, so a bad link still opens. */
export function parseFilters(query: { get(name: string): string | null }): Filters {
  const weeks = query.get("weeks") === "4" ? 4 : 13;
  const show = query.get("show") === "compared" ? "compared" : "all";
  const plant = query.get("plant");
  return { weeks, plant: plant ? plant : null, show };
}

/** The query string for a set of filters; defaults are left out so the plain address stays plain. */
export function filtersQuery(f: Filters, over: Partial<Filters> = {}): string {
  const x = { ...f, ...over };
  const parts = [x.weeks !== DEFAULT_FILTERS.weeks ? `weeks=${x.weeks}` : "", x.plant ? `plant=${encodeURIComponent(x.plant)}` : "",
    x.show !== DEFAULT_FILTERS.show ? `show=${x.show}` : ""].filter(Boolean);
  return parts.join("&");
}

export const portfolioHref = (f: Filters, over: Partial<Filters> = {}) => {
  const q = filtersQuery(f, over);
  return q ? `/company/portfolio?${q}` : "/company/portfolio";
};

/** The rows the filters keep. The API always sends everything; ranking is never recomputed here. */
export function visibleLines(data: Portfolio, f: Filters): PortfolioLine[] {
  return data.lines.filter((l) => (!f.plant || l.plant_id === f.plant) && (f.show === "all" || l.comparable));
}
export function visiblePlants(data: Portfolio, f: Filters): PortfolioPlant[] {
  return data.plants.filter((p) => (!f.plant || p.plant_id === f.plant) && (f.show === "all" || p.rank != null));
}

export const rankText = (rank: number | null) => (rank == null ? "Not ranked" : `#${rank}`);

/** "+3.2 pts" / "−1.0 pts" with a real minus sign; empty when there is nothing to compare. */
export function changeText(points: number | null): string {
  if (points == null) return "No change to show";
  if (points === 0) return "0.0 pts";
  return `${points > 0 ? "+" : "\u2212"}${Math.abs(points).toFixed(1)} pts`;
}

/** Why a row is not ranked, as one line; empty when it is. */
export const markText = (marks: { reason: string }[]) => marks.map((m) => m.reason).join("; ");

const cell = (v: unknown) => {
  let t = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(t)) t = `'${t}`;                     // a name must not run as a spreadsheet formula
  return `"${t.replace(/"/g, '""')}"`;
};

/** The same CSV the API sends, for the offline sample. */
export function toCsv(data: Portfolio): string {
  const head = ["Plant", "Line", "Rank", "Compared", "Why not compared", "OEE %", `Change over ${data.weeks} weeks (points)`, "Top loss",
    "Top loss minutes", "Open critical", "Data", "Last data (UTC)", "KPI definition", "Sample data"];
  const rows = data.lines.map((x) => [x.plant_name, x.line_name, x.rank, x.comparable ? "yes" : "no", markText(x.marks),
    x.oee == null ? "" : (x.oee * 100).toFixed(1), x.change_points, x.top_loss?.label ?? "", x.top_loss?.minutes ?? "", x.critical_open,
    x.freshness, x.last_data_at ? x.last_data_at.slice(0, 16).replace("T", " ") : "", x.definition_id, x.sample ? "yes" : "no"]);
  return [head, ...rows].map((r) => r.map(cell).join(",")).join("\r\n") + "\r\n";
}
