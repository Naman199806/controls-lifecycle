/** Pure helpers for the work-order screens (unit-tested in logic.test.ts). */
import type { ImportOptions, WorkOrder, WorkOrderFormat, WorkOrderType } from "./types";

export const FORMAT_LABELS: Record<WorkOrderFormat, string> = {
  maximo: "IBM Maximo",
  sap_pm: "SAP PM (IW39 / IW49)",
  fiix: "Fiix",
  generic: "Generic CSV (column mapping)",
};

/** Field -> label for the mapping editor, in display order. */
export const FIELD_LABELS: Record<string, string> = {
  external_id: "Work order ID",
  opened_at: "Opened",
  closed_at: "Closed",
  asset_ref: "Asset / machine",
  part_ref: "Part / catalog number",
  description: "Description",
  failure_code: "Failure code",
  downtime_minutes: "Downtime (minutes)",
  downtime_hours: "Downtime (hours)",
  type: "Work type",
};

export const TYPE_LABELS: Record<WorkOrderType, string> = {
  corrective: "Corrective", preventive: "Preventive", inspection: "Inspection", other: "Other",
};

export const PREVIEW_LIMIT = 20;
export const FAILURE_WINDOW_MONTHS = 24;

export function fileProblem(file: { name: string; size: number }): string | null {
  if (!/\.(csv|txt)$/i.test(file.name)) return "Work orders must be a .csv export from your CMMS.";
  if (file.size === 0) return "The file is empty.";
  if (file.size > 25 * 1024 * 1024) return "The file is larger than 25 MB. Split the export and import each part.";
  return null;
}

/** What still blocks an import with this mapping, in plain words (empty = ready). */
export function mappingProblems(map: Record<string, string>, required: string[]): string[] {
  const out: string[] = [];
  for (const f of required) if (!map[f]) out.push(`Choose the column for ${FIELD_LABELS[f] ?? f}.`);
  if (!map.asset_ref && !map.part_ref) out.push("Choose an asset or a part column so work orders can be matched.");
  if (map.downtime_minutes && map.downtime_hours) out.push("Pick downtime in minutes or in hours, not both.");
  const used = Object.entries(map).filter(([, h]) => h);
  const seen = new Map<string, string>();
  for (const [f, h] of used) {
    if (seen.has(h)) out.push(`Column "${h}" is used for both ${FIELD_LABELS[seen.get(h)!] ?? seen.get(h)} and ${FIELD_LABELS[f] ?? f}.`);
    else seen.set(h, f);
  }
  return out;
}

/** Multipart fields for POST /work-orders/preview and /import. */
export function optionFields(o: ImportOptions): Record<string, string> {
  const out: Record<string, string> = { format: o.format };
  const map = Object.fromEntries(Object.entries(o.columnMap).filter(([, h]) => h));
  if (Object.keys(map).length) out.column_map = JSON.stringify(map);
  if (o.dayFirst !== undefined) out.day_first = String(o.dayFirst);
  if (o.decimal) out.decimal = o.decimal;
  return out;
}

export function formatDowntime(minutes: number | null | undefined): string {
  if (minutes == null) return "—";
  if (minutes < 60) return `${minutes} min`;
  const h = minutes / 60;
  return `${Number.isInteger(h) ? h : h.toFixed(1)} h`;
}

export function formatDate(iso: string): string {
  return iso.slice(0, 10);
}

export function provenance(w: Pick<WorkOrder, "source_file" | "source_row">): string {
  if (!w.source_file) return "Imported work order";
  return w.source_row ? `${w.source_file} · row ${w.source_row}` : w.source_file;
}

/** Same window rule as rules.risk.failure_history: failures opened in [asOf - 24 months, asOf]. */
export function failureSummary(orders: WorkOrder[], asOf: Date): { failures: number; downtimeMinutes: number } {
  const start = new Date(asOf);
  start.setUTCMonth(start.getUTCMonth() - FAILURE_WINDOW_MONTHS);
  let failures = 0;
  let downtimeMinutes = 0;
  for (const o of orders) {
    const t = new Date(o.opened_at);
    if (!o.is_failure || t < start || t > asOf) continue;
    failures += 1;
    downtimeMinutes += o.downtime_minutes ?? 0;
  }
  return { failures, downtimeMinutes };
}

/** Newest first, then by work order id, so the list is stable. */
export function sortHistory(orders: WorkOrder[]): WorkOrder[] {
  return [...orders].sort((a, b) => b.opened_at.localeCompare(a.opened_at) || a.external_id.localeCompare(b.external_id));
}

/** Cells for the preview table: the file's headers, values as text. */
export function previewCells(row: Record<string, string | number>, headers: string[]): string[] {
  return headers.map((h) => String(row[h] ?? ""));
}

/** The other orders waiting on the same asset name as `of`: one decision answers them all. */
export function sameAsset<T extends { id: string; asset_ref?: string | null }>(items: T[], of: T): T[] {
  const key = (x: T) => x.asset_ref?.trim().toLowerCase() ?? "";
  const k = key(of);
  return k ? items.filter((x) => x.id !== of.id && key(x) === k) : [];
}
