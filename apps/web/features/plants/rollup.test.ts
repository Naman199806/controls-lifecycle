import { test } from "node:test";
import assert from "node:assert/strict";
import { summarizeMachine, summarizePlant } from "./rollup";
import type { Machine, Match, StoredDevice } from "../../lib/types";

const machine: Machine = { id: "m1", line_id: "l1", name: "Filler", criticality: 5, downtime_cost_per_hour: null };
const sd = (id: string, catalog: string): StoredDevice => ({
  id, machine_id: "m1", device: { name: id, catalog_number: catalog, raw_catalog_number: catalog, vendor: "Rockwell Automation", inhibited: false, is_controller: false },
});
const m = (catalog: string, match_type: Match["match_type"]): Match => ({
  device_name: catalog, catalog_number: catalog, series: null, match_type, qty_available: 0, bins: [], mismatch_series: [], mismatch_qty: 0, mismatch_bins: [],
});

test("machine summary counts statuses, worst status and coverage", () => {
  const s = summarizeMachine(machine, [sd("a", "1756-L61"), sd("b", "1756-IB16")], [m("1756-L61", "no_spare"), m("1756-IB16", "exact")], true);
  assert.equal(s.devices, 2);
  assert.equal(s.worst, "discontinued");
  assert.equal(s.statuses.discontinued, 1);
  assert.equal(s.coverage.coveredPct, 50);
});

test("empty machine has no worst status", () => {
  const s = summarizeMachine(machine, [], [], true);
  assert.equal(s.worst, null);
  assert.equal(s.coverage.total, 0);
});

test("plant summary sums its machines", () => {
  const a = summarizeMachine(machine, [sd("a", "1756-L61")], [], true);
  const b = summarizeMachine(machine, [sd("b", "1756-OB16E"), sd("c", "1756-IB16")], [], true);
  const p = summarizePlant({ id: "p", name: "Akron", site_code: null, created_at: "2026-01-01T00:00:00Z" }, 2, [a, b]);
  assert.equal(p.machines, 2);
  assert.equal(p.devices, 3);
  assert.equal(p.statuses.discontinued + p.statuses.end_of_life, 2);
});

test("plant summary lists its machines for linking, worst status first", () => {
  const press: Machine = { ...machine, id: "m2", name: "Cap press" };
  const empty: Machine = { ...machine, id: "m3", name: "Case wrapper" };
  const a = summarizeMachine(press, [sd("x", "1756-IB16")], [], true);
  const b = summarizeMachine(machine, [sd("a", "1756-L61")], [], true);
  const c = summarizeMachine(empty, [], [], true);
  const p = summarizePlant({ id: "p", name: "Akron", site_code: null, created_at: "2026-01-01T00:00:00Z" }, 1, [c, a, b]);
  assert.deepEqual(p.machineLinks.map((x) => x.id), ["m1", "m2", "m3"]);
  assert.deepEqual(p.machineLinks[0], { id: "m1", name: "Filler", devices: 1, worst: "discontinued", category: null });
});

test("a whole machine with a model counts its own lifecycle, even with no PLC devices", () => {
  const air = { ...machine, id: "m4", name: "Main air compressor", category: "compressor", oem: "Atlas Copco", model: "GA37" } as Machine;
  const s = summarizeMachine(air, [], [], true);
  assert.equal(s.devices, 0);
  assert.equal(s.category, "compressor");
  assert.equal(s.asset?.model, "GA37");
  assert.ok(s.worst);
  assert.equal(Object.values(s.statuses).reduce((a, b) => a + b, 0), 1);
  const p = summarizePlant({ id: "p", name: "Akron", site_code: null, created_at: "2026-01-01T00:00:00Z" }, 1, [s]);
  assert.equal(p.machineLinks[0].category, "compressor");
});
