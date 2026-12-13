import assert from "node:assert/strict";
import { test } from "node:test";
import { EMPTY_COPY, FIRST_DAY_STEPS, NO_COUNTS, firstDayProgress, foundSummary, importerHref } from "./first-day-logic";

test("six steps in the pilot kit's order, each with a reason", () => {
  assert.deepEqual(FIRST_DAY_STEPS.map((s) => s.key), ["stops", "work_orders", "assets", "plc", "storeroom", "manuals"]);
  for (const s of FIRST_DAY_STEPS) assert.ok(s.why.length > 20 && !s.why.includes("\n"));
});

test("an empty tenant: nothing done, the stop log is next", () => {
  const p = firstDayProgress(NO_COUNTS, "line-a1");
  assert.equal(p.done, 0);
  assert.equal(p.label, "0 of 6 files in");
  assert.equal(p.allDone, false);
  assert.equal(p.next?.key, "stops");
  assert.equal(p.steps[0].href, "/add-data/table?line=line-a1");
});

test("a step is done when a file of its kind is in", () => {
  const p = firstDayProgress({ ...NO_COUNTS, stops: 40, assets: 3 }, null);
  assert.deepEqual(p.steps.filter((s) => s.done).map((s) => s.key), ["stops", "assets"]);
  assert.equal(p.next?.key, "work_orders");
  assert.equal(firstDayProgress({ stops: 1, work_orders: 1, assets: 1, plc: 1, storeroom: 1, manuals: 1 }, null).allDone, true);
});

test("the stop log link needs no line to work", () => {
  assert.equal(importerHref("stops", null), "/add-data");
  assert.equal(importerHref("assets", "x"), "/import/assets");
  assert.equal(importerHref("stops", "a b"), "/add-data/table?line=a%20b");
});

test("every empty page names what fills it", () => {
  assert.match(EMPTY_COPY.stops.body, /Import your stop log to see minutes lost/);
  for (const c of Object.values(EMPTY_COPY)) assert.ok(/^(Import|Upload)/.test(c.body) && /^(Import|Upload)/.test(c.cta));
});

test("found summary counts, skips with reasons, and keeps the baseline window", () => {
  const f = foundSummary({ imported: 41, summary: { data_rows: 44, imported: 41, skipped: 3, notes_columns: [], skipped_columns: [],
    reasons: [{ code: "no_start", stage: "rules", reason: "no start time", count: 3, rows: [4, 9, 12] }] } }, "Mar 3 – Apr 2");
  assert.equal(f.headline, "41 stops counted, 3 rows skipped");
  assert.deepEqual(f.reasons, ["3 rows: no start time"]);
  assert.equal(f.baseline, "Mar 3 – Apr 2");
  assert.equal(foundSummary({ imported: 1, summary: { data_rows: 1, imported: 1, skipped: 0, reasons: [], notes_columns: [], skipped_columns: [] } }, null).headline, "1 stop counted");
});
