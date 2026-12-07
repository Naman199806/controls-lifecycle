import { test } from "node:test";
import assert from "node:assert/strict";
import { mockVerdict } from "./mock-verdict";
import type { Device } from "./types";

const dev = { name: "DI_Slot2", catalog_number: "1756-IB16", raw_catalog_number: "1756-IB16/A", series: "A", firmware: "3.1" } as Device;

test("same catalog + series -> compatible, with synthetic citation", () => {
  const v = mockVerdict(dev, { catalog_number: "1756-ib16/A", series: "a", firmware: "3.1" });
  assert.equal(v.result, "compatible");
  assert.ok(v.citations?.length && v.citations.every((c) => c.synthetic));
});
test("different catalog -> not_compatible", () => {
  assert.equal(mockVerdict(dev, { catalog_number: "1756-OB16", series: "A" }).result, "not_compatible");
});
test("series mismatch -> needs_review", () => {
  assert.equal(mockVerdict(dev, { catalog_number: "1756-IB16", series: "B" }).result, "needs_review");
});
test("missing series -> needs_review", () => {
  assert.equal(mockVerdict(dev, { catalog_number: "1756-IB16" }).result, "needs_review");
});
test("firmware mismatch -> needs_review with reason", () => {
  const v = mockVerdict(dev, { catalog_number: "1756-IB16", series: "A", firmware: "4.0" });
  assert.equal(v.result, "needs_review");
  assert.match(v.reasons!.join(" "), /Firmware/);
});
test("every non-empty verdict cites a rule", () => {
  for (const c of [{ catalog_number: "X" }, { catalog_number: "1756-IB16", series: "A" }, { catalog_number: "1756-IB16" }])
    assert.ok(mockVerdict(dev, c).citations!.length > 0);
});
