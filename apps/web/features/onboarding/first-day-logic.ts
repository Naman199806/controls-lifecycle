/**
 * First-day guide (brief 176): the six files a pilot line starts with, in the order the pilot kit asks for them
 * (docs/pilot/pilot-plan.md, week 1). Pure: counts in, steps out. A step is done when a file of its kind is imported
 * (its count is above zero). Nothing here reads or writes a plant system.
 */
import type { TableImportResult } from "@/features/table-import/types";

export type FirstDayKey = "stops" | "work_orders" | "assets" | "plc" | "storeroom" | "manuals";
export type FirstDayCounts = Record<FirstDayKey, number>;

export const NO_COUNTS: FirstDayCounts = { stops: 0, work_orders: 0, assets: 0, plc: 0, storeroom: 0, manuals: 0 };

export interface FirstDayStepDef {
  key: FirstDayKey;
  title: string;
  /** Why it matters, one line. */
  why: string;
  cta: string;
}

export const FIRST_DAY_STEPS: FirstDayStepDef[] = [
  { key: "stops", title: "Stop log", cta: "Import the stop log",
    why: "It gives the baseline: how many minutes the line lost before we started, so Results can show minutes recovered." },
  { key: "work_orders", title: "Work orders", cta: "Import work orders",
    why: "They show what fixed each stop last time, so a technician sees it at 2 a.m." },
  { key: "assets", title: "Asset list", cta: "Import the asset list",
    why: "It names the machines, so stops and work orders land on the right one." },
  { key: "plc", title: "PLC exports", cta: "Upload PLC exports",
    why: "They list the parts inside each machine, which is what lifecycle and spares are checked against." },
  { key: "storeroom", title: "Storeroom list", cta: "Upload the storeroom list",
    why: "It tells us which spares are on the shelf, so a part with none is flagged before it fails." },
  { key: "manuals", title: "Manuals", cta: "Upload manuals",
    why: "Fault codes and fixes come with the manual page, so every answer cites where it came from." },
];

const enc = encodeURIComponent;

/** The importer each file goes to. The stop log needs a line; without one the Add data hub picks it. */
export function importerHref(key: FirstDayKey, lineId: string | null): string {
  switch (key) {
    case "stops": return lineId ? `/add-data/table?line=${enc(lineId)}` : "/add-data";
    case "work_orders": return "/work-orders/import";
    case "assets": return "/import/assets";
    case "plc": return "/upload";
    case "storeroom": return "/onboard";
    case "manuals": return "/upload";
  }
}

export interface FirstDayStatus extends FirstDayStepDef { n: number; done: boolean; count: number; href: string }
export interface FirstDayProgress { steps: FirstDayStatus[]; done: number; total: number; allDone: boolean; label: string; next: FirstDayStatus | null }

export function firstDayProgress(counts: FirstDayCounts, lineId: string | null): FirstDayProgress {
  const steps = FIRST_DAY_STEPS.map((s, i): FirstDayStatus => ({
    ...s, n: i + 1, count: counts[s.key], done: counts[s.key] > 0, href: importerHref(s.key, lineId),
  }));
  const done = steps.filter((s) => s.done).length;
  return { steps, done, total: steps.length, allDone: done === steps.length, label: `${done} of ${steps.length} files in`,
    next: steps.find((s) => !s.done) ?? null };
}

/** What an empty page says: what fills it and where to import it. */
export type EmptyKind = FirstDayKey;
export const EMPTY_COPY: Record<EmptyKind, { title: string; body: string; cta: string }> = {
  stops: { title: "No stops yet", cta: "Import your stop log",
    body: "Import your stop log to see minutes lost, and what to fix first." },
  work_orders: { title: "No work orders yet", cta: "Import work orders",
    body: "Import your work orders to see what fixed each stop last time." },
  assets: { title: "No machines yet", cta: "Import your asset list",
    body: "Import your asset list so stops and work orders land on the right machine." },
  plc: { title: "No PLC projects yet", cta: "Upload PLC exports",
    body: "Upload your PLC exports to list the parts inside each machine." },
  storeroom: { title: "No storeroom list yet", cta: "Upload the storeroom list",
    body: "Upload your storeroom list to see which spares are on the shelf." },
  manuals: { title: "No manuals yet", cta: "Upload manuals",
    body: "Upload manuals so fault codes come with the page that explains them." },
};

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

export interface FoundSummary {
  imported: number;
  skipped: number;
  /** "3 rows have no start time", one entry per reason. */
  reasons: string[];
  /** "Mar 3 – Apr 2", or null when the baseline is not known yet. */
  baseline: string | null;
  headline: string;
}

/** "Here is what Racklore found" after a stop-log import: rows counted, rows skipped and why, the baseline window. */
export function foundSummary(r: Pick<TableImportResult, "imported" | "summary">, baseline: string | null): FoundSummary {
  const reasons = r.summary.reasons.map((x) => `${plural(x.count, "row")}: ${x.reason}`);
  return {
    imported: r.imported, skipped: r.summary.skipped, reasons, baseline,
    headline: `${plural(r.imported, "stop")} counted${r.summary.skipped ? `, ${plural(r.summary.skipped, "row")} skipped` : ""}`,
  };
}
