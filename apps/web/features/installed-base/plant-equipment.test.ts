import { test } from "node:test";
import assert from "node:assert/strict";
import { buildEquipmentRows, categoryOptions, filterEquipment, type EquipmentEntry } from "./plant-equipment";
import type { Machine } from "../../lib/types";

const entry = (id: string, extra: Record<string, unknown>, criticality: number | null = 3): EquipmentEntry => ({
  machine: { id, line_id: "l", name: id, criticality, downtime_cost_per_hour: null, ...extra } as Machine,
  line: "Utilities", plant: "Akron Assembly",
});

const ENTRIES = [
  entry("Filler PLC cell", { category: "plc_cell" }),
  entry("Main air compressor", { category: "compressor", oem: "Atlas Copco", model: "GA37" }, 5),
  entry("Torque tool station", { category: "power_tools", oem: "Atlas Copco", model: "Tensor ST" }),
  entry("CMM inspection", { category: "test_measurement", oem: "Mitutoyo", model: "Crysta-Apex S" }),
  entry("Uncategorized", {}),
  entry("Case wrapper", { category: "packaging" }, 2),
];

test("rows are every categorized machine except PLC cells (those are listed by device)", () => {
  const rows = buildEquipmentRows(ENTRIES, true);
  assert.deepEqual(rows.map((r) => r.name).sort(), ["CMM inspection", "Case wrapper", "Main air compressor", "Torque tool station"]);
  const air = rows.find((r) => r.name === "Main air compressor")!;
  assert.equal(air.manufacturer, "Atlas Copco");
  assert.equal(air.model, "GA37");
  assert.equal(air.line, "Utilities");
});

test("rows are sorted risk first: worst lifecycle status, then criticality, then name", () => {
  const rows = buildEquipmentRows(ENTRIES, true);
  const rank = { discontinued: 4, end_of_life: 3, active_mature: 2, unknown: 1, active: 0 } as const;
  for (let i = 1; i < rows.length; i++) assert.ok(rank[rows[i - 1].status] >= rank[rows[i].status], `${rows[i - 1].name} before ${rows[i].name}`);
  // a machine without a model has no lifecycle to look up: unknown, not "fine"
  assert.equal(rows.find((r) => r.name === "Case wrapper")!.status, "unknown");
});

test("category options list what is present, PLC cells only when devices exist", () => {
  const rows = buildEquipmentRows(ENTRIES, true);
  assert.deepEqual(categoryOptions(rows, true), ["plc_cell", "compressor", "packaging", "power_tools", "test_measurement"]);
  assert.deepEqual(categoryOptions(rows, false), ["compressor", "packaging", "power_tools", "test_measurement"]);
});

test("filter by category and by text (name, manufacturer, model)", () => {
  const rows = buildEquipmentRows(ENTRIES, true);
  assert.deepEqual(filterEquipment(rows, "compressor", "").map((r) => r.name), ["Main air compressor"]);
  assert.deepEqual(filterEquipment(rows, "all", "mitutoyo").map((r) => r.name), ["CMM inspection"]);
  assert.deepEqual(filterEquipment(rows, "all", "tensor").map((r) => r.name), ["Torque tool station"]);
  assert.equal(filterEquipment(rows, "plc_cell", "").length, 0);
  assert.equal(filterEquipment(rows, "all", "").length, rows.length);
});
