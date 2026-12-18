/** PM optimiser and PFMEA services (brief 94). Every action, interval, RPN and action priority comes from
 *  rules.reliability / rules.pfmea on the API; the web only shows them. Read-only toward the CMMS: accepted
 *  changes leave as a CSV people import themselves.
 *  Offline (no API configured) they serve the generated demo line (./demo-data), keep decisions in memory for the
 *  session, and refuse what needs the rules (analysis, PFMEA scoring) or a file (exports). */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import { mockPause } from "@/lib/api/mock-latency";
import { DEMO_PFMEA, DEMO_PM_OVERVIEW, DEMO_PM_RECOMMENDATIONS, DEMO_PM_TASKS } from "./demo-data";
import type {
  AnalyseResult, LinePm, ManualSuggestResult, PfmeaItem, PfmeaPage, PfmeaRow, PmRecommendation, PmTask,
  ProposeResult, TaskImportResult,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
export const OFFLINE = "Sample data: this needs the API (the rules run there, not in the browser).";
const DEMO_LINE = DEMO_PM_OVERVIEW.line_id;

let recs: PmRecommendation[] | null = null;
let tasks: PmTask[] | null = null;
const demoRecs = () => (recs ??= DEMO_PM_RECOMMENDATIONS.map((r) => ({ ...r })));
const demoTasks = () => (tasks ??= DEMO_PM_TASKS.map((t) => ({ ...t })));

export async function getLinePm(lineId: string, windowDays = 365): Promise<LinePm> {
  if (!API_CONFIGURED) {
    await pause(150);
    if (lineId === DEMO_LINE) return DEMO_PM_OVERVIEW;
    return { ...DEMO_PM_OVERVIEW, line_id: lineId, machines: [], counts: {}, pfmea_by_priority: {} };
  }
  return api.get<LinePm>(`/lines/${enc(lineId)}/pm`, { query: { window_days: windowDays } });
}

export async function listRecommendations(lineId: string): Promise<PmRecommendation[]> {
  if (!API_CONFIGURED) { await pause(150); return lineId === DEMO_LINE ? demoRecs() : []; }
  const [open, accepted] = await Promise.all([
    api.get<{ items: PmRecommendation[] }>(`/lines/${enc(lineId)}/pm/recommendations`, { query: { status: "proposed", limit: 200 } }),
    api.get<{ items: PmRecommendation[] }>(`/lines/${enc(lineId)}/pm/recommendations`, { query: { status: "accepted", limit: 200 } }),
  ]);
  return [...open.items, ...accepted.items];
}

export async function analyseLine(lineId: string, windowDays: number): Promise<AnalyseResult> {
  if (!API_CONFIGURED) { await pause(300); throw new Error(OFFLINE); }
  return api.post<AnalyseResult>(`/lines/${enc(lineId)}/pm/analyse`, { body: { window_days: windowDays }, timeoutMs: 120_000 });
}

export async function decide(id: string, accept: boolean, reason?: string): Promise<PmRecommendation> {
  if (!API_CONFIGURED) {
    await mockPause("pm.decide");
    const cur = demoRecs().find((r) => r.id === id);
    if (!cur) throw new Error("Recommendation not found");
    const next: PmRecommendation = { ...cur, status: accept ? "accepted" : "rejected", decision_reason: reason ?? null,
      decided_at: new Date().toISOString() };
    recs = demoRecs().map((r) => (r.id === id ? next : r));
    return next;
  }
  return api.post<PmRecommendation>(`/pm/recommendations/${enc(id)}/decision`, { body: { accept, reason: reason ?? null } });
}

export async function listTasks(lineId: string): Promise<PmTask[]> {
  if (!API_CONFIGURED) { await pause(150); return lineId === DEMO_LINE ? demoTasks() : []; }
  const r = await api.get<{ items: PmTask[] }>(`/lines/${enc(lineId)}/pm/tasks`, { query: { limit: 200 } });
  // Owners are Racklore's own (brief 261); a failure here must never hide the tasks themselves.
  const owners = await api.get<Record<string, { user_id: string; name: string }>>(`/lines/${enc(lineId)}/pm/owners`).catch(() => ({} as Record<string, { user_id: string; name: string }>));
  return r.items.map((t) => (owners[t.id] ? { ...t, owner: owners[t.id] } : t));
}

/** Offline demo only (brief 261): bulk edit changes the in-memory sample tasks, and undo puts the values back. */
export function demoEditTasks(ids: string[], patch: Partial<Pick<PmTask, "interval_days" | "interval_hours" | "owner">>): void {
  const set = new Set(ids);
  tasks = demoTasks().map((t) => (set.has(t.id) ? { ...t, ...patch } : t));
}
export function demoTask(id: string): PmTask | undefined { return demoTasks().find((t) => t.id === id); }

export async function reviewTask(id: string, accept: boolean, reason?: string): Promise<PmTask> {
  if (!API_CONFIGURED) {
    await mockPause("pm.review");
    const cur = demoTasks().find((t) => t.id === id);
    if (!cur) throw new Error("Task not found");
    const next: PmTask = { ...cur, status: accept ? "active" : "rejected", review_reason: reason ?? null, label: null,
      reviewed_at: new Date().toISOString() };
    tasks = demoTasks().map((t) => (t.id === id ? next : t));
    return next;
  }
  return api.post<PmTask>(`/pm/tasks/${enc(id)}/review`, { body: { accept, reason: reason ?? null } });
}

export async function importTasksCsv(lineId: string, file: File): Promise<TaskImportResult> {
  if (!API_CONFIGURED) { await pause(300); throw new Error(OFFLINE); }
  const form = new FormData();
  form.append("file", file);
  return api.post<TaskImportResult>(`/lines/${enc(lineId)}/pm/tasks/import`, { form });
}

export async function tasksFromCmms(lineId: string): Promise<TaskImportResult> {
  if (!API_CONFIGURED) { await pause(300); throw new Error(OFFLINE); }
  return api.post<TaskImportResult>(`/lines/${enc(lineId)}/pm/tasks/from-cmms`, {});
}

export async function suggestFromManual(machineId: string, documentId: string): Promise<ManualSuggestResult> {
  if (!API_CONFIGURED) { await pause(300); throw new Error(OFFLINE); }
  return api.post<ManualSuggestResult>(`/machines/${enc(machineId)}/pm/manual-suggestions`,
    { body: { document_id: documentId }, timeoutMs: 120_000 });
}

export async function listPfmea(lineId: string): Promise<PfmeaPage> {
  if (!API_CONFIGURED) {
    await pause(150);
    return lineId === DEMO_LINE ? DEMO_PFMEA : { ...DEMO_PFMEA, items: [] };
  }
  return api.get<PfmeaPage>(`/lines/${enc(lineId)}/pfmea`, { query: { limit: 200 } });
}

export async function proposePfmea(lineId: string, windowDays: number): Promise<ProposeResult> {
  if (!API_CONFIGURED) { await pause(300); throw new Error(OFFLINE); }
  return api.post<ProposeResult>(`/lines/${enc(lineId)}/pfmea/propose`, { body: { window_days: windowDays } });
}

export async function savePfmea(id: string, row: PfmeaRow): Promise<PfmeaItem> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  return api.put<PfmeaItem>(`/pfmea/${enc(id)}`, { body: { row } });
}

export async function setPfmeaStatus(id: string, status: "draft" | "approved"): Promise<PfmeaItem> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  return api.post<PfmeaItem>(`/pfmea/${enc(id)}/status`, { body: { status } });
}

function filenameFrom(disposition: string | null, fallback: string): string {
  const m = disposition?.match(/filename="?([^";]+)"?/i);
  return m ? m[1] : fallback;
}

/** Downloads a file through the shared client (auth, tenant, request id) and saves it with the server's name. */
async function download(path: string, fallback: string, query?: Record<string, string | boolean>): Promise<string> {
  if (!API_CONFIGURED) { await pause(100); throw new Error(OFFLINE); }
  let blob: Blob | null = null;
  let disposition: string | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      disposition = res.headers.get("Content-Disposition");
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 120_000,
  });
  await client.get(path, { query });
  const name = filenameFrom(disposition, fallback);
  if (blob) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }
  return name;
}

export const exportCmmsCsv = (lineId: string) => download(`/lines/${enc(lineId)}/pm/export.csv`, "pm-changes.csv");
export const exportPfmeaXlsx = (lineId: string) => download(`/lines/${enc(lineId)}/pfmea/export.xlsx`, "pfmea.xlsx");
