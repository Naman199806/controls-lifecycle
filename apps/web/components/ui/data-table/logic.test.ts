import assert from "node:assert/strict";
import { test } from "node:test";
import {
  addView, parseViews, removeView, sameView, viewsKey,
  allSelected, announce, cardSplit, countLabel, filterChips, filterRows, moveColumn, navKey, orderColumns, pruneSelection, removeChip, rowHeight, scrollToRow, stepIndex, toggleId, virtualWindow, VIRTUAL_FROM,
  formatDate, headerLabel, mergePrefs, parsePrefs, phoneColumns, prefsKey, sortRows, toCsv,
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
  const p: Prefs = { sort: { id: "name", dir: "desc" }, query: "x", filters: { line: "A" }, hidden: ["seen"], density: "compact", order: ["line", "name"] };
  assert.deepEqual(parsePrefs(JSON.stringify(p), cols), p);
  assert.equal(parsePrefs("{oops", cols), null);
  assert.equal(parsePrefs(null, cols), null);
  const odd = parsePrefs(JSON.stringify({ sort: { id: "gone", dir: "up" }, filters: { gone: "x", line: 5 }, hidden: ["gone", "seen", "name"], density: "huge" }), [{ ...cols[0], pinned: true }, ...cols.slice(1)])!;
  assert.equal(odd.sort, null);
  assert.deepEqual(odd.filters, {});
  assert.deepEqual(odd.hidden, ["seen"]);
  assert.equal(odd.density, "comfortable");
  assert.deepEqual(mergePrefs({ sort: null, query: "", filters: {}, hidden: [], density: "comfortable", order: [] }, { query: "q" }).query, "q");
});

test("sortValue sorts by something other than the shown text; searchText adds searchable text", () => {
  const c: Column<R>[] = [{ id: "name", header: "Machine", value: (r) => r.name, sortValue: (r) => r.devices }, { id: "x", header: "X", value: () => "", searchText: (r) => `${r.line} line` }];
  assert.deepEqual(sortRows(rows, c, { id: "name", dir: "asc" }).map((r) => r.id), ["2", "4", "1", "3"]);
  assert.deepEqual(filterRows(rows, c, "b line", {}).map((r) => r.id), ["2", "4"]);
});

