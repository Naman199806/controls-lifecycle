import { test } from "node:test";
import assert from "node:assert/strict";
import { buildRows, filterRows, importInfo, NO_FILTER, rowStats, sortRows, vendorsOf } from "./device-rows";
import type { Match, StoredDevice } from "../../lib/types";

const sd = (id: string, name: string, catalog: string, extra: Partial<StoredDevice> = {}, vendor = "Rockwell Automation"): StoredDevice => ({
  id, machine_id: "m1", first_seen_at: null, last_seen_at: null, source_document_id: null,
  device: { name, catalog_number: catalog, raw_catalog_number: catalog, vendor, inhibited: false, is_controller: false },
  ...extra,
});
const match = (catalog: string, match_type: Match["match_type"]): Match => ({
  device_name: catalog, catalog_number: catalog, series: null, match_type, qty_available: match_type === "exact" ? 2 : 0,
  bins: [], mismatch_series: [], mismatch_qty: 0, mismatch_bins: [],
});

const devices = [
  sd("1", "DI_Slot2", "1756-IB16"),
  sd("2", "Local", "1756-L61"),
  sd("3", "DO_Slot3", "1756-OB16E"),
  sd("4", "Drive", "6SL3210-1KE", {}, "Siemens"),
];
const matches = new Map([["1756-IB16", match("1756-IB16", "exact")], ["1756-OB16E", match("1756-OB16E", "series_mismatch")], ["1756-L61", match("1756-L61", "no_spare")]]);
const scores = new Map([["1", { score: 10, band: "low" as const }], ["3", { score: 60, band: "high" as const }]]);
const rows = buildRows(devices, { demoLifecycle: true, matchOf: (c) => matches.get(c), scoreOf: (id) => scores.get(id) });

test("rows join lifecycle, spares and scores", () => {
  const l61 = rows.find((r) => r.id === "2")!;
  assert.equal(l61.status, "discontinued");
  assert.equal(l61.match?.match_type, "no_spare");
  assert.equal(rows.find((r) => r.id === "4")!.status, "unknown");
  assert.equal(rows.find((r) => r.id === "3")!.score, 60);
});

test("default sort puts the worst lifecycle status first", () => {
  assert.deepEqual(sortRows(rows).map((r) => r.id), ["2", "3", "4", "1"]);
});

test("score sort keeps unscored rows last in both directions", () => {
  assert.deepEqual(sortRows(rows, "desc").map((r) => r.id).slice(0, 2), ["3", "1"]);
  assert.deepEqual(sortRows(rows, "asc").map((r) => r.id).slice(0, 2), ["1", "3"]);
});

test("filters: status, vendor, no spare, catalog search", () => {
  assert.deepEqual(filterRows(rows, { ...NO_FILTER, status: "discontinued" }).map((r) => r.id), ["2"]);
  assert.deepEqual(filterRows(rows, { ...NO_FILTER, vendor: "Siemens" }).map((r) => r.id), ["4"]);
  assert.deepEqual(filterRows(rows, { ...NO_FILTER, noSpareOnly: true }).map((r) => r.id).sort(), ["2", "3"]);
  assert.deepEqual(filterRows(rows, { ...NO_FILTER, q: "ob16" }).map((r) => r.id), ["3"]);
  assert.equal(filterRows(rows, NO_FILTER).length, 4);
});

test("stats and vendors", () => {
  assert.deepEqual(rowStats(rows), { devices: 4, eol: 1, discontinued: 1, noSpare: 2 });
  assert.deepEqual(vendorsOf(rows), ["Rockwell Automation", "Siemens"]);
});

test("import info lists distinct sources and the latest import", () => {
  const info = importInfo([
    sd("1", "a", "x", { source_document_id: "doc-1", last_seen_at: "2026-01-01T00:00:00Z" }),
    sd("2", "b", "y", { source_document_id: "doc-1", last_seen_at: "2026-02-01T00:00:00Z" }),
    sd("3", "c", "z", { source_document_id: "doc-2", last_seen_at: null }),
  ]);
  assert.deepEqual(info, { sources: ["doc-1", "doc-2"], lastImport: "2026-02-01T00:00:00Z" });
});
