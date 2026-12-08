/**
 * Floor app services. With the API configured they call services/api routes/floor.py; otherwise they run on
 * mock-floor.ts (localStorage) over the plant mock, so the demo build works end to end. Cards and scanned tokens
 * are saved on the phone (idb.ts) and served from there when there is no signal.
 */
import { api, ApiError, API_CONFIGURED, createClient } from "@/lib/api";
import { getLine, getPlant, listLines, listMachineDevices, listMachines, listPlants } from "@/features/plants/api";
import { cacheCard, cachedCard, cachedToken, cacheToken, forgetToken } from "./idb";
import { emptyFloorDb, floorOps, sampleCard, type MockFloorDb, type MockMachine } from "./mock-floor";
import type { Transport } from "./queue";
import type { FloorCard, FloorLogOut, FloorTag, PhotoOut, Resolved, SyncResponse } from "./types";

const MOCK_KEY = "cl.mock-floor.v1";
const enc = encodeURIComponent;
export const isMockMode = () => !API_CONFIGURED;

let memDb: MockFloorDb | null = null;
function withMock<T>(fn: (db: MockFloorDb) => T): T {
  if (!memDb) {
    try {
      const raw = typeof window !== "undefined" ? window.localStorage.getItem(MOCK_KEY) : null;
      memDb = raw ? (JSON.parse(raw) as MockFloorDb) : emptyFloorDb();
    } catch {
      memDb = emptyFloorDb();
    }
  }
  const out = fn(memDb);
  try { window.localStorage.setItem(MOCK_KEY, JSON.stringify(memDb)); } catch { /* keep in memory */ }
  return out;
}

export function isOffline(): boolean {
  return typeof navigator !== "undefined" && navigator.onLine === false;
}

function offlineCheck() {
  if (isOffline()) throw new ApiError("CLIENT_NETWORK", "No connection", 0, null);
}

/** No connection, timeout or server down: worth falling back to what the phone saved. */
function isNetwork(e: unknown): boolean {
  return !(e instanceof ApiError) || e.status === 0 || e.status >= 500;
}

function asApiError(e: unknown): unknown {
  const x = e as { status?: number; code?: string; message?: string };
  return x?.status ? new ApiError(x.code ?? "STORE_NOT_FOUND", x.message ?? "Not found", x.status, null) : e;
}

async function mockMachines(lineId?: string): Promise<MockMachine[]> {
  const plants = await listPlants();
  const out: MockMachine[] = [];
  for (const p of plants) {
    for (const l of await listLines(p.id)) {
      if (lineId && l.id !== lineId) continue;
      for (const m of await listMachines(l.id)) out.push({ id: m.id, name: m.name, line_id: l.id, line_name: l.name, plant_id: p.id, plant_name: p.name });
    }
  }
  return out;
}

// ---- scan and card ----

export interface CardResult { card: FloorCard; fromCache: boolean }

/** Scanned token -> machine. Offline, a token this phone resolved before still works. */
export async function resolveToken(token: string): Promise<Resolved & { fromCache?: boolean }> {
  try {
    offlineCheck();
    let r: Resolved;
    if (API_CONFIGURED) r = await api.get<Resolved>(`/floor/resolve/${enc(token)}`);
    else {
      const ms = await mockMachines();
      try { r = withMock((db) => floorOps.resolve(db, token, ms)); } catch (e) { throw asApiError(e); }
    }
    await cacheToken(token, r);
    return r;
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) await forgetToken(token);
    if (!isNetwork(e)) throw e;
    const hit = await cachedToken(token);
    if (hit) return { ...hit, fromCache: true };
    throw new ApiError("FLOOR_OFFLINE_UNKNOWN", "No connection, and this label has not been scanned on this device before.", 0, null);
  }
}

async function fetchCard(machineId: string): Promise<FloorCard> {
  if (API_CONFIGURED) return api.get<FloorCard>(`/machines/${enc(machineId)}/floor/card`);
  const m = (await mockMachines()).find((x) => x.id === machineId);
  if (!m) throw new ApiError("STORE_NOT_FOUND", "Machine not found", 404, null);
  const devices = await listMachineDevices(machineId).catch(() => []);
  return withMock((db) => sampleCard(db, m, devices.map((d) => ({ catalog: d.device.catalog_number }))));
}

