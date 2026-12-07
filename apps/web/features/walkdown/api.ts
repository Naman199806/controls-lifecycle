/**
 * Walkdown services. With the API configured they call the walkdown routes; otherwise they run on
 * a mock kept in localStorage, so mock mode works end to end (start, observe, sync, finish).
 * Also holds the phone-side record of each machine's current walkdown (what this phone saw).
 */
import { api, API_CONFIGURED } from "@/lib/api";
import { emptyWalkDb, walkOps, type MockWalkDb } from "./mock-walkdowns";
import { safeStorage, type KV, type Transport } from "./queue";
import type { ObservationIn, ObservationOut, Page, RecordResult, Walkdown } from "./types";

const MOCK_KEY = "cl.mock-walkdowns.v1";
const LOCAL_KEY = "cl.walkdowns.local.v1";
const enc = encodeURIComponent;

let memDb: MockWalkDb | null = null;

function withMock<T>(fn: (db: MockWalkDb) => T): T {
  const store = safeStorage();
  if (!memDb) {
    try {
      const raw = store?.getItem(MOCK_KEY);
      memDb = raw ? (JSON.parse(raw) as MockWalkDb) : emptyWalkDb();
    } catch {
      memDb = emptyWalkDb();
    }
  }
  const out = fn(memDb);
  try { store?.setItem(MOCK_KEY, JSON.stringify(memDb)); } catch { /* keep in memory */ }
  return out;
}

/** Mock mode only: pretend the phone has no signal, so the queue can be shown and retried. */
let mockOffline = false;
export function setMockOffline(v: boolean) { mockOffline = v; }
export const isMockMode = () => !API_CONFIGURED;

function offlineCheck() {
  if (mockOffline || (typeof navigator !== "undefined" && navigator.onLine === false)) throw new TypeError("Offline");
}

export const transport: Transport = {
  async start(machineId, id) {
    offlineCheck();
    if (!API_CONFIGURED) return withMock((db) => walkOps.start(db, machineId, id));
    return api.post<Walkdown>(`/machines/${enc(machineId)}/walkdowns`, { body: { id } });
  },
  async record(walkdownId, observations): Promise<RecordResult> {
    offlineCheck();
    if (!API_CONFIGURED) return withMock((db) => walkOps.record(db, walkdownId, observations));
    return api.post<RecordResult>(`/walkdowns/${enc(walkdownId)}/observations`, { body: { observations } });
  },
  async finish(walkdownId) {
    offlineCheck();
    if (!API_CONFIGURED) return withMock((db) => walkOps.finish(db, walkdownId));
    return api.post<Walkdown>(`/walkdowns/${enc(walkdownId)}/finish`);
  },
};

export async function listWalkdowns(machineId: string): Promise<Walkdown[]> {
  if (!API_CONFIGURED) return withMock((db) => walkOps.list(db, machineId));
  const page = await api.get<Page<Walkdown>>("/walkdowns", { query: { machine_id: machineId, limit: 50 } });
  return page.items;
}

/** Newest observations of one device ("Seen in walkdown"). */
export async function deviceObservations(deviceId: string): Promise<ObservationOut[]> {
  if (!API_CONFIGURED) return withMock((db) => walkOps.forDevice(db, deviceId));
  const page = await api.get<Page<ObservationOut>>(`/devices/${enc(deviceId)}/observations`, { query: { limit: 20 } });
  return page.items;
}

// ---- What this phone saw, per machine (drives progress while offline) ----

export interface LocalWalkdown {
  id: string;
  machineId: string;
  machineName: string;
  startedAt: string;
  finished: boolean;
  observations: ObservationIn[];
}

export function loadLocal(store: KV | null = safeStorage()): Record<string, LocalWalkdown> {
  try {
    const raw = store?.getItem(LOCAL_KEY);
    const v = raw ? JSON.parse(raw) : {};
    return v && typeof v === "object" && !Array.isArray(v) ? v : {};
  } catch {
    return {};
  }
}

export function saveLocal(all: Record<string, LocalWalkdown>, store: KV | null = safeStorage()): void {
  try { store?.setItem(LOCAL_KEY, JSON.stringify(all)); } catch { /* keep in memory */ }
}
