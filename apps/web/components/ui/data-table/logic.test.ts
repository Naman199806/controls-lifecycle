import assert from "node:assert/strict";
import { test } from "node:test";
import {
  countLabel, filterRows, formatDate, headerLabel, mergePrefs, parsePrefs, phoneColumns, prefsKey, sortRows, toCsv,
  type Column, type Prefs,
} from "./logic";

interface R { id: string; name: string; devices: number | null; seen: string | null; line: string }
const rows: R[] = [
  { id: "1", name: "Press 10", devices: 12, seen: "2026-12-01", line: "A" },
  { id: "2", name: "press 2", devices: 3, seen: null, line: "B" },
  { id: "3", name: "Mixer", devices: null, seen: "2026-11-30", line: "A" },
  { id: "4", name: "=cmd|calc", devices: 7, seen: "2026-12-05", line: "B" },
];
const cols: Column<R>[] = [
  { id: "name", header: "Machine", value: (r) => r.name },
  { id: "devices", header: "Devices", unit: "count", numeric: true, value: (r) => r.devices },
  { id: "seen", header: "Last seen", date: true, value: (r) => r.seen },
  { id: "line", header: "Line", filter: "select", value: (r) => r.line },
];

test("sort: numbers numerically, text naturally, empty values last in both directions", () => {
  assert.deepEqual(sortRows(rows, cols, { id: "devices", dir: "asc" }).map((r) => r.id), ["2", "4", "1", "3"]);
  assert.deepEqual(sortRows(rows, cols, { id: "devices", dir: "desc" }).map((r) => r.id), ["1", "4", "2", "3"]);
  assert.deepEqual(sortRows(rows, cols, { id: "name", dir: "asc" }).map((r) => r.id), ["4", "3", "2", "1"]);
  assert.deepEqual(sortRows(rows, cols, { id: "seen", dir: "desc" }).map((r) => r.id), ["4", "1", "3", "2"]);
});
test("sort is stable, does not mutate, and ignores an unknown column", () => {
  const copy = [...rows];
  assert.deepEqual(sortRows(rows, cols, { id: "line", dir: "asc" }).map((r) => r.id), ["1", "3", "2", "4"]);
  assert.deepEqual(rows, copy);
  assert.deepEqual(sortRows(rows, cols, { id: "nope", dir: "asc" }), rows);
  assert.deepEqual(sortRows(rows, cols, null), rows);
});
test("filter: the box searches every column; column filters narrow further", () => {
  assert.deepEqual(filterRows(rows, cols, "press", {}).map((r) => r.id), ["1", "2"]);
  assert.deepEqual(filterRows(rows, cols, "", { line: "A" }).map((r) => r.id), ["1", "3"]);
  assert.deepEqual(filterRows(rows, cols, "press", { line: "B" }).map((r) => r.id), ["2"]);
  assert.deepEqual(filterRows(rows, cols, "  ", {}).length, 4);
  assert.deepEqual(filterRows(rows, cols, "2026-12-05", {}).map((r) => r.id), ["4"]);
});
test("csv: shown rows and visible columns only, units in headers, quoting, formula guard", () => {
  const out = toCsv(sortRows(rows, cols, { id: "devices", dir: "asc" }), cols.filter((c) => c.id !== "line"));
  const lines = out.trim().split("\r\n");
  assert.equal(lines[0], "Machine,Devices (count),Last seen");
  assert.equal(lines[1], "press 2,3,");
  assert.equal(lines[2], "'=cmd|calc,7,2026-12-05");
  assert.equal(lines.length, 5);
  assert.match(toCsv([{ ...rows[0], name: 'a,"b"' }], cols), /"a,""b"""/);
});
test("one date format", () => {
  assert.equal(formatDate("2026-12-01"), "1 Dec 2026");
  assert.equal(formatDate("2026-12-01T23:30:00Z"), "1 Dec 2026");
  assert.equal(formatDate("not a date"), "not a date");
  assert.equal(formatDate(null), "");
});
test("headers carry the unit; counts read '24 of 312 machines'", () => {
  assert.equal(headerLabel(cols[1]), "Devices (count)");
  assert.equal(headerLabel(cols[0]), "Machine");
  assert.equal(countLabel(24, 312, { one: "machine", many: "machines" }), "24 of 312 machines");
  assert.equal(countLabel(1, 1, { one: "machine", many: "machines" }), "1 machine");
  assert.equal(countLabel(0, 5, { one: "machine", many: "machines" }), "0 of 5 machines");
});
test("phone cards show the first 3 visible columns unless some are marked", () => {
  assert.deepEqual(phoneColumns(cols, new Set()).map((c) => c.id), ["name", "devices", "seen"]);
  assert.deepEqual(phoneColumns(cols, new Set(["devices"])).map((c) => c.id), ["name", "seen", "line"]);
  assert.deepEqual(phoneColumns([{ ...cols[0], phone: 2 }, { ...cols[1], phone: 1 }, cols[2], cols[3]], new Set()).map((c) => c.id), ["devices", "name", "seen"]);
});
test("prefs: stored per table per user; bad data falls back", () => {
  assert.equal(prefsKey("machines", "u1"), "cl.table.v1.machines.u1");
  assert.equal(prefsKey("machines", null), "cl.table.v1.machines.anon");
  const p: Prefs = { sort: { id: "name", dir: "desc" }, query: "x", filters: { line: "A" }, hidden: ["seen"], density: "compact" };
  assert.deepEqual(parsePrefs(JSON.stringify(p), cols), p);
  assert.equal(parsePrefs("{oops", cols), null);
  assert.equal(parsePrefs(null, cols), null);
  const odd = parsePrefs(JSON.stringify({ sort: { id: "gone", dir: "up" }, filters: { gone: "x", line: 5 }, hidden: ["gone", "seen", "name"], density: "huge" }), [{ ...cols[0], pinned: true }, ...cols.slice(1)])!;
  assert.equal(odd.sort, null);
  assert.deepEqual(odd.filters, {});
  assert.deepEqual(odd.hidden, ["seen"]);
  assert.equal(odd.density, "comfortable");
  assert.deepEqual(mergePrefs({ sort: null, query: "", filters: {}, hidden: [], density: "comfortable" }, { query: "q" }).query, "q");
});

test("sortValue sorts by something other than the shown text; searchText adds searchable text", () => {
  const c: Column<R>[] = [{ id: "name", header: "Machine", value: (r) => r.name, sortValue: (r) => r.devices }, { id: "x", header: "X", value: () => "", searchText: (r) => `${r.line} line` }];
  assert.deepEqual(sortRows(rows, c, { id: "name", dir: "asc" }).map((r) => r.id), ["2", "4", "1", "3"]);
  assert.deepEqual(filterRows(rows, c, "b line", {}).map((r) => r.id), ["2", "4"]);
});
