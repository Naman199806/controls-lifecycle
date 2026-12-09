/**
 * Mock mode of the floor app (no API configured): labels, cards and synced logs kept in localStorage so the
 * whole flow works in the demo build: print (codes only), scan, card, log, offline queue, sync. Same rules as the
 * API: random tokens, revoked tokens resolve to nothing, a repeat is a duplicate and an edit is a conflict.
 * Sample content is labelled "Sample data" on screen.
 */
import { newId } from "./logic";
import type { FloorCard, FloorLogIn, FloorLogOut, FloorTag, Resolved, SyncResponse } from "./types";

export interface MockMachine { id: string; name: string; line_id: string; line_name: string; plant_id: string; plant_name: string }

export interface MockFloorDb {
  tags: (FloorTag & { line_id: string })[];
  logs: (FloorLogOut & { key: string })[];
}

export const emptyFloorDb = (): MockFloorDb => ({ tags: [], logs: [] });

export function mockToken(): string {
  const abc = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";
  const bytes = new Uint8Array(22);
  globalThis.crypto?.getRandomValues?.(bytes);
  return Array.from(bytes, (b, i) => abc[(b || Math.floor(Math.random() * 256) + i) % 64]).join("");
}

function notFound(message: string): never {
  const e = new Error(message) as Error & { status: number; code: string };
  e.status = 404;
  e.code = "STORE_NOT_FOUND";
  throw e;
}

const live = (db: MockFloorDb, machineId: string) => db.tags.find((t) => t.machine_id === machineId && !t.revoked);

export const floorOps = {
  print(db: MockFloorDb, machines: MockMachine[], now = new Date().toISOString()): FloorTag[] {
    return [...machines].sort((a, b) => a.name.localeCompare(b.name)).map((m) => {
      let t = live(db, m.id);
      if (!t) {
        t = { id: newId(), machine_id: m.id, machine_name: m.name, line_id: m.line_id, token: mockToken(), printed_at: null, revoked: false, revoked_at: null, created_at: now };
        db.tags.push(t);
      }
      t.printed_at = now;
      return t;
    });
  },
  list(db: MockFloorDb, lineId: string): FloorTag[] {
    return db.tags.filter((t) => t.line_id === lineId && !t.revoked).sort((a, b) => a.machine_name.localeCompare(b.machine_name));
  },
  revoke(db: MockFloorDb, tagId: string): FloorTag {
    const t = db.tags.find((x) => x.id === tagId) ?? notFound("Label not found");
    if (!t.revoked) Object.assign(t, { revoked: true, revoked_at: new Date().toISOString() });
    return t;
  },
  reissue(db: MockFloorDb, m: MockMachine): FloorTag {
    const old = live(db, m.id);
    if (old) floorOps.revoke(db, old.id);
    return floorOps.print(db, [m])[0];
  },
  resolve(db: MockFloorDb, token: string, machines: MockMachine[]): Resolved {
    const t = db.tags.find((x) => x.token === token) ?? notFound("Label not found");
    if (t.revoked) notFound("This label was revoked; print a new one from the line's labels page");
    const m = machines.find((x) => x.id === t.machine_id) ?? notFound("Label not found");
    return { tag_id: t.id, machine_id: m.id, machine_name: m.name, line_id: m.line_id, line_name: m.line_name, plant_id: m.plant_id, plant_name: m.plant_name };
  },
  sync(db: MockFloorDb, logs: FloorLogIn[]): SyncResponse {
    const r: SyncResponse = { accepted: [], duplicates: [], conflicts: [] };
    for (const l of logs) {
      const key = JSON.stringify({ ...l, client_id: undefined });
      const same = db.logs.filter((x) => x.client_id === l.client_id);
      if (same.some((x) => x.key === key)) { r.duplicates.push(l.client_id); continue; }
      const id = newId();
      const row: FloorLogOut & { key: string } = {
        id, key, client_id: l.client_id, machine_id: l.machine_id, conflict_of: same[0]?.id ?? null, tag_id: l.tag_id ?? null,
        note: l.note ?? null, voice_text: l.voice_text ?? null, photo_url: null, photo_caption: l.photo_caption ?? null,
        parts_used: l.parts_used.map((p) => ({ catalog_number: p.catalog_number.toUpperCase(), series: null, raw: p.catalog_number, quantity: p.quantity })),
        minutes: l.minutes ?? null, started_at: l.started_at ?? null, logged_at: l.logged_at,
        stock_status: l.parts_used.length ? "proposed" : "none", stock_note: null, stock_decided_at: null, logged_by: null,
        created_at: new Date().toISOString(),
      };
      db.logs.push(row);
      (same.length ? r.conflicts : r.accepted).push(row);
    }
    return r;
  },
  logs(db: MockFloorDb, machineId: string, limit = 50): FloorLogOut[] {
    return db.logs.filter((x) => x.machine_id === machineId).sort((a, b) => b.logged_at.localeCompare(a.logged_at)).slice(0, limit);
  },
};

