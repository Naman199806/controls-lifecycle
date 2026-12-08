import { test } from "node:test";
import assert from "node:assert/strict";
import { seedDb, mockOps } from "./mock-db";

test("seed covers the whole hierarchy: plant > line > machine > devices, plus a storeroom", () => {
  const db = seedDb();
  assert.ok(db.plants.length >= 1);
  const p = db.plants[0];
  const lines = mockOps.listLines(db, p.id);
  assert.ok(lines.length >= 1);
  const machines = mockOps.listMachines(db, lines[0].id);
  assert.ok(machines.length >= 1);
  assert.ok(mockOps.listDevices(db, machines[0].id).length >= 1);
  assert.ok(mockOps.listStorerooms(db, p.id).length >= 1);
});

test("seed has an empty plant and an empty machine so empty states can be demoed", () => {
  const db = seedDb();
  assert.ok(db.plants.some((p) => mockOps.listLines(db, p.id).length === 0));
  assert.ok(db.machines.some((m) => mockOps.listDevices(db, m.id).length === 0));
});

test("creates are scoped to their parent and get unique ids", () => {
  const db = seedDb();
  const p = mockOps.createPlant(db, { name: "Dayton", site_code: "DAY" });
  const l = mockOps.createLine(db, p.id, { name: "Line 1" });
  const m = mockOps.createMachine(db, l.id, { name: "Press 4", criticality: 4, downtime_cost_per_hour: 1200 });
  const s = mockOps.createStoreroom(db, p.id, { name: "Main crib" });
  assert.notEqual(p.id, db.plants[0].id);
  assert.deepEqual(mockOps.listLines(db, p.id).map((x) => x.name), ["Line 1"]);
  assert.equal(mockOps.listMachines(db, l.id)[0].criticality, 4);
  assert.equal(m.downtime_cost_per_hour, 1200);
  assert.equal(mockOps.listStorerooms(db, p.id)[0].id, s.id);
});

test("machine criticality and downtime default to null", () => {
  const db = seedDb();
  const m = mockOps.createMachine(db, db.lines[0].id, { name: "Mystery" });
  assert.equal(m.criticality, null);
  assert.equal(m.downtime_cost_per_hour, null);
  assert.deepEqual(Object.keys(m).sort(), ["criticality", "downtime_cost_per_hour", "id", "line_id", "name"]);
});

test("ingest upserts devices by name into the machine", () => {
  const db = seedDb();
  const empty = db.machines.find((m) => mockOps.listDevices(db, m.id).length === 0)!;
  const r1 = mockOps.ingest(db, empty.id);
  const n = mockOps.listDevices(db, empty.id).length;
  assert.equal(r1.devices_upserted, n);
  assert.ok(n > 0);
  mockOps.ingest(db, empty.id);
  assert.equal(mockOps.listDevices(db, empty.id).length, n, "re-upload must not duplicate devices");
});

test("coverage returns one match per device on the machine", () => {
  const db = seedDb();
  const m = db.machines.find((x) => mockOps.listDevices(db, x.id).length > 0)!;
  const cov = mockOps.coverage(db, m.id);
  assert.equal(cov.matches.length, mockOps.listDevices(db, m.id).length);
});

test("blank names are rejected", () => {
  const db = seedDb();
  assert.throws(() => mockOps.createPlant(db, { name: "  " }), /name/i);
});

test("seed looks like a whole plant: PLC cells next to a compressor, robot, CNC, torque tool and instrument", async () => {
  const { categoryOf, assetLifecycle } = await import("./equipment");
  const db = seedDb();
  const cats = db.machines.map(categoryOf);
  for (const c of ["plc_cell", "compressor", "robot_cell", "cnc_machine", "power_tools", "test_measurement"] as const) {
    assert.ok(cats.includes(c), c);
  }
  const vendors = db.machines.map((m) => assetLifecycle(m, true)?.manufacturer).filter(Boolean);
  assert.ok(vendors.includes("Atlas Copco") && vendors.includes("Haas Automation") && vendors.includes("Mitutoyo"));
  // equipment without a PLC project still has no devices: its own lifecycle carries its status
  const air = mockOps.getMachine(db, "mach-air")!;
  assert.equal(mockOps.listDevices(db, air.id).length, 0);
  assert.ok(assetLifecycle(air, true));
});
