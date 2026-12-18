/**
 * Plant hierarchy services (contract v3). When the API is not configured, everything runs on the
 * offline mock db, kept in sessionStorage so creates and uploads survive navigation.
 */
import { api, ApiError, API_CONFIGURED, type JobCallbacks } from "@/lib/api";
import { runJob } from "@/lib/api/jobs";
import { fetchAll } from "@/lib/api/paginate";
import { mockOps, seedDb, type MockDb } from "./mock-db";
import type { Line, Machine, MachineIn, MachineIngestResult, Match, Page, Plant, StoredDevice, Storeroom } from "@/lib/types";

// v2: mock devices got stable UUID-style ids (brief 57); older sessions reseed.
const KEY = "cl.mock-plants.v2";
let memDb: MockDb | null = null;

function loadDb(): MockDb {
  if (memDb) return memDb;
  try {
    const raw = typeof window !== "undefined" ? window.sessionStorage.getItem(KEY) : null;
    memDb = raw ? (JSON.parse(raw) as MockDb) : seedDb();
  } catch {
    memDb = seedDb();
  }
  return memDb;
}

function withDb<T>(fn: (db: MockDb) => T): T {
  const db = loadDb();
  const out = fn(db);
  try {
    if (typeof window !== "undefined") window.sessionStorage.setItem(KEY, JSON.stringify(db));
  } catch {}
  return out;
}

function notFound(what: string): never {
  throw new ApiError("NOT_FOUND", `${what} not found`, 404, null);
}

/** 404/405: the route is not in this API version (contract v3 lacks some single-item GETs). */
function isMissingRoute(e: unknown): boolean {
  return e instanceof ApiError && (e.status === 404 || e.status === 405);
}

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const enc = encodeURIComponent;

/** Follows next_cursor until the list is complete (capped so a bad cursor can't loop forever). */
async function all<T>(path: string): Promise<T[]> {
  const out: T[] = [];
  let cursor: string | undefined;
  for (let i = 0; i < 50; i++) {
    const page = await api.get<Page<T>>(path, { query: { limit: 200, cursor } });
    out.push(...page.items);
    if (!page.next_cursor) break;
    cursor = page.next_cursor;
  }
  return out;
}

export async function listPlants(): Promise<Plant[]> {
  if (!API_CONFIGURED) return withDb((db) => [...mockOps.listPlants(db)]);
  return all<Plant>("/plants");
}

export async function getPlant(id: string): Promise<Plant> {
  if (!API_CONFIGURED) return withDb((db) => mockOps.getPlant(db, id) ?? notFound("Plant"));
  try {
    return await api.get<Plant>(`/plants/${enc(id)}`);
  } catch (e) {
    if (!isMissingRoute(e)) throw e;
    return (await listPlants()).find((p) => p.id === id) ?? notFound("Plant");
  }
}

export async function createPlant(body: { name: string; site_code?: string }): Promise<Plant> {
  if (!API_CONFIGURED) return withDb((db) => mockOps.createPlant(db, body));
  return api.post<Plant>("/plants", { body });
}

export async function listLines(plantId: string): Promise<Line[]> {
  if (!API_CONFIGURED) return withDb((db) => [...mockOps.listLines(db, plantId)]);
  return all<Line>(`/plants/${enc(plantId)}/lines`);
}

export async function getLine(id: string): Promise<Line> {
  if (!API_CONFIGURED) return withDb((db) => mockOps.getLine(db, id) ?? notFound("Line"));
  // The contract has no GET /lines/{id}: asking for it first logged a 404 on every line and machine
  // page (brief 112 live audit). Find the line through the plants instead (fine at plant scale).
  for (const p of await listPlants()) {
    const hit = (await listLines(p.id)).find((l) => l.id === id);
    if (hit) return hit;
  }
  return notFound("Line");
}

export async function createLine(plantId: string, body: { name: string }): Promise<Line> {
  if (!API_CONFIGURED) return withDb((db) => mockOps.createLine(db, plantId, body));
  return api.post<Line>(`/plants/${enc(plantId)}/lines`, { body });
}

