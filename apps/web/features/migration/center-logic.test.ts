import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_ASSET_DRY_RUN, DEMO_ASSET_MAPPING, DEMO_RECONCILE_AFTER, DEMO_RECONCILE_BEFORE, DEMO_SOURCES } from "./center-demo-data";
import {
  dryRunHeadline, dryRunTone, duplicateText, entityLabel, fieldLabel, groupSources, mappingRows, nextAction,
  problemCounts, reconciliationText, setMapping, stepTitle, stillMissing, uploadFields,
} from "./center-logic";
import type { MigrationProgress, MigrationStep } from "./center-types";

test("source cards group in a fixed order and every card says it never writes", () => {
  const groups = groupSources(DEMO_SOURCES);
  assert.deepEqual(groups.map((g) => g.group), ["cmms", "spreadsheet", "sql", "mes", "historian", "projects", "manuals"]);
  assert.equal(groups[0].cards[0].key, "maximo");
  assert.ok(DEMO_SOURCES.every((s) => /never/i.test(s.never)));
});

test("labels read plainly", () => {
  assert.equal(fieldLabel("external_id"), "Record id");
  assert.equal(fieldLabel("some_new_field"), "Some new field");
  assert.equal(entityLabel("work_orders"), "Work orders");
  assert.equal(entityLabel(null), "");
});

test("mapping rows follow the importer's fields and flag unmet required groups", () => {
  const rows = mappingRows(DEMO_ASSET_MAPPING);
  assert.equal(rows[0].field, "external_id");
  assert.equal(rows[0].header, "ASSETNUM");
  assert.equal(rows[0].how, "importer_profile");
  assert.ok(rows.every((r) => !r.missing));
  const cleared = setMapping(DEMO_ASSET_MAPPING.column_map, "external_id", "");
  const after = mappingRows({ ...DEMO_ASSET_MAPPING, missing: [["external_id"]] }, cleared);
  assert.equal(after[0].missing, true);
  assert.deepEqual(stillMissing({ missing: [["external_id"]] }, cleared), [["external_id"]]);
});

test("a header feeds one field only", () => {
  const map = setMapping({ external_id: "ASSETNUM", description: "DESCRIPTION" }, "model", "DESCRIPTION");
  assert.deepEqual(map, { external_id: "ASSETNUM", model: "DESCRIPTION" });
  assert.deepEqual(setMapping(map, "model", ""), { external_id: "ASSETNUM" });
});

test("dry-run summary, problems and duplicates", () => {
  assert.match(dryRunHeadline(DEMO_ASSET_DRY_RUN), /^4 of 5 rows ready: \d new/);
  assert.equal(dryRunTone(DEMO_ASSET_DRY_RUN), "warning");
  assert.deepEqual(problemCounts(DEMO_ASSET_DRY_RUN).map((p) => p.label),
    ["Rejected rows", "Possible duplicates", "Unmatched machines"]);
  assert.equal(duplicateText({ by: "serial", value: "sn-1002", against: "file", other_row: 3 }), 'Same serial "sn-1002" as row 3');
  assert.equal(duplicateText({ by: "name", value: "x", against: "existing" }), 'Same name "x" as a machine already in Racklore');
  assert.match(dryRunHeadline({ ...DEMO_ASSET_DRY_RUN, importable: false }), /per machine/);
});

test("reconciliation text", () => {
  assert.match(reconciliationText(DEMO_RECONCILE_BEFORE), /missing in Racklore/);
  assert.match(reconciliationText(DEMO_RECONCILE_AFTER), /^In sync/);
});

test("step titles and next actions", () => {
  const step = { kind: "dry_run", entity: "assets", counts: { total_rows: 5 }, report: {} } as unknown as MigrationStep;
  assert.equal(stepTitle(step), "Dry run · assets · 5 rows");
  const phase = { kind: "phase", entity: null, counts: {}, report: { from: "line_pilot", to: "parallel_run" } } as unknown as MigrationStep;
  assert.equal(stepTitle(phase), "Phase · line pilot to parallel run");
  const prog = (phase: string, steps_done: Record<string, number> = {}, cutover = {}) =>
    ({ project: { phase, cutover }, steps_done } as unknown as MigrationProgress);
  assert.match(nextAction(prog("discover")), /Nothing is written/);
  assert.match(nextAction(prog("line_pilot", { import: 1 })), /parallel run/);
  assert.match(nextAction(prog("cutover", {}, { signed_off_at: "x" })), /Nothing was deleted/);
});

test("upload fields", () => {
  assert.deepEqual(uploadFields(null, null), {});
  assert.deepEqual(uploadFields("assets", { external_id: "A" }), { entity: "assets", column_map: '{"external_id":"A"}' });
});
