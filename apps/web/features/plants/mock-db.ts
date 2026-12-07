/**
 * Offline mock of the plant hierarchy (plant > line > machine > devices, plus storerooms).
 * Pure operations over a plain db object so they can be unit-tested; api.ts persists the db
 * in sessionStorage when the API is not configured.
 */
import { MOCK_ITEMS, MOCK_RESULT, mockMatch } from "../../lib/mock";
import type { Match } from "../../lib/types";
import type {
  Line, Machine, MachineIn, MachineIngestResult, Plant, StoredDevice, Storeroom,
} from "./types";

export interface MockDb {
  plants: Plant[];
  lines: Line[];
  machines: Machine[];
  storerooms: Storeroom[];
  devices: StoredDevice[];
  seq: number;
}

const NOW = "2026-01-15T08:00:00Z";

function nextId(db: MockDb, prefix: string): string {
  db.seq += 1;
  return `${prefix}-${db.seq}`;
}

function cleanName(name: string): string {
  const n = (name ?? "").trim();
  if (!n) throw new Error("A name is required.");
  return n;
}

function upsertDevices(db: MockDb, machineId: string, documentId: string | null): number {
  const now = new Date().toISOString();
  let n = 0;
  for (const device of MOCK_RESULT.devices) {
    const existing = db.devices.find((x) => x.machine_id === machineId && x.device.name === device.name);
    if (existing) {
      existing.device = device;
      existing.last_seen_at = now;
      existing.source_document_id = documentId;
    } else {
      db.devices.push({
        id: nextId(db, "dev"), machine_id: machineId, device,
        first_seen_at: now, last_seen_at: now, source_document_id: documentId,
      });
    }
    n += 1;
  }
  return n;
}

export function seedDb(): MockDb {
  const db: MockDb = { plants: [], lines: [], machines: [], storerooms: [], devices: [], seq: 0 };
  db.plants.push(
    { id: "plant-akron", name: "Akron Assembly", site_code: "AKR", created_at: NOW },
    { id: "plant-toledo", name: "Toledo (new site)", site_code: "TOL", created_at: NOW },
  );
  db.lines.push(
    { id: "line-a1", plant_id: "plant-akron", name: "Filler line 1" },
    { id: "line-a2", plant_id: "plant-akron", name: "Packaging line 2" },
  );
  const m = (id: string, line_id: string, name: string, extra: Partial<Machine>): Machine => ({
    id, line_id, name, oem: null, model: null, serial_number: null, category: "other", criticality: null, ...extra,
  });
  db.machines.push(
    m("mach-filler", "line-a1", "Filler PLC cell", { oem: "Krones", model: "Modulfill", category: "plc_cell", criticality: 5 }),
    m("mach-press", "line-a1", "Cap press", { category: "servo_press", criticality: 3 }),
    m("mach-wrap", "line-a2", "Case wrapper", { category: "conveyor", criticality: 2 }),
  );
  db.storerooms.push({ id: "store-akron", plant_id: "plant-akron", name: "Akron main crib" });
  upsertDevices(db, "mach-filler", "doc-seed");
  return db;
}

export const mockOps = {
  listPlants: (db: MockDb): Plant[] => db.plants,
  getPlant: (db: MockDb, id: string): Plant | undefined => db.plants.find((p) => p.id === id),
  listLines: (db: MockDb, plantId: string): Line[] => db.lines.filter((l) => l.plant_id === plantId),
  getLine: (db: MockDb, id: string): Line | undefined => db.lines.find((l) => l.id === id),
  listMachines: (db: MockDb, lineId: string): Machine[] => db.machines.filter((m) => m.line_id === lineId),
  getMachine: (db: MockDb, id: string): Machine | undefined => db.machines.find((m) => m.id === id),
  listDevices: (db: MockDb, machineId: string): StoredDevice[] => db.devices.filter((d) => d.machine_id === machineId),
  listStorerooms: (db: MockDb, plantId: string): Storeroom[] => db.storerooms.filter((s) => s.plant_id === plantId),

  createPlant(db: MockDb, body: { name: string; site_code?: string | null }): Plant {
    const p: Plant = { id: nextId(db, "plant"), name: cleanName(body.name), site_code: body.site_code?.trim() || null, created_at: new Date().toISOString() };
    db.plants.push(p);
    return p;
  },
  createLine(db: MockDb, plantId: string, body: { name: string }): Line {
    const l: Line = { id: nextId(db, "line"), plant_id: plantId, name: cleanName(body.name) };
    db.lines.push(l);
    return l;
  },
  createMachine(db: MockDb, lineId: string, body: MachineIn): Machine {
    const m: Machine = {
      id: nextId(db, "mach"), line_id: lineId, name: cleanName(body.name),
      oem: body.oem?.trim() || null, model: body.model?.trim() || null, serial_number: body.serial_number?.trim() || null,
      category: body.category ?? "other", criticality: body.criticality ?? null,
    };
    db.machines.push(m);
    return m;
  },
  createStoreroom(db: MockDb, plantId: string, body: { name: string }): Storeroom {
    const s: Storeroom = { id: nextId(db, "store"), plant_id: plantId, name: cleanName(body.name) };
    db.storerooms.push(s);
    return s;
  },
  ingest(db: MockDb, machineId: string): MachineIngestResult {
    const document_id = nextId(db, "doc");
    return { document_id, devices_upserted: upsertDevices(db, machineId, document_id), warnings: [] };
  },
  coverage(db: MockDb, machineId: string): { matches: Match[] } {
    const devices = mockOps.listDevices(db, machineId).map((d) => d.device);
    return { matches: mockMatch(devices, MOCK_ITEMS) };
  },
};