const DAY = 86_400_000;
const ago = (ms: number) => new Date(Date.now() - ms).toISOString();

/** Sample card content for the demo machines (stable, so screenshots and tests are repeatable). */
export function sampleCard(db: MockFloorDb, m: MockMachine, devices: { catalog: string }[]): FloorCard {
  const filler = m.id === "mach-filler";
  const counts = new Map<string, number>();
  for (const d of devices) counts.set(d.catalog, (counts.get(d.catalog) ?? 0) + 1);
  const shelf = (c: string) => [...c].reduce((n, ch) => n + ch.charCodeAt(0), 0) % 4;
  const spares = [...counts.entries()].sort().slice(0, 8).map(([c, n]) => ({
    catalog_number: c, series: null, raw_catalog_number: c, installed: n, on_shelf: shelf(c),
    locations: shelf(c) ? [{ storeroom: "Akron main crib", bin: `B-${(shelf(c) * 7) % 30 + 1}` }] : [],
  }));
  return {
    machine: { id: m.id, name: m.name, line_id: m.line_id, line_name: m.line_name, plant_id: m.plant_id, plant_name: m.plant_name },
    open_faults: filler
      ? [{ id: "inc-f1", title: "Filler stops on low air pressure", status: "open", severity: 2, fault_code: "F-217", started_at: ago(DAY / 8) }]
      : [],
    fixes: filler
      ? [
          { source: "incident", id: "inc-x3", title: "Bottle jam at the star wheel", fix: "Reset the star wheel guard switch and cleaned the photo eye.", fault_code: "F-104", done_at: ago(3 * DAY) },
          { source: "incident", id: "inc-x2", title: "Filler stops on low air pressure", fix: "Replaced the cracked air line at the main regulator.", fault_code: "F-217", done_at: ago(11 * DAY) },
          { source: "work_order", id: "wo-x1", title: "WO-48211", fix: "Swapped the output card in slot 4 (1756-OB16E).", fault_code: null, done_at: ago(26 * DAY) },
        ]
      : [{ source: "work_order", id: `wo-${m.id}`, title: "WO-47102", fix: "Greased the bearings and checked the belt tension.", fault_code: null, done_at: ago(40 * DAY) }],
    spares,
    sops: [
      { id: "sop-capjam", title: filler ? "Clear a cap jam on the filler" : `Restart ${m.name} after a stop`, kind: "sop", fault_code: filler ? "F-104" : null, version: 2 },
      { id: "opl-inserts", title: "Lockout before reaching into the machine", kind: "opl", fault_code: null, version: 1 },
    ],
    recent_logs: floorOps.logs(db, m.id, 5),
    line_main: filler
      ? [{ label: "line main", title: "Filler: low air pressure, F-217", kind: "troubleshooting", revision: "B",
           text: "1. Check the main regulator reads 6 bar.\n2. Look for a cracked air line at the regulator.\n3. Reset F-217 on the HMI.",
           library_item_id: "lm-filler-1", workspace_item_id: null }]
      : [],
    fetched_at: new Date().toISOString(),
  };
}
