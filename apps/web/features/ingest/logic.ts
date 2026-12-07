/**
 * Pure helpers for the upload and onboarding flows (no React, no browser globals),
 * so they run under `node --test`.
 */
import type { Device } from "../../lib/types";

export interface AcceptedFormat {
  ext: string;
  label: string;
  vendor: string;
  line: string;
}

/** The three controller formats the parser reads. Shown on the drop zone, one line each. */
export const ACCEPTED_FORMATS: AcceptedFormat[] = [
  { ext: ".l5x", label: "L5X", vendor: "Rockwell Automation", line: "Studio 5000 project export (File > Save As > .L5X)." },
  { ext: ".aml", label: "AML", vendor: "Siemens", line: "TIA Portal hardware export in AutomationML." },
  { ext: ".csv", label: "GX Works CSV", vendor: "Mitsubishi Electric", line: "GX Works module configuration exported as CSV." },
];

export const ACCEPT_ATTR = ACCEPTED_FORMATS.map((f) => f.ext).join(",");
export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;

/** Null when the file can be uploaded, else a plain-words reason. */
export function fileProblem(file: { name: string; size: number }): string | null {
  const name = file.name.toLowerCase();
  if (!ACCEPTED_FORMATS.some((f) => name.endsWith(f.ext))) {
    return `Unsupported file type. Use ${ACCEPTED_FORMATS.map((f) => f.label).join(", ")}.`;
  }
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) return "The file is larger than 50 MB.";
  return null;
}

/** Default machine name from a file name: "Filler_Line3.L5X" -> "Filler_Line3". */
export function machineNameFromFile(fileName: string): string {
  const base = fileName.replace(/^.*[\\/]/, "").replace(/\.[^.]+$/, "").trim();
  return base.slice(0, 200) || "New machine";
}

export type Lifecycle = "active" | "active_mature" | "end_of_life" | "discontinued" | "unknown";

/**
 * Demo-only lifecycle table for the synthetic sample controller (mock mode). The API has no
 * per-device lifecycle lookup yet, so with a live API every device counts as "unknown".
 */
export const DEMO_LIFECYCLE: Record<string, Lifecycle> = {
  "1756-L61": "discontinued",
  "1756-ENBT": "end_of_life",
  "1756-IB16": "active_mature",
  "1756-OB16E": "active",
  "20G1ANC022JN0NNNNN": "active",
};

export function demoLifecycleOf(catalog: string): Lifecycle {
  return DEMO_LIFECYCLE[catalog] ?? "unknown";
}

export interface IngestSummary {
  devices: number;
  endOfLife: number;
  discontinued: number;
  unknown: number;
}

export function summarize(devices: Pick<Device, "catalog_number">[], lifecycleOf: (catalog: string) => Lifecycle): IngestSummary {
  const s: IngestSummary = { devices: devices.length, endOfLife: 0, discontinued: 0, unknown: 0 };
  for (const d of devices) {
    const l = lifecycleOf(d.catalog_number);
    if (l === "end_of_life") s.endOfLife += 1;
    else if (l === "discontinued") s.discontinued += 1;
    else if (l === "unknown") s.unknown += 1;
  }
  return s;
}

/** A tiny synthetic L5X used by "Try sample file" in mock mode (never parsed client-side). */
export const SAMPLE_FILE_NAME = "Filler_Line3.L5X";
export const SAMPLE_FILE_BODY =
  '<?xml version="1.0" encoding="UTF-8"?>\n<RSLogix5000Content SchemaRevision="1.0"><Controller Name="Filler_Line3" ProcessorType="1756-L61"/></RSLogix5000Content>\n';
