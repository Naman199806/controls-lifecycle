import { test } from "node:test";
import assert from "node:assert/strict";
import type { ReportDevice, RiskReport } from "../reports/types";
import {
  assetImportHref, DATA_SOURCES, firstReportCounts, machinesToResearch, manualsHref, MAX_RESEARCH_MACHINES,
  NEXT_STEPS, nextStepHref, researchSummary,
} from "./logic";

function dev(machine: string, status: ReportDevice["lifecycle"]["status"], name = `${machine}-${status}`): ReportDevice {
  return {
    device_name: name, catalog_number: "1756-L61", description: null, vendor: "Rockwell Automation",
    machine, line: "Line 1", slot: null,
    lifecycle: { status, label: status, source_url: null, source_label: "", checked_on: null, description: null },
    spares_on_shelf: null, spare_note: "", risk_score: 0, risk_band: "low", factors: [], candidates: [],
  };
}

function report(devices: ReportDevice[], machines = 2): RiskReport {
  return {
    cover: { company: "Acme", scope: "plant", scope_name: "Plant", plant_name: "Plant", report_date: "2026-12-07", title: "t", generated_by: "Racklore" },
    summary: {
      devices: devices.length,
      end_of_life: devices.filter((d) => d.lifecycle.status === "end_of_life").length,
      discontinued: devices.filter((d) => d.lifecycle.status === "discontinued").length,
      no_spare: 0, top_risk_score: 0, top_risk_band: "low", spares_checked: false, machines,
    },
    devices, method: { weights_version: "v1", bands: {}, paragraphs: [] }, sources: [],
  };
}

test("three data sources, each says what file it needs and where to export it", () => {
  assert.deepEqual(DATA_SOURCES.map((s) => s.id), ["assets", "plc", "manual"]);
  const text = (id: string) => JSON.stringify(DATA_SOURCES.find((s) => s.id === id));
  for (const sys of ["Maximo", "SAP PM", "Fiix"]) assert.match(text("assets"), new RegExp(sys));
  for (const sys of ["Studio 5000", "TIA Portal", "GX Works2"]) assert.match(text("plc"), new RegExp(sys));
  assert.match(text("manual"), /PDF/);
  for (const s of DATA_SOURCES) {
    assert.ok(s.title && s.file && s.exportFrom.length > 0, s.id);
    // Read-only toward plant systems: no card may suggest writing back.
    assert.doesNotMatch(JSON.stringify(s), /write to|push to|sync to/i);
  }
});

test("asset list link preselects the new plant", () => {
  assert.equal(assetImportHref("p 1"), "/import/assets?plant=p%201");
  assert.equal(assetImportHref(null), "/import/assets");
  assert.equal(manualsHref("m/2"), "/machines/m%2F2/manuals");
});

test("first report counts machines, parts, End of Life, Discontinued and Unknown", () => {
  const r = report([dev("A", "end_of_life"), dev("A", "discontinued"), dev("B", "unknown"), dev("B", "unknown"), dev("B", "active")], 3);
  assert.deepEqual(firstReportCounts(r), { machines: 3, parts: 5, endOfLife: 1, discontinued: 1, unknown: 2 });
  assert.deepEqual(firstReportCounts(report([], 0)), { machines: 0, parts: 0, endOfLife: 0, discontinued: 0, unknown: 0 });
});

test("research targets only machines with Unknown parts, capped", () => {
  const r = report([dev("A", "active"), dev("B", "unknown"), dev("C", "unknown")]);
  const machines = [{ id: "a", name: "A" }, { id: "b", name: "B" }, { id: "c", name: "C" }];
  assert.deepEqual(machinesToResearch(r, machines), ["b", "c"]);
  assert.deepEqual(machinesToResearch(report([dev("A", "active")]), machines), []);
  const many = Array.from({ length: 30 }, (_, i) => ({ id: `m${i}`, name: `M${i}` }));
  const big = report(many.map((m) => dev(m.name, "unknown")));
  assert.equal(machinesToResearch(big, many).length, MAX_RESEARCH_MACHINES);
});

test("research summary is plain words and never claims a verdict", () => {
  assert.equal(researchSummary({ requested: 2, failed: 0 }), "Research requested for 2 machines. Statuses update as sources are checked.");
  assert.equal(researchSummary({ requested: 1, failed: 0 }), "Research requested for 1 machine. Statuses update as sources are checked.");
  assert.equal(researchSummary({ requested: 1, failed: 1 }), "Research requested for 1 machine. 1 could not be requested; try again later.");
  assert.equal(researchSummary({ requested: 0, failed: 0 }), "Nothing to research: no machine has Unknown parts.");
  assert.doesNotMatch(researchSummary({ requested: 3, failed: 0 }), /compatible|safe/i);
});

test("what to do next: review AI suggestions, storeroom list, work orders", () => {
  assert.deepEqual(NEXT_STEPS.map((s) => s.id), ["review", "storeroom", "work-orders"]);
  assert.equal(nextStepHref("review", "p1"), "/review");
  assert.equal(nextStepHref("storeroom", "p1"), "/plants/p1");
  assert.equal(nextStepHref("storeroom", null), "/spares");
  assert.equal(nextStepHref("work-orders", "p1"), "/work-orders/import");
});
