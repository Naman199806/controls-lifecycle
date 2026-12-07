import { test } from "node:test";
import assert from "node:assert/strict";
import { mockDeviceId, stableId, UUID_RE } from "./mock-ids";

test("stableId is UUID-shaped and the same for the same parts", () => {
  const a = stableId("device", "mach-filler", "ENET_1");
  assert.match(a, UUID_RE);
  assert.equal(a[14], "8");
  assert.ok("89ab".includes(a[19]));
  assert.equal(stableId("device", "mach-filler", "ENET_1"), a);
});

test("different parts give different ids, and part boundaries matter", () => {
  const ids = new Set(["Local", "ENET_1", "DI_Slot2", "DO_Slot3", "Filler_VFD"].map((n) => mockDeviceId("mach-filler", n)));
  assert.equal(ids.size, 5);
  assert.notEqual(stableId("ab", "c"), stableId("a", "bc"));
  assert.notEqual(mockDeviceId("mach-filler", "Local"), mockDeviceId("mach-press", "Local"));
});

test("a device id never contains the tag name", () => {
  const id = mockDeviceId("mach-filler", "DO_Slot3");
  assert.ok(!id.includes("DO_Slot3") && !id.includes("Slot"));
});
