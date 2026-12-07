/** Pure helpers for the spares screen (unit-tested). Quantities come from the API's rule; nothing here decides them. */
import type {
  LifecycleFilter, PriorityFilter, SpareFilters, SparePriority, SpareRecommendation, SparesRecommendations,
} from "./types";

export const PRIORITY_LABEL: Record<SparePriority, string> = {
  critical: "Critical", high: "High", medium: "Medium", low: "Low", covered: "Covered",
};

export const PRIORITY_TONE: Record<SparePriority, "danger" | "accent" | "info" | "neutral" | "success"> = {
  critical: "danger", high: "accent", medium: "info", low: "neutral", covered: "success",
};

export const PRIORITY_FILTERS: { value: PriorityFilter; label: string }[] = [
  { value: "all", label: "All parts" },
  { value: "short", label: "Needs buying" },
  { value: "critical", label: "Critical" },
  { value: "high", label: "High" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
  { value: "covered", label: "Covered" },
];

export const LIFECYCLE_FILTERS: { value: LifecycleFilter; label: string }[] = [
  { value: "all", label: "Any lifecycle status" },
  { value: "at_risk", label: "End of life or Discontinued" },
  { value: "discontinued", label: "Discontinued" },
  { value: "end_of_life", label: "End of life" },
  { value: "active_mature", label: "Active mature" },
  { value: "active", label: "Active" },
  { value: "unknown", label: "Unknown" },
];

export const DEFAULT_FILTERS: SpareFilters = { priority: "all", lifecycle: "all", query: "" };

export function matchesFilters(r: SpareRecommendation, f: SpareFilters): boolean {
  if (f.priority === "short" ? r.shortfall <= 0 : f.priority !== "all" && r.priority !== f.priority) return false;
  if (f.lifecycle === "at_risk") {
    if (r.lifecycle_status !== "end_of_life" && r.lifecycle_status !== "discontinued") return false;
  } else if (f.lifecycle !== "all" && r.lifecycle_status !== f.lifecycle) return false;
  const q = f.query.trim().toLowerCase();
  if (q) {
    const hay = `${r.catalog_number} ${r.base_catalog_number} ${r.description ?? ""} ${r.vendor}`.toLowerCase();
    const compact = (s: string) => s.replace(/[\s/-]/g, "");
    if (!hay.includes(q) && !compact(hay).includes(compact(q))) return false;
  }
  return true;
}

/** Keeps the API order (most urgent first). */
export function applyFilters(items: SpareRecommendation[], f: SpareFilters): SpareRecommendation[] {
  return items.filter((r) => matchesFilters(r, f));
}

export function isFiltered(f: SpareFilters): boolean {
  return f.priority !== "all" || f.lifecycle !== "all" || f.query.trim() !== "";
}

export interface SpareCounts { toBuy: number; unitsShort: number; critical: number; discontinued: number; endOfLife: number }

export function countSpares(items: SpareRecommendation[]): SpareCounts {
  return {
    toBuy: items.filter((r) => r.shortfall > 0).length,
    unitsShort: items.reduce((n, r) => n + r.shortfall, 0),
    critical: items.filter((r) => r.priority === "critical").length,
    discontinued: items.filter((r) => r.lifecycle_status === "discontinued").length,
    endOfLife: items.filter((r) => r.lifecycle_status === "end_of_life").length,
  };
}

/** Where a Discontinued part's replacement is judged: the device's migration plan tab. */
export function migrationHref(r: Pick<SpareRecommendation, "migration_device_id">): string | null {
  return r.migration_device_id ? `/devices/${encodeURIComponent(r.migration_device_id)}?tab=migration` : null;
}

/** Splits "text (source: x)" so the UI can show the citation apart from the reason. */
export function splitReason(reason: string): { text: string; source: string | null } {
  const m = /^(.*?)\s*\(source: (.*)\)\s*$/.exec(reason);
  return m ? { text: m[1], source: m[2] } : { text: reason, source: null };
}

export function isUrl(s: string): boolean {
  return /^https?:\/\//i.test(s);
}

/** Splits a citation into URL and non-URL parts, so URLs can be linked. */
export function sourceParts(source: string): { text: string; url: boolean }[] {
  return source.split(/(https?:\/\/[^\s;)]+)/i).filter(Boolean).map((t) => ({ text: t, url: isUrl(t) }));
}

// ---- CSV (same columns as GET /plants/{id}/spares/recommendations.csv) ----

const COLS: [string, (r: SpareRecommendation, d: SparesRecommendations) => unknown][] = [
  ["priority", (r) => r.priority],
  ["catalog_number", (r) => r.catalog_number],
  ["vendor", (r) => r.vendor],
  ["description", (r) => r.description],
  ["installed", (r) => r.installed_qty],
  ["machines", (r) => r.machines],
  ["on_shelf", (r) => r.on_shelf],
  ["other_series_on_shelf", (r) => r.mismatch_on_shelf],
  ["target", (r) => r.target_qty],
  ["shortfall", (r) => r.shortfall],
  ["lifecycle_status", (r) => r.lifecycle_status],
  ["last_time_buy", (r) => r.last_time_buy],
  ["failures", (r) => r.failures],
  ["action", (r) => r.action],
  ["reasons", (r) => r.reasons.join(" | ")],
  ["policy_version", (_, d) => d.policy_version],
  ["as_of", (_, d) => d.as_of],
];

function cell(v: unknown): string {
  let s = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; // spreadsheet formula injection
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function sparesToCsv(data: SparesRecommendations, items: SpareRecommendation[] = data.items): string {
  const rows = [COLS.map(([h]) => h).join(",")];
  for (const r of items) rows.push(COLS.map(([, f]) => cell(f(r, data))).join(","));
  return rows.join("\r\n") + "\r\n";
}

export function csvFilename(plantName: string, asOf: string): string {
  const slug = plantName.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "").toLowerCase() || "plant";
  return `spares-${slug}-${asOf}.csv`;
}

export function criticalityText(c: number | null): string {
  return c == null ? "Not set" : `${c}/5`;
}
