/**
 * Line setup services (brief 196). Offline (no API configured) they run on the in-memory mock in ./mock, kept in
 * sessionStorage so leaving the wizard and coming back resumes it. Read-only toward plant systems.
 */
import { api, API_CONFIGURED, ApiError } from "@/lib/api";
import { createLine, createMachine, getLine, listPlants } from "@/features/plants/api";
import * as M from "./mock";
import type { Basics, ImportRow, MachineDraft, People, Setup, SetupMachine, StationDraft } from "./types";

const KEY = "cl.line-setup.v1";
const enc = encodeURIComponent;
const pause = (ms = 80) => new Promise((r) => setTimeout(r, ms));
let mem: M.MockState | null = null;

function state(): M.MockState {
  if (mem) return mem;
  try { const raw = typeof window !== "undefined" ? window.sessionStorage.getItem(KEY) : null; mem = raw ? (JSON.parse(raw) as M.MockState) : M.emptyState(); } catch { mem = M.emptyState(); }
  return mem;
}
function mock<T>(fn: (s: M.MockState) => T): T {
  const s = state();
  try { return fn(s); } catch (e) {
    if (e instanceof M.MockError) throw new ApiError("STORE_INVALID_INPUT", e.message, 422, null);
    throw e;
  } finally {
    try { if (typeof window !== "undefined") window.sessionStorage.setItem(KEY, JSON.stringify(s)); } catch {}
  }
}
const CRIT = { A: 5, B: 3, C: 1 } as const;
/** Machines are real machines in the plant mock too, so the rest of the app lists them: made up front, handed out in order. */
async function makeMachines(lineId: string, list: { name: string; criticality_class?: "A" | "B" | "C" | null }[]): Promise<() => string> {
  const ids: string[] = [];
  for (const m of list) ids.push((await createMachine(lineId, { name: m.name, criticality: m.criticality_class ? CRIT[m.criticality_class] : null })).id);
  let i = 0;
  return () => ids[i++];
}

export async function getSetup(lineId: string): Promise<Setup> {
  if (!API_CONFIGURED) {
    const line = await getLine(lineId);
    await pause();
    return mock((s) => M.toSetup(M.ensureLine(s, line.id, line.plant_id, line.name)));
  }
  return api.get<Setup>(`/lines/${enc(lineId)}/setup`);
}

export async function startLine(plantId: string, name: string, copyFromLineId?: string | null): Promise<Setup> {
  if (!API_CONFIGURED) {
    const line = await createLine(plantId, { name });
    if (!copyFromLineId) return mock((s) => M.toSetup(M.startLine(s, line.id, plantId, name)));
    const src = await getSetup(copyFromLineId);
    const next = await makeMachines(line.id, src.stations.flatMap((st) => st.machines));
    return mock((s) => M.copyLine(s, copyFromLineId, line.id, plantId, name, next));
  }
  return api.post<Setup>(`/plants/${enc(plantId)}/lines/setup`, { body: { name, copy_from_line_id: copyFromLineId ?? null } });
}

export async function saveBasics(lineId: string, body: Basics & { name?: string }, step?: number): Promise<Setup> {
  if (!API_CONFIGURED) { await pause(); return mock((s) => M.saveBasics(s, lineId, body, step)); }
  return api.put<Setup>(`/lines/${enc(lineId)}/setup/basics`, { body: { ...body, step } });
}
export async function savePeople(lineId: string, body: People, step?: number): Promise<Setup> {
  if (!API_CONFIGURED) { await pause(); return mock((s) => M.savePeople(s, lineId, body, step)); }
  return api.put<Setup>(`/lines/${enc(lineId)}/setup/people`, { body: { ...body, step } });
}
export async function saveStations(lineId: string, stations: StationDraft[], step?: number): Promise<Setup> {
  if (!API_CONFIGURED) { await pause(); return mock((s) => M.saveStations(s, lineId, stations, step)); }
  return api.put<Setup>(`/lines/${enc(lineId)}/setup/stations`, { body: { stations, step } });
}

export async function addMachine(lineId: string, body: MachineDraft): Promise<SetupMachine> {
  if (!API_CONFIGURED) {
    await pause();
    const next = await makeMachines(lineId, [{ name: body.name, criticality_class: body.criticality_class }]);
    return mock((s) => M.addMachine(s, lineId, body, next()));
  }
  return api.post<SetupMachine>(`/lines/${enc(lineId)}/setup/machines`, { body });
}
export async function updateMachine(machineId: string, patch: Partial<MachineDraft>): Promise<SetupMachine> {
  if (!API_CONFIGURED) { await pause(); return mock((s) => M.updateMachine(s, machineId, patch)); }
  return api.patch<SetupMachine>(`/machines/${enc(machineId)}/setup`, { body: patch });
}
export async function finishSetup(lineId: string): Promise<Setup> {
  if (!API_CONFIGURED) { await pause(); return mock((s) => M.finish(s, lineId)); }
  return api.post<Setup>(`/lines/${enc(lineId)}/setup/finish`, { body: {} });
}

export async function importAssets(lineId: string, rows: ImportRow[], sample = false): Promise<{ added: number; setup: Setup }> {
  if (!API_CONFIGURED) {
    await pause();
    const picked = sample ? M.SAMPLE_ROWS : rows;
    const next = await makeMachines(lineId, picked.map((r) => ({ name: r.machine, criticality_class: r.criticality_class })));
    return mock((s) => M.importRows(s, lineId, picked, next, sample));
  }
  return api.post<{ added: number; setup: Setup }>(`/lines/${enc(lineId)}/setup/import`, { body: sample ? { sample: true } : { rows } });
}

export async function listUnfinished(plantId?: string): Promise<{ line_id: string; name: string; step: number }[]> {
  if (!API_CONFIGURED) return mock((s) => M.unfinished(s, plantId));
  return api.get(`/line-setups/unfinished`, { query: plantId ? { plant_id: plantId } : undefined });
}

/** Every plant with its lines, for the "copy an existing line" picker. */
export async function plantsForNewLine(): Promise<{ id: string; name: string }[]> {
  return (await listPlants()).map((p) => ({ id: p.id, name: p.name }));
}
