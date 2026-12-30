import assert from "node:assert/strict";
import { test } from "node:test";
import { day, reaching } from "./logic";

const item = (connection_id: string, removed_before: string) =>
  ({ connection_id, line_id: null, label: "Sample PLC", removed_before, removed_on: "2026-12-02T03:00:00Z" });
const items = [item("a", "2026-11-01T00:00:00Z"), item("b", "2026-09-01T00:00:00Z")];

test("only removals that reach into the shown window are said", () => {
  assert.deepEqual(reaching(items, "2026-10-01T00:00:00Z").map((i) => i.connection_id), ["a"]);
  assert.deepEqual(reaching(items, "2026-11-15T00:00:00Z"), []);
  assert.equal(reaching(items).length, 2);
  assert.deepEqual(reaching(items, null, "b").map((i) => i.connection_id), ["b"]);
});

test("the date reads in the reader's language", () => {
  assert.equal(day("2026-11-01T12:00:00Z", "en"), "1 Nov 2026");
  assert.match(day("2026-11-01T12:00:00Z", "es"), /1 nov 2026/);
});