test("column order: chosen first, new columns follow, moves stop at the edges", () => {
  assert.deepEqual(orderColumns(cols, ["line", "name"]).map((c) => c.id), ["line", "name", "devices", "seen"]);
  assert.deepEqual(orderColumns(cols, ["gone", "seen"]).map((c) => c.id), ["seen", "name", "devices", "line"]);
  assert.deepEqual(orderColumns(cols, []), cols);
  assert.deepEqual(moveColumn(cols, [], "devices", -1), ["devices", "name", "seen", "line"]);
  assert.deepEqual(moveColumn(cols, [], "name", -1), ["name", "devices", "seen", "line"]);
  assert.deepEqual(moveColumn(cols, [], "line", 1), ["name", "devices", "seen", "line"]);
});
test("prefs: unknown and repeated order ids are dropped", () => {
  const p = parsePrefs(JSON.stringify({ order: ["seen", "seen", "gone", "name", 4] }), cols)!;
  assert.deepEqual(p.order, ["seen", "name"]);
  assert.deepEqual(parsePrefs("{}", cols)!.order, []);
});
test("filter chips: one per active filter, removable; the search is a chip too", () => {
  const chips = filterChips(cols, " press ", { line: "A", gone: "x" });
  assert.deepEqual(chips, [{ key: "q", label: "Search: press" }, { key: "line", label: "Line: A" }]);
  assert.deepEqual(removeChip("press", { line: "A" }, "line"), { query: "press", filters: {} });
  assert.deepEqual(removeChip("press", { line: "A" }, "q"), { query: "", filters: { line: "A" } });
  assert.deepEqual(filterChips(cols, "", {}), []);
});
test("announcements say what a screen reader needs", () => {
  const n = { one: "machine", many: "machines" };
  assert.equal(announce(2, 4, n), "2 of 4 machines shown");
  assert.equal(announce(4, 4, n), "4 machines shown");
  assert.equal(announce(0, 4, n), "No machines match");
  assert.equal(announce(0, 0, n), "No machines");
});
test("selection: toggle, select all shown, and drop what is no longer shown", () => {
  let s = toggleId(new Set(), "1");
  s = toggleId(s, "2");
  assert.deepEqual([...s], ["1", "2"]);
  assert.deepEqual([...toggleId(s, "1")], ["2"]);
  assert.equal(allSelected(s, ["1", "2"]), true);
  assert.equal(allSelected(s, ["1", "2", "3"]), false);
  assert.equal(allSelected(new Set(), []), false);
  assert.deepEqual([...pruneSelection(s, ["2", "9"])], ["2"]);
  assert.equal(pruneSelection(s, ["1", "2"]), s);
});
test("keyboard: arrows and j/k move, x selects, Enter opens; j/k can be turned off", () => {
  assert.equal(navKey("j"), "down"); assert.equal(navKey("k"), "up");
  assert.equal(navKey("j", false), null); assert.equal(navKey("ArrowDown", false), "down");
  assert.equal(navKey("x"), "select"); assert.equal(navKey("Enter"), "open"); assert.equal(navKey("a"), null);
  assert.equal(stepIndex(0, "up", 5), 0); assert.equal(stepIndex(4, "down", 5), 4);
  assert.equal(stepIndex(2, "down", 5), 3); assert.equal(stepIndex(2, "last", 5), 4); assert.equal(stepIndex(2, "first", 5), 0);
  assert.equal(stepIndex(2, "select", 5), 2); assert.equal(stepIndex(3, "down", 0), 0);
});
test("virtual rows: 5,000 rows draw a few dozen, padded so the scrollbar is right", () => {
  const h = rowHeight("comfortable");
  assert.ok(VIRTUAL_FROM <= 5000);
  const top = virtualWindow(5000, 0, 600, h);
  assert.equal(top.start, 0);
  assert.ok(top.end - top.start < 40, `${top.end - top.start} rows drawn`);
  assert.equal(top.padTop, 0);
  assert.equal(top.padTop + (top.end - top.start) * h + top.padBottom, 5000 * h);
  const mid = virtualWindow(5000, 100_000, 600, h);
  assert.ok(mid.start <= Math.floor(100_000 / h) && mid.end >= Math.ceil(100_700 / h));
  assert.ok(mid.end - mid.start < 40);
  assert.equal(mid.padTop + (mid.end - mid.start) * h + mid.padBottom, 5000 * h);
  const bottom = virtualWindow(5000, 5000 * h, 600, h);
  assert.equal(bottom.end, 5000); assert.equal(bottom.padBottom, 0); assert.ok(bottom.end > bottom.start);
  assert.deepEqual(virtualWindow(0, 0, 600, h), { start: 0, end: 0, padTop: 0, padBottom: 0 });
  assert.equal(rowHeight("compact") < h, true);
});
test("scroll to a row only when it is out of view", () => {
  assert.equal(scrollToRow(3, 0, 600, 44), null);
  assert.equal(scrollToRow(100, 0, 600, 44, 36), 100 * 44 + 44 - 600 + 36);
  assert.equal(scrollToRow(2, 500, 600, 44), 88);
});
test("phone card: three fields up front, the rest behind expand (not the actions column)", () => {
  const wide: Column<R>[] = [...cols, { id: "act", header: "", value: () => "", noExport: true }, { id: "z", header: "Z", value: () => "z" }];
  const { main, more } = cardSplit(wide);
  assert.deepEqual(main.map((c) => c.id), ["name", "devices", "seen"]);
  assert.deepEqual(more.map((c) => c.id), ["line", "z"]);
  assert.deepEqual(cardSplit(cols.slice(0, 2)).more, []);
});
test("csv matches the view: filtered, sorted, in the chosen column order and without hidden columns", () => {
  const view = sortRows(filterRows(rows, cols, "", { line: "A" }), cols, { id: "devices", dir: "desc" });
  const shownCols = orderColumns(cols, ["line", "name"]).filter((c) => c.id !== "seen");
  assert.equal(toCsv(view, shownCols), "Line,Machine,Devices (count)\r\nA,Press 10,12\r\nA,Mixer,\r\n");
});

test("saved views: add, replace by name, cap, remove, and clean against today's columns", () => {
  const p: Prefs = { sort: { id: "name", dir: "asc" }, query: "press", filters: { line: "A" }, hidden: [], density: "compact", order: [] };
  let v = addView([], " Line A ", p, "1");
  assert.deepEqual(v.map((x) => x.name), ["Line A"]);
  v = addView(v, "line a", { ...p, query: "" }, "2");
  assert.deepEqual(v.map((x) => x.id), ["2"]);
  assert.equal(addView(v, "   ", p, "3"), v);
  for (let i = 0; i < 20; i++) v = addView(v, `v${i}`, p, String(i));
  assert.equal(v.length, 12);
  assert.deepEqual(removeView(v, v[0].id).length, 11);
  const stored = JSON.stringify([{ id: "1", name: "A", prefs: { ...p, filters: { gone: "x", line: "A" }, sort: { id: "gone", dir: "asc" } } }, { id: 2 }, { id: "3", name: "", prefs: p }]);
  const back = parseViews(stored, cols);
  assert.equal(back.length, 1);
  assert.deepEqual(back[0].prefs.filters, { line: "A" });
  assert.equal(back[0].prefs.sort, null);
  assert.deepEqual(parseViews("nope", cols), []);
  assert.deepEqual(parseViews(null, cols), []);
  assert.equal(viewsKey("t", "u"), "cl.table.views.v1.t.u");
  assert.equal(sameView(p, { ...p, query: " press " }), true);
  assert.equal(sameView(p, { ...p, density: "comfortable" }), false);
});
