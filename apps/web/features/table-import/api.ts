/** Bring any table services (brief 145). We never connect to the plant's database: the person uploads an export or
 *  pastes a query result. Without an API (sample mode) the preview is the synthetic one in ./demo and nothing leaves
 *  the browser. */
import { api, API_CONFIGURED } from "@/lib/api";
import { DEMO_PREVIEW, DEMO_RESULT } from "./demo";
import { applyEdits } from "./logic";
import type { TableImportInput, TableImportPreview, TableImportResult } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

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
  return f;
}

export async function previewTable(lineId: string, input: TableImportInput): Promise<TableImportPreview> {
  if (!API_CONFIGURED) {
    await pause(250);
    const p = structuredClone(DEMO_PREVIEW);
    return { ...p, source_name: input.sourceName || p.source_name, columns: applyEdits(p.columns, input.mapping ?? {}) };
  }
  return api.post<TableImportPreview>(`/lines/${enc(lineId)}/table-import/preview`, { form: form(input), timeoutMs: 120_000 });
}

/** Import with the mapping a person confirmed (or none: the source's saved mapping, when the headers are the same). */
export async function importTable(lineId: string, input: TableImportInput): Promise<TableImportResult> {
  if (!API_CONFIGURED) { await pause(300); return { ...structuredClone(DEMO_RESULT), source_name: input.sourceName || DEMO_RESULT.source_name }; }
  return api.post<TableImportResult>(`/lines/${enc(lineId)}/table-import`, { form: form(input), timeoutMs: 120_000 });
}