/** The contract has POST but no GET for storerooms yet: asking anyway logged a 405 on every spares
 *  page (brief 112 live audit), so none are listed until the API adds the route. */
export async function listStorerooms(plantId: string): Promise<Storeroom[]> {
  if (!API_CONFIGURED) return withDb((db) => [...mockOps.listStorerooms(db, plantId)]);
  return [];
}

export async function createStoreroom(plantId: string, body: { name: string }): Promise<Storeroom> {
  if (!API_CONFIGURED) return withDb((db) => mockOps.createStoreroom(db, plantId, body));
  return api.post<Storeroom>(`/plants/${enc(plantId)}/storerooms`, { body });
}

export async function listMachines(lineId: string): Promise<Machine[]> {
  if (!API_CONFIGURED) return withDb((db) => [...mockOps.listMachines(db, lineId)]);
  return all<Machine>(`/lines/${enc(lineId)}/machines`);
}

export async function getMachine(id: string): Promise<Machine> {
  if (!API_CONFIGURED) return withDb((db) => mockOps.getMachine(db, id) ?? notFound("Machine"));
  return api.get<Machine>(`/machines/${enc(id)}`);
}

export async function createMachine(lineId: string, body: MachineIn): Promise<Machine> {
  if (!API_CONFIGURED) return withDb((db) => mockOps.createMachine(db, lineId, body));
  return api.post<Machine>(`/lines/${enc(lineId)}/machines`, { body });
}

/** Offline demo only (brief 261): set criticality on sample machines. Signed in, the bulk route does this on the server. */
export async function demoSetCriticality(ids: string[], value: number | null): Promise<void> {
  withDb((db) => mockOps.setCriticality(db, ids, value));
}

export async function listMachineDevices(machineId: string): Promise<StoredDevice[]> {
  if (!API_CONFIGURED) return withDb((db) => [...mockOps.listDevices(db, machineId)]);
  return all<StoredDevice>(`/machines/${enc(machineId)}/devices`);
}

/** One stored device by id (GET /devices/{id}). */
/** Every device of a plant in a few pages (brief 220); the plant page used to ask once per machine. */
export async function listPlantDevices(plantId: string): Promise<StoredDevice[]> {
  return fetchAll<StoredDevice>((path, o) => api.get(path, o), `/plants/${enc(plantId)}/devices`, 500);
}

export async function getDevice(id: string): Promise<StoredDevice> {
  if (!API_CONFIGURED) return withDb((db) => mockOps.getDevice(db, id) ?? notFound("Device"));
  return api.get<StoredDevice>(`/devices/${enc(id)}`);
}

/** POST /machines/{id}/ingest (202 + job), polled to completion. */
export async function ingestIntoMachine(machineId: string, file: File, cb: JobCallbacks = {}): Promise<MachineIngestResult> {
  if (!API_CONFIGURED) {
    for (const s of ["queued", "running"] as const) {
      cb.onState?.(s);
      await pause(400);
    }
    const r = withDb((db) => mockOps.ingest(db, machineId));
    cb.onState?.("succeeded");
    return r;
  }
  const form = new FormData();
  form.append("file", file);
  const r = await runJob<MachineIngestResult>(api, `/machines/${enc(machineId)}/ingest`, form, cb);
  if (r === null) throw new ApiError("NOT_FOUND", "This API does not support machine uploads yet.", 404, null);
  return r;
}

export async function machineCoverage(machineId: string, storeroomId?: string): Promise<Match[]> {
  if (!API_CONFIGURED) return withDb((db) => mockOps.coverage(db, machineId).matches);
  // The API needs a storeroom_id; without one it answers 422 (brief 112 live audit). No storeroom
  // known means nothing on the shelf to match yet.
  if (!storeroomId) return [];
  const r = await api.get<{ matches: Match[] }>(`/machines/${enc(machineId)}/coverage`, { query: { storeroom_id: storeroomId } });
  return r.matches;
}
