import { test } from "node:test";
import assert from "node:assert/strict";
import { compareRisk, summarize, type DeviceRow } from "./summarize";

const row = (name: string, o: Partial<DeviceRow> = {}): DeviceRow => ({
  name, catalogNumber: `CAT-${name}`, vendor: "Rockwell Automation", machineId: "m1", machineName: "Cell",
  lifecycle: "active", spare: "exact", score: 10, ...o,
});

test("counts lifecycle and spare risk", () => {
  const s = summarize([
    row("a", { lifecycle: "end_of_life" }),
    row("b", { lifecycle: "discontinued", spare: "no_spare" }),
    row("c", { lifecycle: "discontinued" }),
    row("d", { spare: "no_spare" }),
    row("e", { spare: null, lifecycle: "unknown" }),
  ], 2);
  assert.deepEqual({ ...s, top: s.top.length }, { devices: 5, endOfLife: 1, discontinued: 2, noSpare: 2, machines: 2, top: 5 });
});

test("top risks: score first, then lifecycle severity, then no spare, then name", () => {
  const rows = [
    row("low", { score: 5 }),
    row("tie-active", { score: 40 }),
    row("tie-disc", { score: 40, lifecycle: "discontinued" }),
    row("high", { score: 90 }),
    row("unscored", { score: null, lifecycle: "discontinued" }),
    row("tie-active-nospare", { score: 40, spare: "no_spare" }),
  ];
  const s = summarize(rows, 1, 5);
  assert.deepEqual(s.top.map((r) => r.name), ["high", "tie-disc", "tie-active-nospare", "tie-active", "low"]);
});

test("empty tenant", () => {
  const s = summarize([], 0);
  assert.equal(s.devices, 0);
  assert.deepEqual(s.top, []);
});

test("ordering is deterministic regardless of input order", () => {
  const rows = [row("b2", { score: 1 }), row("b10", { score: 1 }), row("a", { score: 1 })];
  assert.deepEqual([...rows].sort(compareRisk).map((r) => r.name), ["a", "b2", "b10"]);
  assert.deepEqual([...rows].reverse().sort(compareRisk).map((r) => r.name), ["a", "b2", "b10"]);
});
