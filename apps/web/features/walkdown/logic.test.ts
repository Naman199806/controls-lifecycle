import { test } from "node:test";
import assert from "node:assert/strict";
import { MOCK_RESULT } from "../../lib/mock";
import type { StoredDevice } from "../../lib/types";
import {
  UNASSIGNED, catalogDiffers, deviceState, groupByCabinet, latestByDevice, makeObservation, progress,
  seenDifference, splitCatalog, uuid,
} from "./logic";
import type { ObservationIn } from "./types";

const stored = (i: number, over: Partial<StoredDevice["device"]> = {}): StoredDevice => ({
  id: `dev-${i}`, machine_id: "m1", device: { ...MOCK_RESULT.devices[i % MOCK_RESULT.devices.length], ...over },
});
const DEVICES = MOCK_RESULT.devices.map((d, i) => ({ id: `dev-${i}`, machine_id: "m1", device: d }) as StoredDevice);
const at = (m: number) => new Date(Date.UTC(2026, 11, 7, 9, m)).toISOString();

test("uuid is a v4 string and unique", () => {
  const a = uuid(), b = uuid();
  assert.match(a, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  assert.notEqual(a, b);
});

test("groups devices into cabinets by parent, unassigned last, slots in order", () => {
  const extra = stored(1, { name: "Loose drive", parent: null, slot: null });
  const groups = groupByCabinet([...DEVICES, { ...extra, id: "dev-x" }]);
  assert.deepEqual(groups.map((g) => g.name), ["ENET_1", "Local", UNASSIGNED]);
  const local = groups.find((g) => g.name === "Local")!;
  assert.deepEqual(local.devices.map((d) => d.device.slot), [0, 1, 2, 3]);
  assert.equal(groups.at(-1)!.devices[0].id, "dev-x");
});

test("added devices join their cabinet, or Unassigned", () => {
  const add = makeObservation("add_device", { seen_catalog_number: "25B-D010N104", device_name: "Drive 3", cabinet: "Local" });
  const loose = makeObservation("add_device", { seen_catalog_number: "22F-A2P5N103", device_name: "Fan drive" });
  const groups = groupByCabinet(DEVICES, [add, loose]);
  assert.equal(groups.find((g) => g.name === "Local")!.added.length, 1);
  assert.equal(groups.find((g) => g.name === UNASSIGNED)!.added[0].device_name, "Fan drive");
});

test("device state: latest check wins; spares and notes do not count as checked", () => {
  const obs: ObservationIn[] = [
    { ...makeObservation("missing", { device_id: "dev-1" }), observed_at: at(1) },
    { ...makeObservation("confirm", { device_id: "dev-1" }), observed_at: at(2) },
    { ...makeObservation("spares", { device_id: "dev-2", spares_on_shelf: 3 }), observed_at: at(3) },
  ];
  const latest = latestByDevice(obs);
  assert.equal(deviceState(latest.get("dev-1")), "confirmed");
  assert.equal(deviceState(latest.get("dev-2")), "unchecked");
  assert.equal(latest.get("dev-2")!.spares, 3);
});

test("progress per machine counts checked devices", () => {
  const obs = [makeObservation("confirm", { device_id: "dev-0" }), makeObservation("wrong_part", { device_id: "dev-1", seen_catalog_number: "1756-EN2T" }),
    makeObservation("note", { note: "door latch" })];
  const p = progress(DEVICES, obs);
  assert.deepEqual(p, { checked: 2, total: 5, pct: 40, wrong: 1, missing: 0 });
  assert.deepEqual(progress([], []), { checked: 0, total: 0, pct: 0, wrong: 0, missing: 0 });
});

test("catalog comparison ignores case, spaces and missing series", () => {
  assert.deepEqual(splitCatalog(" 1756-ib16 / a"), { base: "1756-IB16", series: "A" });
  assert.equal(catalogDiffers("1756-IB16/A", "1756-ib16"), false);
  assert.equal(catalogDiffers("1756-IB16/A", "1756-IB16/B"), true);
  assert.equal(catalogDiffers("1756-IB16/A", "1756-IB16D/A"), true);
});

test("seen difference: wrong part, missing, AI read; a confirm means no difference", () => {
  const plc = DEVICES[2].device; // 1756-IB16/A
  assert.equal(seenDifference(plc, []), null);
  assert.equal(seenDifference(plc, [{ kind: "confirm", observed_at: at(1) }]), null);
  const wrong = seenDifference(plc, [{ kind: "wrong_part", seen_catalog_number: "1756-IB16/B", observed_at: at(1) }]);
  assert.equal(wrong?.kind, "wrong_part");
  assert.equal(wrong?.seen, "1756-IB16/B");
  assert.equal(seenDifference(plc, [{ kind: "missing", observed_at: at(1) }])?.kind, "missing");
  const ai = seenDifference(plc, [{ kind: "nameplate", origin: "nameplate_ai", seen_catalog_number: "1756-IB32/B", observed_at: at(1) }]);
  assert.equal(ai?.ai, true);
  // The newest observation decides; a later confirm clears an earlier wrong part.
  assert.equal(seenDifference(plc, [
    { kind: "wrong_part", seen_catalog_number: "1756-IB16/B", observed_at: at(1) },
    { kind: "confirm", observed_at: at(2) },
  ]), null);
});
