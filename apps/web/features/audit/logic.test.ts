import { test } from "node:test";
import assert from "node:assert/strict";
import { AREAS, areaSearch, detailParts, deviceLabel } from "./logic";

test("every area has a label and a search text the API understands", () => {
  assert.deepEqual(AREAS.map((a) => a.id), ["tickets", "line_book", "routing", "permissions", "connections", "links"]);
  for (const a of AREAS) assert.ok(a.label && a.q.length > 0 && a.q.length <= 200);
});

test("an area turns into the search box text, an empty area into nothing", () => {
  assert.equal(areaSearch("permissions"), "permission");
  assert.equal(areaSearch("links"), "link");
  assert.equal(areaSearch(""), undefined);
  assert.equal(areaSearch("nonsense"), undefined);
});

test("detail shows device, ip and a before/after summary in plain words", () => {
  const parts = detailParts({ device: "phone", ip: "203.0.113.9", before: { denied: 0 }, after: { denied: 2, rules: ["tickets.close:maintenance"] } });
  assert.ok(parts.includes("Phone · 203.0.113.9"));
  assert.ok(parts.some((p) => p.startsWith("before: denied 0")));
  assert.ok(parts.some((p) => p.startsWith("after: denied 2")));
  assert.deepEqual(detailParts({}), []);
  assert.deepEqual(detailParts({ device: "script" }), ["Script"]);
});

test("device labels", () => {
  assert.equal(deviceLabel("tablet"), "Tablet");
  assert.equal(deviceLabel("unknown"), "Unknown device");
  assert.equal(deviceLabel(undefined), "");
});
