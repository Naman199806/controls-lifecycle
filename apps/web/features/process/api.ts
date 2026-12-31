/** Process-parameter services. Read-only toward plant systems: exports are imported, nothing is written
 *  back to a PLC, MES or historian. Offline (no API configured) they run on the in-memory mock in ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockProcess, seedProcessDb, type MockProcessDb } from "./mock";
import type {
  EventPage, ExplainResult, ParameterPage, ProcessChart, ProcessEvent, ProcessImportResult, ProcessParameter, SpecImportResult, SpecInput,
} from "./types";
import { AI_LABEL } from "./logic";

import { addReading } from "@/features/reading/form";
import type { Switched } from "@/features/reading/notes";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
let db: MockProcessDb | null = null;
const mock = () => (db ??= seedProcessDb());

/** Every parameter of a machine, following cursors (a machine watches at most 500). */
export async function listParameters(machineId: string): Promise<ProcessParameter[]> {
  if (!API_CONFIGURED) { await pause(200); return mockProcess.list(mock(), machineId); }
  const out: ProcessParameter[] = [];
  let cursor: string | undefined;
  for (let i = 0; i < 5; i++) {
    const page = await api.get<ParameterPage>(`/machines/${enc(machineId)}/process/parameters`, { query: { limit: 500, cursor } });
    out.push(...page.items);
    if (!page.next_cursor) break;
    cursor = page.next_cursor;
  }
  return out;
}

export async function getChart(parameterId: string, maxPoints = 600): Promise<ProcessChart> {
  if (!API_CONFIGURED) { await pause(200); return mockProcess.chart(mock(), parameterId, maxPoints); }
  return api.get<ProcessChart>(`/process/parameters/${enc(parameterId)}/chart`, { query: { max_points: maxPoints } });
}

export async function listEvents(machineId: string, parameterId?: string): Promise<ProcessEvent[]> {
  if (!API_CONFIGURED) { await pause(150); return mockProcess.events(mock(), machineId, parameterId).items.slice(0, 100); }
  return (await api.get<EventPage>(`/machines/${enc(machineId)}/process/events`, { query: { limit: 100, parameter_id: parameterId } })).items;
}

export async function uploadProcessCsv(machineId: string, file: File, pick?: Switched): Promise<ProcessImportResult> {
  if (!API_CONFIGURED) { await pause(500); return mockProcess.importCsv(mock(), machineId, file.name, await file.text()); }
  const form = new FormData();
  form.append("file", file);
  return api.post<ProcessImportResult>(`/machines/${enc(machineId)}/process/import`, { form: addReading(form, pick) });
}

export async function uploadSpecCsv(machineId: string, file: File): Promise<SpecImportResult> {
  if (!API_CONFIGURED) { await pause(300); return mockProcess.importSpecs(mock(), machineId, await file.text()); }
  const form = new FormData();
  form.append("file", file);
  return api.post<SpecImportResult>(`/machines/${enc(machineId)}/process/specs`, { form });
}

export async function setSpec(parameterId: string, spec: SpecInput): Promise<ProcessParameter> {
  if (!API_CONFIGURED) { await pause(250); return mockProcess.setSpec(mock(), parameterId, spec); }
  return api.put<ProcessParameter>(`/process/parameters/${enc(parameterId)}/spec`, { body: spec });
}

/** Optional AI note on likely causes. Offline there are no assistant tools, so it is omitted. */
export async function explainDrift(parameterId: string): Promise<ExplainResult> {
  if (!API_CONFIGURED) {
    await pause(200);
    return { available: false, label: AI_LABEL, text: null, citations: [], reason: "The assistant has no tools for this machine's manuals and work orders yet." };
  }
  return api.post<ExplainResult>(`/process/parameters/${enc(parameterId)}/explain`, {});
}
