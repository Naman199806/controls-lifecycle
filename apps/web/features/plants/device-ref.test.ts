import { test } from "node:test";
import assert from "node:assert/strict";
import { buildDeviceIndex, deviceHref, resolveDeviceRef, storedIdFor } from "./device-ref";
import { mockOps, seedDb } from "./mock-db";
import { UUID_RE } from "../../lib/mock-ids";

const notFound = Object.assign(new Error("Device not found"), { status: 404 });

test("seeded mock devices have stable UUID-style ids, never the tag name", () => {
  const a = seedDb(), b = seedDb();
  const ids = a.devices.map((d) => d.id);
  assert.ok(ids.length > 0);
  for (const d of a.devices) {
    assert.match(d.id, UUID_RE);
    assert.ok(!d.id.includes(d.device.name));
    assert.equal(deviceHref(d.id), `/devices/${d.id}`);
  }
  assert.deepEqual(b.devices.map((d) => d.id), ids);
  assert.equal(new Set(ids).size, ids.length);
});

test("re-ingesting keeps the same device ids", () => {
  const db = seedDb();
  const before = db.devices.map((d) => d.id);
  mockOps.ingest(db, "mach-filler");
  assert.deepEqual(db.devices.map((d) => d.id), before);
  mockOps.ingest(db, "mach-press");
  const press = mockOps.listDevices(db, "mach-press");
  assert.ok(press.every((d) => !before.includes(d.id)));
});

test("resolveDeviceRef: an id resolves to its stored device", async () => {
  const db = seedDb();
  const d = db.devices[1];
  const ref = await resolveDeviceRef(d.id, async (id) => mockOps.getDevice(db, id) ?? Promise.reject(notFound));
  assert.equal(ref.stored?.id, d.id);
  assert.equal(ref.name, d.device.name);
});

test("resolveDeviceRef: old tag-name links and unknown ids fall back to the name", async () => {
  const never = async () => { throw new Error("should not be called"); };
  assert.deepEqual(await resolveDeviceRef("ENET_1", never), { stored: null, name: "ENET_1" });
  const gone = "00000000-0000-4000-8000-000000000000";
  assert.deepEqual(await resolveDeviceRef(gone, async () => { throw notFound; }), { stored: null, name: gone });
});

test("resolveDeviceRef: other errors propagate (shown as an error, not 'not found')", async () => {
  const boom = Object.assign(new Error("down"), { status: 500 });
  await assert.rejects(resolveDeviceRef("00000000-0000-4000-8000-000000000000", async () => { throw boom; }), /down/);
});

test("device index maps name + catalog number to the stored id", () => {
  const db = seedDb();
  const idx = buildDeviceIndex(db.devices);
  const d = db.devices[0];
  assert.equal(storedIdFor(idx, d.device), d.id);
  assert.equal(storedIdFor(idx, { name: d.device.name, catalog_number: "OTHER" }), null);
  assert.equal(storedIdFor(idx, { name: "Nope", catalog_number: d.device.catalog_number }), null);
});
