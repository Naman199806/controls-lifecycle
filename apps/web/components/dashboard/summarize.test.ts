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
  assert.deepEqual({ ...s, top: s.top.length }, {
    devices: 5, endOfLife: 1, discontinued: 2, noSpare: 2, machines: 2,
    machinesScored: 0, machineEndOfLife: 0, machineDiscontinued: 0, top: 5,
  });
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

const mach = (name: string, o: Partial<DeviceRow> = {}): DeviceRow => row(name, {
  kind: "machine", catalogNumber: "GA37", vendor: "Atlas Copco", machineId: `id-${name}`, machineName: name, spare: null, ...o,
});

test("machines and parts are counted separately", () => {
  const s = summarize(
    [row("a", { lifecycle: "end_of_life" }), row("b", { lifecycle: "discontinued" })], 4, 5,
    [mach("Compressor", { lifecycle: "discontinued" }), mach("Robot", { lifecycle: "end_of_life" }), mach("CNC")],
  );
  assert.equal(s.devices, 2);
  assert.equal(s.endOfLife, 1);
  assert.equal(s.discontinued, 1);
  assert.equal(s.machines, 4);
  assert.equal(s.machinesScored, 3);
  assert.equal(s.machineEndOfLife, 1);
  assert.equal(s.machineDiscontinued, 1);
  assert.equal(s.noSpare, 0);
});

test("top risks mix machines and parts, each keeping its kind", () => {
  const s = summarize(
    [row("Local", { score: 90 }), row("DI", { score: 5 })], 2, 3,
    [mach("Main air compressor", { score: 60 }), mach("CNC mill", { score: 10 })],
  );
  assert.deepEqual(s.top.map((r) => [r.kind ?? "part", r.name]), [
    ["part", "Local"], ["machine", "Main air compressor"], ["machine", "CNC mill"],
  ]);
});
