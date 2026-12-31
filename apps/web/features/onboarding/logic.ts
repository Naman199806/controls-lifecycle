/**
 * Guided pilot flow: what each "Add your first data" card asks for, and the counts on the
 * "Your first report" step. Pure (no React, no browser globals), so it runs under `node --test`.
 */
import type { RiskReport } from "../reports/types";
import type { DataSourceId } from "../ingest/onboarding-state";
import { setupTranslator } from "../../lib/i18n/setup-catalog";
import type { Translate } from "../../lib/i18n/locale";

export type { DataSourceId };

export interface DataSource {
  id: DataSourceId;
  title: string;
  /** One line: why start here. */
  body: string;
  /** The file this card needs. */
  file: string;
  /** Where people export that file from, one system per line. */
  exportFrom: { system: string; how: string }[];
}

export const DATA_SOURCES: DataSource[] = [
  {
    id: "assets",
    title: "Asset list",
    body: "The fastest start: every machine and part you already track in maintenance.",
    file: "CSV or Excel export of your equipment register.",
    exportFrom: [
      { system: "IBM Maximo", how: "Assets application > Download (ASSETNUM, MANUFACTURER, LOCATION)." },
      { system: "SAP PM", how: "IH08 or IE05 equipment list > Export > Spreadsheet." },
      { system: "Fiix", how: "Assets > Export to CSV." },
    ],
  },
  {
    id: "plc",
    title: "PLC project",
    body: "Every module in a rack, with catalog numbers and firmware, from one file.",
    file: "L5X, AML or GX Works CSV hardware export.",
    exportFrom: [
      { system: "Studio 5000", how: "File > Save As > .L5X (Rockwell Automation)." },
      { system: "TIA Portal", how: "Export hardware configuration as AutomationML .aml (Siemens)." },
      { system: "GX Works2", how: "Export the module configuration as CSV (Mitsubishi Electric)." },
    ],
  },
  {
    id: "manual",
    title: "OEM manual",
    body: "For a machine with no export: read its parts list from the builder's manual.",
    file: "The machine builder's manual as a PDF (text or scanned).",
    exportFrom: [
      { system: "OEM documentation", how: "The electrical or spare parts section of the machine manual." },
    ],
  },
];

export function assetImportHref(plantId: string | null): string {
  return plantId ? `/import/assets?plant=${encodeURIComponent(plantId)}` : "/import/assets";
}

export function manualsHref(machineId: string): string {
  return `/machines/${encodeURIComponent(machineId)}/manuals`;
}

export interface FirstReportCounts {
  machines: number;
  parts: number;
  endOfLife: number;
  discontinued: number;
  unknown: number;
}

export function firstReportCounts(r: RiskReport): FirstReportCounts {
  return {
    machines: r.summary.machines,
    parts: r.devices.length,
    endOfLife: r.devices.filter((d) => d.lifecycle.status === "end_of_life").length,
    discontinued: r.devices.filter((d) => d.lifecycle.status === "discontinued").length,
    unknown: r.devices.filter((d) => d.lifecycle.status === "unknown").length,
  };
}

/** One research request asks for at most this many machines (limits everywhere). */
export const MAX_RESEARCH_MACHINES = 20;

/** Ids of the machines that have at least one Unknown part, in report order, capped. */
export function machinesToResearch(r: RiskReport, machines: { id: string; name: string }[]): string[] {
  const names = new Set(r.devices.filter((d) => d.lifecycle.status === "unknown").map((d) => d.machine));
  return machines.filter((m) => names.has(m.name)).map((m) => m.id).slice(0, MAX_RESEARCH_MACHINES);
}

export function researchSummary(o: { requested: number; failed: number }, t: Translate = setupTranslator("en")): string {
  if (o.requested === 0 && o.failed === 0) return t("setup.research_none");
  const head = t("setup.research_done", { n: o.requested });
  return `${head} ${o.failed > 0 ? t("setup.research_failed", { failed: o.failed }) : t("setup.research_updates")}`;
}

export type NextStepId = "review" | "storeroom" | "work-orders";

export const NEXT_STEPS: { id: NextStepId; title: string; body: string; action: string }[] = [
  { id: "review", title: "Review AI suggestions", body: "AI proposes lifecycle sources and part matches. A person confirms each one before it counts.", action: "Open review" },
  { id: "storeroom", title: "Add your storeroom list", body: "Spares on the shelf lower the risk of a part. Import the storeroom list for this plant.", action: "Add storeroom" },
  { id: "work-orders", title: "Add work orders", body: "Failure history shows which parts actually break. Import a work-order export.", action: "Import work orders" },
];

export function nextStepHref(id: NextStepId, plantId: string | null): string {
  if (id === "review") return "/review";
  if (id === "work-orders") return "/work-orders/import";
  return plantId ? `/plants/${encodeURIComponent(plantId)}` : "/spares";
}
