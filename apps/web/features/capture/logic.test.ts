import { test } from "node:test";
import assert from "node:assert/strict";
import { MOCK_NAMEPLATE } from "../../lib/mock";
import {
  addCapture, CAPTURES_KEY, displayCatalog, draftFrom, FIELDS, fieldFlag, imageProblem, loadCaptures, pct, saveCaptures,
} from "./logic";

test("image checks: type and 10 MB cap", () => {
  assert.equal(imageProblem({ type: "image/jpeg", size: 1000 }), null);
  assert.match(imageProblem({ type: "image/gif", size: 1000 })!, /JPEG, PNG or WebP/);
  assert.match(imageProblem({ type: "image/png", size: 11 * 1024 * 1024 })!, /10 MB/);
});

test("draft copies every field, nulls become empty strings", () => {
  const d = draftFrom(MOCK_NAMEPLATE);
  assert.equal(Object.keys(d).length, FIELDS.length);
  assert.equal(d.catalog_number_normalized, "1756-IB16");
  assert.equal(d.firmware, "");
});

test("field flags: unreadable beats confidence, low below 0.6", () => {
  assert.equal(fieldFlag(MOCK_NAMEPLATE, "firmware"), "unreadable");
  assert.equal(fieldFlag(MOCK_NAMEPLATE, "serial_number"), "low");
  assert.equal(fieldFlag(MOCK_NAMEPLATE, "manufacturer"), "ok");
  assert.equal(fieldFlag(MOCK_NAMEPLATE, "catalog_number_normalized"), "none");
  assert.equal(pct(0.756), "76%");
  assert.equal(pct(null), null);
});

test("saved captures round-trip, newest first, tolerate bad storage", () => {
  const m = new Map<string, string>();
  const store = { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); } };
  assert.deepEqual(loadCaptures(store), []);
  const fields = draftFrom(MOCK_NAMEPLATE);
  let list = addCapture([], { machineId: "m1", machineName: "Filler", savedAt: "2026-12-07T10:00:00Z", fields });
  list = addCapture(list, { machineId: "m1", machineName: "Filler", savedAt: "2026-12-07T10:05:00Z", fields });
  saveCaptures(store, list);
  const back = loadCaptures(store);
  assert.equal(back.length, 2);
  assert.equal(back[0].savedAt, "2026-12-07T10:05:00Z");
  assert.notEqual(back[0].id, back[1].id);
  m.set(CAPTURES_KEY, "{oops");
  assert.deepEqual(loadCaptures(store), []);
  m.set(CAPTURES_KEY, JSON.stringify({ not: "a list" }));
  assert.deepEqual(loadCaptures(store), []);
  const broken = { getItem: () => { throw new Error("x"); }, setItem: () => { throw new Error("x"); } };
  assert.deepEqual(loadCaptures(broken), []);
  assert.doesNotThrow(() => saveCaptures(broken, list));
});

test("display catalog prefers the normalized number", () => {
  assert.equal(displayCatalog({ catalog_number: "1756-IB16/A", catalog_number_normalized: "1756-IB16" }), "1756-IB16");
  assert.equal(displayCatalog({ catalog_number: "1756-IB16/A", catalog_number_normalized: "" }), "1756-IB16/A");
  assert.equal(displayCatalog({}), "");
});
