import assert from "node:assert/strict";
import { test } from "node:test";
import { countsText, customProblem, formatValue, statusText } from "./logic";

test("no value is shown as no data, never as zero", () => {
  assert.equal(formatValue(null, "%"), "No data yet");
  assert.equal(formatValue(0, "%"), "0%");
  assert.equal(formatValue(7400, "cost"), "7,400");
  assert.equal(formatValue(33, "min"), "33 min");
});

test("status and owner counts in words", () => {
  assert.equal(statusText("partial", 80.4), "Partial, 80% coverage");
  assert.equal(statusText("no_data", 0), "No data yet");
  assert.equal(countsText({ live: 2, partial: 0, no_data: 1 }), "2 live, 1 no data yet");
  assert.equal(countsText({ live: 0, partial: 0, no_data: 0 }), "No data yet");
});

test("a custom KPI needs a name, a written definition and its measures", () => {
  const ok = { name: "x", definition: "Scrap per good unit made.", department_key: "quality", unit: "", direction: "down" as const, owner_kind: "line" as const, op: "ratio" as const, measures: ["scrap_count", "good_count"] };
  assert.equal(customProblem(ok), null);
  assert.match(customProblem({ ...ok, definition: "x" })!, /definition|means/i);
  assert.equal(customProblem({ ...ok, measures: ["scrap_count"] }), "Pick two measures.");
  assert.equal(customProblem({ ...ok, op: "sum", measures: [] }), "Pick a measure.");
});
