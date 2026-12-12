import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_PREVIEW } from "./demo";
import {
  allRowsLabel, applyEdits, blockers, cell, duplicateFields, fieldOptions, mappingOf, originLabel, personalDataColumns, rowsLabel, savedNote, summaryLine,
} from "./logic";

test("the demo is the real preview of the synthetic SQL Server export", () => {
  assert.equal(DEMO_PREVIEW.target, "stops");
  assert.equal(DEMO_PREVIEW.preview_rows.length, 5);
  assert.equal(DEMO_PREVIEW.columns.find((c) => c.header === "StopID")?.origin, "ai");
});

test("AI is always labelled as needing review", () => {
  assert.equal(originLabel("ai").text, "AI suggestion · needs review");
  assert.equal(originLabel("unplaced").text, "Not placed: kept as a note");
});

test("a person's choice wins and unplaced columns are kept as notes", () => {
  const cols = [{ ...DEMO_PREVIEW.columns[0], field: null }, ...DEMO_PREVIEW.columns.slice(1)];
  const m = mappingOf(cols);
  assert.equal(m.StopID, "notes");
  const edited = applyEdits(cols, { EnteredBy: "skip" });
  assert.equal(edited.find((c) => c.header === "EnteredBy")?.origin, "person");
  assert.equal(mappingOf(edited).EnteredBy, "skip");
});

test("field options end with keep as note and skip; needed fields say so", () => {
  const o = fieldOptions(DEMO_PREVIEW.fields);
  assert.equal(o[0].label, "Start (needed)");
  assert.deepEqual(o.slice(-2).map((x) => x.value), ["notes", "skip"]);
});

test("blockers: a field twice, a missing field, the confirmation box", () => {
  const twice = applyEdits(DEMO_PREVIEW.columns, { EndTime: "start" });
  assert.deepEqual(duplicateFields(twice), ["start"]);
  assert.match(blockers(DEMO_PREVIEW, twice, { checked: true, idealCycle: null })[0], /Each field once: start/);
  assert.deepEqual(blockers(DEMO_PREVIEW, DEMO_PREVIEW.columns, { checked: false, idealCycle: null }),
    ["Check each column and the preview, then tick the box."]);
  assert.deepEqual(blockers(DEMO_PREVIEW, DEMO_PREVIEW.columns, { checked: true, idealCycle: null }), []);
  const prod = { ...DEMO_PREVIEW, needs: ["ideal_cycle_seconds"], missing: ["good or total"] };
  assert.deepEqual(blockers(prod, DEMO_PREVIEW.columns, { checked: true, idealCycle: null }),
    ["Map a column to: good or total.", "Give the ideal cycle time (seconds per part)."]);
  assert.deepEqual(blockers({ ...DEMO_PREVIEW, no_questions: true }, DEMO_PREVIEW.columns, { checked: false, idealCycle: null }), []);
});

test("summary names every skip reason", () => {
  assert.equal(summaryLine(DEMO_PREVIEW.summary),
    "5 rows will be imported; 2 skipped (1 the same values as an earlier row, 1 no end time and no duration (an open stop): not counted).");
  assert.equal(summaryLine({ ...DEMO_PREVIEW.summary, skipped: 0, reasons: [] }, true), "5 rows imported; nothing skipped.");
  assert.equal(rowsLabel({ code: "totals", stage: "file", reason: "x", count: 10, rows: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] }),
    "rows 1, 2, 3, 4, 5, 6, 7, 8 and 2 more");
});

test("cells show times, matched machines and what is not matched yet", () => {
  const r = DEMO_PREVIEW.preview_rows[0];
  assert.equal(cell(r, "started_at"), "2026-11-02 06:10");
  assert.equal(cell(r, "machine"), "Filler 1");
  assert.equal(cell({ machine: null, machine_raw: "CASEPACKER_04" }, "machine"), "CASEPACKER_04 (not matched yet)");
  assert.equal(cell({ fault_code: null }, "fault_code"), "-");
});

test("saved note: reused and changed", () => {
  assert.equal(savedNote(DEMO_PREVIEW), null);
  const reused = { ...DEMO_PREVIEW, saved: { ...DEMO_PREVIEW.saved, status: "reused" as const, source_name: "Dashboard", confirmed_at: "2026-11-07T10:00:00Z" } };
  assert.equal(savedNote(reused), 'Same columns as the last import of "Dashboard" (confirmed 2026-11-07). Nothing to confirm.');
  const changed = { ...reused, saved: { ...reused.saved, status: "changed" as const, added_headers: ["Reason"], removed_headers: ["StopReason"] } };
  assert.equal(savedNote(changed), 'The columns changed since the last import of "Dashboard" (new: Reason; gone: StopReason). Confirm them again.');
});

test("every skipped row is listed, and a names column is called out (brief 171)", () => {
  const r = { code: "no_end", stage: "rules" as const, reason: "x", count: 10, rows: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] };
  assert.equal(allRowsLabel(r), "rows 1, 2, 3, 4, 5, 6, 7, 8, 9, 10");
  assert.equal(allRowsLabel({ ...r, count: 205, rows: [3, 4] }), "rows 3, 4 and 203 more");
  const cols = DEMO_PREVIEW.columns.map((c, i) => (i === 0
    ? { ...c, warnings: ["Looks like people's names. Remove personal data from the file before importing."] } : c));
  assert.deepEqual(personalDataColumns(cols), [DEMO_PREVIEW.columns[0].header]);
  assert.deepEqual(personalDataColumns(DEMO_PREVIEW.columns), []);
});
