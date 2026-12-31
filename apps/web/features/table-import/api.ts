/** Bring any table services (brief 145). We never connect to the plant's database: the person uploads an export or
 *  pastes a query result. Without an API (sample mode) the preview is the synthetic one in ./demo and nothing leaves
 *  the browser. */
import { api, API_CONFIGURED } from "@/lib/api";
import { DEMO_PREVIEW, DEMO_RESULT } from "./demo";
import { applyEdits } from "./logic";
import type { TableImportInput, TableImportPreview, TableImportResult } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Sample mode only: sources imported this session, so the next file from the same source reuses its columns, like the API does. */
const SAMPLE_SAVED = "racklore.table-import.sample-saved";
function sampleSaved(): string[] {
  if (typeof window === "undefined") return [];
  try { return JSON.parse(window.sessionStorage.getItem(SAMPLE_SAVED) ?? "[]") as string[]; } catch { return []; }
}

function form(input: TableImportInput): FormData {
  const f = new FormData();
  if (input.file) f.append("file", input.file);
  else if (input.text) f.append("text", input.text);
  f.append("source_name", input.sourceName);
  if (input.target) f.append("target", input.target);
  if (input.sheet) f.append("sheet", input.sheet);
  if (input.locale) f.append("locale", input.locale);
  if (input.mapping) f.append("mapping", JSON.stringify(input.mapping));
  if (input.idealCycleSeconds) f.append("ideal_cycle_seconds", String(input.idealCycleSeconds));
  if (input.decimal) f.append("decimal", input.decimal);
  if (input.dateOrder) f.append("date_order", input.dateOrder);
  return f;
}

export async function previewTable(lineId: string, input: TableImportInput): Promise<TableImportPreview> {
  if (!API_CONFIGURED) {
    await pause(250);
    const p = structuredClone(DEMO_PREVIEW);
    const source = input.sourceName || p.source_name;
    if (sampleSaved().includes(source)) {
      return { ...p, source_name: source, no_questions: true, columns: p.columns.map((c) => ({ ...c, origin: "saved" as const })),
        saved: { status: "reused", id: "sample", source_name: source, confirmed_at: new Date().toISOString(), added_headers: [], removed_headers: [] } };
    }
    return { ...p, source_name: source, columns: applyEdits(p.columns, input.mapping ?? {}) };
  }
  return api.post<TableImportPreview>(`/lines/${enc(lineId)}/table-import/preview`, { form: form(input), timeoutMs: 120_000 });
}

/** Import with the mapping a person confirmed (or none: the source's saved mapping, when the headers are the same). */
export async function importTable(lineId: string, input: TableImportInput): Promise<TableImportResult> {
  if (!API_CONFIGURED) {
    await pause(300);
    const source = input.sourceName || DEMO_RESULT.source_name;
    const reused = sampleSaved().includes(source);
    if (!reused && typeof window !== "undefined") window.sessionStorage.setItem(SAMPLE_SAVED, JSON.stringify([...sampleSaved(), source]));
    return { ...structuredClone(DEMO_RESULT), source_name: source, used_saved_mapping: reused, saved: reused ? "reused" : "new" };
  }
  return api.post<TableImportResult>(`/lines/${enc(lineId)}/table-import`, { form: form(input), timeoutMs: 120_000 });
}
