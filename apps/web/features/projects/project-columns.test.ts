import { test } from "node:test";
import assert from "node:assert/strict";
import { filterRows, sortRows, toCsv } from "../../components/ui/data-table/logic";
import { projectColumns } from "./project-columns";
import type { Project } from "./types";

const p = (id: string, o: Partial<Project>) => ({ id, title: `Project ${id}`, kind: "improvement", status: "in_progress", owner_name: "Erin", line_name: "Line 1", due_date: null,
  overdue: false, budget: null, actual_cost: null, over_budget: false, kpi: "oee", kpi_baseline: null, kpi_target: null, result_headline: null, ...o }) as unknown as Project;
const rows = [p("a", { due_date: "2026-12-20", status: "planned" }), p("b", { due_date: "2026-11-01", overdue: true }), p("c", {})];
const health = { a: { health: "on_track", reason: "" }, b: { health: "off_track", reason: "late" }, c: undefined } as never;
const cols = projectColumns({ info: {}, health, showLine: false });

test("projects sort by due date (no date last) and by health, worst first", () => {
  assert.deepEqual(sortRows(rows, cols, { id: "due", dir: "asc" }).map((r) => r.id), ["b", "a", "c"]);
  assert.deepEqual(sortRows(rows, cols, { id: "health", dir: "asc" }).map((r) => r.id), ["b", "a", "c"]);
});

test("projects filter by status word and search by title", () => {
  assert.deepEqual(filterRows(rows, cols, "", { status: "Planned" }).map((r) => r.id), ["a"]);
  assert.deepEqual(filterRows(rows, cols, "project c", {}).map((r) => r.id), ["c"]);
});

test("projects CSV leaves out the line column unless it is shown, and says health in words", () => {
  assert.ok(!toCsv(rows, cols).split("\r\n")[0].includes("Line"));
  assert.ok(projectColumns({ info: {}, health, showLine: true }).some((c) => c.id === "line"));
  assert.equal(toCsv(rows, cols).split("\r\n")[2].split(",")[2], "Off track");
});
