/** Pilot ready client (brief 243). Read-only apart from locking our own baseline. Offline (no API configured) it runs on ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { SAMPLE_PROOF, SAMPLE_TEMPLATES, sampleDashboard, sampleReady } from "./mock";
import type { Dashboard, ImportTemplate, PilotReady, Proof } from "./types";
import { listLines, listPlants } from "@/features/plants/api";
import { lineBatches, personPositions, reasonList } from "./imports";

const enc = encodeURIComponent;
const pause = () => new Promise((r) => setTimeout(r, 120));
const locked = new Set<string>();   // sample mode only

export async function listTemplates(): Promise<ImportTemplate[]> {
  if (!API_CONFIGURED) return SAMPLE_TEMPLATES;
  return (await api.get<{ templates: ImportTemplate[] }>("/pilot-ready/templates")).templates;
}

export async function getDashboard(): Promise<Dashboard> {
  if (!API_CONFIGURED) { await pause(); return sampleDashboard(); }
  return api.get<Dashboard>("/pilot-ready/dashboard?limit=50");
}

export async function getChecklist(lineId: string): Promise<PilotReady> {
  if (!API_CONFIGURED) { await pause(); return sampleReady(lineId, locked.has(lineId)); }
  return api.get<PilotReady>(`/lines/${enc(lineId)}/pilot-ready`);
}

export async function lockBaseline(lineId: string): Promise<PilotReady> {
  if (!API_CONFIGURED) { locked.add(lineId); return getChecklist(lineId); }
  return api.post<PilotReady>(`/lines/${enc(lineId)}/pilot-ready/baseline-lock`, {});
}

export async function getProof(): Promise<Proof> {
  if (!API_CONFIGURED) { await pause(); return SAMPLE_PROOF; }
  return api.get<Proof>("/pilot-ready/read-only-proof");
}

// --- Import from what plants already have (brief 277). Each call runs only after the person confirms the mapping. ---

export interface LineChoice { id: string; name: string; plant: string }
export async function listLineChoices(): Promise<LineChoice[]> {
  const out: LineChoice[] = [];
  for (const p of await listPlants()) for (const l of await listLines(p.id)) out.push({ id: l.id, name: l.name, plant: p.name });
  return out;
}

export interface ApplyResult { added: number; failed: number; message: string }
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Machines to a line: POST /lines/{id}/setup/import in batches of 500. Rows already on the line are added again by the API's own rules, not here. */
export async function applyLines(lineId: string, rows: Record<string, string>[]): Promise<ApplyResult> {
  let added = 0;
  for (const batch of lineBatches(rows)) {
    if (!API_CONFIGURED) { await pause(); added += batch.length; continue; }
    added += (await api.post<{ added: number }>(`/lines/${enc(lineId)}/setup/import`, { body: { rows: batch } })).added;
  }
  return { added, failed: 0, message: `${plural(added, "machine", "machines")} added to the line. Open the line setup to check the stations.` };
}

/** People to the org chart: POST /org/positions (admins). Nobody is emailed; invite them afterwards from Onboarding. A person who fails is counted, not retried. */
export async function applyPeople(rows: Record<string, string>[], plantId?: string): Promise<ApplyResult> {
  let added = 0, failed = 0;
  for (const p of personPositions(rows, plantId)) {
    try { if (API_CONFIGURED) await api.post("/org/positions", { body: p }); else await pause(); added++; } catch { failed++; }
  }
  return { added, failed, message: `${plural(added, "person", "people")} added to the org chart${failed ? `; ${failed} could not be added (already there, or you are not an admin)` : ""}. Invite them from Onboarding when you are ready.` };
}

const REASONS_KEY = "racklore:plant-stop-reasons";
/** The plant's own stop-reason list is kept in this browser as the crosswalk for the stops import; the server has no list to write yet. */
export async function applyReasons(rows: Record<string, string>[]): Promise<ApplyResult> {
  const list = reasonList(rows);
  try { window.localStorage.setItem(REASONS_KEY, JSON.stringify({ saved_at: new Date().toISOString(), reasons: list })); } catch { /* private mode */ }
  return { added: list.length, failed: 0, message: `${plural(list.length, "stop reason", "stop reasons")} kept as your crosswalk. The stops import uses it to show which of your reasons each stop carries.` };
}
