/** Pure helpers for the asset register screens (unit-tested in logic.test.ts). */
import type { AiStatus, AssetFormat, AssetProposal, ImportOptions } from "./types";

export const FORMAT_LABELS: Record<AssetFormat, string> = {
  maximo: "IBM Maximo (ASSET)",
  sap_pm: "SAP PM equipment list (IE05 / IH08)",
  fiix: "Fiix assets",
  generic: "Generic CSV or Excel (column mapping)",
};

/** Field -> label for the mapping editor, in display order. */
export const FIELD_LABELS: Record<string, string> = {
  external_id: "Asset ID",
  description: "Description",
  manufacturer: "Manufacturer",
  model: "Model",
  serial: "Serial number",
  location: "Location / area",
  parent: "Parent asset ID",
  criticality: "Criticality",
  install_year: "Install year or date",
  category: "Asset type / category",
};

/** data/taxonomy/equipment.yml v1, machine categories. */
export const CATEGORY_LABELS: Record<string, string> = {
  plc_cell: "PLC / controls cell", robot_cell: "Robot cell", vision_system: "Vision system",
  motion_drive: "Motor, drive or servo system", compressor: "Air compressor or dryer", pump: "Pump",
  hydraulic_unit: "Hydraulic power unit", pneumatics: "Pneumatic system", hvac_chiller: "HVAC, chiller or cooling tower",
  boiler: "Boiler or steam system", electrical_distribution: "Switchgear, MCC or UPS", cnc_machine: "CNC machine tool",
  servo_press: "Press", injection_molding: "Injection molding machine", ultrasonic_welder: "Ultrasonic welder",
  welding: "Welding equipment", powder_coating: "Painting or powder coating", packaging: "Packaging machine",
  conveyor: "Conveyor", material_handling: "Material handling or lifting", power_tools: "Industrial power tools and fastening",
  test_measurement: "Test, measurement or precision instrument", lab_instrument: "Lab instrument", other: "Other",
};

export const PREVIEW_LIMIT = 20;
export const MAX_FILE_BYTES = 25 * 1024 * 1024;
const DESCRIBING = ["description", "manufacturer", "model"];

export function categoryLabel(key: string | null | undefined): string {
  return (key && CATEGORY_LABELS[key]) || "Other";
}

export function fileProblem(file: { name: string; size: number }): string | null {
  if (/\.xls$/i.test(file.name)) return "Legacy .xls files are not supported. Save the sheet as .xlsx or .csv.";
  if (!/\.(csv|txt|xlsx)$/i.test(file.name)) return "Asset registers must be a .csv or .xlsx export from your CMMS.";
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_FILE_BYTES) return "The file is larger than 25 MB. Split the export and import each part.";
  return null;
}

/** What still blocks an import with this mapping, in plain words (empty = ready). */
export function mappingProblems(map: Record<string, string>, required: string[]): string[] {
  const out: string[] = [];
  for (const f of required) if (!map[f]) out.push(`Choose the column for ${FIELD_LABELS[f] ?? f}.`);
  if (!DESCRIBING.some((f) => map[f])) out.push("Choose a description, manufacturer or model column so machines can be named.");
  const seen = new Map<string, string>();
  for (const [f, h] of Object.entries(map)) {
    if (!h) continue;
    if (seen.has(h)) out.push(`Column "${h}" is used for both ${FIELD_LABELS[seen.get(h)!] ?? seen.get(h)} and ${FIELD_LABELS[f] ?? f}.`);
    else seen.set(h, f);
  }
  return out;
}

/** Multipart fields for POST /assets/preview and /assets/import. */
export function optionFields(o: ImportOptions): Record<string, string> {
  const out: Record<string, string> = { format: o.format, normalize: o.normalize ? "true" : "false" };
  const map = Object.fromEntries(Object.entries(o.columnMap).filter(([, h]) => h));
  if (Object.keys(map).length) out.column_map = JSON.stringify(map);
  if (o.plantId) out.plant_id = o.plantId;
  return out;
}

/** One line on what AI normalisation did for an import. */
export function aiStatusText(status: AiStatus, proposals: number, needsReview: number): string {
  const n = `${proposals} AI suggestion${proposals === 1 ? "" : "s"}`;
  switch (status) {
    case "not_needed": return "Every row mapped by fixed rules. No AI suggestions needed.";
    case "done": return `${n} waiting for review. Nothing is applied until a person accepts it.`;
    case "partial": return `${n} waiting for review. Some rows got no suggestion; they stay in the unmatched list.`;
    case "skipped": return `AI suggestions were turned off. ${needsReview} row${needsReview === 1 ? "" : "s"} stay unmatched for a person.`;
    case "not_configured": return `AI is off or not set up for this workspace. ${needsReview} row${needsReview === 1 ? "" : "s"} stay unmatched for a person.`;
    case "failed": return "AI suggestions could not be made this time. The machines are imported; try again later.";
  }
}

export function confidenceLabel(c: number): string {
  return `${Math.round(Math.max(0, Math.min(1, c)) * 100)}% confidence`;
}

/** "maximo.csv · row 3" from a proposal's text evidence. */
export function evidenceSource(p: Pick<AssetProposal, "evidence">): string {
  const loc = p.evidence[0]?.locator ?? {};
  const file = typeof loc.file === "string" ? loc.file : "Imported file";
  return typeof loc.row === "number" ? `${file} · row ${loc.row}` : file;
}

/** Cells for the preview table: the file's headers, values as text. */
export function previewCells(row: Record<string, string | number>, headers: string[]): string[] {
  return headers.map((h) => String(row[h] ?? ""));
}

/** Category counts, largest first, then by label, for the plan summary. */
export function categorySummary(categories: Record<string, number>): { key: string; label: string; count: number }[] {
  return Object.entries(categories)
    .map(([key, count]) => ({ key, label: categoryLabel(key), count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

/** The plant to import into before anyone chooses: the company's only plant, else a new one (""). */
export function defaultPlantId(plants: { id: string }[], chosen: string): string {
  return chosen || (plants.length === 1 ? plants[0].id : "");
}
