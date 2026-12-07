import { test } from "node:test";
import assert from "node:assert/strict";
import { buildMockReport, type MockReportInput } from "./mock-report";
import { mockOps, seedDb } from "../plants/mock-db";

function input(withSpares: boolean): MockReportInput {
  const db = seedDb();
  const machine = mockOps.getMachine(db, "mach-filler")!;
  return {
    company: "Demo company", scope: "machine", scopeName: machine.name, plantName: "Akron Assembly", today: "2026-12-07",
    machines: [{
      machine, lineName: "Filler line 1", devices: mockOps.listDevices(db, machine.id),
      matches: withSpares ? mockOps.coverage(db, machine.id).matches : null,
    }],
  };
}

test("devices are sorted by risk, worst first", () => {
  const r = buildMockReport(input(true));
  const scores = r.devices.map((d) => d.risk_score);
  assert.deepEqual(scores, [...scores].sort((a, b) => b - a));
  assert.ok(r.devices.length > 0);
});

test("summary counts match the rows", () => {
  const r = buildMockReport(input(true));
  assert.equal(r.summary.devices, r.devices.length);
  assert.equal(r.summary.discontinued, r.devices.filter((d) => d.lifecycle.status === "discontinued").length);
  assert.equal(r.summary.end_of_life, r.devices.filter((d) => d.lifecycle.status === "end_of_life").length);
  assert.equal(r.summary.top_risk_score, r.devices[0].risk_score);
  assert.equal(r.summary.spares_checked, true);
  assert.equal(r.cover.generated_by, "Racklore");
  assert.equal(r.demo, true);
});

test("candidates carry a rule verdict with a citation, never a bare compatible", () => {
  const r = buildMockReport(input(true));
  const cands = r.devices.flatMap((d) => d.candidates);
  assert.ok(cands.length > 0);
  for (const c of cands) {
    assert.match(c.verdict_label, /^Rule verdict: /);
    assert.ok(c.citations.length > 0);
    assert.notEqual(c.verdict, "compatible");
  }
});

test("without a storeroom spares read not checked", () => {
  const r = buildMockReport(input(false));
  assert.equal(r.summary.spares_checked, false);
  assert.ok(r.devices.every((d) => d.spares_on_shelf === null));
});

test("lifecycle shows demo source and a checked date only when known", () => {
  for (const d of buildMockReport(input(true)).devices) {
    if (d.lifecycle.status === "unknown") assert.equal(d.lifecycle.checked_on, null);
    else assert.equal(d.lifecycle.source_label, "Demo lifecycle data");
  }
});

test("empty scope", () => {
  const r = buildMockReport({ ...input(true), machines: [] });
  assert.equal(r.summary.devices, 0);
  assert.equal(r.summary.top_risk_score, 0);
});