/** The machine card: fresh when online (and saved for later), the saved copy when not. */
export async function loadCard(machineId: string): Promise<CardResult> {
  try {
    offlineCheck();
    const card = await fetchCard(machineId);
    await cacheCard(card);
    return { card, fromCache: false };
  } catch (e) {
    if (!isNetwork(e)) throw e;
    const hit = await cachedCard(machineId);
    if (hit) return { card: hit.card, fromCache: true };
    throw new ApiError("FLOOR_OFFLINE_UNKNOWN", "No connection, and this machine has not been opened on this device before.", 0, null);
  }
}

export async function machineLogs(machineId: string): Promise<FloorLogOut[]> {
  if (!API_CONFIGURED) return withMock((db) => floorOps.logs(db, machineId));
  return (await api.get<{ items: FloorLogOut[] }>(`/machines/${enc(machineId)}/floor/logs`, { query: { limit: 50 } })).items;
}

// ---- sync transport ----

export const transport: Transport = {
  async uploadPhoto(photoId, blob): Promise<PhotoOut> {
    offlineCheck();
    if (!API_CONFIGURED) return { photo_ref: `floor-photo-${photoId.replace(/-/g, "")}.jpg`, media_type: blob.type || "image/jpeg" };
    const form = new FormData();
    form.append("photo_id", photoId);
    form.append("file", blob, "photo");
    return api.post<PhotoOut>("/floor/photos", { form, timeoutMs: 120_000 });
  },
  async sync(logs): Promise<SyncResponse> {
    offlineCheck();
    if (!API_CONFIGURED) return withMock((db) => floorOps.sync(db, logs));
    return api.post<SyncResponse>("/floor/sync", { body: { logs } });
  },
};

// ---- labels (office side, online) ----

export async function listTags(lineId: string): Promise<FloorTag[]> {
  if (!API_CONFIGURED) return withMock((db) => floorOps.list(db, lineId));
  return (await api.get<{ items: FloorTag[] }>(`/lines/${enc(lineId)}/floor/tags`)).items;
}

export async function lineContext(lineId: string) {
  const line = await getLine(lineId);
  const [plant, machines] = await Promise.all([getPlant(line.plant_id), listMachines(line.id)]);
  return { line, plant, machines };
}

function filenameFrom(disposition: string | null, fallback: string): string {
  const m = disposition?.match(/filename="?([^";]+)"?/i);
  return m ? m[1] : fallback;
}

/** Issue labels for the line (or the machines named) and download the PDF sheet. Mock mode issues the codes only. */
export async function printLabels(lineId: string, machineIds?: string[]): Promise<{ file: string | null; count: number }> {
  if (!API_CONFIGURED) {
    const ms = (await mockMachines(lineId)).filter((m) => !machineIds || machineIds.includes(m.id));
    const tags = withMock((db) => floorOps.print(db, ms));
    return { file: null, count: tags.length };
  }
  let blob: Blob | null = null;
  let disposition: string | null = null;
  let count = 0;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      disposition = res.headers.get("Content-Disposition");
      count = Number(res.headers.get("X-Labels") ?? 0);
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 120_000,
  });
  await client.post(`/lines/${enc(lineId)}/floor/labels.pdf`, { body: { base_url: window.location.origin, machine_ids: machineIds ?? null } });
  const name = filenameFrom(disposition, "labels.pdf");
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
  return { file: name, count };
}

export async function revokeTag(tagId: string): Promise<FloorTag> {
  if (!API_CONFIGURED) return withMock((db) => floorOps.revoke(db, tagId));
  return api.post<FloorTag>(`/floor/tags/${enc(tagId)}/revoke`);
}

export async function reissueTag(machineId: string, lineId: string): Promise<FloorTag> {
  if (!API_CONFIGURED) {
    const m = (await mockMachines(lineId)).find((x) => x.id === machineId);
    if (!m) throw new ApiError("STORE_NOT_FOUND", "Machine not found", 404, null);
    return withMock((db) => floorOps.reissue(db, m));
  }
  return api.post<FloorTag>(`/machines/${enc(machineId)}/floor/tag/reissue`);
}
