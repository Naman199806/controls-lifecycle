import { test } from "node:test";
import assert from "node:assert/strict";
import {
  buildRows, explainMissing, freshness, plainImportError, staleInboxItems, type ImportRecord,
} from "./hub-logic";

const NOW = new Date("2026-12-13T12:00:00Z");
const ago = (h: number) => new Date(NOW.getTime() - h * 3_600_000).toISOString();
const rec = (o: Partial<ImportRecord>): ImportRecord => ({
  id: "r", source: "stops", at: ago(1), by: "You", file: "stops.csv", result: "ok", rowsIn: 10, rowsSkipped: 0, ...o,
});
const counts = { stops: 0, work_orders: 0, assets: 0, plc: 0, storeroom: 0, manuals: 0 };

test("freshness: green under 24 h, amber under 7 days, red older, none when never", () => {
  assert.equal(freshness(ago(3), NOW).level, "green");
  assert.equal(freshness(ago(23.9), NOW).level, "green");
  assert.equal(freshness(ago(24), NOW).level, "amber");
  assert.equal(freshness(ago(24 * 6.9), NOW).level, "amber");
  assert.equal(freshness(ago(24 * 7), NOW).level, "red");
  assert.equal(freshness(null, NOW).level, "none");
  assert.equal(freshness(ago(3), NOW).label, "3 hours ago");
  assert.equal(freshness(ago(50), NOW).label, "2 days ago");
});

test("one row per source with last import, rows in, rows skipped and one action", () => {
  const rows = buildRows({
    counts, now: NOW, lineId: "line-a1", connections: null,
    history: [rec({ rowsIn: 80, rowsSkipped: 6 }), rec({ id: "old", at: ago(500), rowsIn: 1 })],
  });
  assert.deepEqual(rows.map((r) => r.key), ["stops", "work_orders", "assets", "plc", "storeroom", "manuals", "connections", "watched"]);
  const stops = rows[0];
  assert.equal(stops.rowsIn, 80);
  assert.equal(stops.rowsSkipped, 6);
  assert.equal(stops.fresh, "green");
  assert.equal(stops.action.label, "Re-import");
  assert.equal(stops.action.href, "/add-data/table?line=line-a1");
  assert.equal(stops.skippedHref, "/add-data/source/stops");
  const wo = rows[1];
  assert.equal(wo.fresh, "none");
  assert.equal(wo.action.label, "Import");
});

test("a failed last import turns the action into Fix and keeps the reason", () => {
  const rows = buildRows({
    counts, now: NOW, lineId: null, connections: null,
    history: [rec({ source: "storeroom", result: "failed", rowsIn: 0, message: "Column 'Part' is missing." })],
  });
  const s = rows.find((r) => r.key === "storeroom")!;
  assert.equal(s.action.label, "Fix");
  assert.equal(s.lastResult, "failed");
  assert.match(s.problem!, /Column 'Part'/);
  assert.equal(s.lastAt, null, "a failed import does not make the data fresh");
});

test("rows in fall back to what the line already holds", () => {
  const rows = buildRows({ counts: { ...counts, assets: 41 }, now: NOW, lineId: null, connections: null, history: [] });
  assert.equal(rows.find((r) => r.key === "assets")!.rowsIn, 41);
  assert.equal(rows.find((r) => r.key === "assets")!.rowsSkipped, null);
});

test("live connections use their last_seen", () => {
  const rows = buildRows({ counts, now: NOW, lineId: null, history: [], connections: { count: 2, lastSeen: ago(30) } });
  const c = rows.find((r) => r.key === "connections")!;
  assert.equal(c.fresh, "amber");
  assert.equal(c.rowsIn, null);
});

test("a source going red makes exactly one inbox item", () => {
  const rows = buildRows({
    counts, now: NOW, lineId: null, connections: null,
    history: [rec({ at: ago(24 * 9) }), rec({ id: "b", source: "assets", at: ago(2) })],
  });
  const items = staleInboxItems(rows);
  assert.equal(items.length, 1);
  assert.equal(items[0].id, "data-stale:stops");
  assert.match(items[0].text, /Stop log/);
  assert.equal(items[0].action.href, "/add-data");
  assert.equal(staleInboxItems(rows).length, 1, "same id every time, so it never duplicates");
});

test("a missing column names the fix", () => {
  assert.equal(
    explainMissing("End", ["Stop start", "Stop end", "Reason"]),
    "Column 'End' missing: map 'Stop end' or give a duration.",
  );
  assert.equal(explainMissing("Machine", ["Foo"]), "Column 'Machine' missing: map a column to it, or import into one machine.");
});

test("errors are plain words, never a stack trace", () => {
  const stack = "TypeError: x is undefined\n    at parse (file.js:10:5)\n    at run (file.js:20:1)";
  const out = plainImportError(new Error(stack));
  assert.ok(!/at parse|TypeError|file\.js/.test(out), out);
  assert.match(plainImportError("Traceback (most recent call last):\n  File \"x.py\", line 1"), /could not read/i);
  assert.match(plainImportError(new Error("Failed to fetch")), /reach/i);
  assert.equal(plainImportError("The file is empty."), "The file is empty.");
});
