/**
 * Offline stand-in for the walkdown API (mock mode: no NEXT_PUBLIC_INGEST_URL). Same rules as the
 * server: client ids, repeated ids come back as duplicates, a finished walkdown takes no new ones.
 */
import { ApiError } from "../../lib/api/client";
import { splitCatalog } from "./logic";
import type { ObservationIn, ObservationOut, RecordResult, Walkdown } from "./types";

export const MOCK_USER = "you (mock mode)";

export interface MockWalkDb { walks: Walkdown[]; obs: ObservationOut[] }

export const emptyWalkDb = (): MockWalkDb => ({ walks: [], obs: [] });

function find(db: MockWalkDb, id: string): Walkdown {
  const w = db.walks.find((x) => x.id === id);
  if (!w) throw new ApiError("STORE_NOT_FOUND", "Walkdown not found", 404, null);
  return w;
}

const count = (db: MockWalkDb, w: Walkdown): Walkdown => ({ ...w, observation_count: db.obs.filter((o) => o.walkdown_id === w.id).length });

export const walkOps = {
  start(db: MockWalkDb, machineId: string, id: string, now = new Date().toISOString()): Walkdown {
    let w = db.walks.find((x) => x.id === id);
    if (!w) {
      w = { id, machine_id: machineId, status: "open", started_by: MOCK_USER, started_at: now, finished_at: null, observation_count: 0 };
      db.walks.push(w);
    }
    return count(db, w);
  },
  record(db: MockWalkDb, walkdownId: string, batch: ObservationIn[], now = new Date().toISOString()): RecordResult {
    const w = find(db, walkdownId);
    const known = new Set(db.obs.map((o) => o.id));
    const fresh = batch.filter((o, i) => !known.has(o.id) && batch.findIndex((x) => x.id === o.id) === i);
    if (fresh.length && w.status !== "open") {
      throw new ApiError("STORE_INVALID_TRANSITION", "Walkdown is finished; start a new one to record more", 409, null);
    }
    for (const o of fresh) {
      const cat = o.seen_catalog_number ? splitCatalog(o.seen_catalog_number) : null;
      db.obs.push({
        ...o, walkdown_id: walkdownId, origin: o.origin ?? "person", seen_catalog_base: cat?.base ?? null,
        seen_series: cat?.series ?? null, observed_by: MOCK_USER, recorded_at: now,
      });
    }
    const accepted = fresh.map((o) => o.id);
    return { accepted, duplicates: [...new Set(batch.map((o) => o.id))].filter((id) => !accepted.includes(id)) };
  },
  finish(db: MockWalkDb, walkdownId: string, now = new Date().toISOString()): Walkdown {
    const w = find(db, walkdownId);
    if (w.status === "open") Object.assign(w, { status: "finished", finished_at: now });
    return count(db, w);
  },
  list(db: MockWalkDb, machineId?: string): Walkdown[] {
    return db.walks.filter((w) => !machineId || w.machine_id === machineId).map((w) => count(db, w));
  },
  forDevice(db: MockWalkDb, deviceId: string): ObservationOut[] {
    return db.obs.filter((o) => o.device_id === deviceId).sort((a, b) => b.observed_at.localeCompare(a.observed_at));
  },
};
