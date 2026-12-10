import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  confirmLocally, fileProblem, formatMinutes, formatStart, methodCounts, methodNote, optionFields, parseAssets, totalMinutes,
} from "./logic";
import type { DerivedStopsFound } from "./types";

// The offline sample is the API's real answer for the synthetic Maximo-style export (pinned by
// services/api/tests/test_derived_stops_routes.py::test_web_sample_matches_the_rules).
const SAMPLE: DerivedStopsFound = JSON.parse(readFileSync(join(import.meta.dirname, "sample-found.json"), "utf8"));

test("the sample is labelled as stops found in work orders, never a stop log", () => {
  assert.equal(SAMPLE.label, "Stops found in work orders");
  assert.match(SAMPLE.not_a_stop_log, /Not a stop log/);
  assert.equal(SAMPLE.stops.length, 4);
});

test("methodNote matches the Python rule word for word", () => {
  assert.equal(methodNote(SAMPLE.stops),
    "Stops found in work orders (4 stops, not a stop log): 1 timed by downtime field on the work order, 1 timed by work started to work completed, 1 timed by opened to completed, capped at 8 hours, 1 with no end time, left out of the impact numbers.");
  const two = SAMPLE.stops.filter((s) => !["wo:WO1004", "wo:WO1007"].includes(s.ref));
  assert.equal(methodNote(two),
    "Stops found in work orders (2 stops, not a stop log): 1 timed by downtime field on the work order, 1 timed by opened to completed, capped at 8 hours.");
  assert.equal(methodNote([]), "Stops found in work orders: none confirmed.");
  const capped = [{ ...SAMPLE.stops[0], capped: true }];
  assert.match(methodNote(capped), /; 1 capped at 8 hours\.$/);
});

test("methodCounts and totalMinutes", () => {
  assert.deepEqual(methodCounts(SAMPLE.stops), SAMPLE.method_counts);
  assert.equal(totalMinutes(SAMPLE.stops), 140);
});

test("confirmLocally keeps every stop but the excluded ones, in the impact shape", () => {
  const c = confirmLocally(SAMPLE, new Set(["wo:WO1004", "wo:nope"]), "  Dana ", new Date("2026-12-10T00:00:00Z"));
  assert.deepEqual(c.excluded_refs, ["wo:WO1004"]);
  assert.deepEqual(c.unknown_refs, ["wo:nope"]);
  assert.equal(c.included.length, 3);
  assert.deepEqual(Object.keys(c.impact_stops[0]).sort(), ["end", "fault_code", "machine", "ref", "start"]);
  assert.equal(c.reviewed_by, "Dana");
  assert.equal(c.stored, false);
});

test("parseAssets splits lines and commas, drops blanks and duplicates", () => {
  assert.deepEqual(parseAssets("Filler\nCapper, labeler\n\nfiller;Case packer"), ["Filler", "Capper", "labeler", "Case packer"]);
  assert.deepEqual(parseAssets("  "), []);
});

test("optionFields sends assets only when given", () => {
  assert.deepEqual(optionFields({ lineAssets: [], capMinutes: 480 }), { cap_minutes: "480" });
  assert.deepEqual(optionFields({ lineAssets: ["Filler"], capMinutes: 240 }), { cap_minutes: "240", line_assets: '["Filler"]' });
});

test("fileProblem", () => {
  assert.equal(fileProblem({ name: "wo.csv", size: 3 }), null);
  assert.match(fileProblem({ name: "wo.xlsx", size: 3 })!, /\.csv/);
  assert.match(fileProblem({ name: "wo.csv", size: 0 })!, /empty/);
  assert.match(fileProblem({ name: "wo.csv", size: 6 * 1024 * 1024 })!, /5 MB/);
});

test("formatting", () => {
  assert.equal(formatMinutes(null), "No end");
  assert.equal(formatMinutes(45), "45 min");
  assert.equal(formatMinutes(80), "1 h 20 min");
  assert.equal(formatMinutes(480), "8 h");
  assert.equal(formatStart("2026-11-02T02:20:00Z"), "Mon 2 Nov, 02:20");
});

test("the offline sample export is the same file the rule tests use", async () => {
  const { SAMPLE_CSV } = await import("./sample");
  const fixture = readFileSync(join(import.meta.dirname, "../../../../packages/rules/tests/fixtures/stops_from_wo/maximo_style.csv"), "utf8");
  assert.equal(SAMPLE_CSV, fixture.replace(/\r\n/g, "\n"));
});
