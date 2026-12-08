import { test } from "node:test";
import assert from "node:assert/strict";
import { byRisk, summarizeMachine } from "./rollup";
import type { Machine, StoredDevice } from "../../lib/types";

const mach = (id: string, criticality: number | null, extra: Record<string, unknown> = {}): Machine =>
  ({ id, line_id: "l", name: id, criticality, downtime_cost_per_hour: null, ...extra }) as Machine;
const sd = (catalog: string): StoredDevice => ({
  id: catalog, machine_id: "m", device: { name: catalog, catalog_number: catalog, raw_catalog_number: catalog, vendor: "Rockwell Automation", inhibited: false, is_controller: false },
});

test("machine tables sort risk first: worst status, then criticality, then name; empty machines last", () => {
  const rows = [
    summarizeMachine(mach("Empty", 5), [], [], true),
    summarizeMachine(mach("Compressor", 5, { category: "compressor", model: "GA37" }), [], [], true), // active mature
    summarizeMachine(mach("PLC low", 2), [sd("1756-L61")], [], true),                                  // discontinued
    summarizeMachine(mach("PLC high", 5), [sd("1756-L61")], [], true),                                 // discontinued
  ];
  assert.deepEqual([...rows].sort(byRisk).map((r) => r.machine.name), ["PLC high", "PLC low", "Compressor", "Empty"]);
});
