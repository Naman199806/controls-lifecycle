import assert from "node:assert/strict";
import { test } from "node:test";
import { goalsText, groupProjects, kpiText } from "./logic";
import type { TeamProject } from "./types";

const p = (id: string, over: Partial<TeamProject> = {}): TeamProject => ({
  id, title: id, line_id: "l1", line_name: "Filler", owner_id: "u1", owner_name: "Zed", department: "Quality", status: "in_progress",
  start_date: null, due_date: null, overdue: false, health: null, risk_reason: null, goals: [], via: "subtree", ...over,
});

test("projects group by person, department, line and goal, in name order with 'No goal' last", () => {
  const items = [p("a", { goals: [{ id: "g1", title: "Scrap" }, { id: "g2", title: "MTTR" }] }), p("b", { owner_id: "u2", owner_name: "Amy", department: null })];
  assert.deepEqual(groupProjects(items, "person").map((g) => g.label), ["Amy", "Zed"]);
  assert.deepEqual(groupProjects(items, "department").map((g) => g.label), ["Quality", "No department"]);
  assert.deepEqual(groupProjects(items, "line").map((g) => [g.label, g.items.length]), [["Filler", 2]]);
  assert.deepEqual(groupProjects(items, "goal").map((g) => [g.label, g.items.map((x) => x.id)]), [["MTTR", ["a"]], ["Scrap", ["a"]], ["No goal", ["b"]]]);
});

test("a KPI without data says so, never a number", () => {
  assert.equal(kpiText({ name: "MTBF", value: null, unit: "h", status: "no_data" }), "MTBF: no data yet");
  assert.equal(kpiText({ name: "OEE", value: 71.234, unit: "%", status: "partial" }), "OEE 71.23% (partial)");
  assert.equal(goalsText({ on_track: 0, at_risk: 0, off_track: 0 }), "No goals");
});
