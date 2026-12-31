import { test } from "node:test";
import assert from "node:assert/strict";
import {
  failureSummary, fileProblem, formatDowntime, mappingProblems, optionFields, previewCells, provenance, sameAsset, sortHistory,
} from "./logic";
import { mockPreview } from "./mock";
import type { WorkOrder } from "./types";

function wo(p: Partial<WorkOrder>): WorkOrder {
  return {
    id: "x", external_id: "W", opened_at: "2026-01-01T00:00:00+00:00", closed_at: null, asset_ref: null, part_ref: null,
    raw_part_ref: null, description: null, failure_code: null, downtime_minutes: null, type: "corrective", is_failure: true,
    machine_id: null, device_id: null, match_status: "matched", match_method: null, match_reason: null,
    source_file: "f.csv", source_format: "maximo", source_row: 2, ...p,
  };
}

test("fileProblem accepts csv only, not empty, under 25 MB", () => {
  assert.equal(fileProblem({ name: "wo.csv", size: 10 }), null);
  assert.equal(fileProblem({ name: "WO.TXT", size: 10 }), null);
  assert.match(fileProblem({ name: "wo.xlsx", size: 10 })!, /\.csv/);
  assert.match(fileProblem({ name: "wo.csv", size: 0 })!, /empty/);
  assert.match(fileProblem({ name: "wo.csv", size: 26 * 1024 * 1024 })!, /25 MB/);
});

test("mappingProblems names what is missing", () => {
  const req = ["external_id", "opened_at"];
  assert.deepEqual(mappingProblems({ external_id: "Id", opened_at: "Open", asset_ref: "M" }, req), []);
  const p = mappingProblems({}, req);
  assert.equal(p.length, 3);
  assert.match(p[0], /Work order ID/);
  assert.match(p[2], /asset or a part/);
  assert.match(mappingProblems({ external_id: "A", opened_at: "A", part_ref: "P" }, req)[0], /used for both/);
  assert.match(mappingProblems({ external_id: "I", opened_at: "O", part_ref: "P", downtime_minutes: "D", downtime_hours: "H" }, req)[0], /not both/);
});

test("optionFields drops empty mappings and sends day_first only when set", () => {
  assert.deepEqual(optionFields({ format: "auto", columnMap: { asset_ref: "" } }), { format: "auto" });
  assert.deepEqual(optionFields({ format: "auto", columnMap: {}, dayFirst: false, decimal: "," }), { format: "auto", day_first: "false", decimal: "," });
  assert.deepEqual(optionFields({ format: "generic", columnMap: { external_id: "Ticket" }, dayFirst: true }),
    { format: "generic", column_map: '{"external_id":"Ticket"}', day_first: "true" });
});

test("formatDowntime", () => {
  assert.equal(formatDowntime(null), "—");
  assert.equal(formatDowntime(45), "45 min");
  assert.equal(formatDowntime(180), "3 h");
  assert.equal(formatDowntime(210), "3.5 h");
});

test("provenance cites file and row", () => {
  assert.equal(provenance({ source_file: "maximo.csv", source_row: 4 }), "maximo.csv · row 4");
  assert.equal(provenance({ source_file: null, source_row: null }), "Imported work order");
});

test("failureSummary uses the 24-month window and failures only", () => {
  const asOf = new Date("2026-12-01T00:00:00Z");
  const orders = [
    wo({ opened_at: "2026-11-30T00:00:00Z", downtime_minutes: 60 }),
    wo({ opened_at: "2024-12-01T00:00:00Z", downtime_minutes: 30 }),
    wo({ opened_at: "2024-11-30T00:00:00Z", downtime_minutes: 999 }),
    wo({ opened_at: "2026-06-01T00:00:00Z", downtime_minutes: 500, type: "preventive", is_failure: false }),
  ];
  assert.deepEqual(failureSummary(orders, asOf), { failures: 2, downtimeMinutes: 90 });
});

test("sortHistory is newest first and stable", () => {
  const s = sortHistory([wo({ external_id: "B", opened_at: "2025-01-01" }), wo({ external_id: "A", opened_at: "2026-01-01" }),
    wo({ external_id: "C", opened_at: "2025-01-01" })]);
  assert.deepEqual(s.map((x) => x.external_id), ["A", "B", "C"]);
});

test("previewCells follows header order", () => {
  assert.deepEqual(previewCells({ row_number: 2, B: "b", A: 1 }, ["A", "B", "Z"]), ["1", "b", ""]);
});

test("mock preview detects Maximo and asks for a mapping on unknown headers", () => {
  const maximo = "WONUM,ASSETNUM,REPORTDATE,WORKTYPE\nW1,Press,2025-01-01,CM\n,,,\nW2,,2025-01-02,PM\n";
  const p = mockPreview(maximo, { format: "auto", columnMap: {}, dayFirst: false });
  assert.equal(p.detected_format, "maximo");
  assert.equal(p.needs_mapping, false);
  assert.deepEqual(p.rows.map((r) => r.row_number), [2, 4]);
  assert.equal(p.column_map.asset_ref, "ASSETNUM");
  const g = mockPreview("Ticket,Opened\nT1,2025-01-01\n", { format: "auto", columnMap: {}, dayFirst: false });
  assert.equal(g.detected_format, null);
  assert.equal(g.needs_mapping, true);
  const quoted = mockPreview('Ticket,Notes\nT1,"a, b ""c"""\n', { format: "auto", columnMap: {}, dayFirst: false });
  assert.equal(quoted.rows[0].Notes, 'a, b "c"');
});

test("one choice covers every order that names the same asset (brief 325: 28 orders, 4 assets)", () => {
  const w = (id: string, asset_ref: string | null) => ({ id, asset_ref });
  const items = [w("1", "JL3-FIL-01"), w("2", "jl3-fil-01 "), w("3", "JL3-CAP-01"), w("4", null), w("5", null)];
  assert.deepEqual(sameAsset(items, items[0]).map((x) => x.id), ["2"]);
  assert.deepEqual(sameAsset(items, items[3]), []);   // no asset named: nothing to go by
});
