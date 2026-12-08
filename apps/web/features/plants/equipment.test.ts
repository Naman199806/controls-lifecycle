import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  CATEGORY_GROUP, MACHINE_CATEGORIES, assetLifecycle, categoriesPresent, categoryLabel, categoryOf, matchesCategory,
} from "./equipment";
import type { Machine } from "../../lib/types";

/** Keys under a top-level mapping in data/taxonomy/equipment.yml (the source of truth). */
function yamlKeys(section: string): string[] {
  const text = readFileSync(new URL("../../../../data/taxonomy/equipment.yml", import.meta.url), "utf-8");
  const body = new RegExp(`^${section}:\\n((?:[ \\t]+.*\\n?)+)`, "m").exec(text.replace(/\r\n/g, "\n"))![1];
  return [...body.matchAll(/^[ \t]+([a-z_]+):/gm)].map((m) => m[1]);
}

const mach = (extra: Record<string, unknown> = {}): Machine =>
  ({ id: "m", line_id: "l", name: "M", criticality: null, downtime_cost_per_hour: null, ...extra }) as Machine;

test("labels mirror the taxonomy file, in the same order", () => {
  assert.deepEqual(Object.keys(MACHINE_CATEGORIES), yamlKeys("machine_categories"));
  assert.equal(categoryLabel("compressor"), "Air compressor or dryer");
  assert.equal(categoryLabel("test_measurement"), "Test, measurement or precision instrument");
});

test("every category has an icon group", () => {
  for (const c of Object.keys(MACHINE_CATEGORIES)) assert.ok(CATEGORY_GROUP[c as keyof typeof CATEGORY_GROUP], c);
  assert.equal(CATEGORY_GROUP.plc_cell, "controls");
  assert.equal(CATEGORY_GROUP.robot_cell, "robot");
  assert.equal(CATEGORY_GROUP.power_tools, "tools");
});

test("categoryOf reads a known category and ignores missing or unknown ones", () => {
  assert.equal(categoryOf(mach({ category: "compressor" })), "compressor");
  assert.equal(categoryOf(mach({ category: "Compressor " })), "compressor");
  assert.equal(categoryOf(mach()), null);
  assert.equal(categoryOf(mach({ category: "spaceship" })), null);
});

test("categoriesPresent keeps taxonomy order and drops duplicates and blanks", () => {
  assert.deepEqual(categoriesPresent(["power_tools", null, "plc_cell", "compressor", "plc_cell"]), ["plc_cell", "compressor", "power_tools"]);
});

test("matchesCategory: all matches everything, otherwise exact", () => {
  assert.ok(matchesCategory("compressor", "all"));
  assert.ok(matchesCategory(null, "all"));
  assert.ok(matchesCategory("compressor", "compressor"));
  assert.ok(!matchesCategory(null, "compressor"));
  assert.ok(!matchesCategory("pump", "compressor"));
});

test("whole-machine lifecycle comes from the demo table only in demo mode", () => {
  const ga37 = mach({ category: "compressor", oem: "Atlas Copco", model: "GA37" });
  assert.equal(assetLifecycle(ga37, true)?.manufacturer, "Atlas Copco");
  assert.ok(assetLifecycle(ga37, true)?.status);
  assert.equal(assetLifecycle(ga37, false)?.status, "unknown");          // a model, but no lookup with the API
  assert.equal(assetLifecycle(mach({ model: "Nope-1" }), true)?.status, "unknown");
  assert.equal(assetLifecycle(mach(), true), null);                       // no model: not a catalogued machine
});
